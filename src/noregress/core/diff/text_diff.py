"""Text-level diff engine — produces structured hunks from two file contents.

Uses difflib (stdlib) to compute unified diffs, then parses the difflib
output into the typed DiffHunk / DiffLine models defined in ``models``.
"""

from __future__ import annotations

import difflib

from noregress.core.diff.models import DiffHunk, DiffLine, FileDiff, FileStatus, LineType


def compute_file_diff(
    path: str,
    status: FileStatus,
    old_content: str | None,
    new_content: str | None,
    old_path: str | None = None,
) -> FileDiff:
    """Build a FileDiff from raw old/new content strings.

    For ADDED files, ``old_content`` is None.
    For DELETED files, ``new_content`` is None.
    For RENAMED-only (no content change), hunks will be empty.
    """
    file_diff = FileDiff(path=path, status=status, old_path=old_path)

    # Nothing to compare if one side is missing or both are identical
    if old_content is None or new_content is None:
        return file_diff
    if old_content == new_content:
        return file_diff

    old_lines = old_content.splitlines(keepends=False)
    new_lines = new_content.splitlines(keepends=False)

    # Generate unified diff and parse it into structured hunks
    diff_iter = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
        lineterm="",
    )

    current_hunk: DiffHunk | None = None
    old_num = new_num = 0
    for line in diff_iter:
        # Hunk header: @@ -old_start,old_count +new_start,new_count @@
        if line.startswith("@@"):
            if current_hunk is not None:
                file_diff.hunks.append(current_hunk)
            current_hunk = _parse_hunk_header(line)
            old_num = current_hunk.old_start
            new_num = current_hunk.new_start
        elif current_hunk is not None:
            dl, old_num, new_num = _parse_diff_line(line, old_num, new_num)
            if dl is not None:
                current_hunk.lines.append(dl)

    if current_hunk is not None:
        file_diff.hunks.append(current_hunk)

    return file_diff


def _parse_hunk_header(line: str) -> DiffHunk:
    """Parse a ``@@ -old_start,old_count +new_start,new_count @@`` header."""
    # Strip the @@ delimiters and extract the two ranges
    inner = line.strip("@@ ").strip()
    # Format: -old_start,old_count +new_start,new_count
    parts = inner.split()
    old_part = parts[0].lstrip("-")
    new_part = parts[1].lstrip("+")

    old_start, _, old_count_s = old_part.partition(",")
    new_start, _, new_count_s = new_part.partition(",")

    return DiffHunk(
        old_start=int(old_start),
        old_count=int(old_count_s) if old_count_s else 1,
        new_start=int(new_start),
        new_count=int(new_count_s) if new_count_s else 1,
    )


def _parse_diff_line(
    line: str, old_num: int, new_num: int
) -> tuple[DiffLine | None, int, int]:
    """Parse a single diff line (' ', '+', '-') into a DiffLine.

    Takes the current old/new line numbers and returns them advanced,
    without mutating the hunk's start positions.
    """
    # Context line
    if line.startswith(" "):
        content = line[1:]
        return DiffLine(LineType.CONTEXT, old_num, new_num, content), old_num + 1, new_num + 1

    # Added line
    if line.startswith("+"):
        content = line[1:]
        return DiffLine(LineType.ADDED, None, new_num, content), old_num, new_num + 1

    # Removed line
    if line.startswith("-"):
        content = line[1:]
        return DiffLine(LineType.REMOVED, old_num, None, content), old_num + 1, new_num

    # Other lines (e.g. '\ No newline at end of file') are ignored
    return None, old_num, new_num
