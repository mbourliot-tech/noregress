"""Application settings — dataclass with JSON persistence.

Stored under the user's home directory (~/.noregress/settings.json) so they
survive across sessions. Includes LLM provider configuration, ignore patterns,
enabled languages, and UI preferences.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

# --- Paths -------------------------------------------------------------------

SETTINGS_DIR = Path.home() / ".noregress"
SETTINGS_FILE = SETTINGS_DIR / "settings.json"


# --- Dataclasses -------------------------------------------------------------

@dataclass
class LLMConfig:
    """Configuration for the LLM backend (Ollama local or external API).

    Authentication is controlled by ``auth_method``:
    - "none"   → no auth (for local Ollama).
    - "api_key"→ key stored securely via keyring (see ``llm.secrets``).
    - "env_var"→ read from an environment variable (e.g. OPENAI_API_KEY).

    The ``api_key`` field is only used as a transient value when the user
    types it in the settings dialog. It is moved to keyring on save and
    should not persist in the JSON file.
    """

    provider: str = "ollama"  # "ollama" | "openai" | "anthropic" | ...
    model: str = "qwen2.5-coder:7b"
    api_base: str = "http://localhost:11434"
    auth_method: str = "none"  # "none" | "api_key" | "env_var"
    api_key: str = ""  # Transient — moved to keyring on save
    env_var_name: str = ""  # e.g. "OPENAI_API_KEY"
    temperature: float = 0.3
    max_tokens: int = 4096
    timeout: int = 120  # seconds


@dataclass
class Settings:
    """Top-level application settings."""

    llm: LLMConfig = field(default_factory=LLMConfig)
    enabled_languages: list[str] = field(
        default_factory=lambda: [
            "python", "javascript", "typescript", "java",
            "csharp", "go", "c", "cpp", "rust", "ruby",
        ]
    )
    ignore_patterns: list[str] = field(
        default_factory=lambda: [
            "*.pyc", "__pycache__/", ".git/", "node_modules/",
            "*.min.js", "*.min.css", "dist/", "build/", ".venv/",
        ]
    )
    theme: str = "dark"  # "dark" | "light"
    last_repo_path: str = ""
    last_folder_a: str = ""
    last_folder_b: str = ""
    window_geometry: str = ""  # Base64-encoded QMainWindow geometry
    dock_layout: str = ""      # Base64-encoded dock widget state

    # --- Persistence ---------------------------------------------------------

    @classmethod
    def load(cls) -> Settings:
        """Load settings from disk, or return defaults on first run."""
        if SETTINGS_FILE.exists():
            try:
                data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                return cls._from_dict(data)
            except (json.JSONDecodeError, KeyError, TypeError):
                pass  # Corrupted file — fall back to defaults
        return cls()

    def save(self) -> None:
        """Persist settings to disk.

        The ``api_key`` field is NOT written to the JSON file — it should
        be stored via the keyring secrets manager. We strip it before
        serializing to avoid leaking secrets.
        """
        SETTINGS_DIR.mkdir(parents=True, exist_ok=True)

        data = asdict(self)
        # Strip the transient api_key from the persisted JSON
        if "llm" in data and "api_key" in data["llm"]:
            data["llm"]["api_key"] = ""

        SETTINGS_FILE.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    @classmethod
    def _from_dict(cls, data: dict[str, Any]) -> Settings:
        """Reconstruct a Settings instance from a plain dict."""
        llm_data = data.get("llm", {})
        # Ignore unknown keys (e.g. from a newer/older version of the app)
        # so a single stale field doesn't reset the whole configuration.
        known = {f.name for f in fields(LLMConfig)}
        llm = LLMConfig(**{k: v for k, v in llm_data.items() if k in known})
        return cls(
            llm=llm,
            enabled_languages=data.get("enabled_languages", cls().enabled_languages),
            ignore_patterns=data.get("ignore_patterns", cls().ignore_patterns),
            theme=data.get("theme", "dark"),
            last_repo_path=data.get("last_repo_path", ""),
            last_folder_a=data.get("last_folder_a", ""),
            last_folder_b=data.get("last_folder_b", ""),
            window_geometry=data.get("window_geometry", ""),
            dock_layout=data.get("dock_layout", ""),
        )
