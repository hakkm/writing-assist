"""Unit tests for the agent workbench initialization script."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

INIT_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "init_agent.py"
_SPEC = importlib.util.spec_from_file_location("init_agent", INIT_SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
init_agent = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(init_agent)


class InitAgentTests(unittest.TestCase):
    def test_gui_display_fails_when_headless_vps(self) -> None:
        env = {"XDG_SESSION_TYPE": "tty"}
        with patch.dict(os.environ, env, clear=True):
            name, status, detail = init_agent._probe_gui_display()
        self.assertEqual(name, "gui_display")
        self.assertEqual(status, "fail")
        self.assertIn("WAYLAND_DISPLAY and DISPLAY are unset", detail)

    def test_gui_display_fails_when_display_server_unreachable(self) -> None:
        fake_gtk = SimpleNamespace(init_check=lambda: False)
        fake_gdk = SimpleNamespace(Display=SimpleNamespace(get_default=lambda: None))
        env = {"DISPLAY": ":99"}
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(init_agent, "_load_gtk_modules", return_value=(fake_gtk, fake_gdk, None)),
        ):
            name, status, detail = init_agent._probe_gui_display()
        self.assertEqual(name, "gui_display")
        self.assertEqual(status, "fail")
        self.assertIn("unreachable", detail)

    def test_gui_display_passes_with_active_display(self) -> None:
        fake_display = SimpleNamespace(get_name=lambda: "wayland-0")
        fake_gtk = SimpleNamespace(init_check=lambda: True)
        fake_gdk = SimpleNamespace(Display=SimpleNamespace(get_default=lambda: fake_display))
        env = {"WAYLAND_DISPLAY": "wayland-0", "XDG_SESSION_TYPE": "wayland"}
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(init_agent, "_load_gtk_modules", return_value=(fake_gtk, fake_gdk, None)),
        ):
            name, status, detail = init_agent._probe_gui_display()
        self.assertEqual(name, "gui_display")
        self.assertEqual(status, "pass")
        self.assertIn("wayland-0", detail)

    def test_gui_libs_fails_when_gi_missing(self) -> None:
        with patch.object(init_agent, "_load_gtk_modules", side_effect=ImportError("No module named gi")):
            name, status, detail = init_agent._probe_gui_libs()
        self.assertEqual(name, "gui_libs")
        self.assertEqual(status, "fail")
        self.assertIn("python3-gi", detail)

    def test_main_returns_nonzero_when_any_probe_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "init_report.json"
            fake_probes = [
                ("runtime", "pass", "python 3.12"),
                ("gui_display", "fail", "no GUI display detected"),
            ]
            with (
                patch.object(init_agent, "REPORT_PATH", report),
                patch.object(init_agent, "run_probes", return_value=fake_probes),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                code = init_agent.main()
            self.assertEqual(code, 1)
            self.assertTrue(report.exists())


if __name__ == "__main__":
    unittest.main()
