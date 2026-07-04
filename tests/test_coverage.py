"""Tests for the coverage trace — crossing the diff with an execution trace."""

from __future__ import annotations

import json

import pytest

from noregress.core.coverage import CoverageTrace
from noregress.core.diff.models import DiffResult, FileDiff, FileStatus, SymbolChange
from noregress.core.impact.analyzer import ImpactAnalyzer
from noregress.core.parser.registry import ParserRegistry


def _write_report(tmp_path, files: dict) -> str:
    """Write a minimal coverage.py JSON report and return its path."""
    report = {"meta": {"version": "7.0"}, "files": files}
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    return str(path)


class TestCoverageTraceParsing:
    """Loading and validating coverage.py JSON reports."""

    def test_loads_executed_lines(self, tmp_path):
        path = _write_report(tmp_path, {
            "src/app.py": {"executed_lines": [1, 2, 5], "missing_lines": [3, 4]},
        })
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("src/app.py") == {1, 2, 5}
        assert trace.source_label == path

    def test_invalid_json_raises(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text("{not json", encoding="utf-8")
        with pytest.raises(ValueError, match="JSON invalide"):
            CoverageTrace.from_file(path)

    def test_missing_files_key_raises(self, tmp_path):
        path = tmp_path / "other.json"
        path.write_text(json.dumps({"totals": {}}), encoding="utf-8")
        with pytest.raises(ValueError, match="'files'"):
            CoverageTrace.from_file(path)

    def test_file_without_executed_lines_is_empty(self, tmp_path):
        path = _write_report(tmp_path, {"src/app.py": {"summary": {}}})
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("src/app.py") == set()


class TestLcovParsing:
    """Loading LCOV reports (gcov/llvm-cov, jest/nyc, cargo llvm-cov…)."""

    def _write(self, tmp_path, content: str) -> str:
        path = tmp_path / "lcov.info"
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_executed_lines_from_da_records(self, tmp_path):
        path = self._write(tmp_path, (
            "TN:\n"
            "SF:src/main.c\n"
            "DA:10,1\n"
            "DA:11,0\n"
            "DA:12,5\n"
            "end_of_record\n"
        ))
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("src/main.c") == {10, 12}

    def test_repeated_file_blocks_are_merged(self, tmp_path):
        # One SF block per test: coverage is the union
        path = self._write(tmp_path, (
            "SF:lib/util.js\n"
            "DA:3,1\n"
            "end_of_record\n"
            "SF:lib/util.js\n"
            "DA:7,1\n"
            "DA:3,0\n"
            "end_of_record\n"
        ))
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("lib/util.js") == {3, 7}

    def test_da_with_checksum_field(self, tmp_path):
        path = self._write(tmp_path, "SF:a.rs\nDA:5,2,abcdef\nend_of_record\n")
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("a.rs") == {5}

    def test_empty_lcov_raises(self, tmp_path):
        path = self._write(tmp_path, "TN:only_a_test_name\n")
        with pytest.raises(ValueError, match="LCOV"):
            CoverageTrace.from_file(path)


class TestCoberturaParsing:
    """Loading Cobertura XML reports (JaCoCo export, coverlet, phpunit…)."""

    def _write(self, tmp_path, content: str) -> str:
        path = tmp_path / "cobertura.xml"
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_executed_lines_from_class_nodes(self, tmp_path):
        path = self._write(tmp_path, """<?xml version="1.0"?>
<coverage line-rate="0.5">
  <packages><package name="app"><classes>
    <class name="Main" filename="src/Main.java">
      <lines>
        <line number="10" hits="3"/>
        <line number="11" hits="0"/>
      </lines>
    </class>
    <class name="Main$Inner" filename="src/Main.java">
      <lines><line number="20" hits="1"/></lines>
    </class>
  </classes></package></packages>
</coverage>""")
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("src/Main.java") == {10, 20}

    def test_wrong_xml_root_raises(self, tmp_path):
        path = self._write(tmp_path, "<report><file/></report>")
        with pytest.raises(ValueError, match="Cobertura"):
            CoverageTrace.from_file(path)

    def test_invalid_xml_raises(self, tmp_path):
        path = self._write(tmp_path, "<coverage><unclosed>")
        with pytest.raises(ValueError, match="XML invalide"):
            CoverageTrace.from_file(path)


class TestFormatDetection:
    """from_file dispatches on content, not extension."""

    def test_unknown_format_raises(self, tmp_path):
        path = tmp_path / "notes.txt"
        path.write_text("du texte quelconque\n", encoding="utf-8")
        with pytest.raises(ValueError, match="Format de rapport non reconnu"):
            CoverageTrace.from_file(path)

    def test_lcov_detected_despite_json_extension(self, tmp_path):
        path = tmp_path / "report.json"
        path.write_text("SF:a.py\nDA:1,1\nend_of_record\n", encoding="utf-8")
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("a.py") == {1}


class TestPathResolution:
    """Matching report paths (absolute, backslashes) against diff paths."""

    def test_exact_match_normalizes_separators_and_case(self, tmp_path):
        path = _write_report(tmp_path, {
            "Src\\App.py": {"executed_lines": [1]},
        })
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("src/app.py") == {1}

    def test_absolute_report_path_matches_relative_diff_path(self, tmp_path):
        path = _write_report(tmp_path, {
            "C:\\work\\project\\src\\app.py": {"executed_lines": [7]},
        })
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("src/app.py") == {7}

    def test_relative_report_path_matches_longer_diff_path(self, tmp_path):
        # Trace run from a subdirectory: report paths are shorter than diff paths
        path = _write_report(tmp_path, {
            "utils/text.py": {"executed_lines": [3]},
        })
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("src/noregress/utils/text.py") == {3}

    def test_unknown_file_returns_none(self, tmp_path):
        path = _write_report(tmp_path, {"src/app.py": {"executed_lines": [1]}})
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("src/other.py") is None

    def test_ambiguous_suffix_returns_none(self, tmp_path):
        path = _write_report(tmp_path, {
            "pkg_a/utils.py": {"executed_lines": [1]},
            "pkg_b/utils.py": {"executed_lines": [2]},
        })
        trace = CoverageTrace.from_file(path)
        assert trace.executed_lines("utils.py") is None


class TestSymbolExecuted:
    """Deciding whether a symbol's body ran during the trace."""

    def _trace(self, tmp_path, executed_lines):
        path = _write_report(tmp_path, {"app.py": {"executed_lines": executed_lines}})
        return CoverageTrace.from_file(path)

    def test_body_line_executed(self, tmp_path):
        trace = self._trace(tmp_path, [10, 11])
        assert trace.symbol_executed("app.py", 10, 15) is True

    def test_only_def_line_executed_is_not_executed(self, tmp_path):
        # coverage.py marks the `def` line at import time — a function that
        # is imported but never called must NOT count as executed.
        trace = self._trace(tmp_path, [10])
        assert trace.symbol_executed("app.py", 10, 15) is False

    def test_no_lines_executed(self, tmp_path):
        trace = self._trace(tmp_path, [1, 2])
        assert trace.symbol_executed("app.py", 10, 15) is False

    def test_one_line_symbol_falls_back_to_def_line(self, tmp_path):
        trace = self._trace(tmp_path, [10])
        assert trace.symbol_executed("app.py", 10, 10) is True

    def test_unknown_file_returns_none(self, tmp_path):
        trace = self._trace(tmp_path, [10])
        assert trace.symbol_executed("other.py", 10, 15) is None


class TestImpactCrossing:
    """ImpactAnalyzer annotates items with the execution trace."""

    def setup_method(self):
        ParserRegistry.reset()

    def _make_diff(self) -> DiffResult:
        fd = FileDiff(path="app.py", status=FileStatus.MODIFIED)
        fd.symbol_changes.append(SymbolChange(
            symbol_name="ran",
            symbol_kind="function",
            change_type="body_changed",
            old_line=1,
            new_line=1,
            new_end_line=5,
        ))
        fd.symbol_changes.append(SymbolChange(
            symbol_name="never_ran",
            symbol_kind="function",
            change_type="body_changed",
            old_line=10,
            new_line=10,
            new_end_line=15,
        ))
        fd.symbol_changes.append(SymbolChange(
            symbol_name="gone",
            symbol_kind="function",
            change_type="removed",
            old_line=20,
            old_signature="def gone():",
        ))
        return DiffResult(source_a="A", source_b="B", file_diffs=[fd])

    def _trace(self, tmp_path) -> CoverageTrace:
        path = _write_report(tmp_path, {
            "app.py": {"executed_lines": [1, 2, 3, 10]},
        })
        return CoverageTrace.from_file(path)

    def test_items_annotated_and_sorted(self, tmp_path):
        analyzer = ImpactAnalyzer(self._make_diff(), coverage_trace=self._trace(tmp_path))
        report = analyzer.analyze_static()

        assert report.coverage_loaded is True
        by_name = {item.symbol_name: item for item in report.items}
        assert by_name["ran"].executed is True
        # Line 10 executed = the `def` line only → never actually called
        assert by_name["never_ran"].executed is False
        # Removed symbol: no line in version B → no information
        assert by_name["gone"].executed is None
        # Never-executed symbols come first in the report
        assert report.items[0].symbol_name == "never_ran"

    def test_no_trace_leaves_items_unannotated(self):
        report = ImpactAnalyzer(self._make_diff()).analyze_static()
        assert report.coverage_loaded is False
        assert all(item.executed is None for item in report.items)
        assert report.coverage_summary is None

    def test_coverage_summary(self, tmp_path):
        analyzer = ImpactAnalyzer(self._make_diff(), coverage_trace=self._trace(tmp_path))
        report = analyzer.analyze_static()
        assert report.coverage_summary == (
            "3 symbole(s) modifié(s), dont 1 jamais exécuté(s) pendant vos tests "
            "(1 sans information de couverture)"
        )
