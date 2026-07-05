"""Tests for the HTML, Markdown and JSON report renderers."""

from __future__ import annotations

import json

from noregress.core.abtest import ABTestResult
from noregress.core.diff.models import DiffResult, FileDiff, FileStatus, SymbolChange
from noregress.core.goldenrun import GoldenRunResult
from noregress.core.impact.analyzer import ImpactItem, ImpactReport, Severity, Verdict
from noregress.export.html_renderer import render_html, render_markdown
from noregress.export.json_renderer import render_json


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


class TestEscaping:
    """Les valeurs utilisateur ne doivent ni casser ni être doublement échappées."""

    def test_html_source_labels_not_double_escaped(self):
        result = DiffResult(source_a="v1 & v2", source_b="a <b>", file_diffs=[])

        html = render_html(result)

        assert "v1 &amp; v2" in html
        assert "&amp;amp;" not in html
        assert "a &lt;b&gt;" in html

    def test_md_pipes_escaped_in_symbol_table(self):
        fd = FileDiff(path="src/main.py", status=FileStatus.MODIFIED)
        fd.symbol_changes.append(SymbolChange(
            symbol_name="find",
            symbol_kind="function",
            change_type="signature_changed",
            old_signature="def find(x: int | None):",
            new_signature="def find(x: int | str,\n         y=0):",
        ))
        result = DiffResult(source_a="a", source_b="b", file_diffs=[fd])

        md = render_markdown(result)

        # Le pipe est échappé pour ne pas casser la table…
        assert "int \\| None" in md
        # …et un retour à la ligne dans une signature ne coupe pas la ligne de table
        row = next(line for line in md.splitlines() if "int \\| str" in line)
        assert row.endswith("|") and "y=0" in row

    def test_html_script_injection_in_summary_and_reasoning(self):
        report = _make_test_impact_report()
        report.items[0].summary = '<script>alert("xss")</script>'
        report.items[0].llm_reasoning = "a & b <img src=x onerror=alert(1)>"

        html = render_html(_make_test_diff_result(), report)

        assert "<script>alert" not in html
        assert "&lt;script&gt;alert" in html
        assert "<img src=x" not in html
        assert "a &amp; b" in html

    def test_html_script_injection_in_symbol_name(self):
        report = _make_test_impact_report()
        report.items[0].symbol_name = "<script>window.x=1</script>"

        html = render_html(_make_test_diff_result(), report)

        assert "<script>window.x=1</script>" not in html
        assert "&lt;script&gt;window.x=1&lt;/script&gt;" in html

    def test_html_diff_pane_content_is_escaped(self):
        from noregress.core.diff.models import DiffHunk, DiffLine, LineType

        fd = FileDiff(path="src/main.py", status=FileStatus.MODIFIED)
        fd.hunks.append(DiffHunk(
            old_start=1, old_count=1, new_start=1, new_count=1,
            lines=[
                DiffLine(LineType.REMOVED, 1, None, 'print("<b>old</b> & stuff")'),
                DiffLine(LineType.ADDED, None, 1, '<script>alert("pane")</script>'),
            ],
        ))
        result = DiffResult(source_a="a", source_b="b", file_diffs=[fd])

        html = render_html(result)

        # Le balisage du panneau (spans, divs) passe, le contenu non
        assert '<span class="line-num">' in html
        assert "<script>alert" not in html
        assert "&lt;script&gt;alert(&#34;pane&#34;)&lt;/script&gt;" in html
        assert "&lt;b&gt;old&lt;/b&gt; &amp; stuff" in html

    def test_md_injection_in_symbol_cells(self):
        fd = FileDiff(path="src/evil.py", status=FileStatus.MODIFIED)
        fd.symbol_changes.append(SymbolChange(
            symbol_name="a|b",
            symbol_kind="function",
            change_type="signature_changed",
            old_signature="def f(x: dict[str, int] | None):",
            new_signature="def f(*, x=None):",
        ))
        result = DiffResult(source_a="a & b", source_b="<x>", file_diffs=[fd])

        md = render_markdown(result)

        assert "a\\|b" in md
        assert "dict[str, int] \\| None" in md


