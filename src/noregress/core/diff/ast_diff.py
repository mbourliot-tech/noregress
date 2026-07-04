"""AST-level diff — uses tree-sitter to detect semantic symbol changes.

This layer sits on top of the text diff: it parses both versions of a file
with tree-sitter, extracts symbols (functions, classes, methods), and
classifies changes as added / removed / signature_changed / body_changed.
This filters out cosmetic noise (whitespace, comments, formatting).
"""

from __future__ import annotations

import difflib
import re

from noregress.core.diff.models import FileDiff, SymbolChange
from noregress.core.parser.registry import ParserRegistry

# Minimum body similarity (after substituting the new name for the old one)
# for a removed+added pair to be reported as a rename.
_RENAME_SIMILARITY_THRESHOLD = 0.85
# Fuzzy matching is unreliable on tiny bodies (e.g. `return a * b` vs
# `return a - b` are 97% similar yet semantically different functions), so
# bodies shorter than this require an exact match after name substitution.
_MIN_FUZZY_RENAME_LINES = 3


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

    # Index by qualified name so homonyms in different scopes don't collide
    old_map = {s["qualified_name"]: s for s in old_symbols}
    new_map = {s["qualified_name"]: s for s in new_symbols}

    removed_syms = [s for name, s in old_map.items() if name not in new_map]
    added_syms = [s for name, s in new_map.items() if name not in old_map]

    # Pair removed+added symbols with near-identical bodies as renames
    renames = _detect_symbol_renames(removed_syms, added_syms)
    renamed_new_names = set(renames.values())

    for old_sym in removed_syms:
        new_qname = renames.get(old_sym["qualified_name"])
        if new_qname is not None:
            new_sym = new_map[new_qname]
            file_diff.symbol_changes.append(SymbolChange(
                symbol_name=new_qname,
                symbol_kind=new_sym["kind"],
                change_type="renamed",
                old_symbol_name=old_sym["qualified_name"],
                old_line=old_sym.get("start_line"),
                old_end_line=old_sym.get("end_line"),
                new_line=new_sym.get("start_line"),
                new_end_line=new_sym.get("end_line"),
                old_signature=old_sym.get("signature"),
                new_signature=new_sym.get("signature"),
            ))
        else:
            file_diff.symbol_changes.append(SymbolChange(
                symbol_name=old_sym["qualified_name"],
                symbol_kind=old_sym["kind"],
                change_type="removed",
                old_line=old_sym.get("start_line"),
                old_end_line=old_sym.get("end_line"),
                old_signature=old_sym.get("signature"),
            ))

    # Detect added symbols (those not consumed by a rename)
    for new_sym in added_syms:
        if new_sym["qualified_name"] in renamed_new_names:
            continue
        file_diff.symbol_changes.append(SymbolChange(
            symbol_name=new_sym["qualified_name"],
            symbol_kind=new_sym["kind"],
            change_type="added",
            new_line=new_sym.get("start_line"),
            new_end_line=new_sym.get("end_line"),
            new_signature=new_sym.get("signature"),
        ))

    # Detect changed symbols (signature or body)
    for name, new_sym in new_map.items():
        old_sym = old_map.get(name)
        if old_sym is None:
            continue
        sig_changed = _canonical_signature(old_sym.get("signature")) != _canonical_signature(
            new_sym.get("signature")
        )
        body_changed = old_sym.get("body_text") != new_sym.get("body_text")

        if sig_changed:
            file_diff.symbol_changes.append(SymbolChange(
                symbol_name=name,
                symbol_kind=new_sym["kind"],
                change_type="signature_changed",
                old_line=old_sym.get("start_line"),
                old_end_line=old_sym.get("end_line"),
                new_line=new_sym.get("start_line"),
                new_end_line=new_sym.get("end_line"),
                old_signature=old_sym.get("signature"),
                new_signature=new_sym.get("signature"),
            ))
        elif body_changed:
            file_diff.symbol_changes.append(SymbolChange(
                symbol_name=name,
                symbol_kind=new_sym["kind"],
                change_type="body_changed",
                old_line=old_sym.get("start_line"),
                old_end_line=old_sym.get("end_line"),
                new_line=new_sym.get("start_line"),
                new_end_line=new_sym.get("end_line"),
            ))

    # Un scope (classe, fonction englobante) dont un enfant est déjà signalé
    # ne porte aucune information propre : son body_changed vient de l'enfant
    # (le corps du parent contient celui de l'enfant). Constaté en recette :
    # chaque méthode modifiée produisait aussi un item pour sa classe.
    reported_names = {sc.symbol_name for sc in file_diff.symbol_changes}
    file_diff.symbol_changes = [
        sc
        for sc in file_diff.symbol_changes
        if not (
            sc.change_type == "body_changed"
            and any(
                other != sc.symbol_name and other.startswith(sc.symbol_name + ".")
                for other in reported_names
            )
        )
    ]


def _canonical_signature(sig: str | None) -> str:
    """Canonical form for signature comparison — immune to reformatting.

    Collapses whitespace, strips spaces around delimiters and drops a
    trailing comma before a closing paren, so that rewrapping a parameter
    list is not reported as a signature change.
    """
    if not sig:
        return ""
    s = " ".join(sig.split())
    s = re.sub(r"\s*([(),:\[\]{}=])\s*", r"\1", s)
    return s.replace(",)", ")")


def _detect_symbol_renames(
    removed_syms: list[dict], added_syms: list[dict]
) -> dict[str, str]:
    """Pair removed and added symbols that are likely renames.

    For each removed symbol, substitutes the candidate's new name for the
    old one in the removed body, then compares the bodies: a pure rename
    scores ~1.0, so small additional edits still pass the threshold.
    Greedy best-match; each added symbol is consumed at most once.

    Returns {old_qualified_name: new_qualified_name}.
    """
    renames: dict[str, str] = {}
    if not removed_syms or not added_syms:
        return renames

    available = list(added_syms)
    for old_sym in removed_syms:
        old_body = old_sym.get("body_text") or ""
        if not old_body:
            continue

        best_idx: int | None = None
        best_ratio = 0.0
        for i, new_sym in enumerate(available):
            if new_sym["kind"] != old_sym["kind"]:
                continue
            new_body = new_sym.get("body_text") or ""
            if not new_body:
                continue
            # Neutralize the rename itself before comparing bodies
            substituted = re.sub(
                rf"\b{re.escape(old_sym['name'])}\b", new_sym["name"], old_body
            )
            if substituted == new_body:
                ratio = 1.0
            elif (
                min(len(substituted.splitlines()), len(new_body.splitlines()))
                < _MIN_FUZZY_RENAME_LINES
            ):
                continue  # Body too small for fuzzy matching — exact only
            else:
                ratio = difflib.SequenceMatcher(None, substituted, new_body).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_idx = i

        if best_idx is not None and best_ratio >= _RENAME_SIMILARITY_THRESHOLD:
            renames[old_sym["qualified_name"]] = available.pop(best_idx)["qualified_name"]

    return renames
