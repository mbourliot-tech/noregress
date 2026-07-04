"""Tests for the impact analyzer — static side-effect detection."""

from __future__ import annotations

from noregress.core.diff.models import (
    DiffHunk,
    DiffLine,
    DiffResult,
    FileDiff,
    FileStatus,
    LineType,
    SymbolChange,
)
from noregress.core.impact.analyzer import ImpactAnalyzer, Severity, Verdict
from noregress.core.parser.registry import ParserRegistry
from noregress.llm.base import LLMProvider, LLMResponse


class _FakeProvider(LLMProvider):
    """LLM provider double — returns a canned response or raises."""

    def __init__(self, response: LLMResponse | None = None, exc: Exception | None = None):
        self.calls = 0
        self._response = response or LLMResponse()
        self._exc = exc

    def analyze(self, prompt: str) -> LLMResponse:
        self.calls += 1
        if self._exc is not None:
            raise self._exc
        return self._response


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

    def test_renamed_symbol_summary_and_recommendations(self):
        """A renamed symbol should mention both names, not read as a removal."""
        fd = FileDiff(path="module.py", status=FileStatus.MODIFIED)
        fd.symbol_changes.append(SymbolChange(
            symbol_name="compute_sum",
            symbol_kind="function",
            change_type="renamed",
            old_symbol_name="compute_total",
            old_line=10,
            new_line=10,
            old_signature="def compute_total(items):",
            new_signature="def compute_sum(items):",
        ))
        result = DiffResult(source_a="a", source_b="b", file_diffs=[fd])
        report = ImpactAnalyzer(result).analyze_static()

        assert len(report.items) == 1
        item = report.items[0]
        assert item.severity == Severity.WARNING
        assert "compute_total" in item.summary
        assert "compute_sum" in item.summary
        assert any("compute_total" in r for r in item.recommendations)


