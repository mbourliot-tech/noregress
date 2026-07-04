"""Content provider — unified interface for reading files from a codebase.

Abstracts over Git (read files at a specific ref) and filesystem (read
files from a directory). Used by the impact analyzer to search the
entire codebase for references to changed symbols — not just the
files that were modified.
"""

from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from pathlib import Path

import pathspec

from noregress.core.git import GitAdapter
from noregress.utils.text import decode_text

logger = logging.getLogger(__name__)

# Extensions to search for references (skip binaries, images, etc.)
_SEARCHABLE_EXTENSIONS: set[str] = {
    ".py", ".js", ".jsx", ".mjs", ".ts", ".tsx", ".java", ".cs",
    ".go", ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".rs", ".rb",
    ".php", ".swift", ".kt", ".scala", ".lua", ".sh", ".yaml", ".yml",
    ".json", ".toml", ".xml", ".html", ".css", ".scss", ".vue", ".svelte",
    ".md", ".txt", ".sql", ".gradle", ".dart",
}


class ContentProvider(ABC):
    """Abstract interface for reading files from a codebase version.

    The impact analyzer uses this to:
    1. List all files in the codebase (at a specific version).
    2. Read file contents to search for references to changed symbols.
    3. Include caller code snippets in the LLM prompt.
    """

    @abstractmethod
    def list_files(self) -> list[str]:
        """Return all file paths in this codebase version."""
        ...

    @abstractmethod
    def get_content(self, file_path: str) -> str | None:
        """Read a file's content. Returns None if not found or binary."""
        ...

    def search_references(
        self, symbol_name: str, max_results: int = 50
    ) -> tuple[list[dict], bool]:
        """Search the codebase for references to a symbol.

        Returns ``(results, truncated)``. ``results`` is a list of dicts:
        - ``file``: file path
        - ``line``: 1-indexed line number
        - ``content``: the matching line text
        - ``context``: 3 lines around the match (for the LLM prompt)

        ``truncated`` is True when the cap was reached and more references
        exist — callers must surface it (to the LLM, the reports, the UI)
        so the count is read as a lower bound, not an exhaustive list.

        When a tree-sitter grammar is available for the file, matches that
        live inside comments or string literals are discarded — only real
        code identifiers count as references. Files without a grammar
        (json, md, ...) keep the plain regex behavior.

        Skips files with non-searchable extensions. Caps results to
        avoid excessive scanning on large codebases.
        """
        import re

        from noregress.core.parser.registry import ParserRegistry

        registry = ParserRegistry.instance()

        # Word-boundary regex to match the symbol name
        pattern = re.compile(rf"\b{re.escape(symbol_name)}\b")
        results: list[dict] = []
        # Scan for one extra match: it distinguishes "exactly max_results
        # references" from "the cap truncated the list".
        limit = max_results + 1

        for file_path in self.list_files():
            if len(results) >= limit:
                break

            ext = Path(file_path).suffix.lower()
            if ext not in _SEARCHABLE_EXTENSIONS:
                continue

            content = self.get_content(file_path)
            if content is None or pattern.search(content) is None:
                continue

            language = registry.detect_language(file_path)
            tree = registry.parse(language, content) if language else None

            lines = content.splitlines(keepends=False)
            for i, line in enumerate(lines):
                if not self._line_has_code_reference(pattern, line, tree, i):
                    continue

                # Build context: 1 line before, the match, 1 line after
                start = max(0, i - 1)
                end = min(len(lines), i + 2)
                context_lines = lines[start:end]

                results.append({
                    "file": file_path,
                    "line": i + 1,  # 1-indexed
                    "content": line.strip(),
                    "context": "\n".join(context_lines),
                })

                if len(results) >= limit:
                    break

        truncated = len(results) > max_results
        return results[:max_results], truncated

    @staticmethod
    def _line_has_code_reference(pattern, line: str, tree, row: int) -> bool:
        """True if the line contains a match that is a real code identifier.

        Without a parse tree, any regex match counts. With one, at least one
        match on the line must be an identifier node (not a comment/string).
        """
        from noregress.core.parser.registry import ParserRegistry

        matches = list(pattern.finditer(line))
        if not matches:
            return False
        if tree is None:
            return True
        for m in matches:
            # tree-sitter points use byte columns
            col_start = len(line[: m.start()].encode("utf-8"))
            col_end = col_start + len(m.group().encode("utf-8"))
            if ParserRegistry.is_identifier_at(tree, row, col_start, col_end):
                return True
        return False


