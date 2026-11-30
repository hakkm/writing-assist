"""Unit tests for early selection capture, CaptureContext, and in-place replacement."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from writing_assist.clipboard import (
    CaptureContext,
    SelectionCapture,
    capture_selection_context,
)
from writing_assist.config import AppConfig


class CaptureContextTests(unittest.TestCase):
    def test_capture_selection_context_primary_preserves_previous_clipboard(self) -> None:
        with (
            patch(
                "writing_assist.clipboard.capture_selected_text",
                return_value=SelectionCapture(text="selected text", source="primary"),
            ),
            patch(
                "writing_assist.clipboard.read_clipboard_text",
                return_value="old clipboard",
            ),
        ):
            ctx = capture_selection_context()

        self.assertEqual(ctx.text, "selected text")
        self.assertEqual(ctx.source, "primary")
        self.assertTrue(ctx.had_active_selection)
        self.assertEqual(ctx.previous_clipboard, "old clipboard")

    def test_capture_selection_context_clipboard_fallback_marks_no_active_selection(self) -> None:
        with (
            patch(
                "writing_assist.clipboard.capture_selected_text",
                return_value=SelectionCapture(text="copied text", source="clipboard"),
            ),
            patch("writing_assist.clipboard.read_clipboard_text") as mock_read_clip,
        ):
            ctx = capture_selection_context()

        self.assertEqual(ctx.text, "copied text")
        self.assertEqual(ctx.source, "clipboard")
        self.assertFalse(ctx.had_active_selection)
        self.assertEqual(ctx.previous_clipboard, "copied text")
        mock_read_clip.assert_not_called()

    def test_window_prepare_applies_pre_captured_primary_context(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._active_mode = "grammar"
        win._config = AppConfig(auto_capture_selection=True, auto_run_grammar=False)
        win._capture_context = CaptureContext("", "manual", False, None)
        win._pending_gtk_capture = False
        win._refresh_provider_badge = MagicMock()
        win.set_mode = MagicMock()
        win.get_visible = MagicMock(return_value=False)
        win.is_active = MagicMock(return_value=False)
        win.set_source_text = MagicMock()
        win.get_source_text = MagicMock(return_value="hello wrld")
        win.refresh_from_selection = MagicMock()

        with patch("writing_assist.ui.window.load_config", return_value=win._config):
            win.prepare_for_presentation(
                initial_text="hello wrld",
                capture_source="primary",
                previous_clipboard="prev clip",
            )

        self.assertTrue(win._capture_context.had_active_selection)
        self.assertEqual(win._capture_context.source, "primary")
        self.assertEqual(win._capture_context.previous_clipboard, "prev clip")
        win.set_source_text.assert_called_once_with("hello wrld", source_label="Selection")
        win.refresh_from_selection.assert_not_called()

    def test_window_prepare_always_refreshes_even_when_visible_and_active(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._active_mode = "grammar"
        win._config = AppConfig(auto_capture_selection=True, auto_run_grammar=False)
        win._capture_context = CaptureContext("existing", "primary", True, "prev")
        win._pending_gtk_capture = False
        win._refresh_provider_badge = MagicMock()
        win._refresh_portal_banner = MagicMock()
        win.set_mode = MagicMock()
        win.get_visible = MagicMock(return_value=True)
        win.is_active = MagicMock(return_value=True)
        win.set_source_text = MagicMock()
        win.get_source_text = MagicMock(return_value="existing")
        win._primary_result_text = ""

        with (
            patch("writing_assist.ui.window.load_config", return_value=win._config),
            patch(
                "writing_assist.ui.window.capture_selection_context",
                return_value=CaptureContext("", "none", False, None),
            ) as mock_capture,
        ):
            win.prepare_for_presentation(initial_text=None)

        mock_capture.assert_called_once_with(
            fallback_to_clipboard=True,
            capture_previous_clipboard=False,
        )
        win.set_source_text.assert_called_once_with("", source_label="Manual")
        self.assertTrue(win._pending_gtk_capture)

    def test_window_prepare_keeps_existing_result_and_skips_reprompt_for_same_text(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._active_mode = "grammar"
        win._config = AppConfig(auto_capture_selection=True, auto_run_grammar=True)
        win._capture_context = CaptureContext("same text", "primary", True, None)
        win._pending_gtk_capture = False
        win._primary_result_text = "Same text."
        win._source_buffer = MagicMock()
        win._source_badge = MagicMock()
        win._results_box = MagicMock()
        win._show_empty_hint = MagicMock()
        win._refresh_provider_badge = MagicMock()
        win._refresh_portal_banner = MagicMock()
        win._refresh_source_replace_button = MagicMock()
        win.set_mode = MagicMock()
        win.set_source_text = MagicMock()
        win.get_source_text = MagicMock(return_value="same text")
        win.run_grammar = MagicMock()

        with patch("writing_assist.ui.window.load_config", return_value=win._config):
            win.prepare_for_presentation(
                initial_text="same text",
                capture_source="primary",
            )

        # Same input: keep existing result, do not clear or re-run AI prompt
        win._show_empty_hint.assert_not_called()
        win.set_source_text.assert_not_called()
        win.run_grammar.assert_not_called()
        self.assertEqual(win._primary_result_text, "Same text.")

        # Different input: clear stale results, update text, and auto-run grammar
        win.get_source_text = MagicMock(side_effect=["same text", "different text"])
        with patch("writing_assist.ui.window.load_config", return_value=win._config):
            win.prepare_for_presentation(
                initial_text="different text",
                capture_source="primary",
            )

        win._show_empty_hint.assert_called_once()
        win.set_source_text.assert_called_once_with("different text", source_label="Selection")
        win.run_grammar.assert_called_once()

    def test_compute_paste_delay_adds_modifier_settle_for_keyboard_shortcut(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._config = AppConfig(paste_focus_delay_ms=250)

        self.assertAlmostEqual(
            win._compute_paste_delay_seconds(from_keyboard_shortcut=False), 0.25
        )
        self.assertAlmostEqual(
            win._compute_paste_delay_seconds(from_keyboard_shortcut=True), 0.43
        )

    def test_portal_paste_restores_previous_clipboard_only_on_success(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._daemon = False
        win._config = AppConfig(restore_clipboard_after_replace=True)
        win._replacing = True
        win._cached_portal_session = None
        win._copy_to_system_clipboard = MagicMock(return_value=True)
        win.set_visible = MagicMock()
        win.close = MagicMock()
        win.get_application = MagicMock(return_value=MagicMock())

        fake_session = MagicMock()
        fake_session.restore_token = "tok"
        fake_session.closed = False

        def _run_inline(target, *args, **kwargs):
            class _Inline:
                def start(self_inner) -> None:
                    target()

            return _Inline()

        with (
            patch("writing_assist.ui.window.time.sleep"),
            patch("writing_assist.ui.window.copy_to_clipboard") as mock_restore_copy,
            patch("writing_assist.ui.window.threading.Thread", side_effect=_run_inline),
            patch("writing_assist.ui.window.GLib.idle_add", side_effect=lambda fn, *a: fn(*a)),
        ):
            win._begin_portal_paste(
                "new text",
                fake_session,
                paste_delay=0.22,
                previous_clipboard="original clipboard",
            )

        mock_restore_copy.assert_called_once_with("original clipboard")

    def test_snapshot_clipboard_skips_restore_when_disabled_or_identical(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._config = AppConfig(restore_clipboard_after_replace=False)
        win._capture_context = CaptureContext("sel", "primary", True, "old clip")
        self.assertIsNone(win._snapshot_clipboard_for_restore("new text"))

        win._config = AppConfig(restore_clipboard_after_replace=True)
        self.assertIsNone(win._snapshot_clipboard_for_restore("old clip"))
        self.assertEqual(win._snapshot_clipboard_for_restore("new text"), "old clip")

    def test_window_prepare_always_applies_fresh_primary_even_when_active(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._active_mode = "grammar"
        win._config = AppConfig(auto_capture_selection=True, auto_run_grammar=False)
        win._capture_context = CaptureContext("original", "primary", True, "prev")
        win._pending_gtk_capture = False
        win._refresh_provider_badge = MagicMock()
        win._refresh_portal_banner = MagicMock()
        win.set_mode = MagicMock()
        win.get_visible = MagicMock(return_value=True)
        win.is_active = MagicMock(return_value=True)
        win.set_source_text = MagicMock()
        win.get_source_text = MagicMock(return_value="original")

        with patch("writing_assist.ui.window.load_config", return_value=win._config):
            win.prepare_for_presentation(
                initial_text="- freshly highlighted bullet",
                capture_source="primary",
            )
            win.set_source_text.assert_called_once_with(
                "- freshly highlighted bullet", source_label="Selection"
            )

    def test_portal_paste_does_not_restore_clipboard_on_failure(self) -> None:
        from writing_assist.portal_paste import PortalPasteError
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._daemon = False
        win._config = AppConfig(restore_clipboard_after_replace=True)
        win._replacing = True
        win._cached_portal_session = None
        win._copy_to_system_clipboard = MagicMock(return_value=True)
        win.set_visible = MagicMock()
        win.present = MagicMock()
        win.show_toast = MagicMock()
        win.get_application = MagicMock(return_value=MagicMock())

        fake_session = MagicMock()
        fake_session.restore_token = "tok"
        fake_session.closed = False
        fake_session.send_ctrl_v.side_effect = PortalPasteError("dbus fail")

        def _run_inline(target, *args, **kwargs):
            class _Inline:
                def start(self_inner) -> None:
                    target()

            return _Inline()

        with (
            patch("writing_assist.ui.window.time.sleep"),
            patch("writing_assist.ui.window.copy_to_clipboard") as mock_restore_copy,
            patch("writing_assist.ui.window.threading.Thread", side_effect=_run_inline),
            patch("writing_assist.ui.window.GLib.idle_add", side_effect=lambda fn, *a: fn(*a)),
        ):
            win._begin_portal_paste(
                "new text",
                fake_session,
                paste_delay=0.22,
                previous_clipboard="original clipboard",
            )

        mock_restore_copy.assert_not_called()
        win.present.assert_called_once()
        win.show_toast.assert_called_once()

    def test_cli_paste_worker_restores_clipboard_only_on_success(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._finish_replace = MagicMock()

        with (
            patch("writing_assist.ui.window.trigger_cli_paste", return_value=True),
            patch("writing_assist.ui.window.time.sleep"),
            patch("writing_assist.ui.window.copy_to_clipboard") as mock_restore,
            patch("writing_assist.ui.window.GLib.idle_add", side_effect=lambda fn, *a: fn(*a)),
        ):
            win._run_cli_paste_worker("xdotool", 0.22, "old clip")
        mock_restore.assert_called_once_with("old clip")

        with (
            patch("writing_assist.ui.window.trigger_cli_paste", return_value=False),
            patch("writing_assist.ui.window.time.sleep"),
            patch("writing_assist.ui.window.copy_to_clipboard") as mock_restore_fail,
            patch("writing_assist.ui.window.GLib.idle_add", side_effect=lambda fn, *a: fn(*a)),
        ):
            win._run_cli_paste_worker("xdotool", 0.22, "old clip")
        mock_restore_fail.assert_not_called()

    def test_stale_token_cleared_in_portal_session_ready(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._config = AppConfig(portal_restore_token="stale-tok")
        win._set_loading = MagicMock()
        win._refresh_portal_banner = MagicMock()
        win._begin_portal_paste = MagicMock()

        fake_session = MagicMock()
        fake_session.restore_token = ""
        fake_session.stale_token_cleared = True
        cleanup = MagicMock()

        with patch("writing_assist.ui.window.save_config") as mock_save:
            win._on_portal_session_ready("fixed", fake_session, cleanup)

        self.assertEqual(win._config.portal_restore_token, "")
        mock_save.assert_called_once_with(win._config)

    def test_replace_button_label_and_direct_source_replace(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._capture_context = CaptureContext("sel", "primary", True, None)
        self.assertEqual(win._replace_button_label(), "Replace")

        win._capture_context = CaptureContext("clip", "clipboard", False, "clip")
        self.assertEqual(win._replace_button_label(), "Insert")

        win.get_source_text = MagicMock(return_value="edited text")
        win._replace_text = MagicMock()
        win._on_replace_from_source(MagicMock())
        win._replace_text.assert_called_once_with("edited text", from_keyboard_shortcut=False)

    def test_gtk_fallback_routes_to_compose_buffer_in_compose_mode(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._active_mode = "compose"
        win._config = AppConfig(auto_run_grammar=False)
        win._compose_buffer = MagicMock()
        win.set_source_text = MagicMock()

        fake_clip = MagicMock()
        fake_clip.read_text_finish.return_value = "draft prompt"
        with patch("writing_assist.ui.window.read_clipboard_text", return_value="prev"):
            win._on_gtk_primary_read(fake_clip, MagicMock(), None)

        win._compose_buffer.set_text.assert_called_once_with("draft prompt")
        win.set_source_text.assert_not_called()

    def test_cli_early_capture_forwards_context_and_daemon_shortcut_command(self) -> None:
        from writing_assist import cli
        from writing_assist.shortcut import default_launch_command

        ctx = CaptureContext(
            text="highlighted",
            source="primary",
            had_active_selection=True,
            previous_clipboard="prev clip",
        )
        with (
            patch("writing_assist.cli.load_config", return_value=AppConfig(auto_capture_selection=True)),
            patch("writing_assist.cli.capture_selection_context", return_value=ctx),
            patch("writing_assist.ui.app.run_app", return_value=0) as mock_run_app,
        ):
            rc = cli.main([])

        self.assertEqual(rc, 0)
        mock_run_app.assert_called_once_with(
            mode=None,
            initial_text="highlighted",
            capture_source="primary",
            previous_clipboard="prev clip",
            daemon=False,
        )

        cmd_normal = default_launch_command(daemon=False)
        cmd_daemon = default_launch_command(daemon=True)
        self.assertFalse(cmd_normal.endswith("--daemon"))
        self.assertTrue(cmd_daemon.endswith("--daemon"))

    def test_replace_via_portal_skips_handle_export_when_restore_token_present(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._config = AppConfig(portal_restore_token="saved-token")
        win._cached_portal_session = None
        win._set_loading = MagicMock()
        win._on_portal_session_ready = MagicMock()

        fake_session = MagicMock()

        def _run_inline(target, *args, **kwargs):
            class _Inline:
                def start(self_inner) -> None:
                    target()

            return _Inline()

        with (
            patch("writing_assist.ui.window.export_gtk_parent_window_handle") as mock_export,
            patch(
                "writing_assist.ui.window.open_remote_desktop_session",
                return_value=fake_session,
            ) as mock_open,
            patch("writing_assist.ui.window.threading.Thread", side_effect=_run_inline),
            patch("writing_assist.ui.window.GLib.idle_add", side_effect=lambda fn, *a: fn(*a)),
        ):
            win._replace_via_portal("new text", paste_delay=0.22, previous_clipboard="old")

        mock_export.assert_not_called()
        mock_open.assert_called_once_with(restore_token="saved-token", parent_window="")
        win._on_portal_session_ready.assert_called_once()


if __name__ == "__main__":
    unittest.main()
