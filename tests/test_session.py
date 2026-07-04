"""Tests for SourceSession — the session state extracted from MainWindow."""

from __future__ import annotations

import zipfile

from noregress.config.settings import Settings
from noregress.core.content_provider import (
    FSContentProvider,
    GitContentProvider,
    ZipContentProvider,
)
from noregress.core.diff.models import DiffResult
from noregress.ui.session import SourceSession


class _FakeAdapter:
    """Double d'adapter Git/ZIP : trace close(), porte les attributs requis."""

    def __init__(self, **attrs):
        self.closed = False
        for name, value in attrs.items():
            setattr(self, name, value)

    def close(self):
        self.closed = True


def _make_zip(path) -> str:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("a.py", "x = 1\n")
    return str(path)


class TestSourceSelection:
    def test_no_source_by_default(self):
        session = SourceSession(Settings())
        assert session.source_type is None
        assert session.validation_error() is not None

    def test_set_folder_source(self, tmp_path):
        (tmp_path / "a").mkdir()
        (tmp_path / "b").mkdir()
        session = SourceSession(Settings())
        session.set_folder_source(str(tmp_path / "a"), str(tmp_path / "b"))

        assert session.source_type == "folder"
        assert session.validation_error() is None
        assert "Folder A (old)" in session.describe_source()
        kwargs = session.diff_worker_kwargs()
        assert kwargs["source_type"] == "folder"
        assert kwargs["fs_adapter"] is session.fs_adapter

    def test_set_git_source(self):
        adapter = _FakeAdapter(repo_path="/repo")
        session = SourceSession(Settings())
        session.set_git_source(adapter, "v1", "v2")

        assert session.source_type == "git"
        assert session.validation_error() is None
        desc = session.describe_source()
        assert "/repo" in desc and "v1" in desc and "v2" in desc
        kwargs = session.diff_worker_kwargs()
        assert kwargs == {
            "source_type": "git", "ref_a": "v1", "ref_b": "v2",
            "git_adapter": adapter,
        }

    def test_switching_source_closes_previous_adapters(self, tmp_path):
        (tmp_path / "a").mkdir()
        (tmp_path / "b").mkdir()
        git = _FakeAdapter(repo_path="/repo")
        session = SourceSession(Settings())
        session.set_git_source(git, "v1", "v2")

        session.set_folder_source(str(tmp_path / "a"), str(tmp_path / "b"))

        assert git.closed is True
        assert session.git_adapter is None
        assert session.ref_a is None and session.ref_b is None

    def test_set_zip_source(self, tmp_path):
        zip_a = _make_zip(tmp_path / "old.zip")
        zip_b = _make_zip(tmp_path / "new.zip")
        session = SourceSession(Settings())
        session.set_zip_source(zip_a, zip_b)

        assert session.source_type == "zip"
        assert session.validation_error() is None
        desc = session.describe_source()
        assert "old.zip" in desc and "new.zip" in desc
        session.close()


class TestResults:
    def test_new_diff_invalidates_impact_report(self):
        session = SourceSession(Settings())
        session.impact_report = object()
        session.set_diff_result(DiffResult(source_a="a", source_b="b"))

        assert session.diff_result is not None
        assert session.impact_report is None


class TestContentProvider:
    def test_none_without_source(self):
        assert SourceSession(Settings()).create_content_provider() is None

    def test_project_dir_takes_priority(self, tmp_path):
        (tmp_path / "a").mkdir()
        (tmp_path / "b").mkdir()
        (tmp_path / "caller").mkdir()
        session = SourceSession(Settings())
        session.set_folder_source(str(tmp_path / "a"), str(tmp_path / "b"))
        session.project_dir = str(tmp_path / "caller")

        provider = session.create_content_provider()

        assert isinstance(provider, FSContentProvider)
        assert str(provider.root) == str(tmp_path / "caller")

    def test_folder_source_uses_dir_b(self, tmp_path):
        (tmp_path / "a").mkdir()
        (tmp_path / "b").mkdir()
        session = SourceSession(Settings())
        session.set_folder_source(str(tmp_path / "a"), str(tmp_path / "b"))

        provider = session.create_content_provider()

        assert isinstance(provider, FSContentProvider)
        assert str(provider.root) == str(tmp_path / "b")

    def test_git_source_uses_ref_b(self):
        adapter = _FakeAdapter(repo_path="/repo")
        session = SourceSession(Settings())
        session.set_git_source(adapter, "v1", "v2")

        provider = session.create_content_provider()

        assert isinstance(provider, GitContentProvider)
        assert provider.ref == "v2"

    def test_zip_source_uses_zip_b(self, tmp_path):
        zip_a = _make_zip(tmp_path / "old.zip")
        zip_b = _make_zip(tmp_path / "new.zip")
        session = SourceSession(Settings())
        session.set_zip_source(zip_a, zip_b)

        provider = session.create_content_provider()

        assert isinstance(provider, ZipContentProvider)
        assert str(provider.zip_path).endswith("new.zip")
        session.close()


class TestClose:
    def test_close_closes_all_adapters(self):
        git = _FakeAdapter(repo_path="/repo")
        session = SourceSession(Settings())
        session.set_git_source(git, "v1", "v2")

        session.close()

        assert git.closed is True
        assert session.git_adapter is None
