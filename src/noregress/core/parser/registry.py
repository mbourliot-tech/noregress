"""Tree-sitter parser registry — multi-language parsing and symbol extraction.

Maintains a singleton registry that maps file extensions to tree-sitter
languages. Uses ``tree-sitter-language-pack`` which bundles pre-compiled
grammars for many languages out of the box.

API notes (tree-sitter 0.25 + tree-sitter-language-pack 1.x):
- We use ``tree_sitter.Parser(get_language(name))`` to get standard
  ``tree_sitter.Node`` objects (not the language-pack's builtins.Node).
- Parse input must be ``bytes``.
- ``QueryCursor(query).matches(node)`` returns
  ``list[tuple[int, dict[str, list[Node]]]]`` — pattern_index + capture groups.
- ``node.text`` is ``bytes``; ``node.start_point`` is ``Point(row, column)``.
"""

from __future__ import annotations

import logging
from pathlib import Path

from tree_sitter import Parser, Query, QueryCursor

logger = logging.getLogger(__name__)

# Mapping of file extensions to tree-sitter language names.
_EXT_TO_LANG: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".cs": "csharp",
    ".go": "go",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".rs": "rust",
    ".rb": "ruby",
    ".php": "php",
    ".swift": "swift",
    ".kt": "kotlin",
    ".scala": "scala",
    ".lua": "lua",
    ".sh": "bash",
    ".yaml": "yaml",
    ".yml": "yaml",
}

# Tree-sitter queries for extracting symbol definitions per language.
# Each query captures definition nodes (function, class, method, etc.) and
# their name identifiers. The capture names map to symbol "kind" labels.
_SYMBOL_QUERIES: dict[str, str] = {
    "python": """
        (function_definition name: (identifier) @name) @function
        (class_definition name: (identifier) @name) @class
    """,
    "javascript": """
        (function_declaration name: (identifier) @name) @function
        (class_declaration name: (identifier) @name) @class
        (method_definition name: (property_identifier) @name) @method
    """,
    "typescript": """
        (function_declaration name: (identifier) @name) @function
        (class_declaration name: (type_identifier) @name) @class
        (method_definition name: (property_identifier) @name) @method
    """,
    "java": """
        (method_declaration name: (identifier) @name) @method
        (class_declaration name: (identifier) @name) @class
    """,
    "csharp": """
        (method_declaration name: (identifier) @name) @method
        (class_declaration name: (identifier) @name) @class
    """,
    "go": """
        (function_declaration name: (identifier) @name) @function
        (method_declaration name: (field_identifier) @name) @method
        (type_declaration (type_spec name: (type_identifier) @name)) @type
    """,
    "c": """
        (function_definition declarator: (function_declarator declarator: (identifier) @name)) @function
    """,
    "cpp": """
        (function_definition declarator: (function_declarator declarator: (identifier) @name)) @function
        (class_specifier name: (type_identifier) @name) @class
    """,
    "rust": """
        (function_item name: (identifier) @name) @function
        (struct_item name: (type_identifier) @name) @struct
        (trait_item name: (type_identifier) @name) @trait
    """,
    "ruby": """
        (method name: (identifier) @name) @method
        (class name: (constant) @name) @class
    """,
}

# Node types that represent identifiers in various languages.
_IDENTIFIER_TYPES = frozenset({
    "identifier", "type_identifier", "property_identifier",
    "field_identifier", "constant",
})


