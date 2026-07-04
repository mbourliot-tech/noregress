"""Health check worker — teste la connexion LLM sans bloquer le thread UI.

Le bouton « Test Connection » des paramètres appelait health_check() sur le
thread UI : jusqu'à 10 s de gel (timeout réseau). Le test tourne désormais
dans un QThread et publie son issue par signal.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QThread, Signal

logger = logging.getLogger(__name__)


class HealthCheckWorker(QThread):
    """Background worker for a single LLM health check.

    Signals:
        result: Emitted with (ok, error_message) — error_message is empty
            when the check completed (successfully or not) without raising.
    """

    result = Signal(bool, str)

    def __init__(self, config, parent=None) -> None:
        super().__init__(parent)
        self.config = config

    def run(self) -> None:
        """Run the health check and emit the outcome."""
        try:
            from noregress.llm.factory import create_provider

            provider = create_provider(self.config)
            self.result.emit(provider.health_check(), "")
        except Exception as exc:
            logger.exception("Health check worker failed")
            self.result.emit(False, str(exc))
