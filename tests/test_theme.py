"""Tests for the theme palette and the UI pieces that depend on it."""

from __future__ import annotations

import pytest

from noregress.core.diff.models import (
    DiffHunk,
    DiffLine,
    FileDiff,
    FileStatus,
    LineType,
)
from noregress.ui import theme


@pytest.fixture(autouse=True)
def _reset_theme():
    yield
    theme.set_theme("dark")


class TestPalette:
    def test_dark_and_light_have_the_same_keys(self):
        # Une clé présente dans un seul thème = KeyError garanti à la bascule
        assert set(theme._DARK) == set(theme._LIGHT)

    def test_set_theme_switches_colors(self):
        theme.set_theme("dark")
        dark = theme.color("diff.added_bg")
        theme.set_theme("light")
        light = theme.color("diff.added_bg")

        assert dark != light

    def test_unknown_theme_falls_back_to_dark(self):
        theme.set_theme("fuchsia")
        assert theme.color("diff.added_bg") == theme._DARK["diff.added_bg"]

    def test_unknown_key_raises(self):
        with pytest.raises(KeyError):
            theme.color("nonexistent.key")


def _file_diff_with_hunk() -> FileDiff:
    fd = FileDiff(path="mod.py", status=FileStatus.MODIFIED)
    fd.hunks.append(DiffHunk(
        old_start=1, old_count=1, new_start=1, new_count=1,
        lines=[
            DiffLine(line_type=LineType.REMOVED, old_number=1, new_number=None, content="x = 1"),
            DiffLine(line_type=LineType.ADDED, old_number=None, new_number=1, content="x = 2"),
        ],
    ))
    return fd


class TestDiffViewDisplay:
    def test_display_builds_panes_from_hunks_only(self, qtbot):
        """display() ne prend plus les contenus complets — les hunks suffisent."""
        from noregress.ui.widgets.diff_view import DiffView

        view = DiffView()
        qtbot.addWidget(view)
        view.display(_file_diff_with_hunk())

        assert "x = 1" in view.pane_old.toPlainText()
        assert "x = 2" in view.pane_new.toPlainText()

    def test_refresh_theme_does_not_crash(self, qtbot):
        from noregress.ui.widgets.diff_view import DiffView

        view = DiffView()
        qtbot.addWidget(view)
        view.display(_file_diff_with_hunk())

        theme.set_theme("light")
        view.refresh_theme()


class TestHealthCheckWorker:
    def test_worker_reports_provider_result(self, qtbot, monkeypatch):
        from noregress.llm import factory
        from noregress.ui.workers.health_worker import HealthCheckWorker

        class _Provider:
            def health_check(self):
                return True

        monkeypatch.setattr(factory, "create_provider", lambda cfg: _Provider())

        worker = HealthCheckWorker(config=None)
        with qtbot.waitSignal(worker.result, timeout=5000) as blocker:
            worker.start()

        assert blocker.args == [True, ""]

    def test_worker_reports_exception_as_message(self, qtbot, monkeypatch):
        from noregress.llm import factory
        from noregress.ui.workers.health_worker import HealthCheckWorker

        def _boom(cfg):
            raise RuntimeError("clé invalide")

        monkeypatch.setattr(factory, "create_provider", _boom)

        worker = HealthCheckWorker(config=None)
        with qtbot.waitSignal(worker.result, timeout=5000) as blocker:
            worker.start()

        assert blocker.args[0] is False
        assert "clé invalide" in blocker.args[1]
