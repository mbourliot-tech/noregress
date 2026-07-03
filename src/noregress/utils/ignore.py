"""Ignore pattern utilities — shared between filesystem and UI layers.

Wraps ``pathspec`` to provide gitignore-style pattern matching for
the folder comparison mode (Git mode uses Git's built-in ignore).
"""

from __future__ import annotations

from pathlib import Path

import pathspec


class IgnoreFilter:
    """Gitignore-style filter for excluding files from comparison.

    Loads patterns from a list (settings) and optionally from .gitignore files.
    """

    def __init__(self, patterns: list[str] | None = None) -> None:
        self._spec = pathspec.PathSpec.from_lines(
            "gitwildmatch", patterns or []
        )

    @classmethod
    def from_directory(cls, root: str, extra_patterns: list[str] | None = None) -> IgnoreFilter:
        """Create a filter from a .gitignore in the directory + extra patterns."""
        patterns: list[str] = []
        gitignore = Path(root) / ".gitignore"
        if gitignore.exists():
            patterns.extend(
                line.strip()
                for line in gitignore.read_text(encoding="utf-8", errors="replace").splitlines()
                if line.strip() and not line.startswith("#")
            )
        if extra_patterns:
            patterns.extend(extra_patterns)
        return cls(patterns)

    def is_ignored(self, path: str) -> bool:
        """Check if a relative path matches any ignore pattern."""
        return self._spec.match_file(path)

    def filter_files(self, files: list[str]) -> list[str]:
        """Return only the files that are NOT ignored."""
        return [f for f in files if not self.is_ignored(f)]
