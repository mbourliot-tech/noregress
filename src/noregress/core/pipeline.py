"""Pipeline de diff — orchestration commune aux trois modes de source.

Cette logique vivait en triple exemplaire dans DiffWorker (git / dossiers /
ZIP). Elle est extraite ici, sans dépendance Qt, pour être partagée entre le
worker UI et le mode CLI headless : lister les fichiers changés, calculer le
diff texte de chacun, l'enrichir du diff AST quand un parseur existe.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Callable

from noregress.core.diff.ast_diff import enrich_with_ast_diff
from noregress.core.diff.models import DiffResult
from noregress.core.diff.text_diff import compute_file_diff

if TYPE_CHECKING:
    from noregress.core.fs import FSAdapter
    from noregress.core.git import GitAdapter
    from noregress.core.zipfs import ZipAdapter

logger = logging.getLogger(__name__)

# Callbacks facultatifs : progression (current, total, message) et annulation
ProgressFn = Callable[[int, int, str], None]
CancelFn = Callable[[], bool]


def compute_diff(
    source_type: str,
    *,
    git_adapter: GitAdapter | None = None,
    fs_adapter: FSAdapter | None = None,
    zip_adapter: ZipAdapter | None = None,
    ref_a: str = "",
    ref_b: str = "",
    use_ast: bool = True,
    on_progress: ProgressFn | None = None,
    should_cancel: CancelFn | None = None,
) -> DiffResult:
    """Compare deux versions et retourne le DiffResult complet.

    ``source_type`` vaut "git" (avec ``git_adapter`` + ``ref_a``/``ref_b``),
    "folder" (avec ``fs_adapter``) ou "zip" (avec ``zip_adapter``). En cas
    d'annulation, le résultat partiel est retourné tel quel.
    """
    if source_type == "git":
        assert git_adapter is not None
        label_a = git_adapter.resolve_ref_label(ref_a)
        label_b = git_adapter.resolve_ref_label(ref_b)
        if on_progress:
            on_progress(0, 0, f"Listing changed files between {ref_a} and {ref_b}...")
        changed = git_adapter.get_changed_files(ref_a, ref_b)
        get_old = lambda path: git_adapter.get_file_content(ref_a, path)  # noqa: E731
        get_new = lambda path: git_adapter.get_file_content(ref_b, path)  # noqa: E731
    elif source_type == "folder":
        assert fs_adapter is not None
        label_a = str(fs_adapter.dir_a)
        label_b = str(fs_adapter.dir_b)
        if on_progress:
            on_progress(0, 0, "Scanning directories...")
        changed = fs_adapter.get_changed_files()
        get_old = lambda path: fs_adapter.get_file_content("a", path)  # noqa: E731
        get_new = lambda path: fs_adapter.get_file_content("b", path)  # noqa: E731
    elif source_type == "zip":
        assert zip_adapter is not None
        label_a = str(zip_adapter.zip_a_path)
        label_b = str(zip_adapter.zip_b_path)
        if on_progress:
            on_progress(0, 0, "Lecture des archives ZIP...")
        changed = zip_adapter.get_changed_files()
        get_old = lambda path: zip_adapter.get_file_content("a", path)  # noqa: E731
        get_new = lambda path: zip_adapter.get_file_content("b", path)  # noqa: E731
    else:
        raise ValueError(f"Unknown source type: {source_type}")

    result = DiffResult(source_a=label_a, source_b=label_b)
    total = len(changed)

    for i, (path, status, old_path) in enumerate(changed):
        if should_cancel and should_cancel():
            return result

        if on_progress:
            on_progress(i, total, f"Diffing {path}...")

        old_content = get_old(old_path if old_path else path)
        new_content = get_new(path)

        file_diff = compute_file_diff(path, status, old_content, new_content, old_path)

        if use_ast and old_content and new_content:
            try:
                enrich_with_ast_diff(file_diff, old_content, new_content)
            except Exception as exc:
                logger.debug("AST diff skipped for %s: %s", path, exc)

        result.file_diffs.append(file_diff)

    return result
