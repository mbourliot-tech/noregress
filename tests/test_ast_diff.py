"""Tests for AST-level semantic diff — symbol change detection via tree-sitter."""

from __future__ import annotations

from noregress.core.diff.ast_diff import enrich_with_ast_diff
from noregress.core.diff.models import FileDiff, FileStatus
from noregress.core.parser.registry import ParserRegistry


class TestASTDiff:
    """Tests for the AST-level diff engine."""

    def setup_method(self):
        """Reset the parser registry singleton before each test."""
        ParserRegistry.reset()

    def test_function_added(self):
        """A newly added function should be detected as 'added'."""
        old_code = "def existing():\n    pass\n"
        new_code = "def existing():\n    pass\n\ndef new_func():\n    return 42\n"
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        changes = fd.symbol_changes
        added = [c for c in changes if c.change_type == "added"]
        assert len(added) == 1
        assert added[0].symbol_name == "new_func"
        assert added[0].symbol_kind == "function"

    def test_function_removed(self):
        """A removed function should be detected as 'removed'."""
        old_code = "def existing():\n    pass\n\ndef to_remove():\n    return 42\n"
        new_code = "def existing():\n    pass\n"
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        changes = fd.symbol_changes
        removed = [c for c in changes if c.change_type == "removed"]
        assert len(removed) == 1
        assert removed[0].symbol_name == "to_remove"

    def test_function_body_changed(self):
        """A function with modified body but same signature should be 'body_changed'."""
        old_code = "def func():\n    return 1\n"
        new_code = "def func():\n    return 2\n"
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        changes = fd.symbol_changes
        body_changed = [c for c in changes if c.change_type == "body_changed"]
        assert len(body_changed) == 1
        assert body_changed[0].symbol_name == "func"

    def test_function_signature_changed(self):
        """A function with a different first line should be 'signature_changed'."""
        old_code = "def func(a):\n    return a\n"
        new_code = "def func(a, b):\n    return a + b\n"
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        changes = fd.symbol_changes
        sig_changed = [c for c in changes if c.change_type == "signature_changed"]
        assert len(sig_changed) == 1
        assert sig_changed[0].symbol_name == "func"
        assert sig_changed[0].old_signature == "def func(a):"
        assert sig_changed[0].new_signature == "def func(a, b):"

    def test_class_added(self):
        """A newly added class should be detected."""
        old_code = "def func():\n    pass\n"
        new_code = "def func():\n    pass\n\nclass MyClass:\n    pass\n"
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        changes = fd.symbol_changes
        added = [c for c in changes if c.change_type == "added"]
        assert any(c.symbol_name == "MyClass" and c.symbol_kind == "class" for c in added)

    def test_unchanged_file_no_symbol_changes(self):
        """A file with no code changes should have zero symbol changes."""
        code = "def func():\n    return 1\n"
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, code, code)

        assert len(fd.symbol_changes) == 0

    def test_unsupported_language_skips_ast(self):
        """Files with unsupported extensions should produce no symbol changes."""
        old_code = "some text content"
        new_code = "some other text"
        fd = FileDiff(path="readme.txt", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        assert len(fd.symbol_changes) == 0

    def test_method_inside_class_detected(self):
        """Methods inside classes should be detected as separate symbols."""
        old_code = "class Foo:\n    def method_a(self):\n        pass\n"
        new_code = (
            "class Foo:\n"
            "    def method_a(self):\n        pass\n"
            "    def method_b(self):\n        return 1\n"
        )
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        changes = fd.symbol_changes
        added = [c for c in changes if c.change_type == "added"]
        assert any(c.symbol_name == "Foo.method_b" for c in added)
        assert all(c.symbol_kind == "method" for c in added if "method_b" in c.symbol_name)

    def test_homonym_methods_in_different_classes(self):
        """Removing ClassA.run while ClassB.run exists must be detected."""
        old_code = (
            "class ClassA:\n"
            "    def run(self):\n"
            "        return 'a'\n"
            "\n"
            "class ClassB:\n"
            "    def run(self):\n"
            "        return 'b'\n"
        )
        new_code = (
            "class ClassA:\n"
            "    pass\n"
            "\n"
            "class ClassB:\n"
            "    def run(self):\n"
            "        return 'b'\n"
        )
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        removed = [c for c in fd.symbol_changes if c.change_type == "removed"]
        assert [c.symbol_name for c in removed] == ["ClassA.run"]

    def test_multiline_signature_change_detected(self):
        """Adding a parameter on a wrapped line IS a signature change."""
        old_code = (
            "def process(\n"
            "    data,\n"
            "    verbose=False,\n"
            "):\n"
            "    return data\n"
        )
        new_code = (
            "def process(\n"
            "    data,\n"
            "    verbose=False,\n"
            "    dry_run=False,\n"
            "):\n"
            "    return data\n"
        )
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        sig_changed = [c for c in fd.symbol_changes if c.change_type == "signature_changed"]
        assert len(sig_changed) == 1
        assert "dry_run" in (sig_changed[0].new_signature or "")

    def test_signature_reformat_is_not_a_signature_change(self):
        """Rewrapping the signature without changing parameters is cosmetic."""
        old_code = "def process(data, verbose=False):\n    return data\n"
        new_code = (
            "def process(\n"
            "    data,\n"
            "    verbose=False,\n"
            "):\n"
            "    return data\n"
        )
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        sig_changed = [c for c in fd.symbol_changes if c.change_type == "signature_changed"]
        assert sig_changed == []

    def test_decorator_change_detected(self):
        """Removing a decorator changes the contract — must be visible."""
        old_code = (
            "class Foo:\n"
            "    @property\n"
            "    def value(self):\n"
            "        return self._value\n"
        )
        new_code = (
            "class Foo:\n"
            "    def value(self):\n"
            "        return self._value\n"
        )
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        sig_changed = [c for c in fd.symbol_changes if c.change_type == "signature_changed"]
        assert len(sig_changed) == 1
        assert sig_changed[0].symbol_name == "Foo.value"
        assert "@property" in (sig_changed[0].old_signature or "")

    def test_function_renamed(self):
        """A renamed function with an identical body is 'renamed', not removed+added."""
        old_code = (
            "def compute_total(items):\n"
            "    total = 0\n"
            "    for item in items:\n"
            "        total += item.price\n"
            "    return total\n"
        )
        new_code = old_code.replace("compute_total", "compute_sum")
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        changes = fd.symbol_changes
        assert len(changes) == 1
        change = changes[0]
        assert change.change_type == "renamed"
        assert change.old_symbol_name == "compute_total"
        assert change.symbol_name == "compute_sum"
        assert change.old_signature == "def compute_total(items):"
        assert change.new_signature == "def compute_sum(items):"

    def test_rename_with_small_body_edit(self):
        """A rename combined with a minor body edit should still be detected."""
        old_code = (
            "def load_config(path):\n"
            "    with open(path) as f:\n"
            "        data = json.load(f)\n"
            "    return data\n"
        )
        new_code = (
            "def read_config(path):\n"
            "    with open(path, encoding='utf-8') as f:\n"
            "        data = json.load(f)\n"
            "    return data\n"
        )
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        renamed = [c for c in fd.symbol_changes if c.change_type == "renamed"]
        assert len(renamed) == 1
        assert renamed[0].old_symbol_name == "load_config"
        assert renamed[0].symbol_name == "read_config"

    def test_unrelated_removed_and_added_not_paired(self):
        """Different removed and added functions must stay removed+added."""
        old_code = (
            "def parse_headers(raw):\n"
            "    return dict(line.split(':') for line in raw.splitlines())\n"
        )
        new_code = (
            "def send_email(to, subject, body):\n"
            "    server = smtplib.SMTP('localhost')\n"
            "    server.sendmail('noreply', to, f'{subject}\\n\\n{body}')\n"
        )
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        types = sorted(c.change_type for c in fd.symbol_changes)
        assert types == ["added", "removed"]

    def test_similar_tiny_bodies_not_paired(self):
        """Near-identical tiny bodies (one operator apart) are NOT a rename."""
        old_code = "def multiply(a, b):\n    return a * b\n"
        new_code = "def subtract(a, b):\n    return a - b\n"
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        types = sorted(c.change_type for c in fd.symbol_changes)
        assert types == ["added", "removed"]

    def test_method_change_does_not_report_enclosing_class(self):
        """A modified method must not also report its class (noise)."""
        old_code = (
            "class Panier:\n"
            "    def total(self, x):\n"
            "        return x * 2\n"
        )
        new_code = (
            "class Panier:\n"
            "    def total(self, x):\n"
            "        return x * 3\n"
        )
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        names = [c.symbol_name for c in fd.symbol_changes]
        assert names == ["Panier.total"]

    def test_class_change_without_child_change_still_reported(self):
        """A class body change outside any method must keep its own item."""
        old_code = (
            "class Panier:\n"
            "    TAUX = 0.20\n"
            "    def total(self, x):\n"
            "        return x * 2\n"
        )
        new_code = (
            "class Panier:\n"
            "    TAUX = 0.25\n"
            "    def total(self, x):\n"
            "        return x * 2\n"
        )
        fd = FileDiff(path="test.py", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        names = [c.symbol_name for c in fd.symbol_changes]
        assert names == ["Panier"]

    def test_cpp_overload_removed_not_masked_by_sibling(self):
        """Removing one C++ overload must be detected despite its homonym."""
        old_code = (
            "int add(int a, int b) {\n    return a + b;\n}\n"
            "double add(double a, double b) {\n    return a + b;\n}\n"
        )
        new_code = "double add(double a, double b) {\n    return a + b;\n}\n"
        fd = FileDiff(path="test.cpp", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        assert len(fd.symbol_changes) == 1
        change = fd.symbol_changes[0]
        assert change.change_type == "removed"
        assert change.symbol_name == "add"
        assert "int a" in (change.old_signature or "")

    def test_java_overload_body_changed_matched_by_signature(self):
        """A body edit in one Java overload must target THAT overload only."""
        old_code = (
            "class Calc {\n"
            "    int add(int a, int b) {\n        return a + b;\n    }\n"
            "    double add(double a, double b) {\n        return a + b;\n    }\n"
            "}\n"
        )
        new_code = (
            "class Calc {\n"
            "    int add(int a, int b) {\n        return a + b + 1;\n    }\n"
            "    double add(double a, double b) {\n        return a + b;\n    }\n"
            "}\n"
        )
        fd = FileDiff(path="test.java", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        body_changed = [c for c in fd.symbol_changes if c.change_type == "body_changed"]
        assert len(body_changed) == 1
        assert body_changed[0].symbol_name == "Calc.add"
        assert body_changed[0].old_line == 2  # the int overload, not the double one

    def test_cpp_overload_signature_changed(self):
        """A parameter added to one overload is a signature change on it alone."""
        old_code = (
            "int add(int a, int b) {\n    return a + b;\n}\n"
            "double add(double a, double b) {\n    return a + b;\n}\n"
        )
        new_code = (
            "int add(int a, int b) {\n    return a + b;\n}\n"
            "double add(double a, double b, double c) {\n    return a + b + c;\n}\n"
        )
        fd = FileDiff(path="test.cpp", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        assert len(fd.symbol_changes) == 1
        change = fd.symbol_changes[0]
        assert change.change_type == "signature_changed"
        assert "double c" in (change.new_signature or "")

    def test_javascript_symbols(self):
        """JavaScript function and class declarations should be detected."""
        old_code = "function foo() { return 1; }\n"
        new_code = "function foo() { return 2; }\nfunction bar() { return 3; }\n"
        fd = FileDiff(path="test.js", status=FileStatus.MODIFIED)

        enrich_with_ast_diff(fd, old_code, new_code)

        changes = fd.symbol_changes
        added = [c for c in changes if c.change_type == "added"]
        assert any(c.symbol_name == "bar" for c in added)
