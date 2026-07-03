"""Tests for the LLM prompt builder and response parser."""

from __future__ import annotations

from noregress.core.impact.analyzer import ImpactItem, Severity
from noregress.llm.prompts import build_impact_prompt, parse_llm_response


class TestPromptBuilder:
    """Tests for the LLM prompt construction."""

    def test_prompt_contains_change_context(self):
        """The prompt should include the symbol name and change type."""
        item = ImpactItem(
            severity=Severity.CRITICAL,
            file_path="module.py",
            symbol_name="important_func",
            symbol_kind="function",
            change_type="removed",
            summary="Function removed",
        )
        prompt = build_impact_prompt(item, "main@abc", "feature@def")

        assert "important_func" in prompt
        assert "removed" in prompt
        assert "module.py" in prompt
        assert "main@abc" in prompt
        assert "feature@def" in prompt

    def test_prompt_contains_affected_locations(self):
        """The prompt should list affected locations when available."""
        item = ImpactItem(
            severity=Severity.WARNING,
            file_path="api.py",
            symbol_name="fetch_data",
            symbol_kind="function",
            change_type="signature_changed",
            summary="Signature changed",
            affected_locations=["caller.py:10", "service.py:25"],
        )
        prompt = build_impact_prompt(item, "a", "b")

        assert "caller.py:10" in prompt
        assert "service.py:25" in prompt

    def test_prompt_requests_json_output(self):
        """The prompt should instruct the LLM to respond in JSON."""
        item = ImpactItem(
            severity=Severity.INFO,
            file_path="util.py",
            symbol_name="helper",
            symbol_kind="function",
            change_type="body_changed",
            summary="Body changed",
        )
        prompt = build_impact_prompt(item, "a", "b")

        assert "JSON" in prompt
        assert "severity" in prompt
        assert "recommendations" in prompt

    def test_prompt_contains_old_and_new_signatures(self):
        """The prompt should include the old and new signatures when available."""
        item = ImpactItem(
            severity=Severity.WARNING,
            file_path="api.py",
            symbol_name="fetch_data",
            symbol_kind="function",
            change_type="signature_changed",
            summary="Signature changed",
            old_signature="def fetch_data(url):",
            new_signature="def fetch_data(url, timeout=30):",
        )
        prompt = build_impact_prompt(item, "a", "b")

        assert "def fetch_data(url):" in prompt
        assert "def fetch_data(url, timeout=30):" in prompt
        assert "Old signature" in prompt
        assert "New signature" in prompt

    def test_prompt_contains_diff_snippet(self):
        """The prompt should include the unified diff snippet when available."""
        item = ImpactItem(
            severity=Severity.INFO,
            file_path="util.py",
            symbol_name="helper",
            symbol_kind="function",
            change_type="body_changed",
            summary="Body changed",
            diff_snippet="@@ -1,3 +1,3 @@\n-def helper():\n+def helper(x):\n     return x",
        )
        prompt = build_impact_prompt(item, "a", "b")

        assert "diff" in prompt.lower()
        assert "def helper(x):" in prompt
        assert "-def helper():" in prompt

    def test_prompt_contains_reviewer_instructions(self):
        """The prompt should contain specific reviewer analysis instructions in French."""
        item = ImpactItem(
            severity=Severity.CRITICAL,
            file_path="m.py",
            symbol_name="f",
            symbol_kind="function",
            change_type="removed",
            summary="Removed",
        )
        prompt = build_impact_prompt(item, "a", "b")

        # Instructions are now in French
        assert "Cassures" in prompt
        assert "Changements de comportement" in prompt
        assert "Impact sur les appelants" in prompt
        assert "critical" in prompt
        assert "warning" in prompt
        assert "français" in prompt  # Language directive

    def test_prompt_caps_affected_locations(self):
        """The prompt should cap at 20 affected locations to avoid token overflow."""
        locations = [f"file_{i}.py:{i}" for i in range(30)]
        item = ImpactItem(
            severity=Severity.WARNING,
            file_path="api.py",
            symbol_name="fetch",
            symbol_kind="function",
            change_type="signature_changed",
            summary="Changed",
            affected_locations=locations,
        )
        prompt = build_impact_prompt(item, "a", "b")

        assert "file_0.py:0" in prompt
        assert "file_19.py:19" in prompt
        assert "file_20.py:20" not in prompt
        assert "10 de plus" in prompt


class TestResponseParser:
    """Tests for the LLM response JSON parser."""

    def test_parse_clean_json(self):
        """A clean JSON response should parse correctly."""
        raw = '{"severity": "critical", "summary": "Breaking change", "recommendations": ["Fix callers"]}'
        parsed = parse_llm_response(raw)

        assert parsed["severity"] == "critical"
        assert parsed["summary"] == "Breaking change"
        assert parsed["recommendations"] == ["Fix callers"]

    def test_parse_json_with_markdown_fences(self):
        """JSON wrapped in markdown fences should parse correctly."""
        raw = '```json\n{"severity": "warning", "summary": "Risk"}\n```'
        parsed = parse_llm_response(raw)

        assert parsed["severity"] == "warning"

    def test_parse_json_with_surrounding_text(self):
        """JSON embedded in prose should be extracted."""
        raw = 'Here is my analysis:\n{"severity": "info", "summary": "Low risk"}\nHope this helps!'
        parsed = parse_llm_response(raw)

        assert parsed["severity"] == "info"
        assert parsed["summary"] == "Low risk"

    def test_parse_invalid_json_returns_raw(self):
        """Invalid JSON should return a dict with the raw text."""
        raw = "This is not JSON at all"
        parsed = parse_llm_response(raw)

        assert "raw" in parsed
        assert parsed["raw"] == raw
