"""Trace d'exécution — croise le diff avec un rapport de couverture.

Le but de l'outil est de trouver les régressions qui survivent aux tests :
elles se cachent par définition dans du code modifié **non exercé**. Ce module
charge un rapport JSON de coverage.py (produit par ``coverage json``, que la
trace vienne d'une suite pytest ou d'une session de recette manuelle avec
``coverage run monapp.py``) et permet de demander, pour un symbole modifié de
la version B, s'il a été exécuté pendant la trace.

Sémantique des réponses :
- ``True``  : au moins une ligne du corps du symbole a été exécutée.
- ``False`` : le fichier est dans la trace mais aucune ligne du corps n'a
  été exécutée — le symbole n'a jamais tourné pendant les tests.
- ``None``  : pas d'information (fichier absent de la trace).
"""

from __future__ import annotations

import json
import logging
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


@dataclass
class CoverageTrace:
    """Rapport de couverture chargé, interrogeable par fichier et plage de lignes."""

    # Chemin normalisé (POSIX, casefold) -> lignes exécutées (1-indexées)
    executed: dict[str, set[int]] = field(default_factory=dict)
    # Libellé d'origine (chemin du JSON) pour l'affichage
    source_label: str = ""

    @classmethod
    def from_json_file(cls, path: str | Path) -> CoverageTrace:
        """Charge un rapport JSON produit par ``coverage json``.

        Lève ``ValueError`` si le fichier n'a pas la structure attendue
        (clé ``files`` avec ``executed_lines`` par fichier).
        """
        raw = Path(path).read_text(encoding="utf-8")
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
