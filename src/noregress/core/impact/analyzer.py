"""Impact analyzer — detects potential side effects from code changes.

Pipeline:
1. Collect symbol changes from all modified files (via AST diff).
2. For each removed / renamed / signature-changed symbol, search the entire
   codebase for references (callers, imports) using tree-sitter queries + regex fallback.
3. Feed the collected context to the LLM for semantic risk assessment.
4. Return structured ImpactReport with severity levels and recommendations.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

from noregress.core.diff.models import DiffResult, FileDiff, SymbolChange
from noregress.core.parser.registry import ParserRegistry

if TYPE_CHECKING:
    from noregress.core.content_provider import ContentProvider
    from noregress.core.coverage import CoverageTrace
    from noregress.llm.base import LLMProvider

logger = logging.getLogger(__name__)


class Severity(str, Enum):
    """Impact severity level."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Verdict(str, Enum):
    """Verdict de régression — l'avis tranché sur chaque changement.

    - REGRESSION   : régression certaine (le code va casser).
    - RISK         : risque de régression (comportement modifié, à vérifier).
    - SAFE         : pas de régression (rétro-compatible, cosmétique).
    - UNDETERMINED : verdict non déterminé (analyse statique seule, pas de LLM).
    """

    REGRESSION = "regression"
    RISK = "risk"
    SAFE = "safe"
    UNDETERMINED = "undetermined"

    @property
    def label(self) -> str:
        """Libellé affichable en français."""
        labels = {
            "regression": "RÉGRESSION",
            "risk": "RISQUE DE RÉGRESSION",
            "safe": "PAS DE RÉGRESSION",
            "undetermined": "NON DÉTERMINÉ",
        }
        return labels.get(self.value, self.value)

    @property
    def color(self) -> str:
        """Couleur pour l'affichage (hex 6 chiffres)."""
        colors = {
            "regression": "#e44444",
            "risk": "#e88000",
            "safe": "#44aa99",
            "undetermined": "#888888",
        }
        return colors.get(self.value, "#888888")

    @property
    def rgba_bg(self) -> str:
        """Couleur de fond semi-transparente pour le CSS (rgba)."""
        rgbs = {
            "regression": "rgba(228,68,68,0.15)",
            "risk": "rgba(232,128,0,0.15)",
            "safe": "rgba(68,170,153,0.15)",
            "undetermined": "rgba(136,136,136,0.15)",
        }
        return rgbs.get(self.value, "rgba(136,136,136,0.15)")


@dataclass
class ImpactItem:
    """A single detected side-effect risk."""

    severity: Severity
    file_path: str
    symbol_name: str
    symbol_kind: str
    change_type: str
    summary: str
    affected_locations: list[str] = field(default_factory=list)
    # True quand la recherche de références a atteint son cap : la liste
    # ci-dessus est une borne inférieure, pas un inventaire exhaustif
    references_truncated: bool = False
    # Propagation transitive : chaînes « symbole ← appelant ← appelant de
    # l'appelant » (les appelants directs seuls restent dans affected_locations)
    call_chains: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    # Plan de recette : tests fonctionnels manuels ciblés (proposés par le LLM)
    manual_checks: list[str] = field(default_factory=list)
    # Cas de test automatisés suggérés par le LLM (symbole jamais exécuté)
    suggested_tests: list[str] = field(default_factory=list)
    llm_reasoning: str = ""
    # Verdict de régression (donné par le LLM ou déduit statiquement)
    verdict: Verdict = Verdict.UNDETERMINED
    # Source code context (populated from SymbolChange / FileDiff)
    old_code: str = ""       # Old version of the symbol (signature + body)
    new_code: str = ""       # New version of the symbol (signature + body)
    old_signature: str = ""  # First line of old definition
    new_signature: str = ""  # First line of new definition
    diff_snippet: str = ""   # Unified diff of the changed lines
    caller_code: str = ""    # Code snippets from files that reference this symbol
    # Croisement avec la trace d'exécution (coverage) :
    # True = exécuté pendant la trace, False = jamais exécuté,
    # None = pas d'information (pas de trace, fichier absent, symbole supprimé)
    executed: bool | None = None


