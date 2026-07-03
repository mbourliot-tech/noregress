"""Tests for the filesystem adapter — directory comparison."""

from __future__ import annotations

from noregress.core.diff.models import FileStatus
from noregress.core.fs import FSAdapter


class TestFSAdapter:
    """Tests for the FSAdapter class."""

    def test_identical_directories(self, tmp_path):
        """Identical directories should report no changes."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()

        (dir_a / "file.py").write_text("x = 1\n", encoding="utf-8")
        (dir_b / "file.py").write_text("x = 1\n", encoding="utf-8")

        adapter = FSAdapter(str(dir_a), str(dir_b))
        changes = adapter.get_changed_files()

        assert len(changes) == 0

    def test_added_file(self, tmp_path):
        """A file present only in B should be reported as added."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()

        (dir_b / "new.py").write_text("x = 1\n", encoding="utf-8")

        adapter = FSAdapter(str(dir_a), str(dir_b))
        changes = adapter.get_changed_files()

        assert len(changes) == 1
        assert changes[0][0] == "new.py"
        assert changes[0][1] == FileStatus.ADDED

    def test_deleted_file(self, tmp_path):
        """A file present only in A should be reported as deleted."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()

        (dir_a / "old.py").write_text("x = 1\n", encoding="utf-8")

        adapter = FSAdapter(str(dir_a), str(dir_b))
        changes = adapter.get_changed_files()

        assert len(changes) == 1
        assert changes[0][0] == "old.py"
        assert changes[0][1] == FileStatus.DELETED

    def test_modified_file(self, tmp_path):
        """A file with different content should be reported as modified."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()

        (dir_a / "file.py").write_text("x = 1\n", encoding="utf-8")
        (dir_b / "file.py").write_text("x = 2\n", encoding="utf-8")

        adapter = FSAdapter(str(dir_a), str(dir_b))
        changes = adapter.get_changed_files()

        assert len(changes) == 1
        assert changes[0][0] == "file.py"
        assert changes[0][1] == FileStatus.MODIFIED

    def test_ignore_patterns(self, tmp_path):
        """Ignored files should not appear in the results."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()

        (dir_a / "file.py").write_text("x = 1\n", encoding="utf-8")
        (dir_b / "file.py").write_text("x = 2\n", encoding="utf-8")
        (dir_b / "cache.pyc").write_text("binary", encoding="utf-8")

        adapter = FSAdapter(str(dir_a), str(dir_b), ignore_patterns=["*.pyc"])
        changes = adapter.get_changed_files()

        paths = {c[0] for c in changes}
        assert "file.py" in paths
        assert "cache.pyc" not in paths

    def test_subdirectory_structure(self, tmp_path):
        """Files in subdirectories should be tracked with relative paths."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()

        (dir_a / "src").mkdir()
        (dir_b / "src").mkdir()
        (dir_a / "src" / "mod.py").write_text("x = 1\n", encoding="utf-8")
        (dir_b / "src" / "mod.py").write_text("x = 2\n", encoding="utf-8")

        adapter = FSAdapter(str(dir_a), str(dir_b))
        changes = adapter.get_changed_files()

        assert len(changes) == 1
        assert changes[0][0] == "src/mod.py"
        assert changes[0][1] == FileStatus.MODIFIED

    def test_get_file_content(self, tmp_path):
        """get_file_content should read files from the correct directory."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()

        (dir_a / "file.py").write_text("old content\n", encoding="utf-8")
        (dir_b / "file.py").write_text("new content\n", encoding="utf-8")

        adapter = FSAdapter(str(dir_a), str(dir_b))
        assert adapter.get_file_content("a", "file.py") == "old content\n"
        assert adapter.get_file_content("b", "file.py") == "new content\n"
