"""Zip adapter — compare two ZIP archives as if they were directories.

Reads file contents directly from ZIP archives using ``zipfile`` (stdlib),
without extracting to disk. Applies ignore patterns just like the filesystem
adapter.
"""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path

import pathspec

from noregress.core.diff.models import FileStatus
from noregress.utils.text import decode_text

logger = logging.getLogger(__name__)

_RENAME_SIMILARITY_THRESHOLD = 0.8


class ZipAdapter:
    """Adapter for comparing two ZIP archives.

    Works like ``FSAdapter`` but reads from ``.zip`` files instead of
    directories. No extraction to disk — everything is read in-memory
    via ``zipfile.ZipFile``.
    """

    def __init__(
        self,
        zip_a: str,
        zip_b: str,
        ignore_patterns: list[str] | None = None,
    ) -> None:
        self.zip_a_path = Path(zip_a)
        self.zip_b_path = Path(zip_b)
        self.ignore_spec = pathspec.PathSpec.from_lines(
            "gitwildmatch", ignore_patterns or []
        )
        # Lazily opened ZipFile handles + file listings
        self._zip_a: zipfile.ZipFile | None = None
        self._zip_b: zipfile.ZipFile | None = None
        self._files_a: dict[str, str] | None = None  # rel_path -> archive internal name
        self._files_b: dict[str, str] | None = None

    # --- ZIP lifecycle --------------------------------------------------------

    def _open(self) -> None:
        """Open both ZIP files and build file listings (if not already done)."""
        if self._zip_a is None:
            self._zip_a = zipfile.ZipFile(self.zip_a_path, "r")
            self._files_a = self._list_zip_files(self._zip_a)
        if self._zip_b is None:
            self._zip_b = zipfile.ZipFile(self.zip_b_path, "r")
            self._files_b = self._list_zip_files(self._zip_b)

    @staticmethod
    def _list_zip_files(zf: zipfile.ZipFile) -> dict[str, str]:
        """Return {normalized_rel_path: archive_internal_name}.

        Skips directories (entries ending with /) and applies ignore patterns
        is done later by the caller.
        """
        files: dict[str, str] = {}
        for info in zf.infolist():
            if info.is_dir():
                continue
            # Use forward slashes for consistency
            name = info.filename.replace("\\", "/")
            files[name] = name
        return files

    def _walk_files(self, files_map: dict[str, str]) -> dict[str, str]:
        """Filter a ZIP file listing through ignore patterns.

        Returns {rel_path: archive_internal_name} for non-ignored files.
        """
        result: dict[str, str] = {}
        for rel_path, internal_name in files_map.items():
            if self.ignore_spec.match_file(rel_path):
                continue
            result[rel_path] = internal_name
        return result

    # --- Content reading ------------------------------------------------------

    @staticmethod
    def _read_bytes_from_zip(zf: zipfile.ZipFile, internal_name: str) -> bytes | None:
        """Read raw bytes from a ZipFile. Returns None if unreadable."""
        try:
            return zf.read(internal_name)
        except (KeyError, zipfile.BadZipFile, RuntimeError):
            return None

    @classmethod
    def _read_from_zip(cls, zf: zipfile.ZipFile, internal_name: str) -> str | None:
        """Read a file's content from a ZipFile. Returns None if binary/unreadable."""
        return decode_text(cls._read_bytes_from_zip(zf, internal_name))

    # --- Changed files --------------------------------------------------------

    def get_changed_files(self) -> list[tuple[str, FileStatus, str | None]]:
        """Compare the two ZIP archives and list changed files.

        Returns a list of (path, status, old_path_if_renamed) tuples.
        """
        self._open()
        assert self._files_a is not None
        assert self._files_b is not None

        files_a = self._walk_files(self._files_a)
        files_b = self._walk_files(self._files_b)

        set_a = set(files_a.keys())
        set_b = set(files_b.keys())

        added = set_b - set_a
        deleted = set_a - set_b
        common = set_a & set_b

        # Detect renames by content similarity
        renames = self._detect_renames(files_a, files_b, deleted, added)

        results: list[tuple[str, FileStatus, str | None]] = []
        renamed_old_to_new: dict[str, str] = {}
        for old_path, new_path in renames.items():
            results.append((new_path, FileStatus.RENAMED, old_path))
            renamed_old_to_new[old_path] = new_path

        for path in sorted(deleted):
            if path not in renamed_old_to_new:
                results.append((path, FileStatus.DELETED, None))

        renamed_new_set = set(renamed_old_to_new.values())
        for path in sorted(added):
            if path not in renamed_new_set:
                results.append((path, FileStatus.ADDED, None))

        for path in sorted(common):
            bytes_a = self._read_bytes_from_zip(self._zip_a, files_a[path])
            bytes_b = self._read_bytes_from_zip(self._zip_b, files_b[path])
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
        files_a: dict[str, str],
        files_b: dict[str, str],
        deleted: set[str],
        added: set[str],
    ) -> dict[str, str]:
        """Heuristic rename detection by content similarity."""
        renames: dict[str, str] = {}
        if not deleted or not added:
            return renames

        import difflib

        for old_path in sorted(deleted):
            old_content = self._read_from_zip(self._zip_a, files_a[old_path])
            if old_content is None:
                continue

            best_match: str | None = None
            best_ratio = 0.0

            for new_path in sorted(added):
                new_content = self._read_from_zip(self._zip_b, files_b[new_path])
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
        """Read a file from source 'a' or 'b' (ZIP archive).

        Args:
            source: "a" or "b".
            file_path: Relative path within the archive.
        """
        self._open()
        if source == "a":
            assert self._zip_a is not None
            assert self._files_a is not None
            files = self._walk_files(self._files_a)
            internal = files.get(file_path)
            if internal is None:
                # Try direct lookup
                internal = file_path
            return self._read_from_zip(self._zip_a, internal)
        else:
            assert self._zip_b is not None
            assert self._files_b is not None
            files = self._walk_files(self._files_b)
            internal = files.get(file_path)
            if internal is None:
                internal = file_path
            return self._read_from_zip(self._zip_b, internal)

    # --- Cleanup --------------------------------------------------------------

    def close(self) -> None:
        """Close both ZIP files."""
        if self._zip_a is not None:
            self._zip_a.close()
            self._zip_a = None
        if self._zip_b is not None:
            self._zip_b.close()
            self._zip_b = None
