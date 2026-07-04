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
