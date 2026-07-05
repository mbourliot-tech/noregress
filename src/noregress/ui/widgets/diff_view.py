"""Diff view widget — side-by-side code comparison with line numbers.

A custom widget that displays old and new file versions in two synchronized
panes with:
- Line numbers in a gutter (separate widget, not painted over text)
- Color-coded added/removed/context lines (green/red/grey)
- Synchronized vertical scroll

The gutter is implemented as a separate child widget positioned to the left
of the text viewport, avoiding any overlap between line numbers and code.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QTextBlock
from PySide6.QtWidgets import (
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from noregress.core.diff.models import FileDiff, FileStatus, LineType
from noregress.ui import theme

logger = logging.getLogger(__name__)


def _qcolor(key: str) -> QColor:
    """Couleur de la palette du thème actif (lue au repaint : un simple
    update() suffit après un changement de thème)."""
    return QColor(theme.color(key))

# Fixed gutter width in pixels (enough for 5-digit line numbers + padding)
_GUTTER_WIDTH = 56

# Plafond de lignes affichées par panneau — au-delà, setPlainText gèle l'UI
# (le diff complet reste disponible dans les exports HTML/Markdown).
_MAX_DISPLAY_LINES = 5000


class GutterWidget(QWidget):
    """Separate widget that paints line numbers to the left of the text.

    Positioned as a child of the DiffPane, automatically moved and resized
    when the pane's viewport changes. Never overlaps the text content.
    """

    def __init__(self, parent: DiffPane) -> None:
        super().__init__(parent)
        self._pane = parent
        self._line_numbers: dict[int, str] = {}
        self._line_types: dict[int, LineType] = {}

    def set_data(
        self,
        line_numbers: dict[int, str],
        line_types: dict[int, LineType],
    ) -> None:
        """Set the line number and type data, then repaint."""
        self._line_numbers = line_numbers
        self._line_types = line_types
        self.update()

    def sizeHint(self) -> QSize:
        """Return the preferred gutter width."""
        return QSize(_GUTTER_WIDTH, 0)

    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint the gutter background and line numbers."""
        painter = QPainter(self)
        painter.fillRect(self.rect(), _qcolor("diff.gutter_bg"))

        painter.setFont(self._pane.font())
        block: QTextBlock = self._pane.firstVisibleBlock()

        while block.isValid():
            block_num = block.blockNumber()
            # Get the block's geometry relative to the pane's content
            geo = self._pane.blockBoundingGeometry(block)
            offset = self._pane.contentOffset()
            y = int(geo.translated(offset).top())

            if y > event.rect().bottom():
                break

            height = int(geo.height())
            if y + height < event.rect().top():
                block = block.next()
                continue

            # Draw line number (right-aligned in the gutter, with padding)
            num_text = self._line_numbers.get(block_num, "")
            if num_text:
                painter.setPen(_qcolor("diff.line_num"))
                text_rect = QRect(4, y, _GUTTER_WIDTH - 10, height)
                painter.drawText(
                    text_rect,
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    num_text,
                )

            # Draw colored marker bar on the right edge of the gutter
            line_type = self._line_types.get(block_num)
            if line_type == LineType.ADDED:
                painter.fillRect(
                    QRect(_GUTTER_WIDTH - 3, y, 3, height),
                    _qcolor("diff.added_marker"),
                )
            elif line_type == LineType.REMOVED:
                painter.fillRect(
                    QRect(_GUTTER_WIDTH - 3, y, 3, height),
                    _qcolor("diff.removed_marker"),
                )

            block = block.next()

        painter.end()


