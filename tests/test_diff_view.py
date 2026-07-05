"""Tests for DiffView — plafond d'affichage des gros diffs.

Le rendu peinture (gutter, couleurs) reste couvert par le smoke test manuel ;
ici on vérifie que display() ne pousse jamais un texte démesuré dans les
QPlainTextEdit (gel de l'UI) et que la troncature est signalée.
"""

from __future__ import annotations

from noregress.core.diff.models import (
    DiffHunk,
    DiffLine,
    FileDiff,
    FileStatus,
    LineType,
)
from noregress.ui.widgets.diff_view import _MAX_DISPLAY_LINES, DiffView


def _big_file_diff(line_count: int) -> FileDiff:
    fd = FileDiff(path="huge.py", status=FileStatus.MODIFIED)
    hunk = DiffHunk(old_start=1, old_count=line_count, new_start=1, new_count=line_count)
    for i in range(line_count):
        hunk.lines.append(DiffLine(LineType.CONTEXT, i + 1, i + 1, f"line {i}"))
    fd.hunks.append(hunk)
    return fd


class TestDisplayCap:
    def test_small_diff_is_not_truncated(self, qtbot):
        view = DiffView()
        qtbot.addWidget(view)

        view.display(_big_file_diff(50))

        assert view.pane_old.blockCount() == 50
        assert "tronqué" not in view.pane_old.toPlainText()

    def test_huge_diff_is_capped_with_notice(self, qtbot):
        view = DiffView()
        qtbot.addWidget(view)

        view.display(_big_file_diff(_MAX_DISPLAY_LINES + 500))

        # Plafond + 1 ligne d'avertissement
        assert view.pane_old.blockCount() == _MAX_DISPLAY_LINES + 1
        assert view.pane_new.blockCount() == _MAX_DISPLAY_LINES + 1
        last_line = view.pane_old.toPlainText().splitlines()[-1]
        assert "tronqué" in last_line
        assert "500" in last_line
