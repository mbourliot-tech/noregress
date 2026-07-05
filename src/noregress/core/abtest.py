"""Comparaison comportementale A/B — exécute les tests sur les deux versions.

Un test vert sur la version A et rouge sur la version B est une **régression
prouvée** : plus un risque estimé par analyse statique ou LLM, mais un fait
observé. Ce module exécute la commande de tests de l'utilisateur sur chaque
version matérialisée, récupère les résultats au format JUnit XML (le pivot
que savent produire pytest, Maven/Gradle Surefire, gotestsum, jest-junit…)
et compare les issues test par test.

Contrat : la commande contient le placeholder ``{junitxml}``, remplacé par le
chemin du rapport attendu. Exemple :

    python -m pytest -q --junitxml={junitxml}
"""

from __future__ import annotations

import logging
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

JUNIT_PLACEHOLDER = "{junitxml}"

# Issue d'un test : "passed" | "failed" | "error" | "skipped"
Outcomes = dict[str, str]


@dataclass
class ABTestResult:
    """Issues des tests sur les deux versions, comparées test par test."""

    command: str
    outcomes_a: Outcomes = field(default_factory=dict)
    outcomes_b: Outcomes = field(default_factory=dict)

    @property
    def proven_regressions(self) -> list[str]:
        """Tests verts en A devenus rouges en B — régressions prouvées."""
        return sorted(
            test_id
            for test_id, status in self.outcomes_a.items()
            if status == "passed"
            and self.outcomes_b.get(test_id) in ("failed", "error")
        )

    @property
    def fixed(self) -> list[str]:
        """Tests rouges en A devenus verts en B."""
        return sorted(
            test_id
            for test_id, status in self.outcomes_a.items()
            if status in ("failed", "error")
            and self.outcomes_b.get(test_id) == "passed"
        )

    @property
    def added(self) -> list[str]:
        """Tests présents uniquement en B."""
        return sorted(set(self.outcomes_b) - set(self.outcomes_a))

    @property
    def removed(self) -> list[str]:
        """Tests présents uniquement en A — une couverture qui disparaît."""
        return sorted(set(self.outcomes_a) - set(self.outcomes_b))

    @staticmethod
    def _counts(outcomes: Outcomes) -> str:
        passed = sum(1 for s in outcomes.values() if s == "passed")
        red = sum(1 for s in outcomes.values() if s in ("failed", "error"))
        return f"{passed} vert(s), {red} rouge(s), {len(outcomes)} au total"

    @property
    def summary(self) -> str:
        """Synthèse affichable de la comparaison."""
        lines = [
            f"A : {self._counts(self.outcomes_a)} — B : {self._counts(self.outcomes_b)}"
        ]
        if self.proven_regressions:
            lines.append(
                f"{len(self.proven_regressions)} régression(s) PROUVÉE(S) "
                "(vert en A → rouge en B)"
            )
        if self.fixed:
            lines.append(f"{len(self.fixed)} test(s) réparé(s) (rouge en A → vert en B)")
        if self.removed:
            lines.append(f"{len(self.removed)} test(s) disparu(s) en B")
        if self.added:
            lines.append(f"{len(self.added)} test(s) nouveau(x) en B")
        return " ; ".join(lines)


def parse_junit_xml(path: str | Path) -> Outcomes:
    """Parse un rapport JUnit XML en {id_de_test: issue}.

    L'id est ``classname::name`` (stable entre deux versions). L'issue est
    déduite des enfants du ``<testcase>`` : failure → failed, error → error,
    skipped → skipped, sinon passed.
    """
    try:
        root = ET.fromstring(Path(path).read_text(encoding="utf-8"))
    except ET.ParseError as exc:
        raise ValueError(f"JUnit XML invalide ({path}) : {exc}") from exc

    outcomes: Outcomes = {}
    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        name = case.get("name", "")
        test_id = f"{classname}::{name}" if classname else name

        status = "passed"
        for child in case:
            if child.tag == "failure":
                status = "failed"
                break
            if child.tag == "error":
                status = "error"
                break
            if child.tag == "skipped":
                status = "skipped"
                break
        outcomes[test_id] = status

    return outcomes


def run_tests(command: str, cwd: str | Path, junit_path: str | Path, timeout: int) -> Outcomes:
    """Exécute la commande de tests dans ``cwd`` et parse le JUnit XML produit.

    La commande peut échouer (tests rouges → code de sortie non nul) : seul
    compte le rapport XML. Une commande qui ne produit AUCUN rapport est en
    revanche une erreur (commande fausse, crash avant les tests).
    """
    if JUNIT_PLACEHOLDER not in command:
        raise ValueError(
            f"La commande de tests doit contenir le placeholder {JUNIT_PLACEHOLDER} "
            f"(ex. : python -m pytest --junitxml={JUNIT_PLACEHOLDER})."
        )

    junit_path = Path(junit_path)
    resolved = command.replace(JUNIT_PLACEHOLDER, str(junit_path))
    logger.info("Tests A/B : %s (cwd=%s)", resolved, cwd)

    completed = subprocess.run(
        resolved,
        shell=True,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        # stdin isolé : voir goldenrun._run_command (blocage dans le serveur MCP)
        stdin=subprocess.DEVNULL,
        timeout=timeout,
    )

    if not junit_path.exists():
        raise RuntimeError(
            f"La commande de tests n'a produit aucun rapport JUnit "
            f"(code de sortie {completed.returncode}) :\n"
            f"{completed.stdout[-2000:]}\n{completed.stderr[-2000:]}"
        )

    return parse_junit_xml(junit_path)


def run_ab_comparison(
    dir_a: str | Path,
    dir_b: str | Path,
    command: str,
    timeout: int = 900,
    work_dir: str | Path | None = None,
) -> ABTestResult:
    """Exécute la même commande de tests sur les deux versions et compare.

    ``work_dir`` accueille les rapports XML (par défaut un dossier temporaire).
    """
    import tempfile

    if work_dir is None:
        work_dir = tempfile.mkdtemp(prefix="noregress-ab-")
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    outcomes_a = run_tests(command, dir_a, work_dir / "junit_a.xml", timeout)
    outcomes_b = run_tests(command, dir_b, work_dir / "junit_b.xml", timeout)

    return ABTestResult(command=command, outcomes_a=outcomes_a, outcomes_b=outcomes_b)
