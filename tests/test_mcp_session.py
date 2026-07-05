"""Tests for the MCP server logic (ComparisonSession) — no MCP client needed.

La session est testée directement : server.py n'ajoute que le câblage
FastMCP (décorateurs + docstrings), sans logique propre.
"""

from __future__ import annotations

import sys

import pytest

from noregress.config.settings import Settings
from noregress.core.parser.registry import ParserRegistry
from noregress.mcp.session import ComparisonSession


def _write_tree(root, files: dict[str, str]) -> str:
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return str(root)


@pytest.fixture()
def folders(tmp_path):
    """Deux versions : helper() change de corps, gone() supprimée mais appelée."""
    ParserRegistry.reset()
    caller = "from lib import helper, gone\n\nprint(helper(2))\nprint(gone(1))\n"
    dir_a = _write_tree(tmp_path / "a", {
        "lib.py": "def helper(x):\n    return x * 2\n\n\ndef gone(x):\n    return x\n",
        "main.py": caller,
    })
    dir_b = _write_tree(tmp_path / "b", {
        "lib.py": "def helper(x):\n    return x * 3\n",
        "main.py": caller,
    })
    return dir_a, dir_b


@pytest.fixture()
def session(folders):
    sess = ComparisonSession(settings=Settings())
    yield sess
    sess.close()


class TestOpenComparison:
    def test_summary_shape(self, session, folders):
        dir_a, dir_b = folders

        summary = session.open_comparison(folder_a=dir_a, folder_b=dir_b)

        # gone() supprimée + encore appelée dans main.py → REGRESSION statique
        assert summary["verdict"] == "regression"
        assert summary["files_summary"] == {"modified": 1}
        assert summary["files"][0]["path"] == "lib.py"
        symbols = {s["symbol"]: s for s in summary["symbols"]}
        assert symbols["gone"]["change_type"] == "removed"
        assert symbols["gone"]["reference_count"] >= 1
        assert symbols["helper"]["change_type"] == "body_changed"
        assert summary["coverage"] is None

    def test_requires_exactly_one_source(self, session, folders):
        dir_a, dir_b = folders
        with pytest.raises(ValueError, match="Exactement une source"):
            session.open_comparison()
        with pytest.raises(ValueError, match="Exactement une source"):
            session.open_comparison(folder_a=dir_a, folder_b=dir_b, zip_a="x.zip", zip_b="y.zip")

    def test_incomplete_git_source_rejected(self, session):
        with pytest.raises(ValueError, match="git"):
            session.open_comparison(git_repo=".", ref_a="v1")  # ref_b manquant

    def test_missing_folder_rejected(self, session, tmp_path):
        with pytest.raises(FileNotFoundError):
            session.open_comparison(
                folder_a=str(tmp_path / "absent"), folder_b=str(tmp_path / "absent2")
            )


class TestDrillDown:
    def test_tools_require_open_comparison_first(self, session):
        with pytest.raises(RuntimeError, match="open_comparison"):
            session.get_symbol_impact("lib.py", "helper")
        with pytest.raises(RuntimeError, match="open_comparison"):
            session.search_references("helper")
        with pytest.raises(RuntimeError, match="open_comparison"):
            session.get_file("b", "lib.py")

    def test_get_symbol_impact_detail(self, session, folders):
        dir_a, dir_b = folders
        session.open_comparison(folder_a=dir_a, folder_b=dir_b)

        detail = session.get_symbol_impact("lib.py", "gone")

        assert len(detail["matches"]) == 1
        match = detail["matches"][0]
        assert match["change_type"] == "removed"
        assert match["verdict"] == "regression"
        assert any("main.py" in loc for loc in match["affected_locations"])
        assert "diff_snippet" in match and "caller_code" in match

    def test_unknown_symbol_lists_available(self, session, folders):
        dir_a, dir_b = folders
        session.open_comparison(folder_a=dir_a, folder_b=dir_b)

        with pytest.raises(ValueError, match="gone"):
            session.get_symbol_impact("lib.py", "inexistant")

    def test_search_references(self, session, folders):
        dir_a, dir_b = folders
        session.open_comparison(folder_a=dir_a, folder_b=dir_b)

        result = session.search_references("helper")

        assert result["truncated"] is False
        assert any(ref["file"] == "main.py" for ref in result["references"])

    def test_get_file_both_versions(self, session, folders):
        dir_a, dir_b = folders
        session.open_comparison(folder_a=dir_a, folder_b=dir_b)

        old = session.get_file("a", "lib.py")
        new = session.get_file("b", "lib.py")

        assert "def gone" in old["content"]
        assert "def gone" not in new["content"]
        assert old["truncated"] is False

    def test_get_file_bad_version_or_path(self, session, folders):
        dir_a, dir_b = folders
        session.open_comparison(folder_a=dir_a, folder_b=dir_b)

        with pytest.raises(ValueError, match="version"):
            session.get_file("c", "lib.py")
        with pytest.raises(ValueError, match="introuvable"):
            session.get_file("b", "absent.py")


class TestExecTools:
    def test_refused_without_allow_exec(self, session, folders):
        dir_a, dir_b = folders
        session.open_comparison(folder_a=dir_a, folder_b=dir_b)

        with pytest.raises(PermissionError, match="allow-exec"):
            session.run_golden("python -c pass")
        with pytest.raises(PermissionError, match="allow-exec"):
            session.run_ab_tests("pytest --junitxml={junitxml}")

    def test_golden_run_with_allow_exec(self, folders):
        dir_a, dir_b = folders
        sess = ComparisonSession(allow_exec=True, settings=Settings())
        try:
            sess.open_comparison(folder_a=dir_a, folder_b=dir_b)
            cmd = f'"{sys.executable}" -c "import lib; print(lib.helper(2))"'

            result = sess.run_golden(cmd, timeout=120)

            assert result["identical"] is False  # 4 en A, 6 en B
            assert "-4" in result["output_diff"] and "+6" in result["output_diff"]
            # gone() supprimée + appelée → le verdict reste REGRESSION
            assert result["verdict"] == "regression"
        finally:
            sess.close()


class TestServerWiring:
    def test_create_server_exposes_expected_tools(self):
        pytest.importorskip("mcp")
        import anyio

        from noregress.mcp.server import create_server

        tools = anyio.run(create_server(allow_exec=False).list_tools)
        names = {tool.name for tool in tools}
        assert names == {
            "open_comparison", "get_symbol_impact", "search_references", "get_file",
        }

        tools_exec = anyio.run(create_server(allow_exec=True).list_tools)
        names_exec = {tool.name for tool in tools_exec}
        assert names_exec == names | {"run_ab_tests", "run_golden"}
