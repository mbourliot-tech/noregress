"""Chat worker — QThread that sends a user prompt to the LLM and streams the response.

Runs in the background so the UI stays responsive during LLM generation.
Communicates the response via Qt signals.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QThread, Signal

from noregress.llm.base import LLMProvider

logger = logging.getLogger(__name__)


class ChatWorker(QThread):
    """Background worker for a single LLM chat query.

    Signals:
        finished_chat: Emitted with the response text when done.
        error: Emitted with an error message string on failure.
    """

    finished_chat = Signal(str)
    error = Signal(str)

    def __init__(self, llm_provider: LLMProvider, prompt: str, parent=None) -> None:
        super().__init__(parent)
        self.llm_provider = llm_provider
        self.prompt = prompt

    def run(self) -> None:
        """Send the prompt to the LLM and emit the response."""
        try:
            import litellm

            # Build kwargs using the provider's internal method
            kwargs = self.llm_provider._build_kwargs(
                [{"role": "user", "content": self.prompt}]
            )
            response = litellm.completion(**kwargs)
            text = response.choices[0].message.content
            self.finished_chat.emit(text)
        except Exception as exc:
            logger.exception("Chat worker failed")
            self.error.emit(str(exc))
