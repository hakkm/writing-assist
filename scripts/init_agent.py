#!/usr/bin/env python3
"""Workbench initialization script for Writing Assist.

Verifies Python runtime, required packages, GTK4/Libadwaita bindings, and an
active GUI display session so headless/VPS environments fail fast.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
REPORT_PATH = ROOT / "init_report.json"
STATE_PATH = ROOT / "agent_state.json"
BOARD_PATH = ROOT / "task_board.json"
ARCHIVE_PATH = ROOT / "outputs" / "archive" / "task_board_archive.jsonl"
REQUIRED_PYTHON = (3, 10)
REQUIRED_DEPS = ["httpx"]
TEST_COMMAND = os.environ.get("WORKBENCH_TEST_COMMAND", "python3")
FRESH_SECONDS = 24 * 60 * 60
MAX_DONE_TASKS = 5


def _probe_runtime() -> tuple[str, str, str]:
    major, minor = sys.version_info[:2]
    ok = (major, minor) >= REQUIRED_PYTHON
    return ("runtime", "pass" if ok else "fail", f"python {major}.{minor}")


def _probe_deps() -> tuple[str, str, str]:
    missing = [dep for dep in REQUIRED_DEPS if importlib.util.find_spec(dep) is None]
    if missing:
        return ("dependencies", "fail", f"missing: {', '.join(missing)}")
    return ("dependencies", "pass", f"importable: {', '.join(REQUIRED_DEPS)}")


def _load_gtk_modules() -> tuple[Any, Any, Any]:
    """Import GTK4 / Libadwaita bindings and return (Gtk, Gdk, Adw)."""
    gi = importlib.import_module("gi")
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gtk = importlib.import_module("gi.repository.Gtk")
    gdk = importlib.import_module("gi.repository.Gdk")
    adw = importlib.import_module("gi.repository.Adw")
    return gtk, gdk, adw


def _probe_gui_libs() -> tuple[str, str, str]:
    try:
        _load_gtk_modules()
    except (ImportError, ValueError) as exc:
        return (
            "gui_libs",
            "fail",
            f"GTK4/Libadwaita unavailable ({exc}); install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1",
        )
    return ("gui_libs", "pass", "Gtk 4.0 and Adw 1 importable")


def _probe_gui_display() -> tuple[str, str, str]:
    wayland = os.environ.get("WAYLAND_DISPLAY", "").strip()
    x11 = os.environ.get("DISPLAY", "").strip()
    session_type = os.environ.get("XDG_SESSION_TYPE", "").strip().lower()

    if not wayland and not x11:
        hint = f" (XDG_SESSION_TYPE={session_type})" if session_type else ""
        return (
            "gui_display",
            "fail",
            f"no GUI display detected: WAYLAND_DISPLAY and DISPLAY are unset{hint} (headless/VPS?)",
        )

    try:
        gtk, gdk, _adw = _load_gtk_modules()
    except (ImportError, ValueError) as exc:
        return ("gui_display", "fail", f"cannot open display without GTK4/Adw ({exc})")

    gtk.init_check()
    display = gdk.Display.get_default()
    if display is None:
        env_desc = f"WAYLAND_DISPLAY={wayland!r}, DISPLAY={x11!r}"
        return (
            "gui_display",
            "fail",
            f"display server unreachable ({env_desc})",
        )

    name = display.get_name() or wayland or x11
    session_label = session_type or ("wayland" if wayland else "x11")
    return ("gui_display", "pass", f"active display: {name} ({session_label})")


def _probe_test_command() -> tuple[str, str, str]:
    resolved = shutil.which(TEST_COMMAND)
    if not resolved:
        return ("test_command", "fail", f"{TEST_COMMAND} not found on PATH")
    return ("test_command", "pass", f"{TEST_COMMAND} ({resolved})")


def _probe_state() -> tuple[str, str, str]:
    if not STATE_PATH.exists():
        return ("state_freshness", "warn", "no agent_state.json yet")
    age = time.time() - STATE_PATH.stat().st_mtime
    if age > FRESH_SECONDS:
        return ("state_freshness", "warn", f"agent_state.json is {int(age // 3600)}h old")
    return ("state_freshness", "pass", f"agent_state.json is {int(age)}s old")


def _compact_board() -> dict[str, Any]:
    script_path = ROOT / "scripts" / "compact_task_board.py"
    spec = importlib.util.spec_from_file_location("compact_task_board", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {script_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.compact_task_board(board_path=BOARD_PATH, archive_path=ARCHIVE_PATH)


def _probe_task_board() -> tuple[str, str, str]:
    if not BOARD_PATH.exists():
        return ("board_size", "warn", "no task_board.json yet")
    try:
        tasks = json.loads(BOARD_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return ("board_size", "warn", f"unreadable task_board.json ({exc})")
    if not isinstance(tasks, list):
        return ("board_size", "warn", "task_board.json is not a JSON list")

    done_count = sum(1 for row in tasks if isinstance(row, dict) and row.get("status") == "done")
    active_count = len(tasks) - done_count
    if done_count > MAX_DONE_TASKS:
        try:
            result = _compact_board()
        except Exception as exc:
            return (
                "board_size",
                "warn",
                f"{done_count} done tasks (max {MAX_DONE_TASKS}); auto-compact failed ({exc})",
            )
        return (
            "board_size",
            "pass",
            f"auto-compacted {result['archived_count']} done tasks "
            f"({result['kept_active']} active, {result['kept_done']} done remaining)",
        )
    return ("board_size", "pass", f"{active_count} active, {done_count} done tasks")


def run_probes() -> list[tuple[str, str, str]]:
    return [
        _probe_runtime(),
        _probe_deps(),
        _probe_gui_libs(),
        _probe_gui_display(),
        _probe_test_command(),
        _probe_state(),
        _probe_task_board(),
    ]


def main() -> int:
    probes = run_probes()
    REPORT_PATH.write_text(
        json.dumps(
            {
                "timestamp": time.time(),
                "probes": [
                    {"name": name, "status": status, "detail": detail}
                    for name, status, detail in probes
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    width = max(len(name) for name, _, _ in probes)
    for name, status, detail in probes:
        print(f"  {name:<{width}}  {status:>4}  {detail}")
    failed = [name for name, status, _ in probes if status == "fail"]
    if failed:
        print(f"\ninit failed: {failed}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
