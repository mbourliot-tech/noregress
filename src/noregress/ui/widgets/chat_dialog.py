"""Chat dialog — interface to query the LLM directly with context awareness.

A modal dialog with:
- A combo to include/exclude diff context (changed files, code, impact)
- A text input for the user's question
- A "Envoyer" button
- A read-only output area showing the LLM response
- History of previous questions in the same session

The context is automatically built from the current DiffResult and
ImpactReport, so the user can ask questions like:
  "Quels fichiers sont les plus risqués ?"
  "Explique-moi le changement dans server.ts"
  "Est-ce que startUi peut casser quelque chose ?"
"""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from noregress.core.diff.models import DiffResult
from noregress.core.impact.analyzer import ImpactReport
from noregress.llm.base import LLMProvider

logger = logging.getLogger(__name__)


def build_context_prompt(
    user_question: str,
    diff_result: DiffResult | None,
    impact_report: ImpactReport | None,
) -> str:
    """Build a prompt that includes the current diff context + the user's question.

    The context section summarizes:
    - Source A / Source B labels
    - Changed files and their status
    - Symbol changes per file
    - Impact analysis verdicts (if available)
    - Diff snippets for modified files

    This gives the LLM enough context to answer questions about the
    current diff without the user having to paste code manually.
    """
    parts: list[str] = []

    parts.append("## Contexte de l'analyse en cours")
    parts.append("")

    if diff_result is not None:
        parts.append(f"**Source A (ancien):** {diff_result.source_a}")
        parts.append(f"**Source B (nouveau):** {diff_result.source_b}")
        parts.append("")

        # Changed files summary
        parts.append(f"### Fichiers modifiés ({len(diff_result.file_diffs)})")
        for fd in diff_result.file_diffs:
            parts.append(f"- [{fd.status.value.upper()}] {fd.path}")
            if fd.symbol_changes:
                for sc in fd.symbol_changes:
                    sig_info = ""
                    if sc.old_signature and sc.new_signature:
                        sig_info = f" (ancien: {sc.old_signature} → nouveau: {sc.new_signature})"
                    parts.append(f"  • {sc.symbol_kind} '{sc.symbol_name}': {sc.change_type}{sig_info}")
        parts.append("")

        # Diff snippets for modified files (cap at 3 files to avoid token overflow)
        snippet_count = 0
        for fd in diff_result.file_diffs:
            if fd.hunks and snippet_count < 3:
                parts.append(f"### Diff — {fd.path}")
                # Build a compact diff snippet
                from noregress.core.diff.models import LineType
                diff_lines: list[str] = []
                for hunk in fd.hunks:
                    for line in hunk.lines:
                        if line.line_type == LineType.ADDED:
                            diff_lines.append(f"+ {line.content}")
                        elif line.line_type == LineType.REMOVED:
                            diff_lines.append(f"- {line.content}")
                        else:
                            diff_lines.append(f"  {line.content}")
                snippet = "\n".join(diff_lines[:60])  # Cap at 60 lines
                if len(diff_lines) > 60:
                    snippet += "\n... (tronqué)"
                parts.append(f"```diff\n{snippet}\n```")
                parts.append("")
                snippet_count += 1

    # Impact analysis verdicts
    if impact_report is not None and impact_report.items:
        parts.append("### Analyse d'impact")
        parts.append(f"**Verdict global:** {impact_report.global_verdict.label}")
        parts.append("")
        for item in impact_report.items:
            parts.append(
                f"- [{item.verdict.label}] {item.symbol_kind} '{item.symbol_name}' "
                f"({item.change_type}) — {item.summary}"
            )
        parts.append("")

    # The user's question
    parts.append("---")
    parts.append("")
    parts.append("## Question de l'utilisateur")
    parts.append(user_question)
    parts.append("")
    parts.append("Réponds en français, de manière claire et concise.")

    return "\n".join(parts)


