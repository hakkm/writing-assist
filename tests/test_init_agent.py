"""Unit tests for the agent workbench initialization script."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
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

    def test_board_size_passes_when_within_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / "task_board.json"
            board.write_text(
                json.dumps(
                    [
                        {"id": "T-001", "status": "done"},
                        {"id": "T-002", "status": "done"},
                        {"id": "T-003", "status": "in_progress"},
                    ]
                ),
                encoding="utf-8",
            )
            with patch.object(init_agent, "BOARD_PATH", board):
                name, status, detail = init_agent._probe_task_board()
        self.assertEqual(name, "board_size")
        self.assertEqual(status, "pass")
        self.assertIn("1 active, 2 done", detail)

    def test_board_size_auto_compacts_when_done_tasks_exceed_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / "task_board.json"
            archive = Path(tmp) / "task_board_archive.jsonl"
            rows = [{"id": f"T-{i:03d}", "status": "done"} for i in range(1, 8)]
            board.write_text(json.dumps(rows), encoding="utf-8")
            with (
                patch.object(init_agent, "BOARD_PATH", board),
                patch.object(init_agent, "ARCHIVE_PATH", archive),
            ):
                name, status, detail = init_agent._probe_task_board()
            kept = json.loads(board.read_text(encoding="utf-8"))
            archived = [json.loads(ln) for ln in archive.read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual(name, "board_size")
        self.assertEqual(status, "pass")
        self.assertIn("auto-compacted 4 done tasks", detail)
        self.assertEqual(len(kept), 3)
        self.assertEqual(len(archived), 4)

    def test_board_size_warns_without_failing_if_auto_compact_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / "task_board.json"
            rows = [{"id": f"T-{i:03d}", "status": "done"} for i in range(1, 8)]
            board.write_text(json.dumps(rows), encoding="utf-8")
            with (
                patch.object(init_agent, "BOARD_PATH", board),
                patch.object(init_agent, "_compact_board", side_effect=OSError("disk full")),
            ):
                name, status, detail = init_agent._probe_task_board()
        self.assertEqual(name, "board_size")
        self.assertEqual(status, "warn")
        self.assertIn("auto-compact failed", detail)


if __name__ == "__main__":
    unittest.main()
