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

from noregress.core.changeset import compute_changed_files
from noregress.core.diff.models import FileStatus
from noregress.utils.text import decode_text

logger = logging.getLogger(__name__)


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

        return compute_changed_files(
            files_a,
            files_b,
            lambda path: self._read_bytes_from_zip(self._zip_a, files_a[path]),
            lambda path: self._read_bytes_from_zip(self._zip_b, files_b[path]),
        )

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
