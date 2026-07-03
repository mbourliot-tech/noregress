"""AST-level diff — uses tree-sitter to detect semantic symbol changes.

This layer sits on top of the text diff: it parses both versions of a file
with tree-sitter, extracts symbols (functions, classes, methods), and
classifies changes as added / removed / signature_changed / body_changed.
This filters out cosmetic noise (whitespace, comments, formatting).
"""

from __future__ import annotations

from noregress.core.diff.models import FileDiff, SymbolChange
from noregress.core.parser.registry import ParserRegistry


def enrich_with_ast_diff(file_diff: FileDiff, old_content: str, new_content: str) -> None:
    """Populate ``file_diff.symbol_changes`` by comparing AST symbols.

    Uses the parser registry to obtain a tree-sitter parser for the file's
    language. If no parser is available, this is a no-op (text diff still works).
    """
    language = ParserRegistry.instance().detect_language(file_diff.path)
    if language is None:
        return  # Unsupported language — skip AST analysis

    registry = ParserRegistry.instance()
    old_symbols = registry.extract_symbols(file_diff.path, old_content)
    new_symbols = registry.extract_symbols(file_diff.path, new_content)

    old_map = {s["name"]: s for s in old_symbols}
    new_map = {s["name"]: s for s in new_symbols}

    # Detect removed symbols
    for name, old_sym in old_map.items():
        if name not in new_map:
            file_diff.symbol_changes.append(SymbolChange(
                symbol_name=name,
                symbol_kind=old_sym["kind"],
                change_type="removed",
                old_line=old_sym.get("start_line"),
                old_signature=old_sym.get("signature"),
            ))

    # Detect added symbols
    for name, new_sym in new_map.items():
        if name not in old_map:
            file_diff.symbol_changes.append(SymbolChange(
                symbol_name=name,
                symbol_kind=new_sym["kind"],
                change_type="added",
                new_line=new_sym.get("start_line"),
                new_signature=new_sym.get("signature"),
            ))

    # Detect changed symbols (signature or body)
    for name, new_sym in new_map.items():
        old_sym = old_map.get(name)
        if old_sym is None:
            continue
        sig_changed = old_sym.get("signature") != new_sym.get("signature")
        body_changed = old_sym.get("body_text") != new_sym.get("body_text")

        if sig_changed:
            file_diff.symbol_changes.append(SymbolChange(
                symbol_name=name,
                symbol_kind=new_sym["kind"],
                change_type="signature_changed",
                old_line=old_sym.get("start_line"),
                new_line=new_sym.get("start_line"),
                old_signature=old_sym.get("signature"),
                new_signature=new_sym.get("signature"),
            ))
        elif body_changed:
            file_diff.symbol_changes.append(SymbolChange(
                symbol_name=name,
                symbol_kind=new_sym["kind"],
                change_type="body_changed",
                old_line=old_sym.get("start_line"),
                new_line=new_sym.get("start_line"),
            ))