class TestJsonRenderer:
    """Tests for the machine-readable JSON report renderer."""

    def test_valid_json_with_schema_and_sources(self):
        doc = json.loads(render_json(_make_test_diff_result()))

        assert doc["schema_version"] == 1
        assert doc["source_a"] == "main@abc123"
        assert doc["source_b"] == "feature@def456"

    def test_files_with_statuses_and_symbol_changes(self):
        doc = json.loads(render_json(_make_test_diff_result()))

        assert doc["files_summary"] == {"modified": 1, "added": 1, "deleted": 1}
        by_path = {f["path"]: f for f in doc["files"]}
        assert by_path["src/util.py"]["status"] == "added"
        sc = by_path["src/main.py"]["symbol_changes"][0]
        assert sc["symbol_name"] == "greet"
        assert sc["change_type"] == "signature_changed"
        assert sc["new_signature"] == "def greet(name, greeting='Hello'):"

    def test_without_impact_report_verdict_null(self):
        doc = json.loads(render_json(_make_test_diff_result(), None))

        assert doc["verdict"] is None
        assert doc["impact"] is None
        assert doc["ab_tests"] is None
        assert doc["golden_run"] is None

    def test_global_verdict_value_and_label(self):
        doc = json.loads(render_json(_make_test_diff_result(), _make_test_impact_report()))

        assert doc["verdict"] == "risk"
        assert doc["verdict_label"] == "RISQUE DE RÉGRESSION"

    def test_impact_items_serialized(self):
        report = _make_test_impact_report()
        report.items[0].affected_locations = ["src/app.py:12"]
        report.items[0].call_chains = ["greet ← main (src/app.py:12)"]
        report.items[0].references_truncated = True
        report.items[0].manual_checks = ["Vérifier le greeting par défaut"]

        doc = json.loads(render_json(_make_test_diff_result(), report))

        item = doc["impact"]["items"][0]
        assert item["symbol_name"] == "greet"
        assert item["severity"] == "warning"
        assert item["verdict"] == "risk"
        assert item["affected_locations"] == ["src/app.py:12"]
        assert item["call_chains"] == ["greet ← main (src/app.py:12)"]
        assert item["references_truncated"] is True
        assert item["manual_checks"] == ["Vérifier le greeting par défaut"]
        # Les gros champs de contexte LLM ne sont pas sérialisés
        assert "old_code" not in item
        assert "caller_code" not in item

    def test_coverage_crossing_serialized(self):
        doc = json.loads(render_json(_make_test_diff_result(), _make_covered_impact_report()))

        cov = doc["impact"]["coverage"]
        assert cov["loaded"] is True
        assert "jamais exécuté(s)" in cov["summary"]
        assert doc["impact"]["items"][0]["executed"] is False

    def test_ab_tests_serialized(self):
        report = _make_test_impact_report()
        report.ab_result = ABTestResult(
            command="pytest --junitxml={junitxml}",
            outcomes_a={"t::a": "passed", "t::b": "passed"},
            outcomes_b={"t::a": "failed", "t::b": "passed"},
        )

        doc = json.loads(render_json(_make_test_diff_result(), report))

        ab = doc["ab_tests"]
        assert ab["proven_regressions"] == ["t::a"]
        assert ab["counts_a"] == {"passed": 2}
        assert ab["counts_b"] == {"failed": 1, "passed": 1}
        assert doc["verdict"] == "regression"

    def test_golden_run_serialized(self):
        report = _make_test_impact_report()
        report.golden_result = GoldenRunResult(
            command="python run.py",
            exit_code_a=0,
            exit_code_b=1,
            output_a="ok\n",
            output_b="ko\n",
        )

        doc = json.loads(render_json(_make_test_diff_result(), report))

        golden = doc["golden_run"]
        assert golden["identical"] is False
        assert golden["exit_code_a"] == 0
        assert golden["exit_code_b"] == 1
        assert "-ok" in golden["output_diff"] and "+ko" in golden["output_diff"]
        # Les sorties brutes complètes ne sont pas sérialisées (le diff suffit)
        assert "output_a" not in golden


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