class ChatDialog(QDialog):
    """Dialog for querying the LLM with optional diff context.

    Usage::

        dialog = ChatDialog(llm_provider, diff_result, impact_report, parent)
        dialog.exec()
    """

    def __init__(
        self,
        llm_provider: LLMProvider | None,
        diff_result: DiffResult | None = None,
        impact_report: ImpactReport | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.llm_provider = llm_provider
        self.diff_result = diff_result
        self.impact_report = impact_report
        self._chat_worker = None
        self._history: list[tuple[str, str]] = []  # (question, response)

        self.setWindowTitle("Interroger le LLM")
        self.resize(800, 600)

        self._build_ui()

        # Disable send button if no LLM provider
        if llm_provider is None:
            self._btn_send.setEnabled(False)
            self._output.setPlainText(
                "Aucun LLM configuré. Ouvrez Settings → LLM Provider pour en configurer un."
            )
            self._input.setEnabled(False)

    def _build_ui(self) -> None:
        """Build the dialog layout."""
        layout = QVBoxLayout(self)

        # --- Context checkbox ---
        self._chk_context = QCheckBox(
            "Inclure le contexte du diff (fichiers modifiés, code, analyse d'impact)"
        )
        self._chk_context.setChecked(True)
        # Disable if no diff result
        if self.diff_result is None:
            self._chk_context.setChecked(False)
            self._chk_context.setEnabled(False)
            self._chk_context.setText(
                "Aucun diff en cours — ouvre un repo et lance un diff d'abord"
            )
        layout.addWidget(self._chk_context)

        # --- Output area (shows responses + history) ---
        self._output = QPlainTextEdit()
        self._output.setReadOnly(True)
        self._output.setPlaceholderText(
            "Les réponses du LLM apparaîtront ici.\n"
            "Tape ta question ci-dessous et clique sur Envoyer."
        )
        self._output.setStyleSheet(
            "QPlainTextEdit { font-family: 'Consolas', monospace; font-size: 13px; }"
        )
        layout.addWidget(self._output, 1)

        # --- Input area ---
        input_label = QLabel("Ta question :")
        layout.addWidget(input_label)

        self._input = QPlainTextEdit()
        self._input.setPlaceholderText(
            "Ex: Quels sont les fichiers les plus risqués ?\n"
            "Ex: Explique-moi le changement dans server.ts\n"
            "Ex: Est-ce que startUi peut casser quelque chose ?\n"
            "Ex: Quels tests devrais-je écrire pour ce changement ?"
        )
        self._input.setMaximumHeight(100)
        self._input.setStyleSheet(
            "QPlainTextEdit { font-family: 'Consolas', monospace; font-size: 13px; }"
        )
        layout.addWidget(self._input)

        # --- Buttons ---
        btn_layout = QHBoxLayout()

        self._btn_send = QPushButton("Envoyer")
        self._btn_send.setFixedHeight(36)
        self._btn_send.setMinimumWidth(120)
        self._btn_send.setStyleSheet(
            "QPushButton { font-size: 14px; font-weight: bold; "
            "background-color: #1a3a4a; color: #49c; border: 1px solid #49c; border-radius: 4px; }"
            "QPushButton:hover { background-color: #2a4a5a; }"
            "QPushButton:disabled { color: #555; border-color: #333; }"
        )
        self._btn_send.clicked.connect(self._on_send)
        btn_layout.addWidget(self._btn_send)

        self._btn_clear = QPushButton("Effacer l'historique")
        self._btn_clear.setFixedHeight(36)
        self._btn_clear.clicked.connect(self._on_clear)
        btn_layout.addWidget(self._btn_clear)

        btn_layout.addStretch()

        # Close button
        self._btn_close = QPushButton("Fermer")
        self._btn_close.setFixedHeight(36)
        self._btn_close.clicked.connect(self.accept)
        btn_layout.addWidget(self._btn_close)

        layout.addLayout(btn_layout)

        # Ctrl+Enter to send
        self._input.keyPressEvent = self._input_key_press  # type: ignore

    def _input_key_press(self, event):
        """Handle Ctrl+Enter in the input area to send the question."""

        if event.key() == Qt.Key.Key_Return and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._on_send()
        else:
            # Call the original keyPressEvent
            QPlainTextEdit.keyPressEvent(self._input, event)  # type: ignore

    # --- Send / receive -------------------------------------------------------

    def _on_send(self) -> None:
        """Send the user's question to the LLM."""
        question = self._input.toPlainText().strip()
        if not question:
            return

        # Build the prompt (with or without context)
        if self._chk_context.isChecked():
            prompt = build_context_prompt(
                question, self.diff_result, self.impact_report
            )
        else:
            prompt = (
                f"{question}\n\nRéponds en français, de manière claire et concise."
            )

        # Show the question in the output
        self._append_to_output("👤 Toi:", question)
        self._append_to_output("⏳ LLM", "Réflexion en cours…")
        self.repaint()

        # Disable send button while working
        self._btn_send.setEnabled(False)
        self._btn_send.setText("En cours…")

        # Launch the worker
        from noregress.ui.workers.chat_worker import ChatWorker

        self._chat_worker = ChatWorker(self.llm_provider, prompt, self)
        self._chat_worker.finished_chat.connect(self._on_response)
        self._chat_worker.error.connect(self._on_error)
        # Free the QThread once its run() has ended (leak prevention)
        self._chat_worker.finished.connect(self._release_chat_worker)
        self._chat_worker.start()

    def _on_response(self, response: str) -> None:
        """Handle the LLM response."""
        self._chat_worker = None
        self._btn_send.setEnabled(True)
        self._btn_send.setText("Envoyer")

        # Remove the "Réflexion en cours…" placeholder and show the response
        # We do this by rewriting the full output
        question = self._input.toPlainText().strip()
        self._history.append((question, response))
        self._refresh_output()

        # Clear the input for the next question
        self._input.clear()
        self._input.setFocus()

    def _on_error(self, error_msg: str) -> None:
        """Handle a chat error."""
        self._chat_worker = None
        self._btn_send.setEnabled(True)
        self._btn_send.setText("Envoyer")
        self._append_to_output("❌ Erreur:", error_msg)

    def _release_chat_worker(self) -> None:
        """Schedule the finished chat QThread for deletion (leak prevention)."""
        worker = self.sender()
        if worker is self._chat_worker:
            self._chat_worker = None
        if worker is not None:
            worker.deleteLater()

    def _on_clear(self) -> None:
        """Clear the chat history."""
        self._history.clear()
        self._output.clear()

    def _append_to_output(self, prefix: str, text: str) -> None:
        """Append a message to the output area."""
        current = self._output.toPlainText()
        if current:
            self._output.setPlainText(f"{current}\n\n{prefix}\n{text}")
        else:
            self._output.setPlainText(f"{prefix}\n{text}")
        # Scroll to bottom
        cursor = self._output.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._output.setTextCursor(cursor)

    def _refresh_output(self) -> None:
        """Rebuild the output from history."""
        parts: list[str] = []
        for q, r in self._history:
            parts.append(f"👤 Toi:\n{q}")
            parts.append(f"🤖 LLM:\n{r}")
        self._output.setPlainText("\n\n".join(parts))
        # Scroll to bottom
        cursor = self._output.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._output.setTextCursor(cursor)

    # --- Cleanup ---------------------------------------------------------------

    def closeEvent(self, event) -> None:
        """Clean up the worker on close."""
        if self._chat_worker is not None and self._chat_worker.isRunning():
            self._chat_worker.quit()
            self._chat_worker.wait(3000)
        super().closeEvent(event)
