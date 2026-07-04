"""Filesystem adapter — compare two arbitrary directories without Git.

Walks both directory trees, applies ignore patterns (via ``pathspec``),
and reports added / deleted / modified / renamed files.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pathspec

from noregress.core.changeset import compute_changed_files
from noregress.core.diff.models import FileStatus
from noregress.utils.text import decode_text

logger = logging.getLogger(__name__)


class FSAdapter:
    """Adapter for comparing two filesystem directories.

    Unlike GitAdapter, this works on any two folders — no Git required.
    """

    def __init__(
        self,
        dir_a: str,
        dir_b: str,
        ignore_patterns: list[str] | None = None,
    ) -> None:
        """Initialize with two directory paths and optional ignore patterns."""
        self.dir_a = Path(dir_a)
        self.dir_b = Path(dir_b)
        self.ignore_spec = pathspec.PathSpec.from_lines(
            "gitwildmatch", ignore_patterns or []
        )

    # --- File discovery -------------------------------------------------------

    def _walk_files(self, root: Path) -> dict[str, Path]:
        """Walk a directory and return {relative_path: absolute_path}.

        Applies ignore patterns to skip files like .git, node_modules, etc.
        """
        files: dict[str, Path] = {}
        for dirpath, dirnames, filenames in os.walk(root):
            # Filter ignored directories in-place (prunes the walk)
            rel_dir = Path(dirpath).relative_to(root).as_posix()
            dirnames[:] = [
                d for d in dirnames
                if not self.ignore_spec.match_file(f"{rel_dir}/{d}/" if rel_dir != "." else f"{d}/")
            ]

            for filename in filenames:
                full_path = Path(dirpath) / filename
                rel_path = full_path.relative_to(root).as_posix()
                if self.ignore_spec.match_file(rel_path):
                    continue
                files[rel_path] = full_path

        return files

    # --- Content reading ------------------------------------------------------

    @staticmethod
    def _read_bytes(path: Path) -> bytes | None:
        """Read raw file bytes. Returns None if unreadable."""
        try:
            return path.read_bytes()
        except OSError:
            return None

    @classmethod
    def _read_file(cls, path: Path) -> str | None:
        """Read a file as normalized text. Returns None if binary or unreadable."""
        return decode_text(cls._read_bytes(path))

    # --- Changed files --------------------------------------------------------

    def get_changed_files(self) -> list[tuple[str, FileStatus, str | None]]:
        """Compare the two directories and list changed files.

        Returns a list of (path, status, old_path_if_renamed) tuples.
        """
        files_a = self._walk_files(self.dir_a)
        files_b = self._walk_files(self.dir_b)

        return compute_changed_files(
            files_a,
            files_b,
            lambda path: self._read_bytes(files_a[path]),
            lambda path: self._read_bytes(files_b[path]),
        )

    # --- Content access -------------------------------------------------------

    def get_file_content(self, source: str, file_path: str) -> str | None:
        """Read a file's content from source 'a' or 'b'.

        Args:
            source: "a" or "b" to select which directory to read from.
            file_path: Relative path within the directory.
        """
        root = self.dir_a if source == "a" else self.dir_b
        full_path = root / file_path
        return self._read_file(full_path)
