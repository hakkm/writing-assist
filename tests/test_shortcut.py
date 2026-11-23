"""Unit tests for GNOME shortcut helpers and clipboard utilities."""

from __future__ import annotations

import subprocess
import unittest
from unittest.mock import patch

from writing_assist.clipboard import capture_selected_text, copy_to_clipboard
from writing_assist.shortcut import (
    WRITING_ASSIST_SLOT,
    format_gsettings_list,
    install_gnome_shortcut,
    parse_gsettings_list,
    uninstall_gnome_shortcut,
)


class ShortcutAndClipboardTests(unittest.TestCase):
    def test_gsettings_list_roundtrip(self) -> None:
        raw = "['/org/gnome/a/', '/org/gnome/b/']"
        parsed = parse_gsettings_list(raw)
        self.assertEqual(parsed, ["/org/gnome/a/", "/org/gnome/b/"])
        self.assertEqual(format_gsettings_list(parsed), raw)
        self.assertEqual(parse_gsettings_list("@as []"), [])
        self.assertEqual(format_gsettings_list([]), "@as []")

    def test_install_preserves_existing_gnome_bindings(self) -> None:
        calls: list[tuple[str, ...]] = []

        def fake_gsettings(*args: str) -> subprocess.CompletedProcess[str]:
            calls.append(args)
            if args[:2] == ("get", "org.gnome.settings-daemon.plugins.media-keys"):
                return subprocess.CompletedProcess(
                    args, 0, stdout="['/org/gnome/custom0/']\n", stderr=""
                )
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

        with (
            patch("writing_assist.shortcut.shutil.which", return_value="/usr/bin/gsettings"),
            patch("writing_assist.shortcut._gsettings", side_effect=fake_gsettings),
        ):
            status = install_gnome_shortcut(binding="<Super><Shift>w", command="writing-assist")

        self.assertTrue(status.installed)
        set_list_calls = [c for c in calls if c[:3] == ("set", "org.gnome.settings-daemon.plugins.media-keys", "custom-keybindings")]
        self.assertEqual(len(set_list_calls), 1)
        self.assertIn("/org/gnome/custom0/", set_list_calls[0][3])
        self.assertIn(WRITING_ASSIST_SLOT, set_list_calls[0][3])

    def test_uninstall_only_removes_writing_assist_slot(self) -> None:
        calls: list[tuple[str, ...]] = []

        def fake_gsettings(*args: str) -> subprocess.CompletedProcess[str]:
            calls.append(args)
            if args[:2] == ("get", "org.gnome.settings-daemon.plugins.media-keys"):
                return subprocess.CompletedProcess(
                    args,
                    0,
                    stdout=f"['/org/gnome/custom0/', '{WRITING_ASSIST_SLOT}']\n",
                    stderr="",
                )
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

        with (
            patch("writing_assist.shortcut.shutil.which", return_value="/usr/bin/gsettings"),
            patch("writing_assist.shortcut._gsettings", side_effect=fake_gsettings),
        ):
            status = uninstall_gnome_shortcut()

        self.assertFalse(status.installed)
        set_list_calls = [c for c in calls if c[:3] == ("set", "org.gnome.settings-daemon.plugins.media-keys", "custom-keybindings")]
        self.assertEqual(set_list_calls[0][3], "['/org/gnome/custom0/']")

    def test_capture_selected_text_wayland_primary_then_clipboard(self) -> None:
        with (
            patch.dict("os.environ", {"XDG_SESSION_TYPE": "wayland"}),
            patch("writing_assist.clipboard.shutil.which", side_effect=lambda c: "/usr/bin/" + c if c == "wl-paste" else None),
            patch("writing_assist.clipboard._run_read", side_effect=["", "", "from clip"]),
        ):
            cap = capture_selected_text(fallback_to_clipboard=True)
        self.assertEqual(cap.source, "clipboard")
        self.assertEqual(cap.text, "from clip")

    def test_copy_to_clipboard_uses_devnull(self) -> None:
        with (
            patch.dict("os.environ", {"XDG_SESSION_TYPE": "wayland"}),
            patch("writing_assist.clipboard.shutil.which", side_effect=lambda c: "/usr/bin/" + c if c == "wl-copy" else None),
            patch("writing_assist.clipboard.subprocess.run") as mock_run,
        ):
            mock_run.return_value = subprocess.CompletedProcess(["wl-copy"], 0)
            ok = copy_to_clipboard("hello")
        self.assertTrue(ok)
        kwargs = mock_run.call_args.kwargs
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)


if __name__ == "__main__":
    unittest.main()
