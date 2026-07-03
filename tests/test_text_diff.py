"""Unit tests for the text diff engine."""

from noregress.core.diff.models import FileStatus, LineType
from noregress.core.diff.text_diff import compute_file_diff


class TestComputeFileDiff:
    """Tests for the text-level diff computation."""

    def test_identical_content_produces_no_hunks(self):
        """Two identical files should produce zero hunks."""
        content = "line1\nline2\nline3\n"
        result = compute_file_diff("test.py", FileStatus.MODIFIED, content, content)
        assert len(result.hunks) == 0

    def test_added_file_has_no_hunks(self):
        """A newly added file (no old content) has no text hunks — status carries the info."""
        result = compute_file_diff(
            "new.py", FileStatus.ADDED, None, "new content\n"
        )
        assert result.status == FileStatus.ADDED
        assert len(result.hunks) == 0

    def test_deleted_file_has_no_hunks(self):
        """A deleted file (no new content) has no text hunks."""
        result = compute_file_diff(
            "old.py", FileStatus.DELETED, "old content\n", None
        )
        assert result.status == FileStatus.DELETED
        assert len(result.hunks) == 0

    def test_simple_modification(self):
        """A single line change should produce one hunk with correct line types."""
        old = "line1\nline2\nline3\n"
        new = "line1\nCHANGED\nline3\n"
        result = compute_file_diff("test.py", FileStatus.MODIFIED, old, new)

        assert len(result.hunks) == 1
        hunk = result.hunks[0]

        # The hunk should contain at least one removed and one added line
        types = [line.line_type for line in hunk.lines]
        assert LineType.REMOVED in types
        assert LineType.ADDED in types

    def test_line_numbers_track_correctly(self):
        """Removed lines get old_number, added lines get new_number, context gets both."""
        old = "a\nb\nc\n"
        new = "a\nB\nc\n"
        result = compute_file_diff("test.txt", FileStatus.MODIFIED, old, new)

        hunk = result.hunks[0]
        for line in hunk.lines:
            if line.line_type == LineType.REMOVED:
                assert line.old_number is not None
                assert line.new_number is None
            elif line.line_type == LineType.ADDED:
                assert line.old_number is None
                assert line.new_number is not None
            elif line.line_type == LineType.CONTEXT:
                assert line.old_number is not None
                assert line.new_number is not None

    def test_hunk_header_preserved_after_parsing(self):
        """Parsing the hunk lines must not mutate the hunk's start positions."""
        old = "\n".join(f"line{i}" for i in range(1, 21)) + "\n"
        new = old.replace("line10", "CHANGED")
        result = compute_file_diff("test.txt", FileStatus.MODIFIED, old, new)

        assert len(result.hunks) == 1
        hunk = result.hunks[0]
        # difflib default context is 3 lines: the hunk starts at line 7
        assert hunk.old_start == 7
        assert hunk.new_start == 7
        # The first line of the hunk must match the hunk's declared start
        first = hunk.lines[0]
        assert first.old_number == hunk.old_start
        assert first.new_number == hunk.new_start
