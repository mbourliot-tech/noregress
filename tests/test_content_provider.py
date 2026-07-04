"""Tests for the content provider reference search (comment/string filtering)."""

from __future__ import annotations

from noregress.core.content_provider import FSContentProvider
from noregress.core.parser.registry import ParserRegistry


class TestSearchReferences:
    """Tests for search_references with tree-sitter identifier filtering."""

    def setup_method(self):
        ParserRegistry.reset()

    def test_call_site_is_found(self, tmp_path):
        (tmp_path / "caller.py").write_text(
            "from lib import helper\n\nresult = helper(42)\n", encoding="utf-8"
        )
        provider = FSContentProvider(str(tmp_path))
        refs, truncated = provider.search_references("helper")

        assert len(refs) == 2  # import + call
        assert all(r["file"] == "caller.py" for r in refs)

    def test_comment_occurrence_is_ignored(self, tmp_path):
        (tmp_path / "notes.py").write_text(
            "# helper is deprecated, do not use\nx = 1\n", encoding="utf-8"
        )
        provider = FSContentProvider(str(tmp_path))
        refs, truncated = provider.search_references("helper")

        assert refs == []

    def test_string_occurrence_is_ignored(self, tmp_path):
        (tmp_path / "messages.py").write_text(
            'MSG = "call helper for details"\n', encoding="utf-8"
        )
        provider = FSContentProvider(str(tmp_path))
        refs, truncated = provider.search_references("helper")

        assert refs == []

    def test_mixed_line_code_wins(self, tmp_path):
        (tmp_path / "mixed.py").write_text(
            "value = helper()  # helper computes the value\n", encoding="utf-8"
        )
        provider = FSContentProvider(str(tmp_path))
        refs, truncated = provider.search_references("helper")

        assert len(refs) == 1

    def test_unparseable_extension_keeps_regex_behavior(self, tmp_path):
        (tmp_path / "doc.md").write_text(
            "Call helper before shutdown.\n", encoding="utf-8"
        )
        provider = FSContentProvider(str(tmp_path))
        refs, truncated = provider.search_references("helper")

        assert len(refs) == 1
        assert refs[0]["file"] == "doc.md"

    def test_cap_reached_reports_truncation(self, tmp_path):
        lines = "\n".join(f"x{i} = helper({i})" for i in range(8))
        (tmp_path / "many.py").write_text(lines + "\n", encoding="utf-8")
        provider = FSContentProvider(str(tmp_path))
        refs, truncated = provider.search_references("helper", max_results=5)

        assert len(refs) == 5
        assert truncated is True

    def test_exactly_max_results_is_not_truncated(self, tmp_path):
        lines = "\n".join(f"x{i} = helper({i})" for i in range(5))
        (tmp_path / "exact.py").write_text(lines + "\n", encoding="utf-8")
        provider = FSContentProvider(str(tmp_path))
        refs, truncated = provider.search_references("helper", max_results=5)

        assert len(refs) == 5
        assert truncated is False

    def test_non_ascii_line_columns(self, tmp_path):
        (tmp_path / "unicode.py").write_text(
            'label = "éàü"  # café\nrésultat = helper(1)\n', encoding="utf-8"
        )
        provider = FSContentProvider(str(tmp_path))
        refs, truncated = provider.search_references("helper")

        assert len(refs) == 1
        assert refs[0]["line"] == 2
