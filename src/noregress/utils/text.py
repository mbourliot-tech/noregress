"""Text decoding utilities — binary detection and line-ending normalization.

Shared by all source adapters (Git, filesystem, ZIP) and content providers
so that binary files are consistently rejected (instead of being decoded
into U+FFFD soup) and CRLF/LF differences never show up as phantom changes.
"""

from __future__ import annotations

# Number of leading bytes inspected for the binary heuristic (same idea as git)
_SNIFF_SIZE = 8192


def is_binary_data(data: bytes) -> bool:
    """Heuristic binary check: a null byte in the leading bytes."""
    return b"\x00" in data[:_SNIFF_SIZE]


def decode_text(data: bytes | None) -> str | None:
    """Decode raw file bytes into normalized text.

    Returns None for binary data (null bytes). Line endings are normalized
    to LF so a CRLF↔LF change is not reported as a modification.
    """
    if data is None:
        return None
    if is_binary_data(data):
        return None
    text = data.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n")
