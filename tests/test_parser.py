"""Unit tests for the parser registry — language detection and symbol extraction."""

from noregress.core.parser.registry import ParserRegistry


class TestParserRegistry:
    """Tests for language detection and parser management."""

    def setup_method(self):
        """Reset the singleton before each test."""
        ParserRegistry.reset()

    def test_detect_python(self):
        """Python files should be detected correctly."""
        reg = ParserRegistry.instance()
        assert reg.detect_language("foo.py") == "python"

    def test_detect_javascript(self):
        """JavaScript files should be detected correctly."""
        reg = ParserRegistry.instance()
        assert reg.detect_language("app.js") == "javascript"
        assert reg.detect_language("app.jsx") == "javascript"

    def test_detect_typescript(self):
        """TypeScript files should be detected correctly."""
        reg = ParserRegistry.instance()
        assert reg.detect_language("app.ts") == "typescript"
        assert reg.detect_language("app.tsx") == "typescript"

    def test_detect_unknown_extension(self):
        """Unknown extensions should return None."""
        reg = ParserRegistry.instance()
        assert reg.detect_language("readme.txt") is None
        assert reg.detect_language("data.bin") is None

    def test_singleton(self):
        """instance() should always return the same object."""
        a = ParserRegistry.instance()
        b = ParserRegistry.instance()
        assert a is b

    def test_reset_creates_new_instance(self):
        """reset() should clear the singleton."""
        a = ParserRegistry.instance()
        ParserRegistry.reset()
        b = ParserRegistry.instance()
        assert a is not b


class TestSymbolExtractionNewLanguages:
    """Symbol queries for the languages added after the initial ten."""

    def setup_method(self):
        ParserRegistry.reset()

    def _symbols(self, filename: str, source: str) -> dict[str, dict]:
        symbols = ParserRegistry.instance().extract_symbols(filename, source)
        return {s["qualified_name"]: s for s in symbols}

    def test_php(self):
        syms = self._symbols("panier.php", (
            "<?php\n"
            "class Panier {\n"
            "    public function total(int $x): int {\n"
            "        return $x * 2;\n"
            "    }\n"
            "}\n"
            "function remise($montant) {\n"
            "    return $montant;\n"
            "}\n"
        ))
        assert syms["Panier"]["kind"] == "class"
        assert syms["Panier.total"]["kind"] == "method"
        assert syms["remise"]["kind"] == "function"

    def test_swift(self):
        syms = self._symbols("panier.swift", (
            "class Panier {\n"
            "    func total(_ x: Int) -> Int {\n"
            "        return x * 2\n"
            "    }\n"
            "}\n"
            "func remise(montant: Double) -> Double {\n"
            "    return montant\n"
            "}\n"
            "protocol Forme {\n"
            "    func aire() -> Double\n"
            "}\n"
        ))
        assert syms["Panier"]["kind"] == "class"
        assert syms["Panier.total"]["kind"] == "method"
        assert syms["remise"]["kind"] == "function"
        assert syms["Forme"]["kind"] == "trait"

    def test_kotlin(self):
        # Kotlin grammar exposes no fields — exercises the fallback paths
        syms = self._symbols("panier.kt", (
            "class Panier {\n"
            "    fun total(x: Int): Int {\n"
            "        return x * 2\n"
            "    }\n"
            "}\n"
            "fun remise(montant: Double): Double {\n"
            "    return montant\n"
            "}\n"
            "object Config {\n"
            "    fun lire(): String { return \"\" }\n"
            "}\n"
        ))
        assert syms["Panier"]["kind"] == "class"
        assert syms["Panier.total"]["kind"] == "method"
        assert syms["remise"]["kind"] == "function"
        assert syms["Config.lire"]["kind"] == "method"

    def test_scala(self):
        syms = self._symbols("panier.scala", (
            "class Panier {\n"
            "  def total(x: Int): Int = x * 2\n"
            "}\n"
            "object Config {\n"
            "  def remise(m: Double): Double = m\n"
            "}\n"
            "trait Forme {}\n"
        ))
        assert syms["Panier"]["kind"] == "class"
        assert syms["Panier.total"]["kind"] == "method"
        assert syms["Config.remise"]["kind"] == "method"
        assert syms["Forme"]["kind"] == "trait"

    def test_lua(self):
        syms = self._symbols("panier.lua", (
            "function remise(montant)\n"
            "  return montant\n"
            "end\n"
            "local function interne(x)\n"
            "  return x\n"
            "end\n"
            "function Panier.total(x)\n"
            "  return x * 2\n"
            "end\n"
        ))
        assert syms["remise"]["kind"] == "function"
        assert syms["interne"]["kind"] == "function"
        assert syms["Panier.total"]["kind"] == "method"

    def test_bash(self):
        syms = self._symbols("deploy.sh", (
            "remise() {\n"
            "  echo \"$1\"\n"
            "}\n"
            "function total {\n"
            "  echo ok\n"
            "}\n"
        ))
        assert syms["remise"]["kind"] == "function"
        assert syms["total"]["kind"] == "function"

    def test_line_ranges_present(self):
        """Coverage crossing needs start/end lines for every language."""
        syms = self._symbols("panier.kt", (
            "fun remise(montant: Double): Double {\n"
            "    return montant\n"
            "}\n"
        ))
        sym = syms["remise"]
        assert sym["start_line"] == 1
        assert sym["end_line"] == 3
