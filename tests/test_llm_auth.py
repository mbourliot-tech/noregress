"""Tests for the LLM auth system — secrets manager and key resolution."""

from __future__ import annotations

import os
from unittest.mock import patch

from noregress.config.settings import LLMConfig
from noregress.llm import secrets
from noregress.llm.factory import resolve_api_key, supports_temperature


class TestResolveApiKey:
    """Tests for the API key resolution logic."""

    def test_none_auth_returns_empty(self):
        """auth_method='none' should always return an empty string."""
        config = LLMConfig(provider="ollama", auth_method="none")
        assert resolve_api_key(config) == ""

    def test_env_var_auth_reads_environment(self):
        """auth_method='env_var' should read from the named env var."""
        config = LLMConfig(
            provider="openai",
            auth_method="env_var",
            env_var_name="MY_TEST_API_KEY",
        )
        with patch.dict(os.environ, {"MY_TEST_API_KEY": "test-key-123"}):
            assert resolve_api_key(config) == "test-key-123"

    def test_env_var_uses_default_for_provider(self):
        """If env_var_name is empty, should use the provider's default env var."""
        config = LLMConfig(
            provider="openai",
            auth_method="env_var",
            env_var_name="",  # Empty → should default to OPENAI_API_KEY
        )
        with patch.dict(os.environ, {"OPENAI_API_KEY": "default-key"}):
            assert resolve_api_key(config) == "default-key"

    def test_env_var_missing_returns_empty(self):
        """If the env var is not set, should return an empty string."""
        config = LLMConfig(
            provider="openai",
            auth_method="env_var",
            env_var_name="NONEXISTENT_VAR_12345",
        )
        # Ensure the var is not set
        with patch.dict(os.environ, {}, clear=True):
            assert resolve_api_key(config) == ""

    def test_api_key_auth_uses_transient_value(self):
        """auth_method='api_key' should use the transient api_key if no keyring entry."""
        config = LLMConfig(
            provider="openai",
            auth_method="api_key",
            api_key="transient-key-abc",
        )
        # Mock keyring to return None (no stored key) — patch at the import site
        with patch("noregress.llm.factory.get_api_key", return_value=None):
            assert resolve_api_key(config) == "transient-key-abc"

    def test_api_key_auth_prefers_keyring(self):
        """auth_method='api_key' should prefer keyring over transient value."""
        config = LLMConfig(
            provider="openai",
            auth_method="api_key",
            api_key="transient-key",
        )
        # Mock keyring to return a stored key — patch at the import site
        with patch("noregress.llm.factory.get_api_key", return_value="stored-key"):
            assert resolve_api_key(config) == "stored-key"

    def test_unknown_auth_method_returns_empty(self):
        """An unknown auth_method should return an empty string."""
        config = LLMConfig(provider="openai", auth_method="invalid_method")
        assert resolve_api_key(config) == ""


