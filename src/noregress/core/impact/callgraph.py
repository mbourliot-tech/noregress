"""Propagation transitive de l'impact — remonte la chaîne des appelants.

La recherche de références donne les appelants DIRECTS d'un symbole modifié.
Ce module remonte plus haut : pour chaque référence, il identifie la
fonction ou méthode englobante (l'appelant) via tree-sitter, puis cherche
qui appelle cet appelant, sur une profondeur bornée. Le résultat est un
ensemble de chaînes « symbole ← appelant ← appelant de l'appelant » qui
montrent au LLM et au lecteur jusqu'où l'impact peut se propager.

Les bornes (fan-out, profondeur, nombre de chaînes) sont volontaires : la
fermeture transitive complète d'un gros codebase est inabordable et
illisible. Comme partout ailleurs, une liste bornée reste honnête : seules
les chaînes MAXIMALES sont rapportées, les appelants directs sans suite
restant couverts par la liste des références.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Longueur maximale d'une chaîne d'appelants (au-delà, l'info n'aide plus).
_MAX_DEPTH = 3
# Appelants distincts suivis par nœud (fan-out).
_MAX_CALLERS_PER_NODE = 8
# Chaînes rapportées par symbole modifié.
_MAX_CHAINS = 20

# Seuls les symboles appelables peuvent être des maillons de chaîne.
_CALLABLE_KINDS = frozenset({"function", "method"})


def find_enclosing_symbol(symbols: list[dict], line: int) -> dict | None:
    """Plus petit symbole appelable dont l'intervalle contient la ligne.

    Une référence au niveau module (import, constante) n'a pas d'englobant :
    elle ne prolonge pas de chaîne d'appel.
    """
    best: dict | None = None
    for sym in symbols:
        if sym["kind"] not in _CALLABLE_KINDS:
            continue
        if sym["start_line"] <= line <= sym["end_line"]:
            if best is None or (
                sym["end_line"] - sym["start_line"]
                < best["end_line"] - best["start_line"]
            ):
                best = sym
    return best


class CallChainBuilder:
    """Construit les chaînes d'appelants transitives d'un symbole modifié.

    Mutualise les résultats entre symboles analysés : les symboles extraits
    par fichier et les recherches de références par nom sont cachés pour la
    durée d'une analyse (les appelants se répètent d'un item à l'autre).
    """

    def __init__(self, content_provider, registry) -> None:
        self.provider = content_provider
        self.registry = registry
        self._symbols_cache: dict[str, list[dict]] = {}
        self._refs_cache: dict[str, list[dict]] = {}

    def _symbols_in(self, file_path: str) -> list[dict]:
        if file_path not in self._symbols_cache:
            content = self.provider.get_content(file_path)
            self._symbols_cache[file_path] = (
                self.registry.extract_symbols(file_path, content) if content else []
            )
        return self._symbols_cache[file_path]

    def _refs_of(self, bare_name: str) -> list[dict]:
        if bare_name not in self._refs_cache:
            refs, _truncated = self.provider.search_references(bare_name)
            self._refs_cache[bare_name] = refs
        return self._refs_cache[bare_name]

    def _callers_from_refs(
        self, refs: list[dict], visited: frozenset[str], skip_qualified: str
    ) -> list[tuple[dict, dict]]:
        """(symbole appelant, référence) uniques pour un lot de références."""
        callers: list[tuple[dict, dict]] = []
        seen: set[str] = set()
        for ref in refs:
            sym = find_enclosing_symbol(self._symbols_in(ref["file"]), ref["line"])
            if sym is None:
                continue
            key = f"{ref['file']}::{sym['qualified_name']}"
            # Récursion directe (le symbole se référence lui-même) et cycles
            # déjà traversés dans cette chaîne sont coupés.
            if sym["qualified_name"] == skip_qualified or key in visited or key in seen:
                continue
            seen.add(key)
            callers.append((sym, ref))
            if len(callers) >= _MAX_CALLERS_PER_NODE:
                break
        return callers

    def build_chains(self, symbol_name: str, direct_refs: list[dict]) -> list[str]:
        """Chaînes d'appelants maximales partant du symbole modifié.

        ``direct_refs`` : les références déjà trouvées par l'analyse (évite
        une nouvelle recherche). Seules les chaînes d'au moins deux maillons
        sont rapportées — un appelant direct sans appelant à lui figure déjà
        dans les références connues.
        """
        chains: list[str] = []

        def walk(refs: list[dict], chain: list[str], visited: frozenset[str], depth: int) -> None:
            if len(chains) >= _MAX_CHAINS:
                return
            callers = self._callers_from_refs(refs, visited, symbol_name)
            for sym, ref in callers:
                if len(chains) >= _MAX_CHAINS:
                    return
                key = f"{ref['file']}::{sym['qualified_name']}"
                step = f"{sym['qualified_name']} ({ref['file']}:{ref['line']})"
                new_chain = chain + [step]
                extended = False
                if depth < _MAX_DEPTH:
                    sub_refs = self._refs_of(sym["name"])
                    before = len(chains)
                    walk(sub_refs, new_chain, visited | {key}, depth + 1)
                    extended = len(chains) > before
                # Chaîne maximale : pas d'appelant plus haut (ou plafond).
                if not extended and len(new_chain) >= 2:
                    chains.append(" ← ".join([symbol_name] + new_chain))

        walk(direct_refs, [], frozenset(), 1)
        return chains