class ParserRegistry:
    """Singleton registry for tree-sitter parsers and symbol extraction.

    Lazily initializes parsers per language on first use. Uses standard
    ``tree_sitter.Parser`` with languages from ``tree-sitter-language-pack``
    to ensure compatibility with ``tree_sitter.Query`` / ``QueryCursor``.
    """

    _instance: ParserRegistry | None = None

    def __init__(self) -> None:
        self._parsers: dict[str, Parser] = {}
        self._languages: dict[str, object] = {}

    @classmethod
    def instance(cls) -> ParserRegistry:
        """Return the singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        """Reset the singleton (useful for tests)."""
        cls._instance = None

    # --- Language detection --------------------------------------------------

    def detect_language(self, file_path: str) -> str | None:
        """Detect the tree-sitter language name from a file extension."""
        ext = Path(file_path).suffix.lower()
        return _EXT_TO_LANG.get(ext)

    # --- Parser management ---------------------------------------------------

    def _get_parser(self, language: str) -> Parser | None:
        """Get or create a ``tree_sitter.Parser`` for the given language.

        Uses ``tree-sitter-language-pack.get_language`` to load the grammar,
        then wraps it in a standard ``tree_sitter.Parser`` so that the
        resulting nodes are ``tree_sitter.Node`` (compatible with Query).

        Returns None if the language is not available.
        """
        if language in self._parsers:
            return self._parsers[language]

        try:
            from tree_sitter_language_pack import get_language

            lang = get_language(language)
            parser = Parser(lang)
            self._languages[language] = lang
            self._parsers[language] = parser
            return parser
        except Exception as exc:
            logger.warning("No tree-sitter grammar for '%s': %s", language, exc)
            return None

    # --- Symbol extraction ---------------------------------------------------

    def extract_symbols(
        self, file_path: str, content: str
    ) -> list[dict]:
        """Extract symbol definitions (functions, classes, methods) from source.

        Returns a list of dicts with keys:
        - ``name``: symbol identifier
        - ``kind``: "function" | "method" | "class" | "struct" | "trait" | "type"
        - ``start_line``: 1-indexed line number
        - ``end_line``: 1-indexed end line number
        - ``signature``: first line of the definition (heuristic)
        - ``body_text``: full source text of the symbol (for body-change detection)

        Returns an empty list if no parser or query is available.
        """
        language = self.detect_language(file_path)
        if language is None:
            return []

        parser = self._get_parser(language)
        if parser is None:
            return []

        query_src = _SYMBOL_QUERIES.get(language)
        if query_src is None:
            return []

        try:
            source_bytes = content.encode("utf-8")
            tree = parser.parse(source_bytes)
            lang_obj = self._languages[language]
            query = Query(lang_obj, query_src)

            # Use matches() to get grouped captures (definition + name together)
            cursor = QueryCursor(query)
            matches = cursor.matches(tree.root_node)
            return self._build_symbols_from_matches(matches, content, source_bytes)
        except Exception as exc:
            logger.debug("Symbol extraction failed for %s: %s", file_path, exc)
            return []

    def _build_symbols_from_matches(
        self, matches, content: str, source_bytes: bytes
    ) -> list[dict]:
        """Build symbol dicts from ``QueryCursor.matches()`` output.

        Each match is a ``(pattern_index, {capture_name: [Node, ...]})`` tuple.
        We look for capture names that are definition kinds (function, class,
        method, etc.) and pair them with the "name" capture in the same match.
        """
        lines = content.splitlines(keepends=False)
        symbols: list[dict] = []
        seen: set[str] = set()

        for _pattern_idx, capture_map in matches:
            # Find the definition node (non-"name" capture) and the name node
            def_node = None
            def_kind = None
            name_node = None

            for cap_name, nodes in capture_map.items():
                if cap_name == "name" and nodes:
                    name_node = nodes[0]
                elif nodes:
                    def_node = nodes[0]
                    def_kind = cap_name

            if def_node is None or name_node is None:
                continue

            # Extract the identifier text from the name node
            name_text = self._node_text(name_node, source_bytes)
            if not name_text:
                continue

            # Deduplicate (a symbol may be matched by multiple patterns)
            key = f"{def_kind}:{name_text}:{def_node.start_point.row}"
            if key in seen:
                continue
            seen.add(key)

            start_line = def_node.start_point.row + 1  # tree-sitter is 0-indexed
            end_line = def_node.end_point.row + 1

            # Signature heuristic: first line of the definition
            signature = (
                lines[start_line - 1].strip()
                if start_line <= len(lines)
                else ""
            )
            body_text = "\n".join(lines[start_line - 1 : end_line])

            symbols.append(
                {
                    "name": name_text,
                    "kind": def_kind,
                    "start_line": start_line,
                    "end_line": end_line,
                    "signature": signature,
                    "body_text": body_text,
                }
            )

        return symbols

    @staticmethod
    def _node_text(node, source_bytes: bytes) -> str:
        """Extract text from a tree-sitter node.

        ``node.text`` returns bytes in tree-sitter 0.25.
        Falls back to byte-range slicing if ``text`` is unavailable.
        """
        try:
            raw = node.text
            if isinstance(raw, bytes):
                return raw.decode("utf-8")
            return str(raw)
        except AttributeError:
            start = node.start_byte
            end = node.end_byte
            return source_bytes[start:end].decode("utf-8", errors="replace")
