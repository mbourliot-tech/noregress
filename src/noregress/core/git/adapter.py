"""Git adapter — extract file contents and change lists from a Git repository.

Wraps GitPython to provide a clean interface for comparing two refs
(commits, branches, tags) within the same repository.
"""

from __future__ import annotations

import logging

from git import Repo
from git.exc import GitCommandError, InvalidGitRepositoryError, NoSuchPathError

from noregress.core.diff.models import FileStatus
from noregress.utils.text import decode_text

logger = logging.getLogger(__name__)


class GitAdapter:
    """Adapter for reading files and diffs from a Git repository.

    Provides methods to list refs, get file content at a specific ref,
    and enumerate changed files between two refs.
    """

    def __init__(self, repo_path: str) -> None:
        """Open a Git repository at ``repo_path``.

        Raises InvalidGitRepositoryError if the path is not a Git repo.
        """
        self.repo_path = repo_path
        self.repo = Repo(repo_path)

    @classmethod
    def is_git_repo(cls, path: str) -> bool:
        """Check whether ``path`` contains a valid Git repository."""
        try:
            Repo(path)
            return True
        except (InvalidGitRepositoryError, NoSuchPathError, Exception):
            return False

    # --- Ref listing ---------------------------------------------------------

    def list_refs(self) -> dict[str, list[str]]:
        """List all refs grouped by type for the ref browser UI.

        Returns a dict with keys "branches", "tags", "commits".
        """
        branches = [b.name for b in self.repo.branches]

        # Include remote branches
        remote_branches = []
        if self.repo.remotes:
            for remote in self.repo.remotes:
                for rb in remote.refs:
                    remote_branches.append(rb.name)

        tags = [t.name for t in self.repo.tags]

        # Recent commits (last 50) — short hash + summary for display
        commits = []
        for commit in self.repo.iter_commits(max_count=50):
            commits.append(f"{commit.hexsha[:8]}  {commit.summary}")

        return {
            "branches": branches + remote_branches,
            "tags": tags,
            "commits": commits,
        }

    # --- File content at a ref ------------------------------------------------

    def get_file_content(self, ref: str, file_path: str) -> str | None:
        """Read a file's content at a specific Git ref.

        Returns None if the file does not exist at that ref.
        """
        try:
            commit = self.repo.commit(ref)
            blob = commit.tree / file_path
            data = blob.data_stream.read()
            return decode_text(data)
        except (KeyError, AttributeError, GitCommandError):
            return None

    # --- Changed files between two refs --------------------------------------

    def get_changed_files(
        self, ref_a: str, ref_b: str
    ) -> list[tuple[str, FileStatus, str | None]]:
        """List files changed between ``ref_a`` (old) and ``ref_b`` (new).

        Returns a list of (path, status, old_path_if_renamed) tuples.
        """
        diff_output = self.repo.git.diff(
            "--name-status", "--find-renames", ref_a, ref_b
        )

        results: list[tuple[str, FileStatus, str | None]] = []
        if not diff_output.strip():
            return results

        for line in diff_output.splitlines():
            parts = line.split("\t")
            code = parts[0]

            if code.startswith("R"):
                # Rename: R<similarity>\told_path\tnew_path
                old_path = parts[1]
                new_path = parts[2]
                results.append((new_path, FileStatus.RENAMED, old_path))
            elif code.startswith("C"):
                # Copy: treated as added
                new_path = parts[2]
                results.append((new_path, FileStatus.ADDED, None))
            elif code == "A":
                results.append((parts[1], FileStatus.ADDED, None))
            elif code == "D":
                results.append((parts[1], FileStatus.DELETED, None))
            elif code.startswith("M"):
                results.append((parts[1], FileStatus.MODIFIED, None))
            else:
                # T (type change), U (unmerged), etc.
                results.append((parts[-1], FileStatus.MODIFIED, None))

        return results

    # --- Helpers --------------------------------------------------------------

    def resolve_ref_label(self, ref: str) -> str:
        """Return a human-readable label for a ref (short hash + summary)."""
        try:
            commit = self.repo.commit(ref)
            return f"{ref}@{commit.hexsha[:8]}"
        except (GitCommandError, Exception):
            return ref

    def close(self) -> None:
        """Close the repository handle."""
        self.repo.close()
