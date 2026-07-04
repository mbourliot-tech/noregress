"""Impact panel widget — displays side-effect analysis results.

Shows impact items grouped by severity (critical / warning / info) with
color-coded entries. Each item is a custom widget (not a QListWidgetItem)
inside a QScrollArea, which properly handles multi-line content and scrolling.

Clicking an item navigates to the corresponding file in the diff view.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from noregress.core.impact.analyzer import ImpactItem, ImpactReport, Verdict
from noregress.ui import theme


def _verdict_bg(v: Verdict) -> str:
    """Fond du cadre d'un item selon son verdict, dans le thème actif."""
    keys = {
        Verdict.REGRESSION: "impact.verdict_regression_bg",
        Verdict.RISK: "impact.verdict_risk_bg",
        Verdict.SAFE: "impact.verdict_safe_bg",
        Verdict.UNDETERMINED: "impact.verdict_undetermined_bg",
    }
    return theme.color(keys.get(v, "impact.verdict_undetermined_bg"))


class ImpactItemWidget(QFrame):
    """A single impact item displayed as a framed widget.

    Shows the verdict, symbol name, file path, summary, LLM reasoning,
    and recommendations — all in a scrollable parent.
    """

    def __init__(self, item: ImpactItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._item = item
        self._build_ui(item)

    def _build_ui(self, item: ImpactItem) -> None:
        """Build the item layout."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        # Colors based on verdict
        v = item.verdict
        bg = _verdict_bg(v)
        border_color = v.color
        frame_border = theme.color("impact.border")

        self.setStyleSheet(f"""
            ImpactItemWidget {{
                background-color: {bg};
                border-left: 4px solid {border_color};
                border-top: 1px solid {frame_border};
                border-right: 1px solid {frame_border};
                border-bottom: 1px solid {frame_border};
                border-radius: 3px;
            }}
        """)

        # --- Title line: [VERDICT] kind 'name' — change_type ---
        title = QLabel(
            f"<b>[{v.label}]</b> {item.symbol_kind} "
            f"<b>'{item.symbol_name}'</b> — {item.change_type}"
        )
        title.setStyleSheet(f"color: {border_color}; font-size: 12px;")
        title.setWordWrap(True)
        layout.addWidget(title)

        # --- File path ---
        file_label = QLabel(f"📁 {item.file_path}")
        file_label.setStyleSheet(
            f"color: {theme.color('impact.muted')}; font-size: 11px; font-family: monospace;"
        )
        layout.addWidget(file_label)

        # --- Execution trace warning ---
        if item.executed is False:
            not_run = QLabel(
                "⚠️ Jamais exécuté pendant vos tests — une régression ici "
                "passerait inaperçue"
            )
            not_run.setWordWrap(True)
            not_run.setStyleSheet(
                "color: #e44444; font-size: 11px; font-weight: bold; "
                "background-color: rgba(228,68,68,0.12); border-radius: 3px; "
                "padding: 4px;"
            )
            layout.addWidget(not_run)

        # --- Summary ---
        summary = QLabel(item.summary)
        summary.setWordWrap(True)
        summary.setStyleSheet(f"color: {theme.color('impact.text')}; font-size: 12px;")
        layout.addWidget(summary)

        # --- Affected locations ---
        if item.affected_locations:
            loc_text = "📍 " + ", ".join(item.affected_locations[:5])
            if len(item.affected_locations) > 5:
                loc_text += f" (+{len(item.affected_locations) - 5} autres)"
            if item.references_truncated:
                loc_text += " — liste tronquée, d'autres références existent"
            loc_label = QLabel(loc_text)
            loc_label.setWordWrap(True)
            loc_label.setStyleSheet(
                f"color: {theme.color('impact.refs')}; font-size: 11px; font-family: monospace;"
            )
            layout.addWidget(loc_label)

        # --- Transitive call chains ---
        if item.call_chains:
            chain_text = "\n".join(f"↖ {c}" for c in item.call_chains[:5])
            if len(item.call_chains) > 5:
                chain_text += f"\n… (+{len(item.call_chains) - 5} chaînes)"
            chain_label = QLabel(chain_text)
            chain_label.setWordWrap(True)
            chain_label.setTextFormat(Qt.TextFormat.PlainText)
            chain_label.setStyleSheet(
                f"color: {theme.color('impact.chains')}; font-size: 11px; font-family: monospace;"
            )
            layout.addWidget(chain_label)

        # --- LLM reasoning ---
        if item.llm_reasoning:
            reasoning = QLabel(item.llm_reasoning)
            reasoning.setWordWrap(True)
            reasoning.setStyleSheet(
                f"color: {theme.color('impact.reasoning')}; font-size: 11px; "
                "font-style: italic; background-color: rgba(0,0,0,0.1); "
                "border-radius: 3px; padding: 6px;"
            )
            layout.addWidget(reasoning)

        # --- Recommendations ---
        if item.recommendations:
            rec_title = QLabel("💡 Recommandations:")
            rec_title.setStyleSheet("color: #e88000; font-size: 11px; font-weight: bold;")
            layout.addWidget(rec_title)
            for rec in item.recommendations:
                rec_label = QLabel(f"• {rec}")
                rec_label.setWordWrap(True)
                rec_label.setStyleSheet(
                    f"color: {theme.color('impact.text_strong')}; font-size: 11px; padding-left: 12px;"
                )
                layout.addWidget(rec_label)

        # --- Manual test checklist (plan de recette) ---
        if item.manual_checks:
            checks_title = QLabel("🧪 Plan de recette (tests manuels):")
            checks_title.setStyleSheet(
                f"color: {theme.color('impact.info')}; font-size: 11px; font-weight: bold;"
            )
            layout.addWidget(checks_title)
            for check in item.manual_checks:
                check_label = QLabel(f"☐ {check}")
                # Texte LLM affiché tel quel — jamais interprété comme du HTML
                check_label.setTextFormat(Qt.TextFormat.PlainText)
                check_label.setWordWrap(True)
                check_label.setStyleSheet(
                    f"color: {theme.color('impact.text_strong')}; font-size: 11px; padding-left: 12px;"
                )
                layout.addWidget(check_label)

        # --- Suggested automated tests (never-executed symbols) ---
        if item.suggested_tests:
            sugg_title = QLabel("🧷 Tests suggérés (symbole jamais exécuté — trou de couverture):")
            sugg_title.setStyleSheet("color: #e44444; font-size: 11px; font-weight: bold;")
            layout.addWidget(sugg_title)
            for snippet in item.suggested_tests:
                snippet_label = QLabel(snippet)
                # Du code (`assert x < y`, generics `List<String>`) serait
                # corrompu par l'auto-détection rich text de QLabel
                snippet_label.setTextFormat(Qt.TextFormat.PlainText)
                snippet_label.setWordWrap(True)
                snippet_label.setTextInteractionFlags(
                    Qt.TextInteractionFlag.TextSelectableByMouse
                )
                snippet_label.setStyleSheet(
                    f"color: {theme.color('impact.text_strong')}; font-size: 11px; "
                    "font-family: monospace; background-color: rgba(0,0,0,0.15); "
                    "border-radius: 3px; padding: 6px;"
                )
                layout.addWidget(snippet_label)

        # --- Navigate button ---
        btn = QPushButton(f"→ Voir {item.file_path}")
        btn.setFixedHeight(24)
        btn.setStyleSheet(
            f"QPushButton {{ font-size: 11px; background-color: {theme.color('impact.badge_bg')}; "
            f"border: 1px solid {theme.color('impact.border')}; border-radius: 3px; padding: 2px 8px; }}"
            f"QPushButton:hover {{ border-color: {theme.color('impact.accent')}; }}"
        )
        btn.clicked.connect(lambda: self.parent_panel_navigate())
        layout.addWidget(btn)

    def parent_panel_navigate(self) -> None:
        """Emit navigation request via the parent panel's signal."""
        parent = self.parent()
        while parent is not None:
            if isinstance(parent, ImpactPanel):
                parent.item_activated.emit(self._item.file_path)
                return
            parent = parent.parent()


class ImpactPanel(QWidget):
    """Right-side panel displaying impact analysis results.

    Uses a QScrollArea with custom ImpactItemWidget children for proper
    scrolling of multi-line content.

    Signal ``item_activated`` is emitted with the file path when the user
    clicks an impact item's navigation button.
    """

    item_activated = Signal(str)  # file_path

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._report: ImpactReport | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        """Build the panel: verdict banner + scroll area with items."""
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        # --- Fixed header area (not scrolled) ---
        header_widget = QWidget()
        header_layout = QVBoxLayout(header_widget)
        header_layout.setContentsMargins(6, 6, 6, 6)
        header_layout.setSpacing(4)

        # Verdict banner
        self.verdict_label = QLabel("")
        self.verdict_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.verdict_label.setFixedHeight(44)
        self.verdict_label.setStyleSheet(
            f"font-size: 16px; font-weight: bold; border-radius: 6px; "
            f"background-color: {theme.color('impact.badge_bg')}; "
            f"color: {theme.color('impact.muted')}; padding: 8px;"
        )
        header_layout.addWidget(self.verdict_label)

        # Header
        self.header_label = QLabel("Analyse d'impact")
        self.header_label.setStyleSheet("font-weight: bold; font-size: 13px; padding: 2px;")
        header_layout.addWidget(self.header_label)

        # Summary
        self.summary_label = QLabel("Aucune analyse lancée.")
        self.summary_label.setStyleSheet(
            f"color: {theme.color('impact.muted')}; font-size: 11px; padding: 2px;"
        )
        self.summary_label.setWordWrap(True)
        header_layout.addWidget(self.summary_label)

        outer_layout.addWidget(header_widget)

        # --- Scrollable items area ---
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet("QScrollArea { background-color: transparent; }")

        # Container widget inside the scroll area
        self._items_container = QWidget()
        self._items_layout = QVBoxLayout(self._items_container)
        self._items_layout.setContentsMargins(6, 6, 6, 6)
        self._items_layout.setSpacing(8)
        self._items_layout.addStretch()  # Push items to the top
        self._scroll.setWidget(self._items_container)

        outer_layout.addWidget(self._scroll, 1)

    # --- Public API -----------------------------------------------------------

    def set_report(self, report: ImpactReport) -> None:
        """Populate the panel with an ImpactReport."""
        self._report = report
        self._populate_items(report)
        self._update_summary(report)

    def show_loading(
        self, message: str, current: int = 0, total: int = 0
    ) -> None:
        """Show a loading state with a message and optional progress."""
        self._clear_items()

        if total > 0:
            pct = int(current / total * 100) if total > 0 else 0
            self.verdict_label.setText(f"Analyse en cours… {current}/{total} ({pct}%)")
        else:
            self.verdict_label.setText("Analyse en cours…")

        self.verdict_label.setStyleSheet(
            f"font-size: 16px; font-weight: bold; border-radius: 6px; "
            f"background-color: {theme.color('impact.info_bg')}; "
            f"color: {theme.color('impact.info')}; "
            f"border: 2px solid {theme.color('impact.info')}; padding: 8px;"
        )
        self.header_label.setText(message)
        self.summary_label.setText("")

    def clear(self) -> None:
        """Clear all results."""
        self._report = None
        self._clear_items()
        self.summary_label.setText("Aucune analyse lancée.")
        self.header_label.setText("Analyse d'impact")
        self.verdict_label.setText("")
        self.verdict_label.setStyleSheet(
            f"font-size: 16px; font-weight: bold; border-radius: 6px; "
            f"background-color: {theme.color('impact.badge_bg')}; "
            f"color: {theme.color('impact.muted')}; padding: 8px;"
        )

    def is_empty(self) -> bool:
        """Return True if no impact items are displayed."""
        return self._report is None or len(self._report.items) == 0

    # --- Internal -------------------------------------------------------------

    def _clear_items(self) -> None:
        """Remove all item widgets from the scroll area."""
        while self._items_layout.count() > 1:
            child = self._items_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

    def _populate_items(self, report: ImpactReport) -> None:
        """Create ImpactItemWidget for each item and add to the scroll area."""
        self._clear_items()

        # Sort: REGRESSION first, then RISK, then UNDETERMINED, then SAFE
        verdict_order = {
            Verdict.REGRESSION: 0,
            Verdict.RISK: 1,
            Verdict.UNDETERMINED: 2,
            Verdict.SAFE: 3,
        }
        # Never-executed symbols first: that's where regressions that
        # survived the tests hide.
        sorted_items = sorted(
            report.items,
            key=lambda i: (
                i.executed is not False,
                verdict_order.get(i.verdict, 99),
                i.symbol_name,
            ),
        )

        for item in sorted_items:
            widget = ImpactItemWidget(item, self._items_container)
            self._items_layout.insertWidget(self._items_layout.count() - 1, widget)

    def _update_summary(self, report: ImpactReport) -> None:
        """Update the verdict banner and summary label."""
        verdict = report.global_verdict
        color = verdict.color
        rgba = verdict.rgba_bg
        self.verdict_label.setText(verdict.label)
        self.verdict_label.setStyleSheet(
            f"font-size: 16px; font-weight: bold; border-radius: 6px; "
            f"background-color: {rgba}; color: {color}; "
            f"border: 2px solid {color}; padding: 8px;"
        )

        v_counts = report.verdict_counts
        if not report.items:
            self.summary_label.setText("Aucun effet de bord détecté.")
            self.header_label.setText("Analyse d'impact — RAS")
            return

        v_parts = []
        for v in [Verdict.REGRESSION, Verdict.RISK, Verdict.SAFE, Verdict.UNDETERMINED]:
            count = v_counts.get(v.value, 0)
            if count > 0:
                v_parts.append(f'<span style="color:{v.color}">{v.label}: {count}</span>')
        summary = "  |  ".join(v_parts)
        if report.coverage_summary:
            summary = (
                f'<span style="color:#e44444"><b>{report.coverage_summary}</b></span>'
                f"<br>{summary}"
            )
        self.summary_label.setText(summary)

        total = len(report.items)
        self.header_label.setText(f"Analyse d'impact — {total} élément(s)")
