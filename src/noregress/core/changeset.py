"""Détection des fichiers changés entre deux arborescences abstraites.

Logique commune à ``FSAdapter`` (dossiers) et ``ZipAdapter`` (archives) —
elle vivait en double exemplaire dans les deux. Chaque adapter fournit ses
chemins relatifs et un lecteur d'octets par côté ; tout le reste (ajoutés /
supprimés / modifiés, détection de renommage) est ici.

La détection de renommage est O(supprimés × ajoutés) par nature ; elle est
bornée pour ne pas geler sur les gros diffs : égalité exacte testée d'abord,
pré-filtre ``quick_ratio`` avant le ``ratio`` complet, comparaison approchée
refusée au-delà d'une taille de contenu, et détection abandonnée (avec log)
au-delà d'un nombre de paires.
"""

from __future__ import annotations

import difflib
import logging
from collections.abc import Callable, Iterable

from noregress.core.diff.models import FileStatus
from noregress.utils.text import decode_text

logger = logging.getLogger(__name__)

_RENAME_SIMILARITY_THRESHOLD = 0.8
# Bornes de la détection de renommage — au-delà, on renonce plutôt que geler :
# les fichiers sont alors rapportés supprimés + ajoutés (jamais silencieux, loggé).
_MAX_RENAME_PAIRS = 10_000
# Au-delà de cette taille de contenu, seule l'égalité exacte compte comme
# renommage (SequenceMatcher.ratio() est quadratique dans le pire cas).
_MAX_RENAME_FUZZY_CHARS = 200_000

# Lecteur d'octets d'un côté : chemin relatif → contenu (None si illisible)
ReadBytes = Callable[[str], "bytes | None"]


def compute_changed_files(
    paths_a: Iterable[str],
    paths_b: Iterable[str],
    read_bytes_a: ReadBytes,
    read_bytes_b: ReadBytes,
) -> list[tuple[str, FileStatus, str | None]]:
    """Compare deux ensembles de fichiers et liste les changements.

    Retourne des tuples (path, status, old_path_si_renommé). Un fichier
    commun dont seuls les fins de ligne diffèrent n'est pas signalé.
    """
    set_a = set(paths_a)
    set_b = set(paths_b)

    added = set_b - set_a
    deleted = set_a - set_b
    common = set_a & set_b

    renames = detect_renames(deleted, added, read_bytes_a, read_bytes_b)

    results: list[tuple[str, FileStatus, str | None]] = []
    for old_path, new_path in renames.items():
        results.append((new_path, FileStatus.RENAMED, old_path))

    renamed_new = set(renames.values())
    for path in sorted(deleted):
        if path not in renames:
            results.append((path, FileStatus.DELETED, None))

    for path in sorted(added):
        if path not in renamed_new:
            results.append((path, FileStatus.ADDED, None))

    for path in sorted(common):
        bytes_a = read_bytes_a(path)
        bytes_b = read_bytes_b(path)
        if bytes_a == bytes_b:
            continue
        content_a = decode_text(bytes_a)
        content_b = decode_text(bytes_b)
        if content_a is None or content_b is None:
            # Binary on either side — bytes differ, so it changed
            results.append((path, FileStatus.MODIFIED, None))
        elif content_a != content_b:
            results.append((path, FileStatus.MODIFIED, None))
        # else: only line endings differ — not a real modification

    return results


def detect_renames(
    deleted: set[str],
    added: set[str],
    read_bytes_a: ReadBytes,
    read_bytes_b: ReadBytes,
) -> dict[str, str]:
    """Apparie supprimés → ajoutés par similarité de contenu.

    Retourne {old_path: new_path}. Les fichiers binaires ou illisibles ne
    participent pas.
    """
    renames: dict[str, str] = {}
    if not deleted or not added:
        return renames

    if len(deleted) * len(added) > _MAX_RENAME_PAIRS:
        logger.warning(
            "Détection de renommages abandonnée : %d supprimé(s) × %d ajouté(s) "
            "dépasse la borne de %d paires — ces fichiers seront rapportés "
            "supprimés + ajoutés.",
            len(deleted), len(added), _MAX_RENAME_PAIRS,
        )
        return renames

    # Contenus ajoutés lus UNE fois (avant : relus à chaque fichier supprimé)
    added_contents = {
        path: decode_text(read_bytes_b(path)) for path in sorted(added)
    }

    for old_path in sorted(deleted):
        old_content = decode_text(read_bytes_a(old_path))
        if old_content is None:
            continue

        old_too_big = len(old_content) > _MAX_RENAME_FUZZY_CHARS
        best_match: str | None = None
        best_ratio = 0.0
        # seq2 fixé une fois : SequenceMatcher met en cache son indexation
        matcher = difflib.SequenceMatcher(None)
        matcher.set_seq2(old_content)

        for new_path, new_content in added_contents.items():
            if new_content is None:
                continue
            if old_content == new_content:
                best_match, best_ratio = new_path, 1.0
                break
            if old_too_big or len(new_content) > _MAX_RENAME_FUZZY_CHARS:
                continue
            matcher.set_seq1(new_content)
            # Bornes supérieures bon marché avant le ratio complet
            if (
                matcher.real_quick_ratio() < _RENAME_SIMILARITY_THRESHOLD
                or matcher.quick_ratio() < _RENAME_SIMILARITY_THRESHOLD
            ):
                continue
            ratio = matcher.ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_match = new_path

        if best_match is not None and best_ratio >= _RENAME_SIMILARITY_THRESHOLD:
            renames[old_path] = best_match

    return renames
