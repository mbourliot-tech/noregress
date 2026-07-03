"""Diff worker — QThread that runs the diff comparison in the background.

Keeps the UI responsive by offloading the potentially slow diff computation
(file reading, text diff, AST diff) to a worker thread. Communicates results
back to the main thread via Qt signals.

Supports three modes:
- Git mode:   uses GitAdapter to compare two refs in a repository.
- Folder mode: uses FSAdapter to compare two directories.
- Zip mode:   uses ZipAdapter to compare two ZIP archives.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QThread, Signal

from noregress.core.diff.ast_diff import enrich_with_ast_diff
from noregress.core.diff.models import DiffResult
from noregress.core.diff.text_diff import compute_file_diff
from noregress.core.fs import FSAdapter
from noregress.core.git import GitAdapter
from noregress.core.zipfs import ZipAdapter

logger = logging.getLogger(__name__)


class DiffWorker(QThread):
    """Background worker that computes a DiffResult between two source versions.

    Signals:
        progress: Emitted with (current, total, message) during computation.
        finished_diff: Emitted with the complete DiffResult when done.
        error: Emitted with an error message string if something goes wrong.
    """

    progress = Signal(int, int, str)  # current, total, message
    finished_diff = Signal(object)  # DiffResult
    error = Signal(str)

    def __init__(
        self,
        source_type: str,  # "git", "folder", or "zip"
        ref_a: str = "",
        ref_b: str = "",
        git_adapter: GitAdapter | None = None,
        fs_adapter: FSAdapter | None = None,
        zip_adapter: ZipAdapter | None = None,
        use_ast: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.source_type = source_type
        self.ref_a = ref_a
        self.ref_b = ref_b
        self.git_adapter = git_adapter
        self.fs_adapter = fs_adapter
        self.zip_adapter = zip_adapter
        self.use_ast = use_ast
        self._cancelled = False

    def cancel(self) -> None:
        """Request cancellation (checked at each file boundary)."""
        self._cancelled = True

    # --- Main work -----------------------------------------------------------

    def run(self) -> None:
        """Execute the diff comparison. Called by QThread.start()."""
        try:
            if self.source_type == "git":
                result = self._run_git_diff()
            elif self.source_type == "folder":
                result = self._run_folder_diff()
            elif self.source_type == "zip":
                result = self._run_zip_diff()
            else:
                self.error.emit(f"Unknown source type: {self.source_type}")
                return

            if self._cancelled:
                return

            self.finished_diff.emit(result)
        except Exception as exc:
            logger.exception("Diff worker failed")
            self.error.emit(str(exc))

    # --- Git mode -------------------------------------------------------------

    def _run_git_diff(self) -> DiffResult:
        """Compare two refs in a Git repository."""
        assert self.git_adapter is not None

        label_a = self.git_adapter.resolve_ref_label(self.ref_a)
        label_b = self.git_adapter.resolve_ref_label(self.ref_b)

        self.progress.emit(0, 0, f"Listing changed files between {self.ref_a} and {self.ref_b}...")
        changed = self.git_adapter.get_changed_files(self.ref_a, self.ref_b)

        result = DiffResult(source_a=label_a, source_b=label_b)
        total = len(changed)

        for i, (path, status, old_path) in enumerate(changed):
            if self._cancelled:
                return result

            self.progress.emit(i, total, f"Diffing {path}...")

            old_content = self.git_adapter.get_file_content(
                self.ref_a, old_path if old_path else path
            )
            new_content = self.git_adapter.get_file_content(self.ref_b, path)

            file_diff = compute_file_diff(path, status, old_content, new_content, old_path)

            if self.use_ast and old_content and new_content:
                try:
                    enrich_with_ast_diff(file_diff, old_content, new_content)
                except Exception as exc:
                    logger.debug("AST diff skipped for %s: %s", path, exc)

            result.file_diffs.append(file_diff)

        return result

    # --- Folder mode ----------------------------------------------------------

    def _run_folder_diff(self) -> DiffResult:
        """Compare two filesystem directories."""
        assert self.fs_adapter is not None

        self.progress.emit(0, 0, "Scanning directories...")
        changed = self.fs_adapter.get_changed_files()

        result = DiffResult(
            source_a=str(self.fs_adapter.dir_a),
            source_b=str(self.fs_adapter.dir_b),
        )
        total = len(changed)

        for i, (path, status, old_path) in enumerate(changed):
            if self._cancelled:
                return result

            self.progress.emit(i, total, f"Diffing {path}...")

            old_content = self.fs_adapter.get_file_content("a", old_path if old_path else path)
            new_content = self.fs_adapter.get_file_content("b", path)

            file_diff = compute_file_diff(path, status, old_content, new_content, old_path)

            if self.use_ast and old_content and new_content:
                try:
                    enrich_with_ast_diff(file_diff, old_content, new_content)
                except Exception as exc:
                    logger.debug("AST diff skipped for %s: %s", path, exc)

            result.file_diffs.append(file_diff)

        return result

    # --- Zip mode -------------------------------------------------------------

    def _run_zip_diff(self) -> DiffResult:
        """Compare two ZIP archives."""
        assert self.zip_adapter is not None

        self.progress.emit(0, 0, "Lecture des archives ZIP...")
        changed = self.zip_adapter.get_changed_files()

        result = DiffResult(
            source_a=str(self.zip_adapter.zip_a_path),
            source_b=str(self.zip_adapter.zip_b_path),
        )
        total = len(changed)

        for i, (path, status, old_path) in enumerate(changed):
            if self._cancelled:
                return result

            self.progress.emit(i, total, f"Diff {path}...")

            old_content = self.zip_adapter.get_file_content("a", old_path if old_path else path)
            new_content = self.zip_adapter.get_file_content("b", path)

            file_diff = compute_file_diff(path, status, old_content, new_content, old_path)

            if self.use_ast and old_content and new_content:
                try:
                    enrich_with_ast_diff(file_diff, old_content, new_content)
                except Exception as exc:
                    logger.debug("AST diff skipped for %s: %s", path, exc)

            result.file_diffs.append(file_diff)

        # NOTE: the adapter stays open — the main window still reads file
        # contents from it after the diff, and owns its lifecycle.
        return result
