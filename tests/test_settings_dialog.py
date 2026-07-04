"""Tests for the settings dialog — must fit on small screens."""

from __future__ import annotations

from noregress.config.settings import Settings
from noregress.ui.widgets.settings_dialog import SettingsDialog


class TestSettingsDialogGeometry:
    def test_minimum_height_fits_small_screens(self, qtbot):
        """Les onglets scrollables ne doivent plus dicter la taille du dialogue.

        Avant correction, l'onglet LLM imposait > 900 px de hauteur minimale,
        d'où le recalage forcé par Windows ("Unable to set geometry").
        """
        dialog = SettingsDialog(Settings())
        qtbot.addWidget(dialog)

        assert dialog.minimumSizeHint().height() < 700

    def test_dialog_builds_and_loads_defaults(self, qtbot):
        dialog = SettingsDialog(Settings())
        qtbot.addWidget(dialog)

        assert dialog.combo_provider.count() > 0