class DiffPane(QPlainTextEdit):
    """A single pane in the side-by-side diff view.

    Extends QPlainTextEdit with:
    - A separate GutterWidget for line numbers (no text overlap)
    - Line-type background coloring (added/removed/context)
    - Synchronized vertical scroll with the other pane
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        # Enable scroll bars explicitly
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        # Monospace font
        font = QFont("Consolas", 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setFamily("Consolas")
        self.setFont(font)

        # Line type data for background coloring
        self._line_types: dict[int, LineType] = {}
        self._line_numbers: dict[int, str] = {}

        # Hide cursor (read-only view)
        self.setCursorWidth(0)

        # Sync target
        self._sync_target: DiffPane | None = None

        # Reserve space for the gutter on the left
        self.setViewportMargins(_GUTTER_WIDTH, 0, 0, 0)

        # Create the gutter as a child widget
        self._gutter = GutterWidget(self)
        self._gutter.setGeometry(0, 0, _GUTTER_WIDTH, self.viewport().height())

        # Update gutter on scroll / edit / resize
        self.updateRequest.connect(self._on_update_request)

    def set_line_data(
        self, line_types: dict[int, LineType], line_numbers: dict[int, str]
    ) -> None:
        """Set the line type and number data for coloring and gutter display."""
        self._line_types = line_types
        self._line_numbers = line_numbers
        self._gutter.set_data(line_numbers, line_types)
        self.viewport().update()

    def set_sync_target(self, other: DiffPane) -> None:
        """Set the pane to synchronize vertical scroll with."""
        self._sync_target = other

    # --- Painting ------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint line backgrounds (added/removed/context), then the text."""
        # Paint line-type backgrounds BEFORE the text
        painter = QPainter(self.viewport())
        block: QTextBlock = self.firstVisibleBlock()

        while block.isValid():
            block_num = block.blockNumber()
            rect = self.blockBoundingGeometry(block).translated(
                self.contentOffset()
            ).toRect()

            if not block.isVisible() or rect.top() > event.rect().bottom():
                block = block.next()
                continue

            if rect.bottom() < event.rect().top():
                block = block.next()
                continue

            line_type = self._line_types.get(block_num)
            if line_type == LineType.ADDED:
                painter.fillRect(rect, _qcolor("diff.added_bg"))
            elif line_type == LineType.REMOVED:
                painter.fillRect(rect, _qcolor("diff.removed_bg"))
            # Context lines use the default QPlainTextEdit background — skip

            block = block.next()

        painter.end()

        # Paint the text (parent handles this, respecting viewport margins)
        super().paintEvent(event)

    # --- Gutter updates -------------------------------------------------------

    def _on_update_request(self, rect: QRect, dy: int) -> None:
        """Update the gutter when the viewport scrolls or content changes."""
        if dy:
            # Scrolled — move the gutter content
            self._gutter.scroll(0, dy)
        else:
            # Content changed — full repaint of the gutter area
            self._gutter.update(0, rect.y(), _GUTTER_WIDTH, rect.height())

        # Always update the gutter geometry to match the viewport
        self._update_gutter_geometry()

    def _update_gutter_geometry(self) -> None:
        """Position the gutter to match the viewport height."""
        vp = self.viewport()
        self._gutter.setGeometry(0, 0, _GUTTER_WIDTH, vp.height())

    def resizeEvent(self, event) -> None:
        """Ensure gutter repaints and repositions on resize."""
        super().resizeEvent(event)
        self._update_gutter_geometry()
        self.viewport().update()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        """Synchronize scroll with the linked pane."""
        super().scrollContentsBy(dx, dy)
        self._gutter.update()
        if self._sync_target is not None:
            target_bar = self._sync_target.verticalScrollBar()
            target_bar.setValue(self.verticalScrollBar().value())
            self._sync_target.viewport().update()
            self._sync_target._gutter.update()


