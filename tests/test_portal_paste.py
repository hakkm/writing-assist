"""Unit tests for xdg-desktop-portal RemoteDesktop paste backend and in-place replace flow."""

from __future__ import annotations

import os
import unittest
from unittest.mock import MagicMock, patch

from writing_assist.clipboard import detect_capabilities, trigger_cli_paste, trigger_paste
from writing_assist.portal_paste import (
    DEVICE_KEYBOARD,
    EVDEV_KEY_LEFTCTRL,
    EVDEV_KEY_V,
    KEY_STATE_PRESSED,
    KEY_STATE_RELEASED,
    PortalPasteError,
    PortalSession,
    open_remote_desktop_session,
)


class _FakeVariant:
    def __init__(self, sig: str, value: object) -> None:
        self.sig = sig
        self.value = value

    def unpack(self) -> object:
        return self.value


class PortalPasteTests(unittest.TestCase):
    def test_detect_capabilities_gnome_wayland_skips_wtype_and_uses_portal(self) -> None:
        with (
            patch.dict(
                os.environ,
                {"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "ubuntu:GNOME"},
                clear=True,
            ),
            patch(
                "writing_assist.clipboard.shutil.which",
                side_effect=lambda cmd: f"/usr/bin/{cmd}" if cmd in ("wl-copy", "wl-paste", "wtype") else None,
            ),
            patch("writing_assist.clipboard._is_ydotool_usable", return_value=False),
            patch("writing_assist.clipboard.is_remote_desktop_portal_available", return_value=True),
        ):
            caps = detect_capabilities()

        self.assertEqual(caps.session_type, "wayland")
        self.assertEqual(caps.paste_backend, "portal")
        self.assertEqual(caps.paste_tool, "xdg-desktop-portal (RemoteDesktop)")

    def test_detect_capabilities_wlroots_wayland_prefers_wtype(self) -> None:
        with (
            patch.dict(
                os.environ,
                {"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "Hyprland"},
                clear=True,
            ),
            patch(
                "writing_assist.clipboard.shutil.which",
                side_effect=lambda cmd: f"/usr/bin/{cmd}" if cmd in ("wl-copy", "wl-paste", "wtype") else None,
            ),
            patch("writing_assist.clipboard.is_remote_desktop_portal_available", return_value=True),
        ):
            caps = detect_capabilities()

        self.assertEqual(caps.paste_backend, "wtype")
        self.assertEqual(caps.paste_tool, "/usr/bin/wtype")

    def test_detect_capabilities_x11_prefers_xdotool(self) -> None:
        with (
            patch.dict(
                os.environ,
                {"XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "GNOME"},
                clear=True,
            ),
            patch(
                "writing_assist.clipboard.shutil.which",
                side_effect=lambda cmd: f"/usr/bin/{cmd}" if cmd in ("xclip", "xdotool") else None,
            ),
            patch("writing_assist.clipboard.is_remote_desktop_portal_available", return_value=True),
        ):
            caps = detect_capabilities()

        self.assertEqual(caps.paste_backend, "xdotool")
        self.assertEqual(caps.paste_tool, "/usr/bin/xdotool")

    def test_portal_session_send_ctrl_v_emits_press_and_release_sequence(self) -> None:
        conn = MagicMock()
        session = PortalSession(
            connection=conn,
            session_handle="/org/freedesktop/portal/desktop/session/1/wa",
            restore_token="tok-123",
            devices=DEVICE_KEYBOARD,
        )

        fake_glib = MagicMock()
        fake_glib.Variant.side_effect = lambda sig, val: _FakeVariant(sig, val)
        fake_gio = MagicMock()

        with (
            patch("writing_assist.portal_paste._load_gio_glib", return_value=(fake_gio, fake_glib)),
            patch("writing_assist.portal_paste.time.sleep"),
        ):
            session.send_ctrl_v(key_delay=0.0)

        self.assertEqual(conn.call_sync.call_count, 4)
        key_events = [call.args[4].value[2:] for call in conn.call_sync.call_args_list]
        self.assertEqual(
            key_events,
            [
                (EVDEV_KEY_LEFTCTRL, KEY_STATE_PRESSED),
                (EVDEV_KEY_V, KEY_STATE_PRESSED),
                (EVDEV_KEY_V, KEY_STATE_RELEASED),
                (EVDEV_KEY_LEFTCTRL, KEY_STATE_RELEASED),
            ],
        )

    def test_portal_session_releases_ctrl_on_partial_failure(self) -> None:
        conn = MagicMock()
        # Succeed on Ctrl down, fail on V down, succeed on cleanup Ctrl up
        conn.call_sync.side_effect = [None, RuntimeError("dbus error"), None]
        session = PortalSession(
            connection=conn,
            session_handle="/org/freedesktop/portal/desktop/session/1/wa",
            devices=DEVICE_KEYBOARD,
        )

        fake_glib = MagicMock()
        fake_glib.Variant.side_effect = lambda sig, val: _FakeVariant(sig, val)
        fake_gio = MagicMock()

        with (
            patch("writing_assist.portal_paste._load_gio_glib", return_value=(fake_gio, fake_glib)),
            self.assertRaises(PortalPasteError),
        ):
            session.send_ctrl_v(key_delay=0.0)

        # Last call must release LeftCtrl so modifier is never stuck
        last_event = conn.call_sync.call_args_list[-1].args[4].value[2:]
        self.assertEqual(last_event, (EVDEV_KEY_LEFTCTRL, KEY_STATE_RELEASED))

    def test_open_remote_desktop_session_returns_restore_token(self) -> None:
        conn = MagicMock()
        conn.get_unique_name.return_value = ":1.42"
        fake_gio = MagicMock()
        fake_gio.bus_get_sync.return_value = conn
        fake_glib = MagicMock()
        fake_glib.Variant.side_effect = lambda sig, val: _FakeVariant(sig, val)

        responses = [
            (0, {"session_handle": "/org/freedesktop/portal/desktop/session/1_42/wa_sess"}),
            (0, {}),
            (0, {"devices": DEVICE_KEYBOARD, "restore_token": "new-restore-token"}),
        ]

        with (
            patch("writing_assist.portal_paste._load_gio_glib", return_value=(fake_gio, fake_glib)),
            patch("writing_assist.portal_paste._call_portal_request", side_effect=responses) as mock_req,
        ):
            session = open_remote_desktop_session(
                restore_token="old-token",
                parent_window="wayland:abc",
            )

        self.assertEqual(session.session_handle, "/org/freedesktop/portal/desktop/session/1_42/wa_sess")
        self.assertEqual(session.restore_token, "new-restore-token")
        self.assertEqual(mock_req.call_count, 3)
        # Verify old restore_token was forwarded in SelectDevices
        select_opts = mock_req.call_args_list[1].args[2].value[1]
        self.assertEqual(select_opts["restore_token"].value, "old-token")

    def test_open_remote_desktop_session_user_cancel_sets_cancelled_flag(self) -> None:
        conn = MagicMock()
        conn.get_unique_name.return_value = ":1.42"
        fake_gio = MagicMock()
        fake_gio.bus_get_sync.return_value = conn
        fake_glib = MagicMock()
        fake_glib.Variant.side_effect = lambda sig, val: _FakeVariant(sig, val)

        responses = [
            (0, {"session_handle": "/org/freedesktop/portal/desktop/session/1_42/wa_sess"}),
            (0, {}),
            (1, {}),
        ]

        with (
            patch("writing_assist.portal_paste._load_gio_glib", return_value=(fake_gio, fake_glib)),
            patch("writing_assist.portal_paste._call_portal_request", side_effect=responses),
            patch("writing_assist.portal_paste._close_handle") as mock_close,
        ):
            with self.assertRaises(PortalPasteError) as ctx:
                open_remote_desktop_session()

        self.assertTrue(ctx.exception.cancelled)
        mock_close.assert_called_once()

    def test_trigger_paste_dispatches_to_portal_and_closes_session(self) -> None:
        fake_session = MagicMock()
        with (
            patch(
                "writing_assist.clipboard.detect_capabilities",
                return_value=MagicMock(paste_backend="portal", paste_tool="xdg-desktop-portal (RemoteDesktop)"),
            ),
            patch("writing_assist.clipboard.open_remote_desktop_session", return_value=fake_session),
            patch("writing_assist.clipboard.time.sleep"),
        ):
            ok = trigger_paste(delay_seconds=0.0, restore_token="tok-1")

        self.assertTrue(ok)
        fake_session.send_ctrl_v.assert_called_once()
        fake_session.close.assert_called_once()

    def test_trigger_cli_paste_wtype_and_xdotool(self) -> None:
        with patch("writing_assist.clipboard.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0)
            self.assertTrue(trigger_cli_paste("wtype", delay_seconds=0.0))
            self.assertEqual(mock_run.call_args.args[0], ["wtype", "-M", "ctrl", "-k", "v", "-m", "ctrl"])

            self.assertTrue(trigger_cli_paste("xdotool", delay_seconds=0.0))
            self.assertEqual(mock_run.call_args.args[0], ["xdotool", "key", "--clearmodifiers", "ctrl+v"])

    def test_window_copy_does_not_clobber_successful_cli_clipboard(self) -> None:
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        fake_display = MagicMock()
        with (
            patch("writing_assist.ui.window.copy_to_clipboard", return_value=True),
            patch("writing_assist.ui.window.Gdk.Display.get_default", return_value=fake_display),
        ):
            ok = win._copy_to_system_clipboard("replaced text")

        self.assertTrue(ok)
        fake_display.get_clipboard.assert_not_called()

    def test_window_portal_session_ready_persists_token_hides_and_finishes(self) -> None:
        from writing_assist.config import AppConfig
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._daemon = False
        win._config = AppConfig(portal_restore_token="")
        win._replacing = True
        win._cached_portal_session = None

        fake_app = MagicMock()
        win.get_application = MagicMock(return_value=fake_app)
        win._set_loading = MagicMock()
        win._copy_to_system_clipboard = MagicMock(return_value=True)
        win.set_visible = MagicMock()
        win.close = MagicMock()

        fake_session = MagicMock()
        fake_session.restore_token = "saved-restore-tok"
        fake_session.closed = False
        cleanup = MagicMock()

        def _run_thread_sync(target, *args, **kwargs):
            class _InlineThread:
                def start(self_inner) -> None:
                    target()

            return _InlineThread()

        with (
            patch("writing_assist.ui.window.save_config") as mock_save,
            patch("writing_assist.ui.window.time.sleep"),
            patch("writing_assist.ui.window.threading.Thread", side_effect=_run_thread_sync),
            patch("writing_assist.ui.window.GLib.idle_add", side_effect=lambda fn, *a: fn(*a)),
        ):
            win._on_portal_session_ready("corrected text", fake_session, cleanup)

        cleanup.assert_called_once()
        self.assertEqual(win._config.portal_restore_token, "saved-restore-tok")
        mock_save.assert_called_once_with(win._config)
        win._copy_to_system_clipboard.assert_called_once_with("corrected text")
        win.set_visible.assert_called_once_with(False)
        fake_session.send_ctrl_v.assert_called_once()
        fake_session.close.assert_called_once()
        win.close.assert_called_once()
        fake_app.release.assert_called_once()
        self.assertFalse(win._replacing)

    def test_open_remote_desktop_session_retries_when_stale_token_rejected(self) -> None:
        conn = MagicMock()
        conn.get_unique_name.return_value = ":1.42"
        fake_gio = MagicMock()
        fake_gio.bus_get_sync.return_value = conn
        fake_glib = MagicMock()
        fake_glib.Variant.side_effect = lambda sig, val: _FakeVariant(sig, val)

        responses = [
            (0, {"session_handle": "/org/freedesktop/portal/desktop/session/1_42/wa_sess"}),
            (2, {}),  # SelectDevices rejects stale restore_token
            (0, {}),  # SelectDevices retry without restore_token succeeds
            (0, {"devices": DEVICE_KEYBOARD, "restore_token": "fresh-tok"}),
        ]

        with (
            patch("writing_assist.portal_paste._load_gio_glib", return_value=(fake_gio, fake_glib)),
            patch("writing_assist.portal_paste._call_portal_request", side_effect=responses) as mock_req,
        ):
            session = open_remote_desktop_session(restore_token="stale-tok")

        self.assertTrue(session.stale_token_cleared)
        self.assertEqual(session.restore_token, "fresh-tok")
        self.assertEqual(mock_req.call_count, 4)
        retry_opts = mock_req.call_args_list[2].args[2].value[1]
        self.assertNotIn("restore_token", retry_opts)

    def test_window_portal_banner_visibility_logic(self) -> None:
        from writing_assist.config import AppConfig
        from writing_assist.ui.window import WritingAssistWindow

        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._config = AppConfig(auto_paste_on_replace=True, portal_restore_token="")
        with patch(
            "writing_assist.ui.window.detect_capabilities",
            return_value=MagicMock(paste_backend="portal"),
        ):
            self.assertTrue(win._should_show_portal_banner())

        win._config.portal_restore_token = "saved-tok"
        with patch(
            "writing_assist.ui.window.detect_capabilities",
            return_value=MagicMock(paste_backend="portal"),
        ):
            self.assertFalse(win._should_show_portal_banner())


if __name__ == "__main__":
    unittest.main()
