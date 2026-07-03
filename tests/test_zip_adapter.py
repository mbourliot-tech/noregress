"""Tests for the ZIP adapter — comparing two ZIP archives in-memory."""

from __future__ import annotations

import io
import zipfile

from noregress.core.diff.models import FileStatus
from noregress.core.zipfs import ZipAdapter


def _make_zip(files: dict[str, str]) -> bytes:
    """Create a ZIP archive in-memory from a {path: content} dict."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, content in files.items():
            zf.writestr(path, content)
    return buf.getvalue()


def _write_zip(path: str, files: dict[str, str]) -> None:
    """Write a ZIP file to disk."""
    data = _make_zip(files)
    with open(path, "wb") as f:
        f.write(data)


class TestZipAdapter:
    """Tests for the ZipAdapter class."""

    def test_identical_zips(self, tmp_path):
        """Identical ZIPs should report no changes."""
        zip_a = tmp_path / "a.zip"
        zip_b = tmp_path / "b.zip"
        _write_zip(str(zip_a), {"src/app.py": "x = 1\n"})
        _write_zip(str(zip_b), {"src/app.py": "x = 1\n"})

        adapter = ZipAdapter(str(zip_a), str(zip_b))
        changes = adapter.get_changed_files()
        adapter.close()

        assert len(changes) == 0

    def test_added_file(self, tmp_path):
        """A file present only in B should be reported as added."""
        zip_a = tmp_path / "a.zip"
        zip_b = tmp_path / "b.zip"
        _write_zip(str(zip_a), {"old.py": "x = 1\n"})
        _write_zip(str(zip_b), {"old.py": "x = 1\n", "new.py": "y = 2\n"})

        adapter = ZipAdapter(str(zip_a), str(zip_b))
        changes = adapter.get_changed_files()

        assert len(changes) == 1
        assert changes[0][0] == "new.py"
        assert changes[0][1] == FileStatus.ADDED
        adapter.close()

    def test_deleted_file(self, tmp_path):
        """A file present only in A should be reported as deleted."""
        zip_a = tmp_path / "a.zip"
        zip_b = tmp_path / "b.zip"
        _write_zip(str(zip_a), {"old.py": "x = 1\n", "gone.py": "z = 3\n"})
        _write_zip(str(zip_b), {"old.py": "x = 1\n"})

        adapter = ZipAdapter(str(zip_a), str(zip_b))
        changes = adapter.get_changed_files()

        assert len(changes) == 1
        assert changes[0][0] == "gone.py"
        assert changes[0][1] == FileStatus.DELETED
        adapter.close()

    def test_modified_file(self, tmp_path):
        """A file with different content should be reported as modified."""
        zip_a = tmp_path / "a.zip"
        zip_b = tmp_path / "b.zip"
        _write_zip(str(zip_a), {"src/app.py": "x = 1\n"})
        _write_zip(str(zip_b), {"src/app.py": "x = 2\n"})

        adapter = ZipAdapter(str(zip_a), str(zip_b))
        changes = adapter.get_changed_files()

        assert len(changes) == 1
        assert changes[0][0] == "src/app.py"
        assert changes[0][1] == FileStatus.MODIFIED
        adapter.close()

    def test_subdirectory_structure(self, tmp_path):
        """Files in subdirectories should be tracked with relative paths."""
        zip_a = tmp_path / "a.zip"
        zip_b = tmp_path / "b.zip"
        _write_zip(str(zip_a), {"src/mod/file.py": "x = 1\n"})
        _write_zip(str(zip_b), {"src/mod/file.py": "x = 2\n"})

        adapter = ZipAdapter(str(zip_a), str(zip_b))
        changes = adapter.get_changed_files()

        assert len(changes) == 1
        assert changes[0][0] == "src/mod/file.py"
        assert changes[0][1] == FileStatus.MODIFIED
        adapter.close()

    def test_get_file_content(self, tmp_path):
        """get_file_content should read from the correct archive."""
        zip_a = tmp_path / "a.zip"
        zip_b = tmp_path / "b.zip"
        _write_zip(str(zip_a), {"file.py": "old content\n"})
        _write_zip(str(zip_b), {"file.py": "new content\n"})

        adapter = ZipAdapter(str(zip_a), str(zip_b))
        assert adapter.get_file_content("a", "file.py") == "old content\n"
        assert adapter.get_file_content("b", "file.py") == "new content\n"
        adapter.close()

    def test_ignore_patterns(self, tmp_path):
        """Ignored files should not appear in the results."""
        zip_a = tmp_path / "a.zip"
        zip_b = tmp_path / "b.zip"
        _write_zip(str(zip_a), {"file.py": "x = 1\n", "cache.pyc": "binary"})
        _write_zip(str(zip_b), {"file.py": "x = 2\n", "cache.pyc": "binary2"})

        adapter = ZipAdapter(str(zip_a), str(zip_b), ignore_patterns=["*.pyc"])
        changes = adapter.get_changed_files()

        paths = {c[0] for c in changes}
        assert "file.py" in paths
        assert "cache.pyc" not in paths
        adapter.close()

    def test_multiple_changes(self, tmp_path):
        """Multiple file changes should all be detected."""
        zip_a = tmp_path / "a.zip"
        zip_b = tmp_path / "b.zip"
        _write_zip(str(zip_a), {
            "keep.py": "x = 1\n",
            "modified.py": "x = 1\n",
            "deleted.py": "x = 1\n",
        })
        _write_zip(str(zip_b), {
            "keep.py": "x = 1\n",
            "modified.py": "x = 2\n",
            "added.py": "y = 2\n",
        })

        adapter = ZipAdapter(str(zip_a), str(zip_b))
        changes = adapter.get_changed_files()

        statuses = {c[0]: c[1] for c in changes}
        assert statuses.get("modified.py") == FileStatus.MODIFIED
        assert statuses.get("deleted.py") == FileStatus.DELETED
        assert statuses.get("added.py") == FileStatus.ADDED
        assert "keep.py" not in statuses
        adapter.close()

    def test_no_extraction_needed(self, tmp_path):
        """Verify that ZipAdapter reads without extracting to disk."""
        zip_a = tmp_path / "a.zip"
        zip_b = tmp_path / "b.zip"
        _write_zip(str(zip_a), {"file.py": "x = 1\n"})
        _write_zip(str(zip_b), {"file.py": "x = 2\n"})

        adapter = ZipAdapter(str(zip_a), str(zip_b))
        content = adapter.get_file_content("b", "file.py")
        assert content == "x = 2\n"

        # Verify no extraction directory was created
        extracted = tmp_path / "extracted"
        assert not extracted.exists()
        adapter.close()
