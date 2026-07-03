"""Tests for the impact analyzer — static side-effect detection."""

from __future__ import annotations

from noregress.core.diff.models import DiffResult, FileDiff, FileStatus, SymbolChange
from noregress.core.impact.analyzer import ImpactAnalyzer, Severity
from noregress.core.parser.registry import ParserRegistry


class TestImpactAnalyzer:
    """Tests for the static impact analysis pipeline."""

    def setup_method(self):
        """Reset parser registry before each test."""
        ParserRegistry.reset()

    def _make_diff_with_removed_symbol(self) -> DiffResult:
        """Create a DiffResult with a removed function (high-impact scenario)."""
        fd = FileDiff(path="module.py", status=FileStatus.MODIFIED)
        fd.symbol_changes.append(SymbolChange(
            symbol_name="important_func",
            symbol_kind="function",
            change_type="removed",
            old_line=10,
            old_signature="def important_func(x, y):",
        ))
        return DiffResult(source_a="main@abc", source_b="feature@def", file_diffs=[fd])

    def _make_diff_with_signature_change(self) -> DiffResult:
        """Create a DiffResult with a signature-changed function."""
        fd = FileDiff(path="api.py", status=FileStatus.MODIFIED)
        fd.symbol_changes.append(SymbolChange(
            symbol_name="fetch_data",
            symbol_kind="function",
            change_type="signature_changed",
            old_line=5,
            new_line=5,
            old_signature="def fetch_data(url):",
            new_signature="def fetch_data(url, timeout=30):",
        ))
        return DiffResult(source_a="main@abc", source_b="feature@def", file_diffs=[fd])

    def _make_diff_with_body_change(self) -> DiffResult:
        """Create a DiffResult with a body-changed function (low impact)."""
        fd = FileDiff(path="util.py", status=FileStatus.MODIFIED)
        fd.symbol_changes.append(SymbolChange(
            symbol_name="helper",
            symbol_kind="function",
            change_type="body_changed",
            old_line=3,
            new_line=3,
        ))
        return DiffResult(source_a="main@abc", source_b="feature@def", file_diffs=[fd])

    def test_removed_symbol_is_critical(self):
        """A removed symbol should produce a CRITICAL impact item."""
        result = self._make_diff_with_removed_symbol()
        analyzer = ImpactAnalyzer(result)
        report = analyzer.analyze_static()

        assert len(report.items) == 1
        assert report.items[0].severity == Severity.CRITICAL
        assert report.items[0].symbol_name == "important_func"
        assert report.items[0].change_type == "removed"

    def test_signature_change_is_warning(self):
        """A signature change should produce a WARNING impact item."""
        result = self._make_diff_with_signature_change()
        analyzer = ImpactAnalyzer(result)
        report = analyzer.analyze_static()

        assert len(report.items) == 1
        assert report.items[0].severity == Severity.WARNING
        assert report.items[0].symbol_name == "fetch_data"

    def test_body_change_is_info(self):
        """A body-only change should produce an INFO impact item."""
        result = self._make_diff_with_body_change()
        analyzer = ImpactAnalyzer(result)
        report = analyzer.analyze_static()

        assert len(report.items) == 1
        assert report.items[0].severity == Severity.INFO

    def test_no_changes_produces_empty_report(self):
        """A diff with no symbol changes should produce an empty report."""
        fd = FileDiff(path="clean.py", status=FileStatus.MODIFIED)
        result = DiffResult(source_a="a", source_b="b", file_diffs=[fd])
        analyzer = ImpactAnalyzer(result)
        report = analyzer.analyze_static()

        assert len(report.items) == 0

    def test_report_counts_property(self):
        """The counts property should aggregate severity counts."""
        result = DiffResult(
            source_a="a",
            source_b="b",
            file_diffs=[
                FileDiff(
                    path="m1.py",
                    status=FileStatus.MODIFIED,
                    symbol_changes=[
                        SymbolChange("f1", "function", "removed"),
                        SymbolChange("f2", "function", "signature_changed"),
                        SymbolChange("f3", "function", "body_changed"),
                    ],
                ),
            ],
        )
        analyzer = ImpactAnalyzer(result)
        report = analyzer.analyze_static()

        counts = report.counts
        assert counts.get("critical") == 1
        assert counts.get("warning") == 1
        assert counts.get("info") == 1

    def test_recommendations_for_removed(self):
        """A removed symbol should have actionable recommendations."""
        result = self._make_diff_with_removed_symbol()
        analyzer = ImpactAnalyzer(result)
        report = analyzer.analyze_static()

        recs = report.items[0].recommendations
        assert len(recs) > 0
        assert any("important_func" in r for r in recs)

    def test_recommendations_for_signature_change(self):
        """A signature change should show old and new signatures in recommendations."""
        result = self._make_diff_with_signature_change()
        analyzer = ImpactAnalyzer(result)
        report = analyzer.analyze_static()

        recs = report.items[0].recommendations
        assert any("fetch_data" in r for r in recs)
        # Should mention the old and new signatures
        all_recs = " ".join(recs)
        assert "def fetch_data(url):" in all_recs
        assert "def fetch_data(url, timeout=30):" in all_recs
