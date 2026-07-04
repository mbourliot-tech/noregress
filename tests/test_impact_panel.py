"""Tests for ImpactItemWidget — adopted from noregress's own report.

Ces tests ont été suggérés par l'analyse d'impact de noregress sur son
propre diff (symbole ImpactItemWidget modifié et jamais exécuté pendant
les tests) : l'outil a désigné le trou de couverture et proposé de quoi
le combler. Premier test de widget Qt du projet (pytest-qt).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel

from noregress.core.impact.analyzer import ImpactItem, Severity
from noregress.ui.widgets.impact_panel import ImpactItemWidget


def _item(**kwargs) -> ImpactItem:
    return ImpactItem(
        severity=Severity.INFO,
        file_path="foo.py",
        symbol_name="helper",
        symbol_kind="function",
        change_type="body_changed",
        summary="corps modifié",
        **kwargs,
    )


def _labels(widget) -> list[QLabel]:
    return widget.findChildren(QLabel)


class TestImpactItemWidget:
    def test_affiche_suggested_tests(self, qtbot):
        widget = ImpactItemWidget(_item(
            suggested_tests=["test_x\ndef test_x(): assert f(1) == 2"],
        ))
        qtbot.addWidget(widget)

        texts = [label.text() for label in _labels(widget)]
        assert any("Tests suggérés" in t for t in texts)
        assert any("def test_x()" in t for t in texts)

    def test_sans_suggested_tests_pas_de_section(self, qtbot):
        widget = ImpactItemWidget(_item(suggested_tests=[]))
        qtbot.addWidget(widget)

        texts = [label.text() for label in _labels(widget)]
        assert not any("Tests suggérés" in t for t in texts)

    def test_snippet_avec_chevrons_rendu_litteral(self, qtbot):
        # Un snippet contenant du pseudo-HTML ne doit pas être interprété
        snippet = "test_generics\nassert isinstance(x, List<String>) and a < b"
        widget = ImpactItemWidget(_item(suggested_tests=[snippet]))
        qtbot.addWidget(widget)

        matching = [label for label in _labels(widget) if "a < b" in label.text()]
        assert matching, "le snippet doit être affiché tel quel"
        assert matching[0].textFormat() == Qt.TextFormat.PlainText

    def test_manual_checks_rendu_litteral(self, qtbot):
        widget = ImpactItemWidget(_item(
            manual_checks=["Vérifier que montant < 0 est rejeté"],
        ))
        qtbot.addWidget(widget)

        matching = [
            label for label in _labels(widget) if "montant < 0" in label.text()
        ]
        assert matching
        assert matching[0].textFormat() == Qt.TextFormat.PlainText

    def test_badge_jamais_execute(self, qtbot):
        widget = ImpactItemWidget(_item(executed=False))
        qtbot.addWidget(widget)

        texts = [label.text() for label in _labels(widget)]
        assert any("Jamais exécuté" in t for t in texts)
