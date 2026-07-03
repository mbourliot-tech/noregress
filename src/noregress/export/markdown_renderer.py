"""Markdown report renderer — re-exports from html_renderer for convenience.

The actual Markdown rendering logic lives in ``html_renderer.render_markdown``
to keep all export logic in one module. This module provides a clean import path.
"""

from noregress.export.html_renderer import render_html, render_markdown

__all__ = ["render_html", "render_markdown"]