class DiffView(QWidget):
    """Side-by-side diff view widget with synchronized scrolling.

    Displays two DiffPanes (old left, new right) in a horizontal splitter.
    Call ``display()`` with a FileDiff to populate both panes.
    """

    file_clicked = Signal(str)  # Emitted with the file path

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        """Build the splitter with two diff panes."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.pane_old = DiffPane()
        self.pane_new = DiffPane()

        # Synchronize scrolling (both directions)
        self.pane_old.set_sync_target(self.pane_new)
        self.pane_new.set_sync_target(self.pane_old)

        splitter.addWidget(self.pane_old)
        splitter.addWidget(self.pane_new)
        splitter.setSizes([500, 500])

        layout.addWidget(splitter)

    def refresh_theme(self) -> None:
        """Repaint both panes after a theme change (colors are read at paint)."""
        for pane in (self.pane_old, self.pane_new):
            pane.viewport().update()
            pane._gutter.update()

    def display(self, file_diff: FileDiff) -> None:
        """Populate both panes with the diff data.

        The panes are built from the diff hunks only — the full file
        contents are never needed (fetching them froze the UI on large
        files, for data that was ultimately ignored).
        """
        old_lines, old_types, old_nums = self._build_pane_data(file_diff, "old")
        new_lines, new_types, new_nums = self._build_pane_data(file_diff, "new")

        old_lines = self._cap_lines(old_lines, old_types, old_nums)
        new_lines = self._cap_lines(new_lines, new_types, new_nums)

        self.pane_old.setPlainText("\n".join(old_lines))
        self.pane_new.setPlainText("\n".join(new_lines))

        self.pane_old.set_line_data(old_types, old_nums)
        self.pane_new.set_line_data(new_types, new_nums)

    @staticmethod
    def _cap_lines(
        lines: list[str],
        line_types: dict[int, LineType],
        line_numbers: dict[int, str],
    ) -> list[str]:
        """Plafonne les lignes affichées et signale la troncature."""
        if len(lines) <= _MAX_DISPLAY_LINES:
            return lines
        hidden = len(lines) - _MAX_DISPLAY_LINES
        capped = lines[:_MAX_DISPLAY_LINES]
        capped.append(
            f"… diff tronqué à l'affichage ({hidden} ligne(s) masquée(s)) — "
            f"le diff complet est dans les exports HTML/Markdown"
        )
        line_types[_MAX_DISPLAY_LINES] = LineType.CONTEXT
        line_numbers[_MAX_DISPLAY_LINES] = ""
        return capped

    def _build_pane_data(
        self, file_diff: FileDiff, side: str
    ) -> tuple[list[str], dict[int, LineType], dict[int, str]]:
        """Build the text lines, line types, and line numbers for one pane.

        For files with no hunks (added/deleted), shows a placeholder message.
        """
        lines: list[str] = []
        line_types: dict[int, LineType] = {}
        line_numbers: dict[int, str] = {}

        if not file_diff.hunks:
            if file_diff.status == FileStatus.ADDED and side == "old":
                lines.append("(fichier ajouté — pas d'ancienne version)")
                line_types[0] = LineType.CONTEXT
                line_numbers[0] = ""
            elif file_diff.status == FileStatus.DELETED and side == "new":
                lines.append("(fichier supprimé — pas de nouvelle version)")
                line_types[0] = LineType.CONTEXT
                line_numbers[0] = ""
            elif file_diff.status == FileStatus.MODIFIED:
                lines.append("(fichier binaire ou aucun changement textuel)")
                line_types[0] = LineType.CONTEXT
                line_numbers[0] = ""
            return lines, line_types, line_numbers

        # Build lines from hunks
        for hunk in file_diff.hunks:
            for line in hunk.lines:
                if side == "old":
                    if line.line_type in (LineType.CONTEXT, LineType.REMOVED):
                        block_num = len(lines)
                        lines.append(line.content)
                        line_types[block_num] = line.line_type
                        line_numbers[block_num] = str(line.old_number) if line.old_number else ""
                else:  # new
                    if line.line_type in (LineType.CONTEXT, LineType.ADDED):
                        block_num = len(lines)
                        lines.append(line.content)
                        line_types[block_num] = line.line_type
                        line_numbers[block_num] = str(line.new_number) if line.new_number else ""

        return lines, line_types, line_numbers

    def clear(self) -> None:
        """Clear both panes."""
        self.pane_old.clear()
        self.pane_new.clear()
        self.pane_old.set_line_data({}, {})
        self.pane_new.set_line_data({}, {})
