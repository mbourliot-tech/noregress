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