class TestAnalyzeWithLLM:
    """Tests for the LLM enhancement loop (with a provider double)."""

    def setup_method(self):
        ParserRegistry.reset()

    def _make_diff(self) -> DiffResult:
        fd = FileDiff(path="module.py", status=FileStatus.MODIFIED)
        fd.symbol_changes.append(SymbolChange(
            symbol_name="important_func",
            symbol_kind="function",
            change_type="removed",
            old_signature="def important_func(x):",
        ))
        return DiffResult(source_a="a", source_b="b", file_diffs=[fd])

    def test_diff_snippet_scoped_per_symbol(self):
        """Each impact item must carry only the hunks touching its symbol."""
        fd = FileDiff(path="mod.py", status=FileStatus.MODIFIED)
        fd.hunks.append(DiffHunk(
            old_start=2, old_count=1, new_start=2, new_count=1,
            lines=[DiffLine(LineType.ADDED, None, 2, "return x * 3  # premiere")],
        ))
        fd.hunks.append(DiffHunk(
            old_start=12, old_count=1, new_start=12, new_count=1,
            lines=[DiffLine(LineType.ADDED, None, 12, "return y - 1  # seconde")],
        ))
        fd.symbol_changes.append(SymbolChange(
            symbol_name="premiere", symbol_kind="function", change_type="body_changed",
            old_line=1, old_end_line=3, new_line=1, new_end_line=3,
        ))
        fd.symbol_changes.append(SymbolChange(
            symbol_name="seconde", symbol_kind="function", change_type="body_changed",
            old_line=11, old_end_line=13, new_line=11, new_end_line=13,
        ))
        diff = DiffResult(source_a="A", source_b="B", file_diffs=[fd])

        report = ImpactAnalyzer(diff).analyze_static()

        by_name = {item.symbol_name: item for item in report.items}
        assert "# premiere" in by_name["premiere"].diff_snippet
        assert "# seconde" not in by_name["premiere"].diff_snippet
        assert "# seconde" in by_name["seconde"].diff_snippet
        assert "# premiere" not in by_name["seconde"].diff_snippet

    def test_diff_snippet_falls_back_to_full_file(self):
        """Ranges that match no hunk must not starve the LLM of the diff."""
        fd = FileDiff(path="mod.py", status=FileStatus.MODIFIED)
        fd.hunks.append(DiffHunk(
            old_start=50, old_count=1, new_start=50, new_count=1,
            lines=[DiffLine(LineType.ADDED, None, 50, "loin du symbole")],
        ))
        fd.symbol_changes.append(SymbolChange(
            symbol_name="ailleurs", symbol_kind="function", change_type="body_changed",
            old_line=1, old_end_line=3, new_line=1, new_end_line=3,
        ))
        diff = DiffResult(source_a="A", source_b="B", file_diffs=[fd])

        report = ImpactAnalyzer(diff).analyze_static()

        assert "loin du symbole" in report.items[0].diff_snippet

    def test_llm_insights_are_merged(self):
        """A valid LLM response should override the static verdict/severity."""
        provider = _FakeProvider(LLMResponse(
            reasoning="Fonction morte, aucun appelant.",
            severity=Severity.INFO,
            verdict=Verdict.SAFE,
            summary="Suppression sans impact.",
        ))
        report = ImpactAnalyzer(self._make_diff()).analyze_with_llm(provider)

        item = report.items[0]
        assert provider.calls == 1
        assert item.verdict == Verdict.SAFE
        assert item.severity == Severity.INFO
        assert item.llm_reasoning == "Fonction morte, aucun appelant."

    def test_manual_checks_are_merged(self):
        """The LLM's manual test checklist should land on the item."""
        provider = _FakeProvider(LLMResponse(
            verdict=Verdict.RISK,
            manual_checks=[
                "Supprimer un élément — vérifier l'absence d'erreur",
                "Appeler l'API sans paramètre — vérifier le message",
            ],
        ))
        report = ImpactAnalyzer(self._make_diff()).analyze_with_llm(provider)

        item = report.items[0]
        assert len(item.manual_checks) == 2
        assert "Supprimer un élément" in item.manual_checks[0]

    def test_suggested_tests_are_merged(self):
        """The LLM's suggested automated tests should land on the item."""
        provider = _FakeProvider(LLMResponse(
            verdict=Verdict.RISK,
            suggested_tests=["test_cas_limite\ndef test_cas_limite(): ..."],
        ))
        report = ImpactAnalyzer(self._make_diff()).analyze_with_llm(provider)

        assert report.items[0].suggested_tests == [
            "test_cas_limite\ndef test_cas_limite(): ..."
        ]

    def test_unparseable_response_keeps_static_verdict(self):
        """A non-JSON LLM response must not silently blank the item."""
        provider = _FakeProvider(LLMResponse(raw="désolé, je ne peux pas", parsed_ok=False))
        report = ImpactAnalyzer(self._make_diff()).analyze_with_llm(provider)

        item = report.items[0]
        assert item.verdict == Verdict.RISK  # Static verdict preserved
        assert "non exploitable" in item.llm_reasoning

    def test_provider_exception_is_reported_per_item(self):
        """An LLM error should keep the static verdict and note the failure."""
        provider = _FakeProvider(exc=RuntimeError("timeout"))
        report = ImpactAnalyzer(self._make_diff()).analyze_with_llm(provider)

        item = report.items[0]
        assert item.verdict == Verdict.RISK
        assert "Analyse LLM ignorée" in item.llm_reasoning

    def test_should_cancel_stops_before_llm_calls(self):
        """When cancellation is requested, no LLM call should be made."""
        provider = _FakeProvider(LLMResponse(verdict=Verdict.SAFE))
        report = ImpactAnalyzer(self._make_diff()).analyze_with_llm(
            provider, should_cancel=lambda: True
        )

        assert provider.calls == 0
        assert report.items[0].verdict == Verdict.RISK  # Static verdict preserved