@dataclass
class ImpactReport:
    """Aggregated impact analysis result."""

    items: list[ImpactItem] = field(default_factory=list)
    # True quand une trace de couverture a été croisée avec le diff
    coverage_loaded: bool = False
    # Comparaison A/B des tests (core.abtest.ABTestResult), attachée après
    # coup quand l'utilisateur a fourni une commande de tests
    ab_result: object | None = None
    # Golden run (core.goldenrun.GoldenRunResult), attaché après coup quand
    # l'utilisateur a fourni une commande de caractérisation
    golden_result: object | None = None

    @property
    def coverage_summary(self) -> str | None:
        """Synthèse du croisement diff × trace d'exécution, ou None sans trace.

        C'est la phrase-clé du rapport : les régressions qui survivent aux
        tests se cachent dans les symboles modifiés jamais exécutés.
        """
        if not self.coverage_loaded:
            return None
        total = len(self.items)
        not_executed = sum(1 for item in self.items if item.executed is False)
        unknown = sum(1 for item in self.items if item.executed is None)
        msg = (
            f"{total} symbole(s) modifié(s), dont {not_executed} jamais "
            f"exécuté(s) pendant vos tests"
        )
        if unknown:
            msg += f" ({unknown} sans information de couverture)"
        return msg

    @property
    def counts(self) -> dict[str, int]:
        """Counts per severity for quick display."""
        counts: dict[str, int] = {}
        for item in self.items:
            counts[item.severity.value] = counts.get(item.severity.value, 0) + 1
        return counts

    @property
    def global_verdict(self) -> Verdict:
        """Verdict global agrégé — le verdict le plus grave parmi tous les items.

        REGRESSION > RISK > UNDETERMINED > SAFE

        Une régression prouvée par la comparaison A/B des tests (vert en A,
        rouge en B) force le verdict : c'est un fait observé, pas une estimation.
        Une différence de golden run est aussi un fait observé, mais elle peut
        être voulue (montée de version) : elle élève le verdict à RISK au
        minimum, jamais à REGRESSION.
        """
        if self.ab_result is not None and self.ab_result.proven_regressions:
            return Verdict.REGRESSION

        golden_diff = (
            self.golden_result is not None and not self.golden_result.identical
        )

        if not self.items:
            return Verdict.RISK if golden_diff else Verdict.SAFE

        has_regression = any(item.verdict == Verdict.REGRESSION for item in self.items)
        if has_regression:
            return Verdict.REGRESSION

        has_risk = any(item.verdict == Verdict.RISK for item in self.items)
        if has_risk or golden_diff:
            return Verdict.RISK

        has_undetermined = any(
            item.verdict == Verdict.UNDETERMINED for item in self.items
        )
        if has_undetermined:
            return Verdict.UNDETERMINED

        return Verdict.SAFE

    @property
    def has_manual_checks(self) -> bool:
        """True si au moins un item porte un plan de recette (pour les rapports)."""
        return any(item.manual_checks for item in self.items)

    @property
    def verdict_counts(self) -> dict[str, int]:
        """Counts per verdict for quick display."""
        counts: dict[str, int] = {}
        for item in self.items:
            counts[item.verdict.value] = counts.get(item.verdict.value, 0) + 1
        return counts


