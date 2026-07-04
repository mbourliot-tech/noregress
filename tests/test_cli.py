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

    def test_format_json_on_stdout(self, tmp_path, capsys):
        dir_a, dir_b = self._make_versions(
            tmp_path,
            "def helper(x):\n    return x * 2\n",
            "def helper(x):\n    return x * 3\n",
        )
        code = main(["--folders", dir_a, dir_b, "--format", "json"])

        assert code == 0
        doc = json.loads(capsys.readouterr().out)
        assert doc["schema_version"] == 1
        assert doc["verdict"] in ("undetermined", "risk", "safe")
        assert any(
            item["symbol_name"] == "helper" for item in doc["impact"]["items"]
        )

    def test_json_format_inferred_from_extension(self, tmp_path):
        dir_a, dir_b = self._make_versions(
            tmp_path,
            "def helper(x):\n    return x * 2\n",
            "def helper(x):\n    return x * 3\n",
        )
        out_file = tmp_path / "rapport.json"
        code = main(["--folders", dir_a, dir_b, "-o", str(out_file)])

        assert code == 0
        doc = json.loads(out_file.read_text(encoding="utf-8"))
        assert doc["source_a"] == dir_a


class TestDependencyScenario:
    """--project-dir : le diff porte sur la dépendance, les usages sur le projet."""

    def setup_method(self):
        ParserRegistry.reset()

    def _make_trees(self, tmp_path) -> tuple[str, str, str]:
        # Deux versions de la dépendance : send_v1 supprimée en B
        dep_a = _write_tree(tmp_path / "dep_a", {
            "mailer.py": "def send_v1(to):\n    return to\n",
        })
        dep_b = _write_tree(tmp_path / "dep_b", {
            "mailer.py": "def send_v2(to, cc):\n    return [to, cc]\n\n\ndef autre(x):\n    return x\n",
        })
        # Le projet utilisateur appelle encore l'API supprimée
        project = _write_tree(tmp_path / "monprojet", {
            "app.py": "from mailer import send_v1\n\nsend_v1('bob')\n",
        })
        return dep_a, dep_b, project

    def test_usages_found_in_caller_project(self, tmp_path):
        dep_a, dep_b, project = self._make_trees(tmp_path)
        out = tmp_path / "rapport.md"

        code = main([
            "--folders", dep_a, dep_b,
            "--project-dir", project,
            "-o", str(out),
        ])

        # send_v1 supprimée + encore appelée dans le projet → REGRESSION → exit 1
        assert code == 1
        content = out.read_text(encoding="utf-8")
        assert "send_v1" in content
        assert "app.py" in content  # la référence vient bien du 3e arbre

    def test_without_project_dir_no_regression(self, tmp_path):
        dep_a, dep_b, _ = self._make_trees(tmp_path)

        # Sans le 3e arbre, aucune référence à send_v1 dans la version B de la
        # dépendance : suppression classée RISK, pas REGRESSION
        assert main(["--folders", dep_a, dep_b]) == 0

    def test_missing_project_dir_exit_2(self, tmp_path):
        dep_a, dep_b, _ = self._make_trees(tmp_path)
        assert main([
            "--folders", dep_a, dep_b,
            "--project-dir", str(tmp_path / "inexistant"),
        ]) == 2
