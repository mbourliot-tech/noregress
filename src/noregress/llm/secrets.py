"""Secrets manager — secure storage for LLM API keys.

Uses the OS keychain via ``keyring`` (Windows Credential Manager, macOS
Keychain, Linux Secret Service) to store API keys. If keyring is not
available (e.g. headless server without a secret service), falls back
to a plain-text file with restricted permissions and a warning.

The JSON settings file never contains the actual key — only the
``auth_method`` and a reference to where the key is stored.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# Keyring service name — all noregress secrets use this prefix
_KEYRING_SERVICE = "noregress.llm"

# Fallback file for when keyring is unavailable
_SECRETS_DIR = Path.home() / ".noregress"
_SECRETS_FILE = _SECRETS_DIR / "secrets.json"

# Try to import keyring; degrade gracefully if not installed or functional
try:
    import keyring as _keyring

    # Test if keyring actually works (some backends silently fail)
    _keyring_available = _keyring.get_keyring() is not None
except Exception:
    _keyring = None
    _keyring_available = False


def _secret_key(provider: str) -> str:
    """Build the keyring username/secret key for a given provider."""
    return f"api_key.{provider}"


# --- Public API ---------------------------------------------------------------


def store_api_key(provider: str, api_key: str) -> None:
    """Securely store an API key for the given provider.

    Uses the OS keychain via keyring. Falls back to a local file if
    keyring is not available.

    Args:
        provider: The LLM provider name (e.g. "openai", "anthropic").
        api_key: The API key to store. Empty string deletes the entry.
    """
    key_id = _secret_key(provider)

    if not api_key:
        # Empty key → delete any existing entry
        delete_api_key(provider)
        return

    if _keyring_available:
        try:
            _keyring.set_password(_KEYRING_SERVICE, key_id, api_key)
            logger.debug("API key for '%s' stored in OS keychain", provider)
            return
        except Exception as exc:
            logger.warning("Keyring storage failed for '%s': %s — using file fallback", provider, exc)

    # Fallback: store in local file (not ideal, but better than JSON settings)
    _store_in_file(key_id, api_key)


def get_api_key(provider: str) -> str | None:
    """Retrieve the stored API key for a provider.

    Returns None if no key is stored.

    Args:
        provider: The LLM provider name.
    """
    key_id = _secret_key(provider)

    if _keyring_available:
        try:
            value = _keyring.get_password(_KEYRING_SERVICE, key_id)
            if value is not None:
                return value
        except Exception as exc:
            logger.warning("Keyring retrieval failed for '%s': %s", provider, exc)

    # Fallback: try the local file
    return _get_from_file(key_id)


def delete_api_key(provider: str) -> None:
    """Delete the stored API key for a provider.

    Removes the entry from both keyring and the fallback file.
    """
    key_id = _secret_key(provider)

    if _keyring_available:
        try:
            _keyring.delete_password(_KEYRING_SERVICE, key_id)
        except Exception:
            pass  # Not found is fine

    _delete_from_file(key_id)


def has_api_key(provider: str) -> bool:
    """Check if an API key is stored for the given provider."""
    return get_api_key(provider) is not None


def is_keyring_available() -> bool:
    """Return True if the OS keychain is available for secure storage."""
    return _keyring_available


# --- File fallback ------------------------------------------------------------


def _store_in_file(key_id: str, api_key: str) -> None:
    """Store a secret in the fallback file (used when keyring is unavailable)."""
    import json

    _SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    data = {}
    if _SECRETS_FILE.exists():
        try:
            data = json.loads(_SECRETS_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            data = {}

    data[key_id] = api_key
    _SECRETS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")

    # Restrict file permissions (owner-only on Unix; no-op on Windows)
    try:
        os.chmod(_SECRETS_FILE, 0o600)
    except OSError:
        pass

    logger.warning("API key stored in fallback file (keyring unavailable): %s", _SECRETS_FILE)


def _get_from_file(key_id: str) -> str | None:
    """Retrieve a secret from the fallback file."""
    import json

    if not _SECRETS_FILE.exists():
        return None
    try:
        data = json.loads(_SECRETS_FILE.read_text(encoding="utf-8"))
        return data.get(key_id)
    except (json.JSONDecodeError, OSError):
        return None


def _delete_from_file(key_id: str) -> None:
    """Delete a secret from the fallback file."""
    import json

    if not _SECRETS_FILE.exists():
        return
    try:
        data = json.loads(_SECRETS_FILE.read_text(encoding="utf-8"))
        if key_id in data:
            del data[key_id]
            _SECRETS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except (json.JSONDecodeError, OSError):
        pass
