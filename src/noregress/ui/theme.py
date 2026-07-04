"""Palette dépendante du thème pour les widgets qui codent leurs couleurs.

Le thème sombre est appliqué par une feuille de style globale (MainWindow),
mais plusieurs widgets peignent (QPainter) ou stylent (setStyleSheet local)
des couleurs en dur : en thème clair elles restaient sombres et illisibles.
Ce module centralise les deux variantes ; MainWindow appelle ``set_theme()``
avant d'appliquer sa feuille de style, les widgets lisent ``color()`` à la
construction ou au repaint.
"""

from __future__ import annotations

_DARK: dict[str, str] = {
    # Diff view
    "diff.added_bg": "#2d4a2d",
    "diff.removed_bg": "#4a2d2d",
    "diff.added_marker": "#4a9",
    "diff.removed_marker": "#e44",
    "diff.gutter_bg": "#2d2d30",
    "diff.line_num": "#858585",
    # Impact panel
    "impact.verdict_regression_bg": "#4a2d2d",
    "impact.verdict_risk_bg": "#4a3a1a",
    "impact.verdict_safe_bg": "#2d4a2d",
    "impact.verdict_undetermined_bg": "#1a3a5a",
    "impact.border": "#3c3c3c",
    "impact.text": "#ccc",
    "impact.text_strong": "#ddd",
    "impact.muted": "#888",
    "impact.refs": "#88aacc",
    "impact.chains": "#aa99cc",
    "impact.reasoning": "#aaa",
    "impact.badge_bg": "#2d2d30",
    "impact.accent": "#007acc",
    "impact.info": "#6bb6ff",
    "impact.info_bg": "#1a3a5a",
    # Ref selector
    "refsel.a_bg": "#2d4a2d",
    "refsel.a_fg": "#4a9",
    "refsel.a_hover": "#3d5a3d",
    "refsel.b_bg": "#1a3a4a",
    "refsel.b_fg": "#49c",
    "refsel.b_hover": "#2a4a5a",
    "refsel.disabled_fg": "#555",
    "refsel.disabled_border": "#333",
    "refsel.muted": "#888",
}

_LIGHT: dict[str, str] = {
    # Diff view
    "diff.added_bg": "#ddf4dd",
    "diff.removed_bg": "#f8dcdc",
    "diff.added_marker": "#2a8a5a",
    "diff.removed_marker": "#c33",
    "diff.gutter_bg": "#f0f0f0",
    "diff.line_num": "#888",
    # Impact panel
    "impact.verdict_regression_bg": "#f8dcdc",
    "impact.verdict_risk_bg": "#f5e6c8",
    "impact.verdict_safe_bg": "#dcf0dc",
    "impact.verdict_undetermined_bg": "#dce8f5",
    "impact.border": "#c8c8c8",
    "impact.text": "#333",
    "impact.text_strong": "#222",
    "impact.muted": "#777",
    "impact.refs": "#3a6a9c",
    "impact.chains": "#7a5aa0",
    "impact.reasoning": "#666",
    "impact.badge_bg": "#eaeaea",
    "impact.accent": "#007acc",
    "impact.info": "#1a6ac0",
    "impact.info_bg": "#dce8f8",
    # Ref selector
    "refsel.a_bg": "#dcf0dc",
    "refsel.a_fg": "#1a7a4a",
    "refsel.a_hover": "#cbe6cb",
    "refsel.b_bg": "#d8eaf5",
    "refsel.b_fg": "#1a6a9c",
    "refsel.b_hover": "#c6dfee",
    "refsel.disabled_fg": "#aaa",
    "refsel.disabled_border": "#ccc",
    "refsel.muted": "#777",
}

_current: dict[str, str] = _DARK


def set_theme(name: str) -> None:
    """Sélectionne la palette active ("dark" ou "light" ; défaut : sombre)."""
    global _current
    _current = _LIGHT if name == "light" else _DARK


def color(key: str) -> str:
    """Couleur hexadécimale de la palette active. KeyError si clé inconnue."""
    return _current[key]


