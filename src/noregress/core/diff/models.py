"""Data models for the diff engine.

These dataclasses are used across the text-diff and AST-diff layers, as well
as by the impact analyzer and the UI. Keeping them in a single module avoids
circular imports between diff sub-modules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class FileStatus(str, Enum):
    """Status of a file between two versions."""

    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"
    RENAMED = "renamed"
    UNCHANGED = "unchanged"


class LineType(str, Enum):
    """Type of a single line within a diff hunk."""

    CONTEXT = "context"
    ADDED = "added"
    REMOVED = "removed"


@dataclass
class DiffLine:
    """A single line in a unified diff hunk."""

    line_type: LineType
    old_number: int | None  # 1-indexed in old file, None if purely added
    new_number: int | None  # 1-indexed in new file, None if purely removed
    content: str


@dataclass
class DiffHunk:
    """A contiguous block of changes in a unified diff."""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[DiffLine] = field(default_factory=list)


@dataclass
class FileDiff:
    """Complete diff for a single file between two versions."""

    path: str
    status: FileStatus
    old_path: str | None = None  # Set when renamed
    hunks: list[DiffHunk] = field(default_factory=list)
    # AST-level metadata (filled by ast_diff when a parser is available)
    symbol_changes: list[SymbolChange] = field(default_factory=list)

    @property
    def is_binary(self) -> bool:
        """True if the file could not be decoded as text."""
        return not self.hunks and self.status == FileStatus.MODIFIED


@dataclass
class SymbolChange:
    """A change detected at the AST symbol level (function, class, method, etc.)."""

    symbol_name: str
    symbol_kind: str  # "function", "method", "class", ...
    change_type: str  # "added", "removed", "renamed", "signature_changed", "body_changed"
    # Previous name when change_type == "renamed" (symbol_name holds the new name)
    old_symbol_name: str | None = None
    old_line: int | None = None
    new_line: int | None = None
    # Line ranges of the symbol in each version — used to cross the diff with
    # an execution trace (coverage) and to scope the diff snippet per symbol
    old_end_line: int | None = None
    new_end_line: int | None = None
    old_signature: str | None = None
    new_signature: str | None = None


@dataclass
class DiffResult:
    """Aggregated result of comparing two source versions."""

    source_a: str  # Human-readable label (e.g. "main@abc123" or "/path/to/dirA")
    source_b: str
    file_diffs: list[FileDiff] = field(default_factory=list)

    @property
    def summary(self) -> dict[str, int]:
        """Counts per status for quick display."""
        counts: dict[str, int] = {}
        for fd in self.file_diffs:
            counts[fd.status.value] = counts.get(fd.status.value, 0) + 1
        return counts
