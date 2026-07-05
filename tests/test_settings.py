"""Unit tests for settings persistence."""

from unittest.mock import patch

from noregress.config.settings import LLMConfig, Settings


class TestSettings:
    """Tests for the Settings dataclass and JSON persistence."""

    def test_defaults(self):
        """Default settings should have sensible values."""
        s = Settings()
        assert s.llm.provider == "ollama"
        assert s.llm.model == "qwen2.5-coder:7b"
        assert "python" in s.enabled_languages
        assert "*.pyc" in s.ignore_patterns
        assert s.theme == "dark"

    def test_llm_config_defaults(self):
        """LLMConfig defaults should be set."""
        c = LLMConfig()
        assert c.temperature == 0.3
        assert c.max_tokens == 4096
        assert c.timeout == 120
        assert c.auth_method == "none"
        assert c.env_var_name == ""

    def test_auth_fields_roundtrip(self, tmp_path):
        """Auth method and env var name should survive a save→load cycle."""
        settings_file = tmp_path / "settings.json"

        s = Settings()
        s.llm.provider = "openai"
        s.llm.auth_method = "env_var"
        s.llm.env_var_name = "OPENAI_API_KEY"
        s.llm.api_key = "should-not-persist"

        with patch("noregress.config.settings.SETTINGS_DIR", tmp_path), \
             patch("noregress.config.settings.SETTINGS_FILE", settings_file):
            s.save()

            # Read the raw JSON to verify api_key is stripped
            import json
            raw = json.loads(settings_file.read_text(encoding="utf-8"))
            assert raw["llm"]["api_key"] == ""  # Stripped on save

            loaded = Settings.load()
            assert loaded.llm.auth_method == "env_var"
            assert loaded.llm.env_var_name == "OPENAI_API_KEY"
            assert loaded.llm.api_key == ""  # Not persisted

    def test_save_and_load_roundtrip(self, tmp_path):
        """Settings should survive a save→load cycle."""
        settings_file = tmp_path / "settings.json"

        s = Settings()
        s.llm.provider = "openai"
        s.llm.model = "gpt-4o"
        s.theme = "light"
        s.last_repo_path = "/some/repo"

        # Patch the SETTINGS_FILE path to use our temp dir
        with patch("noregress.config.settings.SETTINGS_DIR", tmp_path), \
             patch("noregress.config.settings.SETTINGS_FILE", settings_file):
            s.save()
            assert settings_file.exists()

            loaded = Settings.load()
            assert loaded.llm.provider == "openai"
            assert loaded.llm.model == "gpt-4o"
            assert loaded.theme == "light"
            assert loaded.last_repo_path == "/some/repo"

    def test_load_returns_defaults_on_missing_file(self, tmp_path):
        """Loading when no settings file exists should return defaults."""
        settings_file = tmp_path / "nonexistent.json"
        with patch("noregress.config.settings.SETTINGS_FILE", settings_file):
            s = Settings.load()
            assert s.llm.provider == "ollama"  # Default

    def test_unknown_llm_key_does_not_reset_settings(self, tmp_path):
        """A stale/unknown key in the llm section must not wipe the whole config."""
        import json

        settings_file = tmp_path / "settings.json"
        data = {
            "llm": {"provider": "openai", "model": "gpt-4o", "removed_field": True},
            "theme": "light",
        }
        settings_file.write_text(json.dumps(data), encoding="utf-8")

        with patch("noregress.config.settings.SETTINGS_FILE", settings_file):
            loaded = Settings.load()
            assert loaded.llm.provider == "openai"
            assert loaded.llm.model == "gpt-4o"
            assert loaded.theme == "light"


class TestValidation:
    """Bornes et whitelist — un settings.json édité à la main ne doit pas
    injecter de valeurs absurdes."""

    def test_temperature_out_of_bounds_is_clamped(self):
        from noregress.config.settings import LLMConfig

        assert LLMConfig(temperature=99.0).temperature == 2.0
        assert LLMConfig(temperature=-1.0).temperature == 0.0

    def test_temperature_non_numeric_falls_back_to_default(self):
        from noregress.config.settings import LLMConfig

        assert LLMConfig(temperature="abc").temperature == 0.3

    def test_timeout_bounds_and_fallback(self):
        from noregress.config.settings import LLMConfig

        assert LLMConfig(timeout=0).timeout == 1
        assert LLMConfig(timeout=999999).timeout == 3600
        assert LLMConfig(timeout="abc").timeout == 120

    def test_unknown_auth_method_falls_back_to_none(self):
        from noregress.config.settings import LLMConfig

        assert LLMConfig(auth_method="password").auth_method == "none"
        assert LLMConfig(auth_method="env_var").auth_method == "env_var"

    def test_invalid_values_in_file_are_sanitized_on_load(self, tmp_path):
        import json

        settings_file = tmp_path / "settings.json"
        data = {
            "llm": {"temperature": 42, "timeout": -5, "auth_method": "hack"},
        }
        settings_file.write_text(json.dumps(data), encoding="utf-8")

        with patch("noregress.config.settings.SETTINGS_FILE", settings_file):
            loaded = Settings.load()

        assert loaded.llm.temperature == 2.0
        assert loaded.llm.timeout == 1
        assert loaded.llm.auth_method == "none"

    def test_schema_version_is_persisted(self, tmp_path):
        import json

        from noregress.config.settings import SCHEMA_VERSION

        settings_file = tmp_path / "settings.json"
        with patch("noregress.config.settings.SETTINGS_DIR", tmp_path), \
             patch("noregress.config.settings.SETTINGS_FILE", settings_file):
            Settings().save()
            raw = json.loads(settings_file.read_text(encoding="utf-8"))

        assert raw["schema_version"] == SCHEMA_VERSION