# Feuille de style globale du thème sombre (le clair = style système Qt).
_DARK_STYLESHEET = """
    QMainWindow { background-color: #1e1e1e; }
    QWidget { color: #d4d4d4; }
    QTreeView { background-color: #252526; border: none; }
    QPlainTextEdit { background-color: #1e1e1e; border: 1px solid #3c3c3c; }
    QListWidget { background-color: #252526; border: none; }
    QToolBar { background-color: #2d2d30; border: none; spacing: 4px; padding: 4px; }
    QToolBar QToolButton { padding: 4px 8px; border-radius: 3px; }
    QToolBar QToolButton:hover { background-color: #3c3c3c; }
    QStatusBar { background-color: #007acc; color: white; }
    QLabel { color: #d4d4d4; }
    QMenu { background-color: #252526; border: 1px solid #3c3c3c; padding: 4px; }
    QMenu::item { padding: 6px 24px; border-radius: 3px; }
    QMenu::item:selected { background-color: #3784cc; }
    QMenu::separator { height: 1px; background: #3c3c3c; margin: 4px 8px; }
    QProgressBar { background-color: #2d2d30; border: 1px solid #3c3c3c; border-radius: 2px; }
    QProgressBar::chunk { background-color: #007acc; border-radius: 2px; }
    QGroupBox { border: 1px solid #3c3c3c; border-radius: 4px; margin-top: 8px; padding-top: 8px; }
    QGroupBox::title { color: #888; }
    QRadioButton { padding: 2px; }
    QRadioButton::indicator { width: 14px; height: 14px; }
    QRadioButton::indicator:checked { background-color: #007acc; border-radius: 7px; }
    QCheckBox { spacing: 6px; }
    QCheckBox::indicator { width: 14px; height: 14px; border-radius: 2px; }
    QCheckBox::indicator:checked { background-color: #007acc; border: 1px solid #007acc; }
    QComboBox { background-color: #2d2d30; border: 1px solid #3c3c3c; border-radius: 3px; padding: 4px 8px; }
    QComboBox:hover { border-color: #007acc; }
    QComboBox::drop-down { border: none; width: 20px; }
    QLineEdit { background-color: #2d2d30; border: 1px solid #3c3c3c; border-radius: 3px; padding: 4px 8px; }
    QLineEdit:focus { border-color: #007acc; }
    QSpinBox, QDoubleSpinBox { background-color: #2d2d30; border: 1px solid #3c3c3c; border-radius: 3px; padding: 2px 4px; }
    QPushButton { background-color: #2d2d30; border: 1px solid #3c3c3c; border-radius: 3px; padding: 6px 16px; }
    QPushButton:hover { background-color: #3c3c3c; border-color: #007acc; }
    QPushButton:pressed { background-color: #007acc; }
    QPushButton:disabled { color: #555; border-color: #333; }

    /* Dock widgets — professional IDE look */
    QDockWidget {
        titlebar-close-icon: none;
        titlebar-normal-icon: none;
    }
    QDockWidget::title {
        background-color: #2d2d30;
        border: none;
        border-bottom: 1px solid #3c3c3c;
        padding: 6px 12px;
        font-weight: bold;
        font-size: 12px;
        color: #aaa;
    }
    QDockWidget::title:hover {
        background-color: #333333;
        color: #d4d4d4;
    }
    QDockWidget::close-button, QDockWidget::float-button {
        border: none;
        padding: 2px;
        border-radius: 3px;
    }
    QDockWidget::close-button:hover, QDockWidget::float-button:hover {
        background-color: #3c3c3c;
    }

    /* Scroll bars — professional IDE look */
    QScrollBar:vertical {
        background: #1e1e1e;
        width: 12px;
        margin: 0;
        border: none;
    }
    QScrollBar::handle:vertical {
        background: #424242;
        min-height: 30px;
        border-radius: 4px;
        margin: 2px;
    }
    QScrollBar::handle:vertical:hover {
        background: #4f4f4f;
    }
    QScrollBar::handle:vertical:pressed {
        background: #007acc;
    }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
        height: 0;
        background: none;
        border: none;
    }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
        background: none;
    }

    QScrollBar:horizontal {
        background: #1e1e1e;
        height: 12px;
        margin: 0;
        border: none;
    }
    QScrollBar::handle:horizontal {
        background: #424242;
        min-width: 30px;
        border-radius: 4px;
        margin: 2px;
    }
    QScrollBar::handle:horizontal:hover {
        background: #4f4f4f;
    }
    QScrollBar::handle:horizontal:pressed {
        background: #007acc;
    }
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
        width: 0;
        background: none;
        border: none;
    }
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
        background: none;
    }

    /* ScrollArea for docked widgets */
    QScrollArea { border: none; background-color: transparent; }

"""


def stylesheet(name: str) -> str:
    """Feuille de style globale de l'application pour le thème demandé."""
    return _DARK_STYLESHEET if name != "light" else ""
