"""Integration tests — end-to-end diff + AST + impact pipeline.

These tests verify that the full pipeline works together:
Git/folder source → text diff → AST symbol extraction → impact analysis.
"""

from __future__ import annotations

import os

from git import Repo

from noregress.core.diff.ast_diff import enrich_with_ast_diff
from noregress.core.diff.models import FileStatus
from noregress.core.diff.text_diff import compute_file_diff
from noregress.core.fs import FSAdapter
from noregress.core.git import GitAdapter
from noregress.core.impact.analyzer import ImpactAnalyzer, Severity
from noregress.core.parser.registry import ParserRegistry
from noregress.export.html_renderer import render_html, render_markdown


def _create_test_repo(dir_path: str) -> tuple[Repo, str, str]:
    """Create a Git repo with code changes for integration testing."""
    repo = Repo.init(dir_path)
    repo.config_writer().set_value("user", "name", "Test").release()
    repo.config_writer().set_value("user", "email", "test@test.com").release()

    # First commit: a module with a function
    os.makedirs(os.path.join(dir_path, "src"), exist_ok=True)
    with open(os.path.join(dir_path, "src", "math_utils.py"), "w", encoding="utf-8") as f:
        f.write(
            "def add(a, b):\n"
            "    return a + b\n"
            "\n"
            "def multiply(a, b):\n"
            "    return a * b\n"
        )
    repo.index.add(["src/math_utils.py"])
    commit_a = repo.index.commit("Add math_utils module")

    # Second commit: remove multiply, change add signature, add subtract
    with open(os.path.join(dir_path, "src", "math_utils.py"), "w", encoding="utf-8") as f:
        f.write(
            "def add(a, b, c=0):\n"
            "    return a + b + c\n"
            "\n"
            "def subtract(a, b):\n"
            "    return a - b\n"
        )
    repo.index.add(["src/math_utils.py"])
    commit_b = repo.index.commit("Refactor math_utils: change add signature, add subtract")

    return repo, commit_a.hexsha, commit_b.hexsha


class TestFullPipelineGit:
    """End-to-end integration test: Git → diff → AST → impact → export."""

    def test_full_pipeline(self, tmp_path):
        """Verify the complete pipeline from Git repo to exported reports."""
        ParserRegistry.reset()

        # 1. Create test repo
        repo, ref_a, ref_b = _create_test_repo(str(tmp_path))
        adapter = GitAdapter(str(tmp_path))

        # 2. Get changed files
        changed = adapter.get_changed_files(ref_a, ref_b)
        assert len(changed) == 1
        path, status, old_path = changed[0]
        assert path == "src/math_utils.py"
        assert status == FileStatus.MODIFIED

        # 3. Get file content at both refs
        old_content = adapter.get_file_content(ref_a, path)
        new_content = adapter.get_file_content(ref_b, path)
        assert old_content is not None
        assert new_content is not None

        # 4. Text diff
        file_diff = compute_file_diff(path, status, old_content, new_content)
        assert len(file_diff.hunks) > 0

        # 5. AST diff — should detect symbol changes
        enrich_with_ast_diff(file_diff, old_content, new_content)
        symbol_names = {sc.symbol_name for sc in file_diff.symbol_changes}

        assert "multiply" in symbol_names  # removed
        assert "subtract" in symbol_names  # added
        assert "add" in symbol_names       # signature changed

        # Verify change types
        changes_by_name = {sc.symbol_name: sc.change_type for sc in file_diff.symbol_changes}
        assert changes_by_name["multiply"] == "removed"
        assert changes_by_name["subtract"] == "added"
        assert changes_by_name["add"] == "signature_changed"

        # 6. Impact analysis
        from noregress.core.diff.models import DiffResult

        result = DiffResult(
            source_a=f"main@{ref_a[:8]}",
            source_b=f"feature@{ref_b[:8]}",
            file_diffs=[file_diff],
        )
        analyzer = ImpactAnalyzer(result)
        report = analyzer.analyze_static()

        # Should have critical (removed) and warning (signature changed) items
        severities = {item.severity for item in report.items}
        assert Severity.CRITICAL in severities  # multiply removed
        assert Severity.WARNING in severities   # add signature changed

        # 7. Export HTML
        html = render_html(result, report)
        assert "<html" in html
        assert "multiply" in html
        assert "add" in html

        # 8. Export Markdown
        md = render_markdown(result, report)
        assert "# noregress Report" in md
        assert "multiply" in md
        assert "signature_changed" in md

        adapter.close()

    def test_folder_mode_pipeline(self, tmp_path):
        """Verify the pipeline works in folder comparison mode."""
        ParserRegistry.reset()

        dir_a = tmp_path / "version_a"
        dir_b = tmp_path / "version_b"
        (dir_a / "src").mkdir(parents=True)
        (dir_b / "src").mkdir(parents=True)

        # Version A: has greet() and utils()
        (dir_a / "src" / "app.py").write_text(
            "def greet(name):\n"
            "    return f'Hello, {name}'\n"
            "\n"
            "def utils():\n"
            "    return 42\n",
            encoding="utf-8",
        )

        # Version B: greet signature changed, utils removed, farewell added
        (dir_b / "src" / "app.py").write_text(
            "def greet(name, greeting='Hello'):\n"
            "    return f'{greeting}, {name}'\n"
            "\n"
            "def farewell(name):\n"
            "    return f'Bye, {name}'\n",
            encoding="utf-8",
        )

        # Run folder comparison
        fs_adapter = FSAdapter(str(dir_a), str(dir_b))
        changed = fs_adapter.get_changed_files()
        assert len(changed) == 1
        assert changed[0][0] == "src/app.py"
        assert changed[0][1] == FileStatus.MODIFIED

        # Text diff + AST diff
        old_content = fs_adapter.get_file_content("a", "src/app.py")
        new_content = fs_adapter.get_file_content("b", "src/app.py")
        file_diff = compute_file_diff("src/app.py", FileStatus.MODIFIED, old_content, new_content)
        enrich_with_ast_diff(file_diff, old_content, new_content)

        # Verify symbol changes
        changes_by_name = {sc.symbol_name: sc.change_type for sc in file_diff.symbol_changes}
        assert changes_by_name.get("utils") == "removed"
        assert changes_by_name.get("farewell") == "added"
        assert changes_by_name.get("greet") == "signature_changed"

        # Impact analysis
        from noregress.core.diff.models import DiffResult

        result = DiffResult(
            source_a=str(dir_a),
            source_b=str(dir_b),
            file_diffs=[file_diff],
        )
        analyzer = ImpactAnalyzer(result)
        report = analyzer.analyze_static()

        assert len(report.items) >= 2  # removed + signature changed
        severities = {item.severity for item in report.items}
        assert Severity.CRITICAL in severities  # utils removed
