"""Diff worker — QThread that runs the diff comparison in the background.

Keeps the UI responsive by offloading the potentially slow diff computation
(file reading, text diff, AST diff) to a worker thread. Communicates results
back to the main thread via Qt signals.

The actual diff orchestration lives in ``noregress.core.pipeline`` (shared
with the headless CLI); this worker only adds the Qt signal plumbing.

Supports three modes:
- Git mode:   uses GitAdapter to compare two refs in a repository.
- Folder mode: uses FSAdapter to compare two directories.
- Zip mode:   uses ZipAdapter to compare two ZIP archives.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QThread, Signal

from noregress.core.fs import FSAdapter
from noregress.core.git import GitAdapter
from noregress.core.pipeline import compute_diff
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

    def run(self) -> None:
        """Execute the diff comparison. Called by QThread.start()."""
        try:
            # NOTE: for zip mode the adapter stays open — the main window
            # still reads file contents from it after the diff, and owns
            # its lifecycle.
            result = compute_diff(
                self.source_type,
                git_adapter=self.git_adapter,
                fs_adapter=self.fs_adapter,
                zip_adapter=self.zip_adapter,
                ref_a=self.ref_a,
                ref_b=self.ref_b,
                use_ast=self.use_ast,
                on_progress=self.progress.emit,
                should_cancel=lambda: self._cancelled,
            )

            if self._cancelled:
                return

            self.finished_diff.emit(result)
        except ValueError as exc:
            self.error.emit(str(exc))
        except Exception as exc:
            logger.exception("Diff worker failed")
            self.error.emit(str(exc))
