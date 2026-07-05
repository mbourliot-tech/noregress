"""Tests for the golden run — process-level characterization tests."""

from __future__ import annotations

from noregress.cli import main
from noregress.core.goldenrun import GoldenRunResult, run_golden
from noregress.core.impact.analyzer import (
    ImpactItem,
    ImpactReport,
    Severity,
    Verdict,
)
from noregress.core.parser.registry import ParserRegistry


class TestGoldenRunResult:
    def test_identical_outputs(self):
        r = GoldenRunResult(command="cmd", output_a="ok\n", output_b="ok\n")
        assert r.identical is True
        assert r.output_diff == ""
        assert "identiques" in r.summary

    def test_different_stdout(self):
        r = GoldenRunResult(command="cmd", output_a="total: 4\n", output_b="total: 6\n")
        assert r.identical is False
        assert "-total: 4" in r.output_diff
        assert "+total: 6" in r.output_diff
        assert "sortie standard différente" in r.summary

    def test_different_exit_code_same_output(self):
        r = GoldenRunResult(command="cmd", exit_code_a=0, exit_code_b=1)
        assert r.identical is False
        assert r.output_diff == ""
        assert "code de sortie 0 → 1" in r.summary

    def test_huge_diff_is_capped_and_flagged(self):
        r = GoldenRunResult(
            command="cmd",
            output_a="\n".join(f"a{i}" for i in range(500)),
            output_b="\n".join(f"b{i}" for i in range(500)),
        )
        lines = r.output_diff.splitlines()
        assert len(lines) == 401  # plafond + ligne de troncature
        assert "diff tronqué" in lines[-1]


class TestGlobalVerdict:
    def _item(self, verdict: Verdict) -> ImpactItem:
        return ImpactItem(
            severity=Severity.INFO,
            file_path="f.py",
            symbol_name="s",
            symbol_kind="function",
            change_type="body_changed",
            summary="",
            verdict=verdict,
        )

    def test_golden_diff_raises_empty_report_to_risk(self):
        report = ImpactReport()
        report.golden_result = GoldenRunResult(command="c", output_a="a", output_b="b")
        assert report.global_verdict == Verdict.RISK

    def test_golden_identical_keeps_safe(self):
        report = ImpactReport()
        report.golden_result = GoldenRunResult(command="c", output_a="x", output_b="x")
        assert report.global_verdict == Verdict.SAFE

    def test_golden_diff_raises_undetermined_to_risk(self):
        report = ImpactReport(items=[self._item(Verdict.UNDETERMINED)])
        report.golden_result = GoldenRunResult(command="c", output_a="a", output_b="b")
        assert report.global_verdict == Verdict.RISK

    def test_golden_diff_never_forces_regression(self):
        report = ImpactReport(items=[self._item(Verdict.SAFE)])
        report.golden_result = GoldenRunResult(command="c", output_a="a", output_b="b")
        assert report.global_verdict == Verdict.RISK

    def test_regression_item_stays_regression(self):
        report = ImpactReport(items=[self._item(Verdict.REGRESSION)])
        report.golden_result = GoldenRunResult(command="c", output_a="x", output_b="x")
        assert report.global_verdict == Verdict.REGRESSION


_GOLDEN_CMD = "python traitement.py"


def _make_project(root, factor: int) -> str:
    """Mini projet legacy sans tests : un script qui imprime un résultat."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "traitement.py").write_text(
        f"def double(x):\n    return x * {factor}\n\n\nprint('total:', double(2))\n",
        encoding="utf-8",
    )
    return str(root)


class TestEndToEnd:
    """Vraie commande en sous-processus sur deux versions d'un mini projet."""

    def setup_method(self):
        ParserRegistry.reset()

    def test_run_golden_detects_output_change(self, tmp_path):
        dir_a = _make_project(tmp_path / "a", factor=2)   # total: 4
        dir_b = _make_project(tmp_path / "b", factor=3)   # total: 6

        result = run_golden(dir_a, dir_b, _GOLDEN_CMD)

        assert result.identical is False
        assert "-total: 4" in result.output_diff
        assert "+total: 6" in result.output_diff

    def test_run_golden_identical_versions(self, tmp_path):
        dir_a = _make_project(tmp_path / "a", factor=2)
        dir_b = _make_project(tmp_path / "b", factor=2)

        result = run_golden(dir_a, dir_b, _GOLDEN_CMD)

        assert result.identical is True

    def test_cli_golden_diff_fails_on_risk(self, tmp_path):
        dir_a = _make_project(tmp_path / "a", factor=2)
        dir_b = _make_project(tmp_path / "b", factor=3)

        code = main([
            "--folders", dir_a, dir_b,
            "--golden-cmd", _GOLDEN_CMD,
            "--fail-on", "risk",
            "-o", str(tmp_path / "rapport.md"),
        ])

        # double() modifié = UNDETERMINED sans golden run ; la différence de
        # sortie observée élève le verdict à RISK → exit 1 avec --fail-on risk.
        assert code == 1
        content = (tmp_path / "rapport.md").read_text(encoding="utf-8")
        assert "## Golden run (test de caractérisation)" in content
        assert "Comportement différent entre A et B" in content
        assert "+total: 6" in content

    def test_run_golden_stdin_isole_du_processus_hote(self, tmp_path):
        """Régression : hôte type serveur MCP stdio (stdin = pipe lu par un
        thread) — l'enfant python héritait ce stdin et se figeait à l'init.
        Le stdin des commandes doit être isolé (DEVNULL)."""
        import subprocess
        import sys

        dir_a = _make_project(tmp_path / "a", factor=2)
        dir_b = _make_project(tmp_path / "b", factor=2)
        hote = (
            "import sys, threading\n"
            "threading.Thread(target=sys.stdin.buffer.read, daemon=True).start()\n"
            "from noregress.core.goldenrun import run_golden\n"
            f"r = run_golden({dir_a!r}, {dir_b!r}, {_GOLDEN_CMD!r}, timeout=30)\n"
            "print('IDENTIQUE' if r.identical else 'DIFFERENT')\n"
        )
        import threading

        proc = subprocess.Popen(
            [sys.executable, "-c", hote],
            stdin=subprocess.PIPE,   # tenu ouvert : simule le canal JSON-RPC
            stdout=subprocess.PIPE,
            text=True,
        )
        resultat: list[str] = []
        lecteur = threading.Thread(
            target=lambda: resultat.append(proc.stdout.readline()), daemon=True
        )
        lecteur.start()
        lecteur.join(timeout=45)
        proc.kill()
        assert resultat and "IDENTIQUE" in resultat[0], (
            "run_golden bloqué ou en échec : le stdin de l'hôte a fuité "
            "vers la commande golden"
        )

    def test_cli_golden_identical_exit_0(self, tmp_path):
        dir_a = _make_project(tmp_path / "a", factor=2)
        dir_b = _make_project(tmp_path / "b", factor=2)

        code = main([
            "--folders", dir_a, dir_b,
            "--golden-cmd", _GOLDEN_CMD,
            "--fail-on", "risk",
            "-o", str(tmp_path / "rapport.md"),
        ])
        assert code == 0
        content = (tmp_path / "rapport.md").read_text(encoding="utf-8")
        assert "comportement caractérisé inchangé" in content
