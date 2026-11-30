#!/usr/bin/env python3
"""Real Wayland/GTK4 multi-run E2E test for selection capture and replace pipeline.

Verifies on the live Wayland session (without mocking Wayland, clipboard, GTK4, or portal):
  1. Four consecutive `--daemon` shortcut invocations with distinct Wayland PRIMARY
     selections (including rapid back-to-back 2nd/3rd/4th triggers): each run must
     capture the exact newly highlighted text quickly (no stale text from Run 1),
     classify it as active `primary` selection, and dismiss cleanly.
  2. Real Wayland clipboard write -> read -> restore round trip (`wl-copy` / `wl-paste`).
  3. Real `xdg-desktop-portal` `RemoteDesktop` keyboard capability check (and optional
     live session open when `--with-portal-session` is passed).

Exit code 0 on full pass, 1 on any failure.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from writing_assist.clipboard import copy_to_clipboard, read_clipboard_text  # noqa: E402
from writing_assist.config import load_config, save_config  # noqa: E402
from writing_assist.portal_paste import (  # noqa: E402
    DEVICE_KEYBOARD,
    PortalPasteError,
    is_remote_desktop_portal_available,
    open_remote_desktop_session,
)

SENTINEL_CLIPBOARD = "E2E_SENTINEL_CLIPBOARD_DO_NOT_LOSE"
PHRASES = [
    "First highlighted phrase: teh quick brown fox",
    "Second highlighted phrase: she dont like rain",
    "- Leading hyphen markdown bullet: we was going home",
    "--double-dash flag text: they is running late",
    "Fifth phrase while daemon window stayed open",
]


def _kill_existing_daemons() -> None:
    my_pids = {os.getpid(), os.getppid()}
    out = subprocess.run(
        ["pgrep", "-af", "writing_assist"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    for line in out.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and "-m writing_assist" in parts[1]:
            try:
                pid = int(parts[0])
            except ValueError:
                continue
            if pid not in my_pids:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
    time.sleep(0.25)


def _set_primary_selection(text: str) -> None:
    subprocess.run(
        ["wl-copy", "--primary", "--type", "text/plain;charset=utf-8"],
        input=text.encode("utf-8"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=1.5,
        check=True,
    )
    time.sleep(0.05)


def run_capture_e2e() -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    procs: list[subprocess.Popen[str]] = []

    with tempfile.TemporaryDirectory(prefix="writing-assist-e2e-") as tmp:
        tmp_dir = Path(tmp)
        try:
            for idx, phrase in enumerate(PHRASES, start=1):
                _set_primary_selection(phrase)
                report_path = tmp_dir / f"run_{idx}.json"

                env = os.environ.copy()
                env["PYTHONPATH"] = str(SRC_DIR)
                env["WRITING_ASSIST_E2E_REPORT"] = str(report_path)
                # Leave window visible after Run 4 to verify Run 5 still overwrites
                # the editor with fresh `wl-paste --primary` even while window is open.
                env["WRITING_ASSIST_E2E_DISMISS"] = "0" if idx == 4 else "1"

                t0 = time.time()
                proc = subprocess.Popen(
                    [sys.executable, "-m", "writing_assist", "--daemon"],
                    cwd=str(ROOT),
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                procs.append(proc)

                deadline = t0 + 4.0
                data: dict[str, object] | None = None
                while time.time() < deadline:
                    if report_path.exists():
                        try:
                            data = json.loads(report_path.read_text(encoding="utf-8"))
                            break
                        except json.JSONDecodeError:
                            pass
                    time.sleep(0.03)

                elapsed_ms = int((time.time() - t0) * 1000)
                if data is None:
                    results.append(
                        {
                            "run": idx,
                            "passed": False,
                            "error": "timeout waiting for daemon capture report",
                            "expected": phrase,
                            "elapsed_ms": elapsed_ms,
                        }
                    )
                    break

                # Warm runs (2..4) must be fast (< 700ms); cold run 1 < 1500ms.
                latency_budget_ms = 1500 if idx == 1 else 700
                captured_ok = data.get("captured_text") == phrase
                source_ok = data.get("capture_source") == "primary"
                active_sel_ok = bool(data.get("had_active_selection"))
                fast_ok = elapsed_ms <= latency_budget_ms
                passed = bool(captured_ok and source_ok and active_sel_ok and fast_ok)

                results.append(
                    {
                        "run": idx,
                        "passed": passed,
                        "expected": phrase,
                        "captured_text": data.get("captured_text"),
                        "capture_source": data.get("capture_source"),
                        "had_active_selection": data.get("had_active_selection"),
                        "elapsed_ms": elapsed_ms,
                        "latency_budget_ms": latency_budget_ms,
                    }
                )
                # Shorter gap before Run 4 to stress-test rapid re-triggering.
                time.sleep(0.08 if idx == 3 else 0.16)
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.terminate()
            _kill_existing_daemons()

    return results


def run_portal_and_clipboard_e2e(*, test_portal_session: bool = False) -> dict[str, object]:
    portal_available = is_remote_desktop_portal_available()

    # Verify real clipboard write -> read -> restore round trip
    copy_ok = copy_to_clipboard("E2E_REPLACEMENT_TEXT")
    time.sleep(0.05)
    after_write = read_clipboard_text()
    restore_ok = copy_to_clipboard(SENTINEL_CLIPBOARD)
    time.sleep(0.05)
    after_restore = read_clipboard_text()

    clip_ok = bool(
        copy_ok
        and after_write == "E2E_REPLACEMENT_TEXT"
        and restore_ok
        and after_restore == SENTINEL_CLIPBOARD
    )

    portal_runs: list[dict[str, object]] = []
    portal_sessions_ok = True
    if test_portal_session:
        cfg = load_config()
        if not cfg.portal_restore_token:
            portal_sessions_ok = False
            portal_runs.append({"run": 1, "passed": False, "error": "missing portal_restore_token"})
        else:
            for idx in (1, 2):
                t0 = time.time()
                try:
                    session = open_remote_desktop_session(
                        restore_token=cfg.portal_restore_token,
                        timeout_seconds=5.0,
                    )
                    elapsed_ms = int((time.time() - t0) * 1000)
                    keyboard_ok = bool(session.devices & DEVICE_KEYBOARD)
                    if session.restore_token and session.restore_token != cfg.portal_restore_token:
                        cfg.portal_restore_token = session.restore_token
                        save_config(cfg)
                    session.close()
                    run_ok = keyboard_ok and elapsed_ms < 2000
                    portal_runs.append(
                        {
                            "run": idx,
                            "passed": run_ok,
                            "keyboard_granted": keyboard_ok,
                            "elapsed_ms": elapsed_ms,
                        }
                    )
                    if not run_ok:
                        portal_sessions_ok = False
                except PortalPasteError as exc:
                    portal_sessions_ok = False
                    portal_runs.append(
                        {"run": idx, "passed": False, "error": str(exc), "reason": exc.reason}
                    )
                    break

    return {
        "passed": bool(portal_available and clip_ok and portal_sessions_ok),
        "portal_available": portal_available,
        "clipboard_roundtrip": clip_ok,
        "portal_runs": portal_runs,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Real Wayland/GTK4 E2E test for Writing Assist.")
    ap.add_argument(
        "--with-portal-session",
        action="store_true",
        help="Also open 2 live RemoteDesktop portal sessions using saved restore_token.",
    )
    args = ap.parse_args()

    prev_user_clipboard = read_clipboard_text()
    _kill_existing_daemons()
    copy_to_clipboard(SENTINEL_CLIPBOARD)
    time.sleep(0.06)

    try:
        capture_runs = run_capture_e2e()
        portal_check = run_portal_and_clipboard_e2e(
            test_portal_session=args.with_portal_session
        )
    finally:
        _kill_existing_daemons()
        if prev_user_clipboard is not None:
            copy_to_clipboard(prev_user_clipboard)

    capture_ok = len(capture_runs) == len(PHRASES) and all(
        bool(r.get("passed")) for r in capture_runs
    )
    all_passed = bool(capture_ok and portal_check.get("passed"))

    summary = {
        "passed": all_passed,
        "capture_runs": capture_runs,
        "portal_and_clipboard": portal_check,
    }
    print(json.dumps(summary, indent=2))
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
