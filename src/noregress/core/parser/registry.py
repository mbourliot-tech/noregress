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
    "php": """
        (function_definition name: (name) @name) @function
        (method_declaration name: (name) @name) @method
        (class_declaration name: (name) @name) @class
    """,
    "swift": """
        (function_declaration name: (simple_identifier) @name) @function
        (class_declaration name: (type_identifier) @name) @class
        (protocol_declaration name: (type_identifier) @name) @trait
    """,
    # Kotlin grammar exposes no fields — match direct children by type.
    "kotlin": """
        (function_declaration (simple_identifier) @name) @function
        (class_declaration (type_identifier) @name) @class
        (object_declaration (type_identifier) @name) @class
    """,
    "scala": """
        (function_definition name: (identifier) @name) @function
        (class_definition name: (identifier) @name) @class
        (object_definition name: (identifier) @name) @class
        (trait_definition name: (identifier) @name) @trait
    """,
    # Lua: `function Panier.total()` names via dot_index_expression — its
    # text ("Panier.total") becomes the symbol name directly.
    "lua": """
        (function_declaration name: (identifier) @name) @function
        (function_declaration name: (dot_index_expression) @name) @method
    """,
    "bash": """
        (function_definition name: (word) @name) @function
    """,
}

# Node types that represent identifiers in various languages.
_IDENTIFIER_TYPES = frozenset({
    "identifier", "type_identifier", "property_identifier",
    "field_identifier", "constant",
    # Swift/Kotlin, PHP, Bash
    "simple_identifier", "name", "word",
})

# Ancestor node types that define a naming scope — used to build qualified
# names like ``ClassA.method`` so homonyms in different classes don't collide.
_SCOPE_TYPES = frozenset({
    # Python
    "function_definition", "class_definition",
    # JS/TS/Java/C#
    "function_declaration", "class_declaration", "method_definition",
    "method_declaration",
    # C++/Rust/Ruby/Go
    "class_specifier", "function_item", "struct_item", "trait_item",
    "impl_item", "class", "method", "module",
    # Kotlin/Scala/Swift
    "object_declaration", "object_definition", "trait_definition",
    "protocol_declaration",
})

# Scope types that represent a class-like container (used to relabel a
# nested "function" capture as a "method").
_CLASS_SCOPE_TYPES = frozenset({
    "class_definition", "class_declaration", "class_specifier",
    "impl_item", "class", "struct_item", "trait_item",
    "object_declaration", "object_definition", "trait_definition",
    "protocol_declaration",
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
        self._queries: dict[str, Query] = {}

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

    # --- Parsing helpers -------------------------------------------------------

    def parse(self, language: str, content: str):
        """Parse source content, returning a tree-sitter Tree or None."""
        parser = self._get_parser(language)
        if parser is None:
            return None
        try:
            return parser.parse(content.encode("utf-8"))
        except Exception as exc:
            logger.debug("Parse failed for language %s: %s", language, exc)
            return None

    @staticmethod
    def is_identifier_at(tree, row: int, byte_col_start: int, byte_col_end: int) -> bool:
        """True if the node spanning (row, cols) is a code identifier.

        Used by the reference search to reject matches that live inside
        comments or string literals. Columns are byte offsets in the line
        (tree-sitter points are byte-based).
        """
        node = tree.root_node.descendant_for_point_range(
            (row, byte_col_start), (row, byte_col_end)
        )
        return node is not None and node.type in _IDENTIFIER_TYPES

    # --- Symbol extraction ---------------------------------------------------

    def extract_symbols(
        self, file_path: str, content: str
    ) -> list[dict]:
        """Extract symbol definitions (functions, classes, methods) from source.

        Returns a list of dicts with keys:
        - ``name``: bare symbol identifier
        - ``qualified_name``: scope-qualified identifier (e.g. "ClassA.method")
        - ``kind``: "function" | "method" | "class" | "struct" | "trait" | "type"
        - ``start_line``: 1-indexed line number
        - ``end_line``: 1-indexed end line number
        - ``signature``: whitespace-normalized header from the AST
          (up to the body, decorators included)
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
            query = self._queries.get(language)
            if query is None:
                query = Query(self._languages[language], query_src)
                self._queries[language] = query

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

            signature = self._build_signature(def_node, source_bytes, lines, start_line)
            body_text = "\n".join(lines[start_line - 1 : end_line])
            qualified_name, in_class = self._qualify_name(def_node, name_text, source_bytes)

            # A "function" nested in a class-like scope is really a method
            if def_kind == "function" and in_class:
                def_kind = "method"

            symbols.append(
                {
                    "name": name_text,
                    "qualified_name": qualified_name,
                    "kind": def_kind,
                    "start_line": start_line,
                    "end_line": end_line,
                    "signature": signature,
                    "body_text": body_text,
                }
            )

        return symbols

    def _build_signature(
        self, def_node, source_bytes: bytes, lines: list[str], start_line: int
    ) -> str:
        """Build a signature from the AST: everything before the body node.

        Handles multi-line signatures (a parameter added on a wrapped line is
        still a signature change) and normalizes whitespace (a pure reformat
        is NOT a signature change). Python decorators — which live outside
        the definition node — are prepended so a decorator change surfaces
        as a signature change.
        """
        body_node = def_node.child_by_field_name("body")
        if body_node is not None:
            raw = source_bytes[def_node.start_byte : body_node.start_byte].decode(
                "utf-8", errors="replace"
            )
        else:
            # Fallback: first line of the definition
            raw = lines[start_line - 1] if start_line <= len(lines) else ""
        signature = " ".join(raw.split())

        # Prepend decorators (Python: siblings inside decorated_definition)
        parent = def_node.parent
        if parent is not None and parent.type == "decorated_definition":
            decorators = [
                " ".join(self._node_text(child, source_bytes).split())
                for child in parent.children
                if child.type == "decorator"
            ]
            if decorators:
                signature = " ".join(decorators) + " " + signature

        return signature

    def _qualify_name(
        self, def_node, name_text: str, source_bytes: bytes
    ) -> tuple[str, bool]:
        """Build a scope-qualified name (``Outer.Class.method``) for a symbol.

        Walks the ancestors and prepends the name of each enclosing scope.
        Returns (qualified_name, is_inside_class).
        """
        parts = [name_text]
        in_class = False
        node = def_node.parent
        while node is not None:
            if node.type in _SCOPE_TYPES:
                name_child = node.child_by_field_name("name") or node.child_by_field_name("type")
                if name_child is None:
                    # Grammars without fields (Kotlin): first direct child
                    # that looks like an identifier.
                    name_child = next(
                        (c for c in node.children if c.type in _IDENTIFIER_TYPES),
                        None,
                    )
                if name_child is not None:
                    parts.append(self._node_text(name_child, source_bytes))
                if node.type in _CLASS_SCOPE_TYPES:
                    in_class = True
            node = node.parent
        return ".".join(reversed(parts)), in_class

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
