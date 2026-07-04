"""JSON report renderer — sortie machine pour la CI et l'outillage.

Sérialise la même information que les rapports Markdown/HTML, mais en
document JSON stable (``schema_version``) : à consommer par un pipeline CI
ou, plus tard, par le serveur MCP. Les gros champs de contexte destinés au
LLM (old_code/new_code, caller_code, diff_snippet) ne sont volontairement
pas sérialisés : la charge utile actionnable est le verdict, les items
d'impact et les exécutions observées (A/B, golden run).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from noregress.core.abtest import ABTestResult
    from noregress.core.diff.models import DiffResult, FileDiff, SymbolChange
    from noregress.core.goldenrun import GoldenRunResult
    from noregress.core.impact.analyzer import ImpactItem, ImpactReport

SCHEMA_VERSION = 1


def render_json(
    diff_result: DiffResult, impact_report: ImpactReport | None = None
) -> str:
    """Rend le rapport complet en JSON indenté (UTF-8, non échappé)."""
    doc = {
        "schema_version": SCHEMA_VERSION,
        "source_a": diff_result.source_a,
        "source_b": diff_result.source_b,
        "verdict": impact_report.global_verdict.value if impact_report else None,
        "verdict_label": impact_report.global_verdict.label if impact_report else None,
        "files_summary": diff_result.summary,
        "files": [_file(fd) for fd in diff_result.file_diffs],
        "impact": _impact(impact_report) if impact_report else None,
        "ab_tests": (
            _ab_tests(impact_report.ab_result)
            if impact_report and impact_report.ab_result
            else None
        ),
        "golden_run": (
            _golden_run(impact_report.golden_result)
            if impact_report and impact_report.golden_result
            else None
        ),
    }
    return json.dumps(doc, ensure_ascii=False, indent=2)


def _file(fd: FileDiff) -> dict:
    return {
        "path": fd.path,
        "status": fd.status.value,
        "old_path": fd.old_path,
        "symbol_changes": [_symbol_change(sc) for sc in fd.symbol_changes],
    }


def _symbol_change(sc: SymbolChange) -> dict:
    return {
        "symbol_name": sc.symbol_name,
        "symbol_kind": sc.symbol_kind,
        "change_type": sc.change_type,
        "old_symbol_name": sc.old_symbol_name,
        "old_line": sc.old_line,
        "new_line": sc.new_line,
        "old_signature": sc.old_signature,
        "new_signature": sc.new_signature,
    }


def _impact(report: ImpactReport) -> dict:
    return {
        "counts": report.counts,
        "verdict_counts": report.verdict_counts,
        "coverage": {
            "loaded": report.coverage_loaded,
            "summary": report.coverage_summary,
        },
        "items": [_item(item) for item in report.items],
    }


def _item(item: ImpactItem) -> dict:
    return {
        "verdict": item.verdict.value,
        "severity": item.severity.value,
        "file_path": item.file_path,
        "symbol_name": item.symbol_name,
        "symbol_kind": item.symbol_kind,
        "change_type": item.change_type,
        "summary": item.summary,
        "old_signature": item.old_signature,
        "new_signature": item.new_signature,
        "affected_locations": item.affected_locations,
        "references_truncated": item.references_truncated,
        "call_chains": item.call_chains,
        "executed": item.executed,
        "recommendations": item.recommendations,
        "manual_checks": item.manual_checks,
        "suggested_tests": item.suggested_tests,
        "llm_reasoning": item.llm_reasoning,
    }


def _outcome_counts(outcomes: dict[str, str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for status in outcomes.values():
        counts[status] = counts.get(status, 0) + 1
    return counts


def _ab_tests(ab: ABTestResult) -> dict:
    return {
        "command": ab.command,
        "summary": ab.summary,
        "counts_a": _outcome_counts(ab.outcomes_a),
        "counts_b": _outcome_counts(ab.outcomes_b),
        "proven_regressions": ab.proven_regressions,
        "fixed": ab.fixed,
        "added": ab.added,
        "removed": ab.removed,
    }


def _golden_run(golden: GoldenRunResult) -> dict:
    # Les sorties brutes complètes ne sont pas sérialisées : le diff unifié
    # (déjà plafonné côté GoldenRunResult) porte toute l'information utile.
    return {
        "command": golden.command,
        "identical": golden.identical,
        "exit_code_a": golden.exit_code_a,
        "exit_code_b": golden.exit_code_b,
        "summary": golden.summary,
        "output_diff": golden.output_diff,
    }
