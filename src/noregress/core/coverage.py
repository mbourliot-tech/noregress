"""Trace d'exécution — croise le diff avec un rapport de couverture.

Le but de l'outil est de trouver les régressions qui survivent aux tests :
elles se cachent par définition dans du code modifié **non exercé**. Ce module
charge un rapport de couverture — que la trace vienne d'une suite de tests ou
d'une session de recette manuelle — et permet de demander, pour un symbole
modifié de la version B, s'il a été exécuté pendant la trace.

Formats acceptés (détectés automatiquement au chargement) :
- **coverage.py JSON** (``coverage json``) — Python ;
- **LCOV** (``lcov.info``) — C/C++ (gcov, llvm-cov), JS/TS (jest, nyc),
  Rust (cargo llvm-cov), Swift, Dart/Flutter ;
- **Cobertura XML** — Java (JaCoCo export, plugins Maven/Gradle),
  .NET (coverlet), PHP, Python.

Tous se réduisent à la même structure : ``{fichier → lignes exécutées}``.

Sémantique des réponses :
- ``True``  : au moins une ligne du corps du symbole a été exécutée.
- ``False`` : le fichier est dans la trace mais aucune ligne du corps n'a
  été exécutée — le symbole n'a jamais tourné pendant les tests.
- ``None``  : pas d'information (fichier absent de la trace).
"""

from __future__ import annotations

import json
import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


def _normalize(path: str) -> str:
    """Normalise un chemin pour la comparaison : séparateurs POSIX, casse pliée.

    La casse est pliée car les rapports coverage.py sous Windows mélangent
    librement les casses de lecteur/répertoires ; le risque de collision
    entre deux fichiers ne différant que par la casse est négligeable ici.
    """
    return path.replace("\\", "/").strip("/").casefold()