class GitContentProvider(ContentProvider):
    """Content provider for Git repositories — reads files at a specific ref."""

    def __init__(self, adapter: GitAdapter, ref: str) -> None:
        self.adapter = adapter
        self.ref = ref
        self._files_cache: list[str] | None = None

    def list_files(self) -> list[str]:
        """List all files at the Git ref via ``git ls-tree``."""
        if self._files_cache is not None:
            return self._files_cache

        try:
            output = self.adapter.repo.git.ls_tree(
                "-r", "--name-only", self.ref
            )
            self._files_cache = [
                line for line in output.splitlines() if line.strip()
            ]
        except Exception as exc:
            logger.warning("Failed to list files at ref %s: %s", self.ref, exc)
            self._files_cache = []

        return self._files_cache

    def get_content(self, file_path: str) -> str | None:
        """Read a file's content at the Git ref."""
        return self.adapter.get_file_content(self.ref, file_path)


class FSContentProvider(ContentProvider):
    """Content provider for filesystem directories."""

    def __init__(
        self,
        root: str,
        ignore_patterns: list[str] | None = None,
    ) -> None:
        self.root = Path(root)
        self.ignore_spec = pathspec.PathSpec.from_lines(
            "gitwildmatch", ignore_patterns or []
        )
        self._files_cache: list[str] | None = None

    def list_files(self) -> list[str]:
        """Walk the directory and return all non-ignored file paths."""
        if self._files_cache is not None:
            return self._files_cache

        files: list[str] = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            rel_dir = Path(dirpath).relative_to(self.root).as_posix()
            # Filter ignored directories
            dirnames[:] = [
                d for d in dirnames
                if not self.ignore_spec.match_file(
                    f"{rel_dir}/{d}/" if rel_dir != "." else f"{d}/"
                )
            ]
            for filename in filenames:
                full_path = Path(dirpath) / filename
                rel_path = full_path.relative_to(self.root).as_posix()
                if self.ignore_spec.match_file(rel_path):
                    continue
                files.append(rel_path)

        self._files_cache = files
        return files

    def get_content(self, file_path: str) -> str | None:
        """Read a file from the directory. None if binary or unreadable."""
        full_path = self.root / file_path
        try:
            return decode_text(full_path.read_bytes())
        except OSError:
            return None


class ZipContentProvider(ContentProvider):
    """Content provider for ZIP archives — reads files from a ZIP in-memory.

    Used for the impact analyzer to search references inside a ZIP archive
    without extracting it to disk.
    """

    def __init__(self, zip_path: str, ignore_patterns: list[str] | None = None) -> None:
        import zipfile

        self.zip_path = Path(zip_path)
        self._zf = zipfile.ZipFile(self.zip_path, "r")
        self.ignore_spec = pathspec.PathSpec.from_lines(
            "gitwildmatch", ignore_patterns or []
        )
        self._files_cache: list[str] | None = None

    def list_files(self) -> list[str]:
        """List all non-ignored files in the ZIP."""
        if self._files_cache is not None:
            return self._files_cache

        files: list[str] = []
        for info in self._zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if self.ignore_spec.match_file(name):
                continue
            files.append(name)

        self._files_cache = files
        return files

    def get_content(self, file_path: str) -> str | None:
        """Read a file from the ZIP. None if binary or unreadable."""
        import zipfile

        try:
            return decode_text(self._zf.read(file_path))
        except (KeyError, zipfile.BadZipFile, RuntimeError, OSError):
            return None


def create_content_provider(
    source_type: str,
    git_adapter: GitAdapter | None = None,
    ref: str = "",
    fs_dir: str = "",
    zip_path: str = "",
    ignore_patterns: list[str] | None = None,
) -> ContentProvider | None:
    """Factory: create a ContentProvider for the current source.

    For Git mode, reads files at ``ref`` (the "new" version).
    For folder mode, reads files from ``fs_dir`` (folder B / new version).
    For zip mode, reads files from ``zip_path`` (archive B / new version).
    """
    if source_type == "git" and git_adapter and ref:
        return GitContentProvider(git_adapter, ref)
    elif source_type == "folder" and fs_dir:
        return FSContentProvider(fs_dir, ignore_patterns)
    elif source_type == "zip" and zip_path:
        return ZipContentProvider(zip_path, ignore_patterns)
    return None
