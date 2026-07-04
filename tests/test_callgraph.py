"""Tests for the transitive call-chain propagation."""

from __future__ import annotations

from noregress.core.content_provider import FSContentProvider
from noregress.core.diff.models import DiffResult, FileDiff, FileStatus, SymbolChange
from noregress.core.impact.analyzer import ImpactAnalyzer
from noregress.core.impact.callgraph import CallChainBuilder, find_enclosing_symbol
from noregress.core.parser.registry import ParserRegistry


class TestFindEnclosingSymbol:
    def _symbols(self) -> list[dict]:
        return [
            {"qualified_name": "Outer", "name": "Outer", "kind": "class",
             "start_line": 1, "end_line": 20},
            {"qualified_name": "Outer.run", "name": "run", "kind": "method",
             "start_line": 2, "end_line": 10},
            {"qualified_name": "free", "name": "free", "kind": "function",
             "start_line": 22, "end_line": 25},
        ]

    def test_smallest_callable_wins(self):
        sym = find_enclosing_symbol(self._symbols(), 5)
        assert sym["qualified_name"] == "Outer.run"

    def test_class_is_not_a_caller(self):
        # Ligne 15 : dans Outer mais hors de run — pas de maillon de chaîne
        assert find_enclosing_symbol(self._symbols(), 15) is None

    def test_module_level_line_has_no_enclosing(self):
        assert find_enclosing_symbol(self._symbols(), 21) is None


def _make_chain_project(root) -> FSContentProvider:
    """util.target() ← service.process() ← app.main()"""
    (root / "util.py").write_text(
        "def target():\n    return 1\n", encoding="utf-8"
    )
    (root / "service.py").write_text(
        "from util import target\n\n\ndef process():\n    return target() + 1\n",
        encoding="utf-8",
    )
    (root / "app.py").write_text(
        "from service import process\n\n\ndef main():\n    return process()\n",
        encoding="utf-8",
    )
    return FSContentProvider(str(root))


class TestCallChainBuilder:
    def setup_method(self):
        ParserRegistry.reset()

    def _build(self, provider: FSContentProvider, name: str) -> list[str]:
        builder = CallChainBuilder(provider, ParserRegistry.instance())
        refs, _ = provider.search_references(name.split(".")[-1])
        return builder.build_chains(name, refs)

    def test_two_level_chain_detected(self, tmp_path):
        provider = _make_chain_project(tmp_path)
        chains = self._build(provider, "target")

        assert len(chains) == 1
        chain = chains[0]
        assert chain.startswith("target ← process (service.py:")
        assert "← main (app.py:" in chain

    def test_direct_caller_without_parents_yields_no_chain(self, tmp_path):
        # main() n'a aucun appelant : pas de chaîne (déjà dans les références)
        provider = _make_chain_project(tmp_path)
        chains = self._build(provider, "process")

        assert chains == []

    def test_mutual_recursion_terminates(self, tmp_path):
        (tmp_path / "rec.py").write_text(
            "def alpha():\n    return beta()\n\n\ndef beta():\n    return alpha()\n",
            encoding="utf-8",
        )
        provider = FSContentProvider(str(tmp_path))
        chains = self._build(provider, "alpha")

        # beta est un appelant DIRECT (déjà dans les références) et le cycle
        # beta → alpha est coupé : pas de chaîne, et surtout pas de boucle.
        assert chains == []

    def test_chain_count_is_capped(self, tmp_path):
        # 30 appelants directs, chacun appelé par un parent → 30 chaînes brutes
        lines = ["def target():", "    return 1", ""]
        for i in range(30):
            lines += [f"def caller_{i}():", "    return target()", ""]
            lines += [f"def parent_{i}():", f"    return caller_{i}()", ""]
        (tmp_path / "big.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
        provider = FSContentProvider(str(tmp_path))
        chains = self._build(provider, "target")

        assert 0 < len(chains) <= 20


class TestAnalyzerIntegration:
    def setup_method(self):
        ParserRegistry.reset()

    def test_impact_item_carries_call_chains(self, tmp_path):
        provider = _make_chain_project(tmp_path)
        fd = FileDiff(path="util.py", status=FileStatus.MODIFIED)
        fd.symbol_changes.append(SymbolChange(
            symbol_name="target",
            symbol_kind="function",
            change_type="body_changed",
            old_line=1,
            new_line=1,
        ))
        diff = DiffResult(source_a="a", source_b="b", file_diffs=[fd])

        report = ImpactAnalyzer(diff, content_provider=provider).analyze_static()

        assert len(report.items) == 1
        chains = report.items[0].call_chains
        assert len(chains) == 1
        assert "process" in chains[0] and "main" in chains[0]

    def test_no_provider_no_chains(self):
        fd = FileDiff(path="util.py", status=FileStatus.MODIFIED)
        fd.symbol_changes.append(SymbolChange(
            symbol_name="target",
            symbol_kind="function",
            change_type="body_changed",
            old_line=1,
        ))
        diff = DiffResult(source_a="a", source_b="b", file_diffs=[fd])

        report = ImpactAnalyzer(diff).analyze_static()

        assert report.items[0].call_chains == []
