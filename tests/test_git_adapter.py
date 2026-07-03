"""Tests for the Git adapter — ref listing and changed file detection.

These tests create a temporary Git repository with real commits to verify
the adapter works end-to-end.
"""

from __future__ import annotations

import os

from git import Repo

from noregress.core.diff.models import FileStatus
from noregress.core.git import GitAdapter


def _create_test_repo(dir_path: str) -> Repo:
    """Create a temporary Git repo with two commits for testing."""
    repo = Repo.init(dir_path)
    repo.config_writer().set_value("user", "name", "Test").release()
    repo.config_writer().set_value("user", "email", "test@test.com").release()

    # First commit: create a file
    file1 = os.path.join(dir_path, "hello.py")
    with open(file1, "w", encoding="utf-8") as f:
        f.write("def hello():\n    return 'hello'\n")
    repo.index.add(["hello.py"])
    commit_a = repo.index.commit("Initial commit: add hello.py")

    # Second commit: modify the file + add a new one
    with open(file1, "w", encoding="utf-8") as f:
        f.write("def hello():\n    return 'world'\n")
    file2 = os.path.join(dir_path, "world.py")
    with open(file2, "w", encoding="utf-8") as f:
        f.write("def world():\n    return 'world'\n")
    repo.index.add(["hello.py", "world.py"])
    commit_b = repo.index.commit("Second commit: modify hello.py, add world.py")

    return repo, commit_a.hexsha, commit_b.hexsha


class TestGitAdapter:
    """Tests for the GitAdapter class."""

    def test_is_git_repo_valid(self, tmp_path):
        """is_git_repo should return True for a valid repository."""
        _create_test_repo(str(tmp_path))
        assert GitAdapter.is_git_repo(str(tmp_path)) is True

    def test_is_git_repo_invalid(self, tmp_path):
        """is_git_repo should return False for a non-Git directory."""
        assert GitAdapter.is_git_repo(str(tmp_path)) is False

    def test_list_refs(self, tmp_path):
        """list_refs should return branches and commits."""
        _create_test_repo(str(tmp_path))
        adapter = GitAdapter(str(tmp_path))

        refs = adapter.list_refs()
        assert "main" in refs["branches"] or "master" in refs["branches"]
        assert len(refs["commits"]) >= 2

        adapter.close()

    def test_get_changed_files(self, tmp_path):
        """get_changed_files should detect modified and added files."""
        _create_test_repo(str(tmp_path))
        adapter = GitAdapter(str(tmp_path))

        # Get the two commit hashes
        commits = list(adapter.repo.iter_commits())
        commit_b = commits[0].hexsha  # Latest
        commit_a = commits[1].hexsha  # Previous

        changed = adapter.get_changed_files(commit_a, commit_b)

        paths = {item[0] for item in changed}
        statuses = {item[0]: item[1] for item in changed}

        assert "hello.py" in paths
        assert statuses["hello.py"] == FileStatus.MODIFIED
        assert "world.py" in paths
        assert statuses["world.py"] == FileStatus.ADDED

        adapter.close()

    def test_get_file_content_at_ref(self, tmp_path):
        """get_file_content should return the file content at a specific ref."""
        _create_test_repo(str(tmp_path))
        adapter = GitAdapter(str(tmp_path))

        commits = list(adapter.repo.iter_commits())
        commit_a = commits[1].hexsha  # First commit
        commit_b = commits[0].hexsha  # Second commit

        content_a = adapter.get_file_content(commit_a, "hello.py")
        assert content_a is not None
        assert "hello" in content_a

        content_b = adapter.get_file_content(commit_b, "hello.py")
        assert content_b is not None
        assert "world" in content_b

        adapter.close()

    def test_get_file_content_missing_file(self, tmp_path):
        """get_file_content should return None for a non-existent file."""
        _create_test_repo(str(tmp_path))
        adapter = GitAdapter(str(tmp_path))

        commits = list(adapter.repo.iter_commits())
        result = adapter.get_file_content(commits[1].hexsha, "nonexistent.py")
        assert result is None

        adapter.close()
