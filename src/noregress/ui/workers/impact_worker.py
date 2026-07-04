"""Impact worker — QThread that runs side-effect analysis in the background.

Runs the static impact analysis (symbol cross-reference search) and optionally
the LLM-enhanced analysis, keeping the UI responsive. Communicates results
via Qt signals.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QThread, Signal

from noregress.core.diff.models import DiffResult
from noregress.core.impact.analyzer import ImpactAnalyzer
from noregress.llm.base import LLMProvider

if TYPE_CHECKING:
    from noregress.core.content_provider import ContentProvider
    from noregress.core.coverage import CoverageTrace

logger = logging.getLogger(__name__)


class ImpactWorker(QThread):
    """Background worker for impact/side-effect analysis.

    Signals:
        progress: (current, total, message) during analysis.
        finished_analysis: ImpactReport when done.
        error: error message string on failure.
    """

    progress = Signal(int, int, str)
    finished_analysis = Signal(object)  # ImpactReport
    error = Signal(str)

    def __init__(
        self,
        diff_result: DiffResult,
        llm_provider: LLMProvider | None = None,
        content_provider: ContentProvider | None = None,
        coverage_trace: CoverageTrace | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.diff_result = diff_result
        self.llm_provider = llm_provider
        self.content_provider = content_provider
        self.coverage_trace = coverage_trace
        self._cancelled = False

    def cancel(self) -> None:
        """Request cancellation."""
        self._cancelled = True

    def run(self) -> None:
        """Execute the impact analysis. Called by QThread.start()."""
        try:
            analyzer = ImpactAnalyzer(
                self.diff_result, self.content_provider, self.coverage_trace
            )

            # Phase 1: static analysis (searches full codebase for references)
            self.progress.emit(0, 0, "Recherche des références dans le codebase…")
            report = analyzer.analyze_static()

            if self._cancelled:
                return

            # Phase 2: LLM enhancement (if provider available)
            if self.llm_provider is None:
                self.progress.emit(0, 0, "Pas de LLM configuré — analyse statique uniquement")
                logger.info("No LLM provider — running static analysis only")

            elif not report.items:
                self.progress.emit(0, 0, "Aucun changement détecté — LLM non nécessaire")

            else:
                model_name = getattr(self.llm_provider, "_model", "modèle inconnu")
                temperature = getattr(self.llm_provider.config, "temperature", "?")

                # Health check
                self.progress.emit(0, 0, f"Vérification de la connexion LLM ({model_name})…")

                if self.llm_provider.health_check():
                    total_items = len(report.items)
                    self.progress.emit(
                        0, total_items,
                        f"Analyse LLM en cours — {total_items} élément(s) à analyser…",
                    )

                    def on_progress(current: int, total: int) -> None:
                        if not self._cancelled:
                            self.progress.emit(
                                current,
                                total,
                                f"LLM {current}/{total} — {model_name} (temp={temperature})",
                            )

                    report = analyzer.analyze_with_llm(
                        self.llm_provider,
                        on_progress,
                        should_cancel=lambda: self._cancelled,
                    )
                else:
                    logger.warning("LLM health check failed — using static only")
                    self.progress.emit(
                        0, 0,
                        f"LLM indisponible ({model_name}) — analyse statique uniquement",
                    )

            if self._cancelled:
                return

            self.finished_analysis.emit(report)
        except Exception as exc:
            logger.exception("Impact worker failed")
            self.error.emit(str(exc))
