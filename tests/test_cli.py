"""Tests for the headless CLI — end-to-end on folder sources."""

from __future__ import annotations

import json

from noregress.cli import main
from noregress.core.parser.registry import ParserRegistry


def _write_tree(root, files: dict[str, str]) -> str:
    """Create a directory tree from {relative_path: content}."""
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return str(root)


class TestCli:
    def setup_method(self):
        ParserRegistry.reset()

    def _make_versions(self, tmp_path, old_lib: str, new_lib: str) -> tuple[str, str]:
        """Two folder versions sharing a caller of lib.helper()."""
        caller = "from lib import helper\n\nprint(helper(2))\n"
        dir_a = _write_tree(tmp_path / "a", {"lib.py": old_lib, "main.py": caller})
        dir_b = _write_tree(tmp_path / "b", {"lib.py": new_lib, "main.py": caller})
        return dir_a, dir_b

    def test_body_change_report_on_stdout_exit_0(self, tmp_path, capsys):
        dir_a, dir_b = self._make_versions(
            tmp_path,
            "def helper(x):\n    return x * 2\n",
            "def helper(x):\n    return x * 3\n",
        )
        code = main(["--folders", dir_a, dir_b])

        assert code == 0
        out = capsys.readouterr().out
        assert "# noregress Report" in out
        assert "helper" in out

    def test_removed_symbol_with_caller_exit_1(self, tmp_path):
        dir_a, dir_b = self._make_versions(
            tmp_path,
            "def helper(x):\n    return x * 2\n",
            "def other(x):\n    return None\n\n\ndef unrelated(y):\n    return y\n",
        )
        code = main(["--folders", dir_a, dir_b, "--fail-on", "regression"])

        # helper removed but still called from main.py → static REGRESSION
        assert code == 1

    def test_fail_on_none_always_0(self, tmp_path):
        dir_a, dir_b = self._make_versions(
            tmp_path,
            "def helper(x):\n    return x * 2\n",
            "def other(x):\n    return None\n\n\ndef unrelated(y):\n    return y\n",
        )
        assert main(["--folders", dir_a, dir_b, "--fail-on", "none"]) == 0

    def test_fail_on_risk_triggers_on_signature_change(self, tmp_path):
        dir_a, dir_b = self._make_versions(
            tmp_path,
            "def helper(x):\n    return x * 2\n",
            "def helper(x, y=0):\n    return x * 2 + y\n",
        )
        assert main(["--folders", dir_a, dir_b, "--fail-on", "risk"]) == 1
        assert main(["--folders", dir_a, dir_b, "--fail-on", "regression"]) == 0

    def test_coverage_crossing_in_report(self, tmp_path, capsys):
        dir_a, dir_b = self._make_versions(
            tmp_path,
            "def helper(x):\n    return x * 2\n",
            "def helper(x):\n    return x * 3\n",
        )
        # Trace : seule la ligne def (1) exécutée → corps jamais exécuté
        cov = tmp_path / "coverage.json"
        cov.write_text(
            json.dumps({"files": {"lib.py": {"executed_lines": [1]}}}),
            encoding="utf-8",
        )
        code = main(["--folders", dir_a, dir_b, "--coverage", str(cov)])

        assert code == 0
        out = capsys.readouterr().out
        assert "jamais exécuté(s) pendant vos tests" in out

    def test_invalid_coverage_exit_2(self, tmp_path):
        dir_a, dir_b = self._make_versions(
            tmp_path,
            "def helper(x):\n    return x\n",
            "def helper(x):\n    return x + 1\n",
        )
        bad = tmp_path / "bad.txt"
        bad.write_text("pas un rapport", encoding="utf-8")
        assert main(["--folders", dir_a, dir_b, "--coverage", str(bad)]) == 2

    def test_output_file_and_html_format_inferred(self, tmp_path):
        dir_a, dir_b = self._make_versions(
            tmp_path,
            "def helper(x):\n    return x * 2\n",
            "def helper(x):\n    return x * 3\n",
        )
        out_file = tmp_path / "rapport.html"
        code = main(["--folders", dir_a, dir_b, "-o", str(out_file)])

        assert code == 0
        content = out_file.read_text(encoding="utf-8")
        assert content.startswith("<!DOCTYPE html>")

    def test_missing_source_exit_2(self, tmp_path):
        assert main(["--folders", str(tmp_path / "absent_a"), str(tmp_path / "absent_b")]) == 2
