"""GTK4/Libadwaita UI tests for User Profile in PreferencesDialog and Compose mode."""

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
class UserProfileUITests(unittest.TestCase):
    def test_preferences_dialog_profile_roundtrip_preserves_response_language(self) -> None:
        from writing_assist.ui.preferences import PreferencesDialog

        initial = AppConfig(
            response_language="fr",
            use_profile_in_compose=True,
            user_name="Alex Khabir",
            user_role="Tech Lead",
            user_organization="Acme",
            user_sign_off="Cordialement, Alex",
            user_context="Keep replies brief.",
        )
        dialog = PreferencesDialog(initial, initial_page="profile")
        self.assertEqual(dialog.get_visible_page_name(), "profile")

        dialog._user_name_row.set_text("Samira Benali")
        dialog._user_role_row.set_text("Product Manager")
        dialog._user_org_row.set_text("Nova Labs")
        dialog._user_sign_off_row.set_text("Best, Samira")
        dialog._user_context_buffer.set_text("Friendly and concise.")
        dialog._use_profile_row.set_active(False)

        collected = dialog._collect_config()
        self.assertEqual(collected.response_language, "fr")
        self.assertFalse(collected.use_profile_in_compose)
        self.assertEqual(collected.user_name, "Samira Benali")
        self.assertEqual(collected.user_role, "Product Manager")
        self.assertEqual(collected.user_organization, "Nova Labs")
        self.assertEqual(collected.user_sign_off, "Best, Samira")
        self.assertEqual(collected.user_context, "Friendly and concise.")

    def test_compose_profile_controls_sync_with_config(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        app = Adw.Application(application_id="io.github.writingassist.ProfileUITest")
        app.register(None)
        win = WritingAssistWindow(app, daemon=True)
        try:
            win._config = AppConfig()
            win._refresh_compose_profile_controls()
            self.assertFalse(win._compose_profile_toggle.get_visible())
            self.assertTrue(win._compose_profile_setup_btn.get_visible())

            win._config = AppConfig(
                use_profile_in_compose=True,
                user_name="Alex Khabir",
            )
            win._refresh_compose_profile_controls()
            self.assertTrue(win._compose_profile_toggle.get_visible())
            self.assertFalse(win._compose_profile_setup_btn.get_visible())
            self.assertTrue(win._compose_profile_toggle.get_active())
            self.assertEqual(win._compose_profile_toggle.get_label(), "Profile: Alex")
        finally:
            win.destroy()


if __name__ == "__main__":
    unittest.main()
