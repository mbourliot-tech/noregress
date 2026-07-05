"""Golden run — test de caractérisation au niveau processus.

Pour le legacy SANS suite de tests : l'utilisateur fournit une commande
représentative (script batch, traitement de fichier, CLI de l'application) ;
elle est exécutée telle quelle sur les deux versions matérialisées, puis la
sortie standard et le code de sortie sont comparés. Une différence est un
changement de comportement **observé** — pas une estimation — mais elle peut
être voulue (c'est une montée de version) : le verdict associé est RISK, à
trancher par un humain, contrairement à l'A/B de tests dont le vert→rouge
prouve une régression.

La sortie est normalisée (CRLF→LF) pour ne pas signaler de fantômes
Windows/Unix. Une sortie non déterministe (timestamps, UUID, ordres
d'itération…) produira de faux positifs — des masques regex pourront être
ajoutés si le besoin se confirme.
"""

from __future__ import annotations

import difflib
import logging
import subprocess
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Le diff affiché dans les rapports est plafonné : une sortie volumineuse
# rendrait le rapport illisible. Le plafond est signalé, jamais silencieux.
_MAX_DIFF_LINES = 400


@dataclass
class GoldenRunResult:
    """Sorties de la même commande sur les deux versions, comparées."""

    command: str
    exit_code_a: int = 0
    exit_code_b: int = 0
    output_a: str = ""
    output_b: str = ""

    @property
    def identical(self) -> bool:
        """True si code de sortie ET sortie standard sont identiques."""
        return (
            self.exit_code_a == self.exit_code_b
            and self.output_a == self.output_b
        )

    @property
    def output_diff(self) -> str:
        """Diff unifié des sorties, plafonné pour rester lisible en rapport."""
        if self.output_a == self.output_b:
            return ""
        lines = list(
            difflib.unified_diff(
                self.output_a.splitlines(),
                self.output_b.splitlines(),
                fromfile="A",
                tofile="B",
                lineterm="",
            )
        )
        if len(lines) > _MAX_DIFF_LINES:
            hidden = len(lines) - _MAX_DIFF_LINES
            lines = lines[:_MAX_DIFF_LINES] + [
                f"… diff tronqué ({hidden} ligne(s) supplémentaire(s))"
            ]
        return "\n".join(lines)

    @property
    def summary(self) -> str:
        """Synthèse affichable de la comparaison."""
        if self.identical:
            return (
                "Sortie et code de sortie identiques sur les deux versions "
                f"(code {self.exit_code_a}) — comportement caractérisé inchangé."
            )
        parts = []
        if self.exit_code_a != self.exit_code_b:
            parts.append(
                f"code de sortie {self.exit_code_a} → {self.exit_code_b}"
            )
        if self.output_a != self.output_b:
            parts.append("sortie standard différente")
        return "Comportement différent entre A et B : " + ", ".join(parts) + "."


def _run_command(command: str, cwd, timeout: int) -> tuple[str, int]:
    """Exécute la commande dans ``cwd`` ; retourne (stdout normalisé, code)."""
    logger.info("Golden run : %s (cwd=%s)", command, cwd)
    completed = subprocess.run(
        command,
        shell=True,
        cwd=str(cwd),
        capture_output=True,
        # stdin isolé : hérité, l'enfant recevrait le stdin du processus hôte —
        # dans le serveur MCP stdio c'est le canal JSON-RPC, et un python
        # enfant se fige dessus (lecture concurrente du même pipe).
        stdin=subprocess.DEVNULL,
        timeout=timeout,
    )
    output = completed.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
    return output, completed.returncode


def run_golden(dir_a, dir_b, command: str, timeout: int = 900) -> GoldenRunResult:
    """Exécute la même commande sur les deux versions et compare les sorties."""
    output_a, code_a = _run_command(command, dir_a, timeout)
    output_b, code_b = _run_command(command, dir_b, timeout)
    return GoldenRunResult(
        command=command,
        exit_code_a=code_a,
        exit_code_b=code_b,
        output_a=output_a,
        output_b=output_b,
    )
