"""Filesystem adapter — compare two arbitrary directories without Git.

Walks both directory trees, applies ignore patterns (via ``pathspec``),
and reports added / deleted / modified / renamed files.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pathspec

from noregress.core.diff.models import FileStatus
from noregress.utils.text import decode_text

logger = logging.getLogger(__name__)

# Quick heuristic for detecting renames: files with identical content hash
# in both deleted and added sets. We compare by size first, then by content.
_RENAME_SIMILARITY_THRESHOLD = 0.8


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

        results: list[tuple[str, FileStatus, str | None]] = []

        set_a = set(files_a.keys())
        set_b = set(files_b.keys())

        # Added files (in B but not in A)
        added = set_b - set_a
        # Deleted files (in A but not in B)
        deleted = set_a - set_b
        # Common files — check for modifications
        common = set_a & set_b

        # Detect renames among added+deleted by content similarity
        renames = self._detect_renames(files_a, files_b, deleted, added)

        # Build result list
        renamed_old_to_new = {}
        for old_path, new_path in renames.items():
            results.append((new_path, FileStatus.RENAMED, old_path))
            renamed_old_to_new[old_path] = new_path

        for path in sorted(deleted):
            if path not in renamed_old_to_new:
                results.append((path, FileStatus.DELETED, None))

        for path in sorted(added):
            if path not in {v for v in renamed_old_to_new.values()}:
                results.append((path, FileStatus.ADDED, None))

        # Check common files for modifications
        for path in sorted(common):
            bytes_a = self._read_bytes(files_a[path])
            bytes_b = self._read_bytes(files_b[path])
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

    def _detect_renames(
        self,
        files_a: dict[str, Path],
        files_b: dict[str, Path],
        deleted: set[str],
        added: set[str],
    ) -> dict[str, str]:
        """Heuristic rename detection: match deleted→added by content similarity.

        Returns a dict {old_path: new_path} for detected renames.
        """
        renames: dict[str, str] = {}
        if not deleted or not added:
            return renames

        # Compare by content similarity (using difflib ratio)
        import difflib

        for old_path in sorted(deleted):
            old_content = self._read_file(files_a[old_path])
            if old_content is None:
                continue

            best_match: str | None = None
            best_ratio = 0.0

            for new_path in sorted(added):
                new_content = self._read_file(files_b[new_path])
                if new_content is None:
                    continue

                ratio = difflib.SequenceMatcher(
                    None, old_content, new_content
                ).ratio()

                if ratio > best_ratio:
                    best_ratio = ratio
                    best_match = new_path

            if best_match is not None and best_ratio >= _RENAME_SIMILARITY_THRESHOLD:
                renames[old_path] = best_match

        return renames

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
