"""Tests for the LLM prompt builder and response parser."""

from __future__ import annotations

from noregress.core.impact.analyzer import ImpactItem, Severity, Verdict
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

    def test_prompt_signals_truncated_references(self):
        """A truncated reference list must be flagged as a lower bound."""
        item = ImpactItem(
            severity=Severity.WARNING,
            file_path="api.py",
            symbol_name="fetch_data",
            symbol_kind="function",
            change_type="signature_changed",
            summary="Signature changed",
            affected_locations=[f"caller.py:{i}" for i in range(50)],
            references_truncated=True,
        )
        prompt = build_impact_prompt(item, "a", "b")

        assert "TRONQUÉE" in prompt
        assert "minimum" in prompt

    def test_prompt_without_truncation_has_no_warning(self):
        """A complete reference list must not carry the truncation warning."""
        item = ImpactItem(
            severity=Severity.WARNING,
            file_path="api.py",
            symbol_name="fetch_data",
            symbol_kind="function",
            change_type="signature_changed",
            summary="Signature changed",
            affected_locations=["caller.py:10"],
        )
        prompt = build_impact_prompt(item, "a", "b")

        assert "TRONQUÉE" not in prompt

    def test_prompt_notes_caller_snippet_cap(self):
        """More references than snippets → the prompt says snippets are partial."""
        item = ImpactItem(
            severity=Severity.WARNING,
            file_path="api.py",
            symbol_name="fetch_data",
            symbol_kind="function",
            change_type="signature_changed",
            summary="Signature changed",
            affected_locations=[f"caller.py:{i}" for i in range(12)],
            caller_code="// caller.py:1\nfetch_data()",
        )
        prompt = build_impact_prompt(item, "a", "b")

        assert "extraits des 5 premiers appelants sur 12" in prompt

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

    def _body_changed_item(self, executed: bool | None) -> ImpactItem:
        return ImpactItem(
            severity=Severity.INFO,
            file_path="util.py",
            symbol_name="helper",
            symbol_kind="function",
            change_type="body_changed",
            summary="Body changed",
            executed=executed,
        )

    def test_suggested_tests_requested_only_when_never_executed(self):
        """The suggested-tests section targets uncovered symbols only."""
        prompt_uncovered = build_impact_prompt(self._body_changed_item(False), "a", "b")
        assert "TESTS SUGGÉRÉS" in prompt_uncovered
        assert "suggested_tests" in prompt_uncovered

    def test_no_suggested_tests_when_executed_or_unknown(self):
        for executed in (True, None):
            prompt = build_impact_prompt(self._body_changed_item(executed), "a", "b")
            assert "TESTS SUGGÉRÉS" not in prompt
            assert "suggested_tests" not in prompt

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

    def test_signature_fences_are_well_formed(self):
        """Code fences must open and close on their own lines."""
        item = ImpactItem(
            severity=Severity.WARNING,
            file_path="api.py",
            symbol_name="fetch",
            symbol_kind="function",
            change_type="signature_changed",
            summary="Changed",
            old_signature="def fetch(url)",
            new_signature="def fetch(url, timeout)",
        )
        prompt = build_impact_prompt(item, "a", "b")

        assert "```\ndef fetch(url)\n```" in prompt
        assert "```\ndef fetch(url, timeout)\n```" in prompt
        # No fence glued to its content
        assert "```def fetch" not in prompt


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

    def test_parse_json_with_trailing_comma_in_object(self):
        """A trailing comma before } should be stripped and parsed."""
        raw = '{"severity": "warning", "summary": "Risk",}'
        parsed = parse_llm_response(raw)

        assert parsed["severity"] == "warning"
        assert parsed["summary"] == "Risk"

    def test_parse_json_with_trailing_comma_in_list(self):
        """A trailing comma before ] should be stripped and parsed."""
        raw = '{"recommendations": ["Fix callers", "Add tests",], "summary": "ok"}'
        parsed = parse_llm_response(raw)

        assert parsed["recommendations"] == ["Fix callers", "Add tests"]

    def test_trailing_comma_inside_string_value_is_preserved(self):
        """The trailing-comma fallback must not fire on valid JSON."""
        raw = '{"summary": "attention à ,} dans une chaîne"}'
        parsed = parse_llm_response(raw)

        assert parsed["summary"] == "attention à ,} dans une chaîne"

    def test_parse_trailing_comma_with_surrounding_text(self):
        """Trailing commas combined with prose should still parse."""
        raw = 'Voici :\n{"severity": "info", "summary": "ok",}\nVoilà.'
        parsed = parse_llm_response(raw)

        assert parsed["severity"] == "info"


