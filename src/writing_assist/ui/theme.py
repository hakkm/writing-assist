"""Libadwaita theme (System / Light / Dark) helpers."""

from __future__ import annotations

import gi

gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

from writing_assist.config import normalize_theme  # noqa: E402

_THEME_TO_COLOR_SCHEME: dict[str, Adw.ColorScheme] = {
    "system": Adw.ColorScheme.DEFAULT,
    "light": Adw.ColorScheme.FORCE_LIGHT,
    "dark": Adw.ColorScheme.FORCE_DARK,
}


def color_scheme_for_theme(theme: str | None) -> Adw.ColorScheme:
    """Map a theme setting ('system', 'light', 'dark') to Adw.ColorScheme."""
    return _THEME_TO_COLOR_SCHEME[normalize_theme(theme)]


def apply_theme(theme: str | None) -> str:
    """Apply the requested theme to the default Adw.StyleManager and return it."""
    normalized = normalize_theme(theme)
    style_manager = Adw.StyleManager.get_default()
    style_manager.set_color_scheme(_THEME_TO_COLOR_SCHEME[normalized])
    return normalized
