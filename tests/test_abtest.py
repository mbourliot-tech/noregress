"""Tests for the A/B behavioral comparison — proven regressions."""

from __future__ import annotations

import pytest

from noregress.cli import main
from noregress.core.abtest import (
    ABTestResult,
    parse_junit_xml,
    run_ab_comparison,
    run_tests,
)
from noregress.core.parser.registry import ParserRegistry

_JUNIT_SAMPLE = """<?xml version="1.0" encoding="utf-8"?>
<testsuites>
  <testsuite name="pytest" tests="4">
    <testcase classname="test_calc" name="test_ok"/>
    <testcase classname="test_calc" name="test_ko">
      <failure message="assert 4 == 5">boom</failure>
    </testcase>
    <testcase classname="test_calc" name="test_err">
      <error message="ImportError">boom</error>
    </testcase>
    <testcase classname="test_calc" name="test_skip">
      <skipped message="pas ici"/>
    </testcase>
  </testsuite>
</testsuites>
"""


class TestParseJunit:
    def test_outcomes(self, tmp_path):
        path = tmp_path / "junit.xml"
        path.write_text(_JUNIT_SAMPLE, encoding="utf-8")
        outcomes = parse_junit_xml(path)

        assert outcomes["test_calc::test_ok"] == "passed"
        assert outcomes["test_calc::test_ko"] == "failed"
        assert outcomes["test_calc::test_err"] == "error"
        assert outcomes["test_calc::test_skip"] == "skipped"

    def test_invalid_xml_raises(self, tmp_path):
        path = tmp_path / "junit.xml"
        path.write_text("<pas fermé", encoding="utf-8")
        with pytest.raises(ValueError, match="JUnit XML invalide"):
            parse_junit_xml(path)


class TestABTestResult:
    def _result(self) -> ABTestResult:
        return ABTestResult(
            command="cmd",
            outcomes_a={
                "t::regressed": "passed",
                "t::still_ok": "passed",
                "t::fixed": "failed",
                "t::gone": "passed",
            },
            outcomes_b={
                "t::regressed": "failed",
                "t::still_ok": "passed",
                "t::fixed": "passed",
                "t::new": "passed",
            },
        )

    def test_classification(self):
        r = self._result()
        assert r.proven_regressions == ["t::regressed"]
        assert r.fixed == ["t::fixed"]
        assert r.removed == ["t::gone"]
        assert r.added == ["t::new"]

    def test_summary_mentions_proven_regressions(self):
        assert "1 régression(s) PROUVÉE(S)" in self._result().summary


class TestRunTests:
    def test_missing_placeholder_raises(self, tmp_path):
        with pytest.raises(ValueError, match="junitxml"):
            run_tests("pytest -q", tmp_path, tmp_path / "j.xml", timeout=10)

    def test_no_report_produced_raises(self, tmp_path):
        with pytest.raises(RuntimeError, match="aucun rapport"):
            run_tests(
                "python -c \"print('{junitxml}')\"",
                tmp_path, tmp_path / "j.xml", timeout=30,
            )


_PYTEST_CMD = "python -m pytest -q -p no:cacheprovider --junitxml={junitxml}"


def _make_project(root, factor: int) -> str:
    """Mini projet : calc.py + un test qui vérifie double(2) == 4."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "calc.py").write_text(
        f"def double(x):\n    return x * {factor}\n", encoding="utf-8"
    )
    (root / "test_calc.py").write_text(
        "from calc import double\n\n\ndef test_double():\n    assert double(2) == 4\n",
        encoding="utf-8",
    )
    return str(root)


class TestEndToEnd:
    """Vrai pytest en sous-processus sur deux versions d'un mini projet."""

    def setup_method(self):
        ParserRegistry.reset()

    def test_proven_regression_detected(self, tmp_path):
        dir_a = _make_project(tmp_path / "a", factor=2)   # double(2) == 4 : vert
        dir_b = _make_project(tmp_path / "b", factor=3)   # double(2) == 6 : rouge

        result = run_ab_comparison(dir_a, dir_b, _PYTEST_CMD, work_dir=tmp_path / "w")

        assert result.proven_regressions == ["test_calc::test_double"]
        assert result.fixed == []

    def test_cli_ab_forces_regression_verdict(self, tmp_path):
        dir_a = _make_project(tmp_path / "a", factor=2)
        dir_b = _make_project(tmp_path / "b", factor=3)

        code = main([
            "--folders", dir_a, dir_b,
            "--ab-tests", _PYTEST_CMD,
            "--fail-on", "regression",
            "-o", str(tmp_path / "rapport.md"),
        ])

        # Sans A/B, double() modifié = UNDETERMINED (exit 0) ; la régression
        # prouvée force le verdict → exit 1.
        assert code == 1
        content = (tmp_path / "rapport.md").read_text(encoding="utf-8")
        assert "## Comparaison A/B des tests" in content
        assert "Régressions prouvées" in content
        assert "test_calc::test_double" in content

    def test_cli_ab_identical_versions_exit_0(self, tmp_path):
        dir_a = _make_project(tmp_path / "a", factor=2)
        dir_b = _make_project(tmp_path / "b", factor=2)

        code = main([
            "--folders", dir_a, dir_b,
            "--ab-tests", _PYTEST_CMD,
            "--fail-on", "regression",
            "-o", str(tmp_path / "rapport.md"),
        ])
        assert code == 0