class TestSecretsManager:
    """Tests for the secrets manager (keyring + file fallback)."""

    def test_store_and_retrieve_via_fallback_file(self, tmp_path):
        """Storing and retrieving a key should work via the file fallback."""
        secrets_file = tmp_path / "secrets.json"

        with patch.object(secrets, "_SECRETS_DIR", tmp_path), \
             patch.object(secrets, "_SECRETS_FILE", secrets_file), \
             patch.object(secrets, "_keyring_available", False):

            secrets.store_api_key("openai", "my-secret-key")
            assert secrets_file.exists()

            retrieved = secrets.get_api_key("openai")
            assert retrieved == "my-secret-key"

    def test_delete_removes_key(self, tmp_path):
        """Deleting a key should remove it from the fallback file."""
        secrets_file = tmp_path / "secrets.json"

        with patch.object(secrets, "_SECRETS_DIR", tmp_path), \
             patch.object(secrets, "_SECRETS_FILE", secrets_file), \
             patch.object(secrets, "_keyring_available", False):

            secrets.store_api_key("openai", "key-to-delete")
            assert secrets.get_api_key("openai") == "key-to-delete"

            secrets.delete_api_key("openai")
            assert secrets.get_api_key("openai") is None

    def test_store_empty_key_deletes(self, tmp_path):
        """Storing an empty key should delete any existing entry."""
        secrets_file = tmp_path / "secrets.json"

        with patch.object(secrets, "_SECRETS_DIR", tmp_path), \
             patch.object(secrets, "_SECRETS_FILE", secrets_file), \
             patch.object(secrets, "_keyring_available", False):

            secrets.store_api_key("openai", "real-key")
            secrets.store_api_key("openai", "")  # Empty → delete
            assert secrets.get_api_key("openai") is None

    def test_has_api_key(self, tmp_path):
        """has_api_key should return True/False correctly."""
        secrets_file = tmp_path / "secrets.json"

        with patch.object(secrets, "_SECRETS_DIR", tmp_path), \
             patch.object(secrets, "_SECRETS_FILE", secrets_file), \
             patch.object(secrets, "_keyring_available", False):

            assert secrets.has_api_key("openai") is False
            secrets.store_api_key("openai", "some-key")
            assert secrets.has_api_key("openai") is True

    def test_keyring_mocked_store_and_retrieve(self):
        """When keyring is available, should use it for storage."""
        stored: dict[str, str] = {}

        def mock_set(service, key, value):
            stored[f"{service}:{key}"] = value

        def mock_get(service, key):
            return stored.get(f"{service}:{key}")

        def mock_delete(service, key):
            stored.pop(f"{service}:{key}", None)

        with patch.object(secrets, "_keyring_available", True), \
             patch.object(secrets, "_keyring") as mock_kr:

            mock_kr.set_password = mock_set
            mock_kr.get_password = mock_get
            mock_kr.delete_password = mock_delete

            secrets.store_api_key("anthropic", "ant-key-123")
            assert secrets.get_api_key("anthropic") == "ant-key-123"
            assert secrets.has_api_key("anthropic") is True

            secrets.delete_api_key("anthropic")
            assert secrets.get_api_key("anthropic") is None

    def test_keyring_get_password_raising_falls_back_to_file(self, tmp_path):
        """Keyring présent mais get_password lève (backend cassé, session
        verrouillée) → la lecture doit se replier sur le fichier."""
        secrets_file = tmp_path / "secrets.json"

        with patch.object(secrets, "_SECRETS_DIR", tmp_path), \
             patch.object(secrets, "_SECRETS_FILE", secrets_file), \
             patch.object(secrets, "_keyring_available", False):
            # Pré-remplir le fichier de repli
            secrets.store_api_key("openai", "file-key")

        with patch.object(secrets, "_SECRETS_DIR", tmp_path), \
             patch.object(secrets, "_SECRETS_FILE", secrets_file), \
             patch.object(secrets, "_keyring_available", True), \
             patch.object(secrets, "_keyring") as mock_kr:
            mock_kr.get_password.side_effect = RuntimeError("backend cassé")

            assert secrets.get_api_key("openai") == "file-key"
            assert secrets.has_api_key("openai") is True

    def test_keyring_store_raising_falls_back_to_file(self, tmp_path):
        """Keyring présent mais set_password lève → stockage dans le fichier,
        la clé reste récupérable."""
        secrets_file = tmp_path / "secrets.json"

        with patch.object(secrets, "_SECRETS_DIR", tmp_path), \
             patch.object(secrets, "_SECRETS_FILE", secrets_file), \
             patch.object(secrets, "_keyring_available", True), \
             patch.object(secrets, "_keyring") as mock_kr:
            mock_kr.set_password.side_effect = RuntimeError("backend cassé")
            mock_kr.get_password.side_effect = RuntimeError("backend cassé")

            secrets.store_api_key("openai", "rescued-key")
            assert secrets_file.exists()
            assert secrets.get_api_key("openai") == "rescued-key"


