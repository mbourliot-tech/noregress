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

    # Group by qualified name so homonyms in different scopes don't collide.
    # A name can hold several symbols: C++/Java/C# overloads share their
    # qualified name and would shadow each other in a plain dict.
    old_groups: dict[str, list[dict]] = {}
    for s in old_symbols:
        old_groups.setdefault(s["qualified_name"], []).append(s)
    new_groups: dict[str, list[dict]] = {}
    for s in new_symbols:
        new_groups.setdefault(s["qualified_name"], []).append(s)

    pairs: list[tuple[dict, dict]] = []
    removed_syms: list[dict] = []
    added_syms: list[dict] = []

    all_names = list(old_groups) + [n for n in new_groups if n not in old_groups]
    for name in all_names:
        olds = list(old_groups.get(name, []))
        news = list(new_groups.get(name, []))
        # Match overloads by canonical signature first, so each one is
        # compared with its counterpart rather than with a homonym.
        for old_sym in list(olds):
            match = next(
                (
                    n
                    for n in news
                    if _canonical_signature(n.get("signature"))
                    == _canonical_signature(old_sym.get("signature"))
                ),
                None,
            )
            if match is not None:
                pairs.append((old_sym, match))
                olds.remove(old_sym)
                news.remove(match)
        # Leftovers pair up in source order: same name, different signature
        # → signature_changed (this also covers the non-overloaded case).
        while olds and news:
            pairs.append((olds.pop(0), news.pop(0)))
        removed_syms.extend(olds)
        added_syms.extend(news)

    # Pair removed+added symbols with near-identical bodies as renames
    renames = _detect_symbol_renames(removed_syms, added_syms)
    rename_by_old_id = {id(old_sym): new_sym for old_sym, new_sym in renames}
    renamed_new_ids = {id(new_sym) for _, new_sym in renames}

    for old_sym in removed_syms:
        new_sym = rename_by_old_id.get(id(old_sym))
        if new_sym is not None:
            new_qname = new_sym["qualified_name"]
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
        if id(new_sym) in renamed_new_ids:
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
    for old_sym, new_sym in pairs:
        name = new_sym["qualified_name"]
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
) -> list[tuple[dict, dict]]:
    """Pair removed and added symbols that are likely renames.

    For each removed symbol, substitutes the candidate's new name for the
    old one in the removed body, then compares the bodies: a pure rename
    scores ~1.0, so small additional edits still pass the threshold.
    Greedy best-match; each added symbol is consumed at most once.

    Returns (old_symbol, new_symbol) pairs — symbol objects, not names,
    because removed overloads can share a qualified name.
    """
    renames: list[tuple[dict, dict]] = []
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
            renames.append((old_sym, available.pop(best_idx)))

    return renames
