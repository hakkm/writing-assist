"""Linux Wayland & X11 selection capture, clipboard copy, and optional auto-paste."""

from __future__ import annotations

from dataclasses import dataclass
import os
import shutil
import subprocess
import time


@dataclass(frozen=True)
class SelectionCapture:
    """Captured text and its source ('primary', 'clipboard', or 'none')."""

    text: str
    source: str


@dataclass(frozen=True)
class PlatformCapabilities:
    """Detected display session and clipboard/paste utilities."""

    session_type: str
    desktop: str
    clipboard_read_tool: str | None
    clipboard_write_tool: str | None
    paste_tool: str | None


def detect_capabilities() -> PlatformCapabilities:
    """Inspect current Linux session and installed clipboard/input tools."""
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if not session:
        if os.environ.get("WAYLAND_DISPLAY"):
            session = "wayland"
        elif os.environ.get("DISPLAY"):
            session = "x11"
        else:
            session = "unknown"

    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "unknown")

    read_tool = None
    write_tool = None
    paste_tool = None

    if session == "wayland":
        read_tool = shutil.which("wl-paste") or shutil.which("xclip") or shutil.which("xsel")
        write_tool = shutil.which("wl-copy") or shutil.which("xclip") or shutil.which("xsel")
        paste_tool = shutil.which("wtype") or shutil.which("ydotool")
    else:
        read_tool = shutil.which("xclip") or shutil.which("xsel") or shutil.which("wl-paste")
        write_tool = shutil.which("xclip") or shutil.which("xsel") or shutil.which("wl-copy")
        paste_tool = shutil.which("xdotool") or shutil.which("ydotool")

    return PlatformCapabilities(
        session_type=session,
        desktop=desktop,
        clipboard_read_tool=read_tool,
        clipboard_write_tool=write_tool,
        paste_tool=paste_tool,
    )


def _run_read(cmd: list[str], timeout: float = 0.8) -> str:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return proc.stdout
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


def capture_selected_text(fallback_to_clipboard: bool = True) -> SelectionCapture:
    """Grab currently highlighted text (PRIMARY), optionally falling back to CLIPBOARD."""
    caps = detect_capabilities()

    if caps.session_type == "wayland" and shutil.which("wl-paste"):
        primary = _run_read(["wl-paste", "--primary", "--no-newline", "--type", "text/plain"])
        if not primary:
            primary = _run_read(["wl-paste", "--primary", "--no-newline"])
        if primary.strip():
            return SelectionCapture(text=primary, source="primary")

        if fallback_to_clipboard:
            clip = _run_read(["wl-paste", "--no-newline", "--type", "text/plain"])
            if not clip:
                clip = _run_read(["wl-paste", "--no-newline"])
            if clip.strip():
                return SelectionCapture(text=clip, source="clipboard")
        return SelectionCapture(text="", source="none")

    if shutil.which("xclip"):
        primary = _run_read(["xclip", "-o", "-selection", "primary"])
        if primary.strip():
            return SelectionCapture(text=primary, source="primary")
        if fallback_to_clipboard:
            clip = _run_read(["xclip", "-o", "-selection", "clipboard"])
            if clip.strip():
                return SelectionCapture(text=clip, source="clipboard")
        return SelectionCapture(text="", source="none")

    if shutil.which("xsel"):
        primary = _run_read(["xsel", "-op"])
        if primary.strip():
            return SelectionCapture(text=primary, source="primary")
        if fallback_to_clipboard:
            clip = _run_read(["xsel", "-ob"])
            if clip.strip():
                return SelectionCapture(text=clip, source="clipboard")

    return SelectionCapture(text="", source="none")


def copy_to_clipboard(text: str) -> bool:
    """Copy text to the Linux clipboard without hanging on forked Wayland/X11 helpers."""
    caps = detect_capabilities()
    encoded = text.encode("utf-8")

    # Note: wl-copy and xclip fork background processes to serve clipboard requests;
    # stdout/stderr MUST be DEVNULL so subprocess.run does not block on open pipes.
    commands: list[list[str]] = []
    if caps.session_type == "wayland" and shutil.which("wl-copy"):
        commands.append(["wl-copy", "--type", "text/plain;charset=utf-8"])
    if shutil.which("xclip"):
        commands.append(["xclip", "-selection", "clipboard"])
    if shutil.which("xsel"):
        commands.append(["xsel", "-ib"])
    if caps.session_type != "wayland" and shutil.which("wl-copy"):
        commands.append(["wl-copy", "--type", "text/plain;charset=utf-8"])

    for cmd in commands:
        try:
            proc = subprocess.run(
                cmd,
                input=encoded,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.5,
                check=False,
            )
            if proc.returncode == 0:
                return True
        except (OSError, subprocess.TimeoutExpired):
            continue
    return False


def trigger_paste(delay_seconds: float = 0.18) -> bool:
    """Simulate Ctrl+V into the previously focused window if a paste helper is installed."""
    caps = detect_capabilities()
    if not caps.paste_tool:
        return False

    if delay_seconds > 0:
        time.sleep(delay_seconds)

    tool_name = os.path.basename(caps.paste_tool)
    try:
        if tool_name == "wtype":
            proc = subprocess.run(
                ["wtype", "-M", "ctrl", "-k", "v", "-m", "ctrl"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.5,
                check=False,
            )
            return proc.returncode == 0
        if tool_name == "xdotool":
            proc = subprocess.run(
                ["xdotool", "key", "--clearmodifiers", "ctrl+v"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.5,
                check=False,
            )
            return proc.returncode == 0
        if tool_name == "ydotool":
            # Linux input keycodes: 29 = LEFTCTRL, 47 = V
            proc = subprocess.run(
                ["ydotool", "key", "29:1", "47:1", "47:0", "29:0"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.5,
                check=False,
            )
            return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False

    return False