class ImpactAnalyzer:
    """Analyzes a DiffResult to detect potential side effects.

    Combines static reference search with optional LLM semantic analysis.

    If a ``ContentProvider`` is supplied, the analyzer searches the **entire
    codebase** (at the "new" version) for references to changed symbols.
    Without it, only the changed files themselves are searched — which
    misses callers in other files.
    """

    def __init__(
        self,
        diff_result: DiffResult,
        content_provider: ContentProvider | None = None,
        coverage_trace: CoverageTrace | None = None,
    ) -> None:
        self.diff_result = diff_result
        self.content_provider = content_provider
        self.coverage_trace = coverage_trace
        self.registry = ParserRegistry.instance()
        if content_provider is not None:
            from noregress.core.impact.callgraph import CallChainBuilder

            self._chain_builder = CallChainBuilder(content_provider, self.registry)
        else:
            self._chain_builder = None

    # --- Static analysis ------------------------------------------------------

    def analyze_static(self) -> ImpactReport:
        """Run static impact analysis (no LLM).

        For each changed symbol:
        1. Searches the **entire codebase** (via ContentProvider) for references.
        2. Collects the caller code snippets (the lines that use the symbol).
        3. Includes the old/new signatures and diff snippet for the LLM.

        Without a ContentProvider, only the changed files are searched —
        which misses callers in other files. The LLM still gets the diff
        but cannot assess cross-file impact.
        """
        report = ImpactReport()

        for fd in self.diff_result.file_diffs:
            for sc in fd.symbol_changes:
                old_code = sc.old_signature or ""
                new_code = sc.new_signature or ""
                executed = self._symbol_executed(fd, sc)
                # Chaque symbole reçoit SON diff (les hunks qui le touchent),
                # pas celui du fichier entier — sinon tous les items d'un même
                # fichier montrent le même diff au LLM (bruit constaté en recette)
                diff_snippet = self._build_diff_snippet(fd, sc)

                # Search the full codebase for references to this symbol
                affected: list[str] = []
                caller_snippets: list[str] = []
                call_chains: list[str] = []
                refs_truncated = False

                if self.content_provider is not None:
                    # For a rename, the risky callers are those still using
                    # the OLD name in the new version of the codebase.
                    search_name = (
                        sc.old_symbol_name
                        if sc.change_type == "renamed" and sc.old_symbol_name
                        else sc.symbol_name
                    )
                    # Symbol names are scope-qualified (Class.method) —
                    # callers use the bare name.
                    search_name = search_name.split(".")[-1]
                    refs, refs_truncated = self.content_provider.search_references(search_name)
                    for ref in refs:
                        # Skip the file being analyzed (it's in the diff already)
                        if ref["file"] == fd.path:
                            continue
                        affected.append(f"{ref['file']}:{ref['line']}")
                        # Collect caller code snippets (cap at 5 for the prompt)
                        if len(caller_snippets) < 5:
                            caller_snippets.append(
                                f"// {ref['file']}:{ref['line']}\n{ref['context']}"
                            )
                    if refs:
                        # Propagation transitive : qui appelle les appelants ?
                        # (les références du fichier analysé comptent aussi —
                        # un appelant local peut être appelé d'ailleurs)
                        call_chains = self._chain_builder.build_chains(
                            sc.symbol_name, refs
                        )

                if sc.change_type in ("removed", "signature_changed", "renamed"):
                    severity = (
                        Severity.CRITICAL if sc.change_type == "removed"
                        else Severity.WARNING
                    )

                    # Verdict statique :
                    # - removed + appelants = REGRESSION certaine
                    # - removed sans appelants = RISK (peut être mort)
                    # - signature_changed + appelants = RISK (peut casser)
                    # - signature_changed sans appelants = RISK (interne)
                    if sc.change_type == "removed" and affected:
                        static_verdict = Verdict.REGRESSION
                    elif sc.change_type == "removed":
                        static_verdict = Verdict.RISK
                    else:
                        static_verdict = Verdict.RISK

                    report.items.append(ImpactItem(
                        severity=severity,
                        file_path=fd.path,
                        symbol_name=sc.symbol_name,
                        symbol_kind=sc.symbol_kind,
                        change_type=sc.change_type,
                        summary=self._build_static_summary(sc, affected),
                        affected_locations=affected,
                        references_truncated=refs_truncated,
                        call_chains=call_chains,
                        recommendations=self._build_recommendations(sc),
                        verdict=static_verdict,
                        old_code=old_code,
                        new_code=new_code,
                        old_signature=sc.old_signature or "",
                        new_signature=sc.new_signature or "",
                        diff_snippet=diff_snippet,
                        caller_code="\n\n".join(caller_snippets),
                        executed=executed,
                    ))
                elif sc.change_type == "body_changed":
                    # body_changed : verdict par défaut UNDETERMINED, le LLM
                    # décidera (peut être SAFE si cosmétique, RISK si
                    # comportement observable change, voire REGRESSION)
                    report.items.append(ImpactItem(
                        severity=Severity.INFO,
                        file_path=fd.path,
                        symbol_name=sc.symbol_name,
                        symbol_kind=sc.symbol_kind,
                        change_type=sc.change_type,
                        summary=f"Corps de {sc.symbol_kind} '{sc.symbol_name}' modifié — en attente d'analyse LLM.",
                        affected_locations=affected,
                        references_truncated=refs_truncated,
                        call_chains=call_chains,
                        verdict=Verdict.UNDETERMINED,
                        old_code=old_code,
                        new_code=new_code,
                        diff_snippet=diff_snippet,
                        caller_code="\n\n".join(caller_snippets),
                        executed=executed,
                    ))

        if self.coverage_trace is not None:
            report.coverage_loaded = True
            # Les symboles modifiés jamais exécutés passent en tête : c'est
            # là que se cachent les régressions qui survivent aux tests.
            report.items.sort(key=lambda item: item.executed is not False)

        return report

    def _symbol_executed(self, fd: FileDiff, sc: SymbolChange) -> bool | None:
        """Croise un symbole modifié avec la trace d'exécution (version B)."""
        if self.coverage_trace is None or sc.new_line is None:
            return None
        return self.coverage_trace.symbol_executed(
            fd.path, sc.new_line, sc.new_end_line or sc.new_line
        )

    @staticmethod
    def _build_diff_snippet(file_diff: FileDiff, sc: SymbolChange | None = None) -> str:
        """Extract a unified-diff text snippet from a FileDiff's hunks.

        This gives the LLM the actual changed lines (with + / - prefixes)
        so it can see exactly what was modified. When ``sc`` is given, only
        the hunks touching that symbol's line ranges are kept; if none match
        (ranges unknown, lines shifted), falls back to the full-file snippet.
        """
        lines: list[str] = []
        from noregress.core.diff.models import LineType

        for hunk in file_diff.hunks:
            if sc is not None and not ImpactAnalyzer._hunk_touches_symbol(hunk, sc):
                continue
            lines.append(f"@@ -{hunk.old_start},{hunk.old_count} +{hunk.new_start},{hunk.new_count} @@")
            for line in hunk.lines:
                if line.line_type == LineType.ADDED:
                    lines.append(f"+ {line.content}")
                elif line.line_type == LineType.REMOVED:
                    lines.append(f"- {line.content}")
                else:
                    lines.append(f"  {line.content}")

        if sc is not None and not lines:
            return ImpactAnalyzer._build_diff_snippet(file_diff)

        # Cap to avoid token overflow (~80 lines max)
        if len(lines) > 80:
            lines = lines[:75] + ["... (truncated)"]

        return "\n".join(lines)

    @staticmethod
    def _hunk_touches_symbol(hunk, sc: SymbolChange) -> bool:
        """Le hunk intersecte-t-il les plages de lignes du symbole ?

        Compare le côté « new » du hunk à [new_line, new_end_line] et le côté
        « old » à [old_line, old_end_line]. Sans aucune plage connue, le hunk
        est conservé (pas d'information pour filtrer).
        """

        def overlap(start1: int, end1: int, start2: int, end2: int) -> bool:
            return start1 <= end2 and start2 <= end1

        known = False
        if sc.new_line is not None:
            known = True
            hunk_new_end = hunk.new_start + max(hunk.new_count, 1) - 1
            if overlap(hunk.new_start, hunk_new_end, sc.new_line, sc.new_end_line or sc.new_line):
                return True
        if sc.old_line is not None:
            known = True
            hunk_old_end = hunk.old_start + max(hunk.old_count, 1) - 1
            if overlap(hunk.old_start, hunk_old_end, sc.old_line, sc.old_end_line or sc.old_line):
                return True
        return not known

    # --- LLM-enhanced analysis ------------------------------------------------

    def analyze_with_llm(
        self, llm_provider: LLMProvider, on_progress=None, should_cancel=None
    ) -> ImpactReport:
        """Run static analysis then enhance with LLM semantic assessment.

        Args:
            llm_provider: An LLM backend (Ollama, OpenAI, etc.).
            on_progress: Optional callback(current, total) for progress reporting.
            should_cancel: Optional callback() -> bool; when it returns True,
                the remaining items are skipped (they keep their static verdict).
        """
        from noregress.llm.prompts import build_impact_prompt

        # Start with static analysis
        report = self.analyze_static()

        # Send ALL items to the LLM — body_changed can have side effects too
        # (behavioral changes, mutations, error handling, global state).
        # The LLM will assess the real severity based on the actual code.
        items_to_analyze = list(enumerate(report.items))

        total = len(items_to_analyze)
        for idx, (report_idx, item) in enumerate(items_to_analyze):
            if should_cancel and should_cancel():
                logger.info("LLM analysis cancelled at item %d/%d", idx, total)
                break

            if on_progress:
                on_progress(idx + 1, total)

            try:
                prompt = build_impact_prompt(item, self.diff_result.source_a, self.diff_result.source_b)
                response = llm_provider.analyze(prompt)
                if not response.parsed_ok:
                    # The model did not return usable JSON — keep the static
                    # verdict and say so, instead of merging empty fields.
                    logger.warning(
                        "LLM response for %s was not valid JSON", item.symbol_name
                    )
                    item.llm_reasoning = (
                        "Analyse LLM non exploitable (réponse non-JSON) — "
                        "verdict statique conservé."
                    )
                    continue
                # Merge LLM insights into the item
                item.llm_reasoning = response.reasoning
                if response.severity:
                    item.severity = response.severity
                if response.verdict:
                    item.verdict = response.verdict
                if response.recommendations:
                    item.recommendations = response.recommendations
                if response.manual_checks:
                    item.manual_checks = response.manual_checks
                if response.suggested_tests:
                    item.suggested_tests = response.suggested_tests
                if response.summary:
                    item.summary = response.summary
            except Exception as exc:
                logger.warning("LLM analysis failed for %s: %s", item.symbol_name, exc)
                item.llm_reasoning = f"Analyse LLM ignorée: {exc}"

        return report

    # --- Reference search -----------------------------------------------------

    def _find_references(
        self, symbol: SymbolChange, all_files: dict[str, str]
    ) -> list[str]:
        """Search for references to a symbol across all known files.

        Uses regex as a fast fallback. A more precise implementation would
        use tree-sitter identifier queries per language.
        """
        locations: list[str] = []
        # Simple word-boundary regex search for the symbol name
        pattern = re.compile(rf"\b{re.escape(symbol.symbol_name)}\b")

        for file_path, content in all_files.items():
            for match in pattern.finditer(content):
                line_num = content[:match.start()].count("\n") + 1
                locations.append(f"{file_path}:{line_num}")

        return locations

    @staticmethod
    def _build_static_summary(sc: SymbolChange, affected: list[str]) -> str:
        """Build a human-readable summary from a symbol change and its references."""
        if sc.change_type == "removed":
            msg = f"{sc.symbol_kind} '{sc.symbol_name}' a été supprimé(e)."
        elif sc.change_type == "renamed":
            msg = (
                f"{sc.symbol_kind} '{sc.old_symbol_name}' a été renommé(e) "
                f"en '{sc.symbol_name}'."
            )
        elif sc.change_type == "signature_changed":
            msg = f"La signature de {sc.symbol_kind} '{sc.symbol_name}' a changé."
        else:
            msg = f"{sc.symbol_kind} '{sc.symbol_name}' a été modifié(e)."

        if affected:
            if sc.change_type == "renamed":
                msg += (
                    f" {len(affected)} référence(s) utilisent encore "
                    f"l'ancien nom '{sc.old_symbol_name}'."
                )
            else:
                msg += f" {len(affected)} référence(s) potentiellement impactée(s)."
        else:
            msg += " Aucune référence trouvée dans les fichiers analysés."

        return msg

    @staticmethod
    def _build_recommendations(sc: SymbolChange) -> list[str]:
        """Generate actionable recommendations based on the change type."""
        recs: list[str] = []

        if sc.change_type == "removed":
            recs.append(f"Rechercher tous les appels à '{sc.symbol_name}' dans le code et les mettre à jour ou les supprimer.")
            recs.append("Envisager de fournir un alias déprécié si c'est une API publique.")
        elif sc.change_type == "signature_changed":
            recs.append(f"Mettre à jour tous les appelants de '{sc.symbol_name}' pour correspondre à la nouvelle signature.")
            if sc.old_signature and sc.new_signature:
                recs.append(f"Ancien: {sc.old_signature}")
                recs.append(f"Nouveau: {sc.new_signature}")
        elif sc.change_type == "renamed":
            old = sc.old_symbol_name or "l'ancien nom"
            recs.append(f"Mettre à jour toutes les références de '{old}' vers '{sc.symbol_name}'.")

        return recs