class TestSupportsTemperature:
    """Tests for the supports_temperature function."""

    def test_standard_models_support_temperature(self):
        """Regular chat models should support temperature."""
        assert supports_temperature("openai", "gpt-4o") is True
        assert supports_temperature("openai", "gpt-4.1") is True
        assert supports_temperature("anthropic", "claude-sonnet-4-6") is True
        assert supports_temperature("anthropic", "claude-3-5-sonnet-20241022") is True
        assert supports_temperature("ollama", "qwen2.5-coder:7b") is True
        assert supports_temperature("mistral", "mistral-large-latest") is True

    def test_thinking_models_do_not_support_temperature(self):
        """Reasoning/thinking models should not support temperature."""
        assert supports_temperature("anthropic", "claude-opus-4-8") is False
        assert supports_temperature("anthropic", "claude-fable-5") is False

    def test_o_series_models_do_not_support_temperature(self):
        """OpenAI o-series reasoning models should not support temperature."""
        assert supports_temperature("openai", "o3") is False
        assert supports_temperature("openai", "o3-mini") is False
        assert supports_temperature("openai", "o3-pro") is False

    def test_deepseek_reasoner_does_not_support_temperature(self):
        """DeepSeek Reasoner (thinking mode) should not support temperature."""
        assert supports_temperature("deepseek", "deepseek-reasoner") is False
        # But deepseek-chat and deepseek-coder do support it
        assert supports_temperature("deepseek", "deepseek-chat") is True
        assert supports_temperature("deepseek", "deepseek-coder") is True

    def test_prefixed_model_names(self):
        """Model names with provider prefixes should be handled correctly."""
        assert supports_temperature("ollama", "ollama/qwen2.5-coder:7b") is True
        assert supports_temperature("openai", "openai/o3") is False


class TestFileFallbackEncryption:
    """The fallback file must not hold the key in clear text on Windows."""

    def test_stored_file_does_not_contain_plaintext_key(self, tmp_path):
        import json
        import sys

        secrets_file = tmp_path / "secrets.json"
        with patch.object(secrets, "_SECRETS_DIR", tmp_path), \
             patch.object(secrets, "_SECRETS_FILE", secrets_file), \
             patch.object(secrets, "_keyring_available", False):
            secrets.store_api_key("openai", "sk-super-secret-123")

            raw = secrets_file.read_text(encoding="utf-8")
            if sys.platform == "win32":
                assert "sk-super-secret-123" not in raw
                assert "dpapi" in json.loads(raw)["api_key.openai"]
            # Roundtrip must work on every platform
            assert secrets.get_api_key("openai") == "sk-super-secret-123"

    def test_legacy_plaintext_value_still_readable(self, tmp_path):
        import json

        secrets_file = tmp_path / "secrets.json"
        secrets_file.write_text(
            json.dumps({"api_key.openai": "legacy-plain-key"}), encoding="utf-8"
        )
        with patch.object(secrets, "_SECRETS_DIR", tmp_path), \
             patch.object(secrets, "_SECRETS_FILE", secrets_file), \
             patch.object(secrets, "_keyring_available", False):
            assert secrets.get_api_key("openai") == "legacy-plain-key"

    def test_corrupt_dpapi_value_returns_none(self, tmp_path):
        import json

        secrets_file = tmp_path / "secrets.json"
        secrets_file.write_text(
            json.dumps({"api_key.openai": {"dpapi": "cGFzLXVuLXZyYWktYmxvYg=="}}),
            encoding="utf-8",
        )
        with patch.object(secrets, "_SECRETS_DIR", tmp_path), \
             patch.object(secrets, "_SECRETS_FILE", secrets_file), \
             patch.object(secrets, "_keyring_available", False):
            assert secrets.get_api_key("openai") is None
