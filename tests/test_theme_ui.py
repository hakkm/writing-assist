"""GTK4/Libadwaita UI tests for dark, light, and system theming."""

from __future__ import annotations

import unittest

from writing_assist.config import AppConfig

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gtk

    HAS_GTK = Gtk.init_check()
except Exception:  # pragma: no cover - headless fallback
    HAS_GTK = False


@unittest.skipUnless(HAS_GTK, "GTK4 display not available")
class ThemeUITests(unittest.TestCase):
    def tearDown(self) -> None:
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.DEFAULT)

    def test_apply_theme_sets_adw_color_scheme(self) -> None:
        from writing_assist.ui.theme import apply_theme, color_scheme_for_theme

        style_manager = Adw.StyleManager.get_default()

        self.assertEqual(apply_theme("dark"), "dark")
        self.assertEqual(style_manager.get_color_scheme(), Adw.ColorScheme.FORCE_DARK)
        self.assertEqual(color_scheme_for_theme("dark"), Adw.ColorScheme.FORCE_DARK)

        self.assertEqual(apply_theme("light"), "light")
        self.assertEqual(style_manager.get_color_scheme(), Adw.ColorScheme.FORCE_LIGHT)
        self.assertEqual(color_scheme_for_theme("light"), Adw.ColorScheme.FORCE_LIGHT)

        self.assertEqual(apply_theme("system"), "system")
        self.assertEqual(style_manager.get_color_scheme(), Adw.ColorScheme.DEFAULT)
        self.assertEqual(color_scheme_for_theme("system"), Adw.ColorScheme.DEFAULT)

        self.assertEqual(apply_theme("unknown"), "system")
        self.assertEqual(style_manager.get_color_scheme(), Adw.ColorScheme.DEFAULT)

    def test_preferences_dialog_theme_selection_live_applies_and_collects(self) -> None:
        from writing_assist.ui.preferences import PreferencesDialog

        style_manager = Adw.StyleManager.get_default()
        dialog = PreferencesDialog(AppConfig(theme="light"), initial_page="behavior")

        self.assertEqual(dialog._selected_theme(), "light")

        dark_idx = dialog._theme_ids.index("dark")
        dialog._theme_row.set_selected(dark_idx)
        self.assertEqual(style_manager.get_color_scheme(), Adw.ColorScheme.FORCE_DARK)
        self.assertEqual(dialog._collect_config().theme, "dark")

        system_idx = dialog._theme_ids.index("system")
        dialog._theme_row.set_selected(system_idx)
        self.assertEqual(style_manager.get_color_scheme(), Adw.ColorScheme.DEFAULT)
        self.assertEqual(dialog._collect_config().theme, "system")

    def test_window_applies_theme_on_config_saved(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        app = Adw.Application(application_id="io.github.writingassist.ThemeUITest")
        app.register(None)
        win = WritingAssistWindow(app, daemon=True)
        try:
            style_manager = Adw.StyleManager.get_default()
            win._on_config_saved(AppConfig(theme="dark"))
            self.assertEqual(style_manager.get_color_scheme(), Adw.ColorScheme.FORCE_DARK)

            win._on_config_saved(AppConfig(theme="light"))
            self.assertEqual(style_manager.get_color_scheme(), Adw.ColorScheme.FORCE_LIGHT)
        finally:
            win.destroy()


if __name__ == "__main__":
    unittest.main()