class TestLiteLLMProviderAnalyze:
    """Tests for LiteLLMProvider.analyze with a mocked litellm backend."""

    def _make_provider(self):
        from noregress.config.settings import LLMConfig
        from noregress.llm.factory import LiteLLMProvider

        return LiteLLMProvider(LLMConfig(provider="ollama", auth_method="none"))

    @staticmethod
    def _completion_result(content: str):
        """Mimic the litellm completion response shape."""
        from types import SimpleNamespace

        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )

    def test_valid_json_response_is_mapped(self):
        from unittest.mock import patch

        raw = (
            '{"verdict": "regression", "severity": "critical", '
            '"summary": "Casse les appelants", "reasoning": "Le param a disparu", '
            '"recommendations": ["Mettre à jour les appels"]}'
        )
        provider = self._make_provider()
        with patch("litellm.completion", return_value=self._completion_result(raw)):
            response = provider.analyze("prompt")

        assert response.parsed_ok is True
        assert response.verdict == Verdict.REGRESSION
        assert response.severity == Severity.CRITICAL
        assert response.summary == "Casse les appelants"
        assert response.recommendations == ["Mettre à jour les appels"]

    def test_non_json_response_sets_parsed_ok_false(self):
        from unittest.mock import patch

        provider = self._make_provider()
        with patch(
            "litellm.completion",
            return_value=self._completion_result("Je ne peux pas répondre en JSON."),
        ):
            response = provider.analyze("prompt")

        assert response.parsed_ok is False
        assert response.verdict is None
        assert response.severity is None
        assert response.raw == "Je ne peux pas répondre en JSON."

    def test_analyze_sends_distinct_system_prompt(self):
        from unittest.mock import patch

        from noregress.llm.prompts import SYSTEM_PROMPT

        provider = self._make_provider()
        with patch(
            "litellm.completion",
            return_value=self._completion_result('{"summary": "ok"}'),
        ) as mock_completion:
            provider.analyze("le prompt utilisateur")

        messages = mock_completion.call_args.kwargs["messages"]
        assert messages[0] == {"role": "system", "content": SYSTEM_PROMPT}
        assert messages[1] == {"role": "user", "content": "le prompt utilisateur"}

    def test_invalid_enum_values_degrade_to_none(self):
        from unittest.mock import patch

        raw = '{"verdict": "maybe", "severity": "huge", "summary": "ok"}'
        provider = self._make_provider()
        with patch("litellm.completion", return_value=self._completion_result(raw)):
            response = provider.analyze("prompt")

        assert response.parsed_ok is True  # JSON valide, valeurs hors enum
        assert response.verdict is None
        assert response.severity is None
        assert response.summary == "ok"

    def test_transient_error_is_retried(self):
        from unittest.mock import patch

        raw = '{"verdict": "safe", "summary": "ok"}'
        provider = self._make_provider()
        with patch(
            "litellm.completion",
            side_effect=[TimeoutError("réseau"), self._completion_result(raw)],
        ) as mock_completion, patch("noregress.llm.factory.time.sleep") as mock_sleep:
            response = provider.analyze("prompt")

        assert mock_completion.call_count == 2
        assert mock_sleep.called
        assert response.verdict == Verdict.SAFE

    def test_non_transient_error_raises_immediately(self):
        from unittest.mock import patch

        import pytest

        provider = self._make_provider()
        with patch(
            "litellm.completion", side_effect=ValueError("clé API invalide")
        ) as mock_completion, patch("noregress.llm.factory.time.sleep") as mock_sleep:
            with pytest.raises(ValueError):
                provider.analyze("prompt")

        assert mock_completion.call_count == 1
        assert not mock_sleep.called

    def test_exhausted_retries_raise_last_error(self):
        from unittest.mock import patch

        import pytest

        provider = self._make_provider()
        with patch(
            "litellm.completion", side_effect=TimeoutError("toujours en panne")
        ) as mock_completion, patch("noregress.llm.factory.time.sleep"):
            with pytest.raises(TimeoutError):
                provider.analyze("prompt")

        assert mock_completion.call_count == 3
