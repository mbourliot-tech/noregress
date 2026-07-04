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
        trace = CoverageTrace.from_json_file(path)
        assert trace.executed_lines("src/app.py") == {1, 2, 5}
        assert trace.source_label == path

    def test_invalid_json_raises(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text("{not json", encoding="utf-8")
        with pytest.raises(ValueError, match="JSON invalide"):
            CoverageTrace.from_json_file(path)

    def test_missing_files_key_raises(self, tmp_path):
        path = tmp_path / "other.json"
        path.write_text(json.dumps({"totals": {}}), encoding="utf-8")
        with pytest.raises(ValueError, match="'files'"):
            CoverageTrace.from_json_file(path)

    def test_file_without_executed_lines_is_empty(self, tmp_path):
        path = _write_report(tmp_path, {"src/app.py": {"summary": {}}})
        trace = CoverageTrace.from_json_file(path)
        assert trace.executed_lines("src/app.py") == set()


class TestPathResolution:
    """Matching report paths (absolute, backslashes) against diff paths."""

    def test_exact_match_normalizes_separators_and_case(self, tmp_path):
        path = _write_report(tmp_path, {
            "Src\\App.py": {"executed_lines": [1]},
        })
        trace = CoverageTrace.from_json_file(path)
        assert trace.executed_lines("src/app.py") == {1}

    def test_absolute_report_path_matches_relative_diff_path(self, tmp_path):
        path = _write_report(tmp_path, {
            "C:\\work\\project\\src\\app.py": {"executed_lines": [7]},
        })
        trace = CoverageTrace.from_json_file(path)
        assert trace.executed_lines("src/app.py") == {7}

    def test_relative_report_path_matches_longer_diff_path(self, tmp_path):
        # Trace run from a subdirectory: report paths are shorter than diff paths
        path = _write_report(tmp_path, {
            "utils/text.py": {"executed_lines": [3]},
        })
        trace = CoverageTrace.from_json_file(path)
        assert trace.executed_lines("src/noregress/utils/text.py") == {3}

    def test_unknown_file_returns_none(self, tmp_path):
        path = _write_report(tmp_path, {"src/app.py": {"executed_lines": [1]}})
        trace = CoverageTrace.from_json_file(path)
        assert trace.executed_lines("src/other.py") is None

    def test_ambiguous_suffix_returns_none(self, tmp_path):
        path = _write_report(tmp_path, {
            "pkg_a/utils.py": {"executed_lines": [1]},
            "pkg_b/utils.py": {"executed_lines": [2]},
        })
        trace = CoverageTrace.from_json_file(path)
        assert trace.executed_lines("utils.py") is None


class TestSymbolExecuted:
    """Deciding whether a symbol's body ran during the trace."""

    def _trace(self, tmp_path, executed_lines):
        path = _write_report(tmp_path, {"app.py": {"executed_lines": executed_lines}})
        return CoverageTrace.from_json_file(path)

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
        return CoverageTrace.from_json_file(path)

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
