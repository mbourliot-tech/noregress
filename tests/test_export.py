"""Tests for the HTML and Markdown report renderers."""

from __future__ import annotations

from noregress.core.diff.models import DiffResult, FileDiff, FileStatus, SymbolChange
from noregress.core.impact.analyzer import ImpactItem, ImpactReport, Severity, Verdict
from noregress.export.html_renderer import render_html, render_markdown


def _make_test_diff_result() -> DiffResult:
    """Create a small DiffResult for testing the renderers."""
    fd = FileDiff(path="src/main.py", status=FileStatus.MODIFIED)
    fd.symbol_changes.append(SymbolChange(
        symbol_name="greet",
        symbol_kind="function",
        change_type="signature_changed",
        old_line=5,
        new_line=5,
        old_signature="def greet(name):",
        new_signature="def greet(name, greeting='Hello'):",
    ))
    fd2 = FileDiff(path="src/util.py", status=FileStatus.ADDED)
    fd3 = FileDiff(path="src/old.py", status=FileStatus.DELETED)

    return DiffResult(
        source_a="main@abc123",
        source_b="feature@def456",
        file_diffs=[fd, fd2, fd3],
    )


def _make_test_impact_report() -> ImpactReport:
    """Create a small ImpactReport for testing the renderers."""
    return ImpactReport(items=[
        ImpactItem(
            severity=Severity.WARNING,
            file_path="src/main.py",
            symbol_name="greet",
            symbol_kind="function",
            change_type="signature_changed",
            summary="La signature de greet a changé — les appelants doivent être mis à jour.",
            recommendations=["Mettre à jour tous les appelants de greet() pour passer le nouveau paramètre."],
            verdict=Verdict.RISK,
        ),
    ])


def _make_covered_impact_report() -> ImpactReport:
    """ImpactReport crossed with an execution trace (one never-executed symbol)."""
    report = _make_test_impact_report()
    report.coverage_loaded = True
    report.items[0].executed = False
    return report


class TestManualChecksInReports:
    """The manual test checklist (plan de recette) must surface in both formats."""

    def _report_with_checks(self) -> ImpactReport:
        report = _make_test_impact_report()
        report.items[0].manual_checks = [
            "Appeler greet() sans second argument — vérifier 'Hello' par défaut",
        ]
        return report

    def test_html_has_recette_section(self):
        result = _make_test_diff_result()
        html = render_html(result, self._report_with_checks())

        assert "Plan de recette" in html
        assert "vérifier &#39;Hello&#39; par défaut" in html or "vérifier 'Hello' par défaut" in html

    def test_markdown_has_recette_checklist(self):
        result = _make_test_diff_result()
        md = render_markdown(result, self._report_with_checks())

        assert "## Plan de recette" in md
        assert "- [ ] Appeler greet() sans second argument" in md

    def test_no_checks_no_section(self):
        result = _make_test_diff_result()
        md = render_markdown(result, _make_test_impact_report())

        assert "Plan de recette" not in md


class TestSuggestedTestsInReports:
    """Suggested automated tests must render as code in both formats."""

    def _report(self) -> ImpactReport:
        report = _make_test_impact_report()
        report.items[0].executed = False
        report.items[0].suggested_tests = [
            "test_greeting_par_defaut\ndef test_greeting_par_defaut():\n    assert greet('X') == 'Hello X'",
        ]
        return report

    def test_markdown_renders_code_fence(self):
        md = render_markdown(_make_test_diff_result(), self._report())

        assert "Tests suggérés" in md
        assert "def test_greeting_par_defaut():" in md

    def test_html_renders_snippet(self):
        html = render_html(_make_test_diff_result(), self._report())

        assert "Tests suggérés" in html
        assert "test_greeting_par_defaut" in html


class TestCoverageInReports:
    """The execution-trace crossing must surface in both report formats."""

    def test_html_shows_coverage_summary_and_flag(self):
        result = _make_test_diff_result()
        html = render_html(result, _make_covered_impact_report())

        assert "jamais exécuté(s) pendant vos tests" in html
        assert "Jamais exécuté pendant vos tests" in html

    def test_markdown_shows_coverage_summary_and_flag(self):
        result = _make_test_diff_result()
        md = render_markdown(result, _make_covered_impact_report())

        assert "jamais exécuté(s) pendant vos tests" in md
        assert "Jamais exécuté pendant vos tests" in md

    def test_no_coverage_no_mention(self):
        result = _make_test_diff_result()
        md = render_markdown(result, _make_test_impact_report())

        assert "exécuté" not in md


class TestHTMLRenderer:
    """Tests for the HTML report renderer."""

    def test_html_contains_source_labels(self):
        """The HTML report should include the source labels."""
        result = _make_test_diff_result()
        html = render_html(result)

        assert "main@abc123" in html
        assert "feature@def456" in html

    def test_html_contains_file_paths(self):
        """The HTML report should list all changed files."""
        result = _make_test_diff_result()
        html = render_html(result)

        assert "src/main.py" in html
        assert "src/util.py" in html
        assert "src/old.py" in html

    def test_html_contains_status_badges(self):
        """The HTML report should include status badges for each file."""
        result = _make_test_diff_result()
        html = render_html(result)

        assert "MODIFIED" in html
        assert "ADDED" in html
        assert "DELETED" in html

    def test_html_with_impact_report(self):
        """The HTML report should include impact analysis when provided."""
        result = _make_test_diff_result()
        impact = _make_test_impact_report()
        html = render_html(result, impact)

        assert "Analyse d'impact" in html
        assert "greet" in html
        assert "RISQUE DE RÉGRESSION" in html  # Verdict label (global)

    def test_html_without_impact_report(self):
        """The HTML report should work without an impact report."""
        result = _make_test_diff_result()
        html = render_html(result, None)

        # Should still be valid HTML with the diff content
        assert "<html" in html
        assert "</html>" in html

    def test_html_contains_timestamp(self):
        """The HTML report should include a generation timestamp."""
        result = _make_test_diff_result()
        html = render_html(result)

        assert "Generated:" in html


class TestMarkdownRenderer:
    """Tests for the Markdown report renderer."""

    def test_md_contains_source_labels(self):
        """The Markdown report should include the source labels."""
        result = _make_test_diff_result()
        md = render_markdown(result)

        assert "main@abc123" in md
        assert "feature@def456" in md

    def test_md_contains_file_paths(self):
        """The Markdown report should list all changed files."""
        result = _make_test_diff_result()
        md = render_markdown(result)

        assert "src/main.py" in md
        assert "src/util.py" in md

    def test_md_contains_summary_table(self):
        """The Markdown report should include a summary table."""
        result = _make_test_diff_result()
        md = render_markdown(result)

        assert "| Status | Count |" in md
        assert "modified" in md

    def test_md_with_impact_report(self):
        """The Markdown report should include impact analysis when provided."""
        result = _make_test_diff_result()
        impact = _make_test_impact_report()
        md = render_markdown(result, impact)

        assert "Analyse d'impact" in md
        assert "greet" in md
        assert "WARNING" in md

    def test_md_contains_symbol_changes_table(self):
        """The Markdown report should include a symbol changes detail table."""
        result = _make_test_diff_result()
        md = render_markdown(result)

        assert "Symbol Changes Detail" in md
        assert "signature_changed" in md
        assert "def greet(name):" in md
