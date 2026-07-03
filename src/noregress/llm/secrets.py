"""Secrets manager — secure storage for LLM API keys.

Uses the OS keychain via ``keyring`` (Windows Credential Manager, macOS
Keychain, Linux Secret Service) to store API keys. If keyring is not
available (e.g. headless server without a secret service), falls back
to a plain-text file with restricted permissions and a warning.

The JSON settings file never contains the actual key — only the
``auth_method`` and a reference to where the key is stored.
"""

from __future__ import annotations

import base64
import logging
import os
import sys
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


# --- Windows DPAPI ------------------------------------------------------------
# On Windows, chmod 0o600 is a no-op, so the fallback file would otherwise
# hold the key in clear text. DPAPI (CryptProtectData) encrypts it with the
# current user's credentials — no extra dependency, decryptable only by the
# same Windows user on the same machine.


def _dpapi_crypt(data: bytes, encrypt: bool) -> bytes | None:
    """Encrypt or decrypt bytes with Windows DPAPI. None on failure/non-Windows."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DataBlob()
    func = (
        ctypes.windll.crypt32.CryptProtectData
        if encrypt
        else ctypes.windll.crypt32.CryptUnprotectData
    )
    if not func(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        return None
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _encode_secret(api_key: str) -> dict | str | None:
    """Encode a secret for file storage.

    Windows → DPAPI-encrypted dict; other platforms → plain string
    (protected by chmod 0o600). Returns None if encryption fails on
    Windows — better to refuse than to write the key in clear text.
    """
    if sys.platform != "win32":
        return api_key
    encrypted = _dpapi_crypt(api_key.encode("utf-8"), encrypt=True)
    if encrypted is None:
        return None
    return {"dpapi": base64.b64encode(encrypted).decode("ascii")}


def _decode_secret(value: dict | str | None) -> str | None:
    """Decode a stored secret (DPAPI dict or legacy plain string)."""
    if value is None:
        return None
    if isinstance(value, dict):
        b64 = value.get("dpapi")
        if not b64:
            return None
        try:
            decrypted = _dpapi_crypt(base64.b64decode(b64), encrypt=False)
        except (ValueError, OSError):
            return None
        return decrypted.decode("utf-8") if decrypted is not None else None
    return value


# --- File fallback ------------------------------------------------------------


def _store_in_file(key_id: str, api_key: str) -> None:
    """Store a secret in the fallback file (used when keyring is unavailable)."""
    import json

    encoded = _encode_secret(api_key)
    if encoded is None:
        logger.error(
            "Chiffrement DPAPI indisponible — la clé API n'a PAS été stockée "
            "(pas de stockage en clair sous Windows)."
        )
        return

    _SECRETS_DIR.mkdir(parents=True, exist_ok=True)
    data = {}
    if _SECRETS_FILE.exists():
        try:
            data = json.loads(_SECRETS_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            data = {}

    data[key_id] = encoded
    _SECRETS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")

    # Restrict file permissions (owner-only on Unix; no-op on Windows,
    # where the DPAPI encryption above is the actual protection)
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
        return _decode_secret(data.get(key_id))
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