def _parse_coverage_py_json(raw: str) -> dict[str, set[int]]:
    """Parse la sortie de ``coverage json`` (coverage.py, Python)."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON invalide : {exc}") from exc

    files = data.get("files")
    if not isinstance(files, dict):
        raise ValueError(
            "Rapport de couverture non reconnu : clé 'files' absente "
            "(attendu : sortie de 'coverage json')."
        )

    executed: dict[str, set[int]] = {}
    for file_path, info in files.items():
        lines = info.get("executed_lines", []) if isinstance(info, dict) else []
        executed[_normalize(file_path)] = set(lines)
    return executed


def _looks_like_lcov(raw: str) -> bool:
    """Un fichier LCOV est fait de blocs ``SF:<fichier>`` … ``end_of_record``."""
    return any(
        line.startswith(("SF:", "TN:")) for line in raw.splitlines()[:10]
    )


def _parse_lcov(raw: str) -> dict[str, set[int]]:
    """Parse un rapport LCOV (gcov/llvm-cov, jest/nyc, cargo llvm-cov, …).

    Format : blocs ``SF:<fichier>`` suivis de lignes ``DA:<ligne>,<hits>``
    jusqu'à ``end_of_record``. Une ligne est exécutée si hits > 0. Les blocs
    répétés pour un même fichier (un par test) sont fusionnés par union.
    """
    executed: dict[str, set[int]] = {}
    current: set[int] | None = None

    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("SF:"):
            current = executed.setdefault(_normalize(line[3:]), set())
        elif line.startswith("DA:") and current is not None:
            fields = line[3:].split(",")
            try:
                line_num, hits = int(fields[0]), int(fields[1])
            except (IndexError, ValueError):
                continue  # Ligne DA malformée — ignorée
            if hits > 0:
                current.add(line_num)
        elif line == "end_of_record":
            current = None

    if not executed:
        raise ValueError("Rapport LCOV vide ou sans bloc 'SF:'.")
    return executed


def _parse_cobertura(raw: str) -> dict[str, set[int]]:
    """Parse un rapport Cobertura XML (JaCoCo export, coverlet, phpunit, …).

    Structure : ``<coverage>…<class filename="…"><lines><line number="…"
    hits="…"/>``. Les entrées ``<class>`` répétées pour un même fichier
    sont fusionnées par union.
    """
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError(f"XML invalide : {exc}") from exc

    if root.tag != "coverage":
        raise ValueError(
            f"XML non reconnu : racine '<{root.tag}>' (attendu : "
            "'<coverage>' au format Cobertura)."
        )

    executed: dict[str, set[int]] = {}
    for cls_node in root.iter("class"):
        filename = cls_node.get("filename")
        if not filename:
            continue
        lines = executed.setdefault(_normalize(filename), set())
        for line_node in cls_node.iter("line"):
            try:
                line_num = int(line_node.get("number", ""))
                hits = int(float(line_node.get("hits", "0")))
            except ValueError:
                continue  # Attributs malformés — ignorés
            if hits > 0:
                lines.add(line_num)
    return executed


@dataclass
class CoverageTrace:
    """Rapport de couverture chargé, interrogeable par fichier et plage de lignes."""

    # Chemin normalisé (POSIX, casefold) -> lignes exécutées (1-indexées)
    executed: dict[str, set[int]] = field(default_factory=dict)
    # Libellé d'origine (chemin du JSON) pour l'affichage
    source_label: str = ""

    @classmethod
    def from_file(cls, path: str | Path) -> CoverageTrace:
        """Charge un rapport de couverture en détectant son format.

        Détection sur le contenu (pas l'extension) : JSON → coverage.py,
        XML → Cobertura, lignes ``SF:``/``TN:`` → LCOV. Lève ``ValueError``
        si le format n'est reconnu par aucun parseur.
        """
        raw = Path(path).read_text(encoding="utf-8")
        stripped = raw.lstrip()

        if stripped.startswith("{"):
            executed = _parse_coverage_py_json(stripped)
        elif stripped.startswith("<"):
            executed = _parse_cobertura(stripped)
        elif _looks_like_lcov(stripped):
            executed = _parse_lcov(stripped)
        else:
            raise ValueError(
                "Format de rapport non reconnu (attendu : coverage.py JSON, "
                "LCOV ou Cobertura XML)."
            )

        logger.info("Trace de couverture chargée : %d fichier(s) depuis %s", len(executed), path)
        return cls(executed=executed, source_label=str(path))

    def executed_lines(self, file_path: str) -> set[int] | None:
        """Retourne les lignes exécutées du fichier, ou None s'il est absent.

        Les chemins du rapport (souvent absolus ou relatifs au répertoire où
        la trace a tourné) et ceux du diff (relatifs à la racine comparée) ne
        coïncident pas forcément : on tente une correspondance exacte, puis
        par suffixe dans les deux sens — retenue seulement si elle est unique.
        """
        target = _normalize(file_path)
        if target in self.executed:
            return self.executed[target]

        matches = [
            key
            for key in self.executed
            if key.endswith("/" + target) or target.endswith("/" + key)
        ]
        if len(matches) == 1:
            return self.executed[matches[0]]
        if len(matches) > 1:
            logger.warning(
                "Chemin ambigu dans la trace de couverture : %s correspond à %s",
                file_path,
                matches,
            )
        return None

    def symbol_executed(
        self, file_path: str, start_line: int, end_line: int
    ) -> bool | None:
        """Le symbole défini sur [start_line, end_line] a-t-il été exécuté ?

        La ligne de définition (``def``/``class``) est exclue quand le corps
        s'étend au-delà : coverage.py la marque exécutée dès l'import du
        module, même si la fonction n'est jamais appelée. Pour un symbole
        tenant sur une seule ligne, on retombe sur cette ligne (au prix d'un
        faux « exécuté » possible à l'import).
        """
        lines = self.executed_lines(file_path)
        if lines is None:
            return None
        if end_line > start_line:
            return any(line in lines for line in range(start_line + 1, end_line + 1))
        return start_line in lines
