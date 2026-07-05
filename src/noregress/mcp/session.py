"""Logique du serveur MCP — une comparaison active, des outils de forage.

Volontairement SANS import du SDK ``mcp`` : toute la logique est ici,
testable en unitaire ; ``server.py`` ne fait que le câblage FastMCP.

Une seule comparaison est active à la fois : ``open_comparison`` calcule le
diff + l'analyse statique une fois et garde tout en mémoire ; les autres
outils lisent cet état sans recalculer. Les deux outils d'exécution
(``run_ab_tests``, ``run_golden``) sont refusés sauf si la session a été
créée avec ``allow_exec=True`` — ils lancent des commandes arbitraires.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from noregress.config.settings import Settings
from noregress.core.content_provider import create_content_provider
from noregress.core.coverage import CoverageTrace
from noregress.core.impact.analyzer import ImpactAnalyzer, ImpactReport
from noregress.core.materialize import materialized_versions
from noregress.core.pipeline import compute_diff
from noregress.export.json_renderer import _ab_tests, _golden_run, _item

logger = logging.getLogger(__name__)

# Contenu maximal retourné par get_file (les fichiers générés énormes ne
# doivent pas exploser le contexte de l'agent) — plafond signalé, jamais muet
_MAX_FILE_CHARS = 200_000


@dataclass
class _State:
    """Tout ce que open_comparison calcule et que les autres outils lisent."""

    source_type: str
    diff_result: object
    report: ImpactReport
    content_provider: object
    materialize_kwargs: dict = field(default_factory=dict)
    git_adapter: object = None
    fs_adapter: object = None
    zip_adapter: object = None
    ref_a: str | None = None
    ref_b: str | None = None


class ComparisonSession:
    """Une comparaison active + les outils factuels qui la consultent."""

    def __init__(self, allow_exec: bool = False, settings: Settings | None = None) -> None:
        self.allow_exec = allow_exec
        self.settings = settings if settings is not None else Settings.load()
        self._state: _State | None = None

    # --- Outil d'entrée ---------------------------------------------------------

    def open_comparison(
        self,
        git_repo: str | None = None,
        ref_a: str | None = None,
        ref_b: str | None = None,
        folder_a: str | None = None,
        folder_b: str | None = None,
        zip_a: str | None = None,
        zip_b: str | None = None,
        project_dir: str | None = None,
        coverage: str | None = None,
    ) -> dict:
        """Calcule le diff + l'analyse statique et retourne la synthèse compacte.

        Remplace la comparaison précédente (une seule active à la fois).
        """
        sources = [bool(git_repo or ref_a or ref_b), bool(folder_a or folder_b),
                   bool(zip_a or zip_b)]
        if sum(sources) != 1:
            raise ValueError(
                "Exactement une source attendue : git_repo+ref_a+ref_b, "
                "folder_a+folder_b ou zip_a+zip_b."
            )

        self.close()
        ignore = self.settings.ignore_patterns

        if git_repo or ref_a or ref_b:
            if not (git_repo and ref_a and ref_b):
                raise ValueError("Source git incomplète : git_repo, ref_a et ref_b requis.")
            from noregress.core.git import GitAdapter

            git_adapter = GitAdapter(git_repo)
            diff_result = compute_diff(
                "git", git_adapter=git_adapter, ref_a=ref_a, ref_b=ref_b
            )
            state = _State(
                source_type="git",
                diff_result=diff_result,
                report=None,  # rempli plus bas
                content_provider=None,
                materialize_kwargs={"git": (git_repo, ref_a, ref_b)},
                git_adapter=git_adapter,
                ref_a=ref_a,
                ref_b=ref_b,
            )
        elif folder_a or folder_b:
            if not (folder_a and folder_b):
                raise ValueError("Source dossiers incomplète : folder_a et folder_b requis.")
            from pathlib import Path

            for folder in (folder_a, folder_b):
                if not Path(folder).is_dir():
                    raise FileNotFoundError(f"Dossier introuvable : {folder}")
            from noregress.core.fs import FSAdapter

            fs_adapter = FSAdapter(folder_a, folder_b, ignore_patterns=ignore)
            diff_result = compute_diff("folder", fs_adapter=fs_adapter)
            state = _State(
                source_type="folder",
                diff_result=diff_result,
                report=None,
                content_provider=None,
                materialize_kwargs={"folders": (folder_a, folder_b)},
                fs_adapter=fs_adapter,
            )
        else:
            if not (zip_a and zip_b):
                raise ValueError("Source ZIP incomplète : zip_a et zip_b requis.")
            from noregress.core.zipfs import ZipAdapter

            zip_adapter = ZipAdapter(zip_a, zip_b, ignore_patterns=ignore)
            diff_result = compute_diff("zip", zip_adapter=zip_adapter)
            state = _State(
                source_type="zip",
                diff_result=diff_result,
                report=None,
                content_provider=None,
                materialize_kwargs={"zips": (zip_a, zip_b)},
                zip_adapter=zip_adapter,
            )

        # Provider de références : le projet appelant prime (scénario dépendance)
        if project_dir:
            from pathlib import Path

            if not Path(project_dir).is_dir():
                raise FileNotFoundError(f"Projet appelant introuvable : {project_dir}")
            state.content_provider = create_content_provider(
                source_type="folder", fs_dir=project_dir, ignore_patterns=ignore
            )
        elif state.source_type == "git":
            state.content_provider = create_content_provider(
                source_type="git", git_adapter=state.git_adapter, ref=state.ref_b
            )
        elif state.source_type == "folder":
            state.content_provider = create_content_provider(
                source_type="folder", fs_dir=folder_b, ignore_patterns=ignore
            )
        else:
            state.content_provider = create_content_provider(
                source_type="zip", zip_path=zip_b, ignore_patterns=ignore
            )

        coverage_trace = CoverageTrace.from_file(coverage) if coverage else None
        analyzer = ImpactAnalyzer(diff_result, state.content_provider, coverage_trace)
        state.report = analyzer.analyze_static()

        self._state = state
        return self._summary()

    def _summary(self) -> dict:
        state = self._require_state()
        report = state.report
        return {
            "verdict": report.global_verdict.value,
            "verdict_label": report.global_verdict.label,
            "source_a": state.diff_result.source_a,
            "source_b": state.diff_result.source_b,
            "files_summary": state.diff_result.summary,
            "files": [
                {"path": fd.path, "status": fd.status.value,
                 "symbol_change_count": len(fd.symbol_changes)}
                for fd in state.diff_result.file_diffs
            ],
            "coverage": (
                {"loaded": True, "summary": report.coverage_summary}
                if report.coverage_loaded
                else None
            ),
            "symbols": [
                {
                    "file": item.file_path,
                    "symbol": item.symbol_name,
                    "kind": item.symbol_kind,
                    "change_type": item.change_type,
                    "verdict": item.verdict.value,
                    "executed": item.executed,
                    "reference_count": len(item.affected_locations),
                    "references_truncated": item.references_truncated,
                }
                for item in report.items
            ],
            "hint": (
                "Utilisez get_symbol_impact(file, symbol) pour le détail d'un "
                "symbole (diff, références, chaînes d'appelants)."
            ),
        }

    # --- Outils de forage ---------------------------------------------------------

    def get_symbol_impact(self, file: str, symbol: str) -> dict:
        """Détail complet d'un symbole changé : diff scopé, références, chaînes."""
        state = self._require_state()
        matches = [
            item
            for item in state.report.items
            if item.file_path == file
            and symbol in (item.symbol_name, item.symbol_name.split(".")[-1])
        ]
        if not matches:
            available = sorted({
                item.symbol_name
                for item in state.report.items
                if item.file_path == file
            })
            raise ValueError(
                f"Aucun changement pour '{symbol}' dans {file}. "
                + (f"Symboles changés de ce fichier : {', '.join(available)}."
                   if available
                   else "Aucun symbole changé dans ce fichier.")
            )
        return {
            "matches": [
                {
                    **_item(item),
                    "diff_snippet": item.diff_snippet,
                    "caller_code": item.caller_code,
                }
                for item in matches
            ]
        }

    def search_references(self, name: str) -> dict:
        """Références à un nom dans la version B (ou le projet appelant)."""
        state = self._require_state()
        references, truncated = state.content_provider.search_references(name)
        return {"references": references, "truncated": truncated}

    def get_file(self, version: str, path: str) -> dict:
        """Contenu d'un fichier dans la version 'a' (ancienne) ou 'b' (nouvelle)."""
        state = self._require_state()
        if version not in ("a", "b"):
            raise ValueError("version doit être 'a' (ancienne) ou 'b' (nouvelle).")

        if state.source_type == "git":
            ref = state.ref_a if version == "a" else state.ref_b
            content = state.git_adapter.get_file_content(ref, path)
        elif state.source_type == "folder":
            content = state.fs_adapter.get_file_content(version, path)
        else:
            content = state.zip_adapter.get_file_content(version, path)

        if content is None:
            raise ValueError(f"Fichier introuvable ou binaire : {path} (version {version})")

        truncated = len(content) > _MAX_FILE_CHARS
        if truncated:
            content = content[:_MAX_FILE_CHARS]
        return {"path": path, "version": version, "content": content, "truncated": truncated}

    # --- Outils d'exécution observée ------------------------------------------------

    def run_ab_tests(self, command: str, timeout: int = 900) -> dict:
        """Exécute la commande de tests sur les DEUX versions et compare (JUnit)."""
        state = self._require_state()
        self._require_exec()
        from noregress.core.abtest import run_ab_comparison

        with materialized_versions(**state.materialize_kwargs) as (dir_a, dir_b):
            result = run_ab_comparison(dir_a, dir_b, command, timeout=timeout)
        state.report.ab_result = result
        return {
            **_ab_tests(result),
            "verdict": state.report.global_verdict.value,
            "verdict_label": state.report.global_verdict.label,
        }

    def run_golden(self, command: str, timeout: int = 900) -> dict:
        """Exécute la même commande sur les DEUX versions et compare les sorties."""
        state = self._require_state()
        self._require_exec()
        from noregress.core.goldenrun import run_golden

        with materialized_versions(**state.materialize_kwargs) as (dir_a, dir_b):
            result = run_golden(dir_a, dir_b, command, timeout=timeout)
        state.report.golden_result = result
        return {
            **_golden_run(result),
            "verdict": state.report.global_verdict.value,
            "verdict_label": state.report.global_verdict.label,
        }

    # --- Garde-fous et nettoyage -----------------------------------------------------

    def _require_state(self) -> _State:
        if self._state is None:
            raise RuntimeError(
                "Aucune comparaison ouverte — appelez d'abord open_comparison."
            )
        return self._state

    def _require_exec(self) -> None:
        if not self.allow_exec:
            raise PermissionError(
                "Exécution de commandes désactivée — relancez le serveur avec "
                "--allow-exec pour autoriser run_ab_tests et run_golden."
            )

    def close(self) -> None:
        """Ferme les adapters de la comparaison courante."""
        if self._state is None:
            return
        for adapter in (self._state.git_adapter, self._state.zip_adapter):
            if adapter is not None:
                try:
                    adapter.close()
                except Exception:
                    logger.warning("Fermeture d'adapter échouée", exc_info=True)
        self._state = None
