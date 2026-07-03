"""Tests for binary detection and line-ending normalization."""

from __future__ import annotations

from noregress.core.diff.models import FileStatus
from noregress.core.fs.adapter import FSAdapter
from noregress.utils.text import decode_text, is_binary_data


class TestDecodeText:
    def test_plain_text_roundtrip(self):
        assert decode_text(b"hello\nworld\n") == "hello\nworld\n"

    def test_binary_returns_none(self):
        assert decode_text(b"\x89PNG\x00\x1a\n") is None
        assert is_binary_data(b"MZ\x00\x03")

    def test_crlf_normalized_to_lf(self):
        assert decode_text(b"line1\r\nline2\r\n") == "line1\nline2\n"

    def test_none_passthrough(self):
        assert decode_text(None) is None


class TestBinaryAndEolInFSAdapter:
    def test_eol_only_change_is_not_modified(self, tmp_path):
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()
        (dir_a / "same.py").write_bytes(b"x = 1\ny = 2\n")
        (dir_b / "same.py").write_bytes(b"x = 1\r\ny = 2\r\n")

        adapter = FSAdapter(str(dir_a), str(dir_b))
        assert adapter.get_changed_files() == []

    def test_binary_change_is_reported(self, tmp_path):
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()
        (dir_a / "blob.bin").write_bytes(b"\x00\x01\x02")
        (dir_b / "blob.bin").write_bytes(b"\x00\x01\x03")

        adapter = FSAdapter(str(dir_a), str(dir_b))
        changed = adapter.get_changed_files()
        assert changed == [("blob.bin", FileStatus.MODIFIED, None)]

    def test_binary_content_reads_as_none(self, tmp_path):
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()
        (dir_a / "blob.bin").write_bytes(b"\x00\x01")
        (dir_b / "blob.bin").write_bytes(b"\x00\x01")

        adapter = FSAdapter(str(dir_a), str(dir_b))
        assert adapter.get_file_content("a", "blob.bin") is None
