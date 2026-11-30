"""Linux Wayland & X11 selection capture, clipboard copy, and optional auto-paste."""

from __future__ import annotations

from dataclasses import dataclass
import os
import shutil
import subprocess
import time

from writing_assist.portal_paste import (
    PortalPasteError,
    is_remote_desktop_portal_available,
    open_remote_desktop_session,
)


@dataclass(frozen=True)
class SelectionCapture:
    """Captured text and its source ('primary', 'clipboard', or 'none')."""

    text: str
    source: str


@dataclass(frozen=True)
class CaptureContext:
    """Full selection capture metadata for in-place replacement."""

    text: str
    source: str
    had_active_selection: bool
    previous_clipboard: str | None = None


@dataclass(frozen=True)
class PlatformCapabilities:
    """Detected display session and clipboard/paste utilities."""

    session_type: str
    desktop: str
    clipboard_read_tool: str | None
    clipboard_write_tool: str | None
    paste_tool: str | None
    paste_backend: str | None = None


def _is_gnome_or_kde(desktop: str) -> bool:
    tokens = [part.strip().lower() for part in desktop.split(":") if part.strip()]
    return any(tok in ("gnome", "kde", "plasma") or "gnome" in tok or "kde" in tok for tok in tokens)


def _is_ydotool_usable() -> bool:
    """Return True if ydotool is installed and its uinput device or daemon socket is accessible."""
    if not shutil.which("ydotool"):
        return False

    env_sock = os.environ.get("YDOTOOL_SOCKET", "").strip()
    if env_sock and os.path.exists(env_sock):
        return True

    uid = os.getuid() if hasattr(os, "getuid") else 0
    candidate_sockets = (
        f"/run/user/{uid}/.ydotool_socket",
        "/tmp/.ydotool_socket",
    )
    if any(os.path.exists(path) for path in candidate_sockets):
        return True

    return os.access("/dev/uinput", os.W_OK)


def _detect_session_type() -> str:
    """Fast session-type check without D-Bus/portal round trips."""
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session:
        return session
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "unknown"


def detect_capabilities() -> PlatformCapabilities:
    """Inspect current Linux session and installed clipboard/input tools."""
    session = _detect_session_type()

    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "unknown")

    read_tool = None
    write_tool = None
    paste_tool = None
    paste_backend = None

    if session == "wayland":
        read_tool = shutil.which("wl-paste") or shutil.which("xclip") or shutil.which("xsel")
        write_tool = shutil.which("wl-copy") or shutil.which("xclip") or shutil.which("xsel")
        # wtype uses zwp_virtual_keyboard_v1 which GNOME Mutter and KWin do not implement.
        if not _is_gnome_or_kde(desktop):
            wtype = shutil.which("wtype")
            if wtype:
                paste_tool = wtype
                paste_backend = "wtype"
        if paste_tool is None and _is_ydotool_usable():
            paste_tool = shutil.which("ydotool")
            paste_backend = "ydotool"
        if paste_tool is None and is_remote_desktop_portal_available():
            paste_tool = "xdg-desktop-portal (RemoteDesktop)"
            paste_backend = "portal"
    else:
        read_tool = shutil.which("xclip") or shutil.which("xsel") or shutil.which("wl-paste")
        write_tool = shutil.which("xclip") or shutil.which("xsel") or shutil.which("wl-copy")
        xdotool = shutil.which("xdotool")
        if xdotool:
            paste_tool = xdotool
            paste_backend = "xdotool"
        elif _is_ydotool_usable():
            paste_tool = shutil.which("ydotool")
            paste_backend = "ydotool"
        elif is_remote_desktop_portal_available():
            paste_tool = "xdg-desktop-portal (RemoteDesktop)"
            paste_backend = "portal"

    return PlatformCapabilities(
        session_type=session,
        desktop=desktop,
        clipboard_read_tool=read_tool,
        clipboard_write_tool=write_tool,
        paste_tool=paste_tool,
        paste_backend=paste_backend,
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
    session = _detect_session_type()

    if session == "wayland" and shutil.which("wl-paste"):
        # Always read `wl-paste --primary --no-newline` directly so any highlighted
        # selection is captured consistently on every trigger.
        primary = _run_read(["wl-paste", "--primary", "--no-newline"])
        if primary.strip():
            return SelectionCapture(text=primary, source="primary")

        if fallback_to_clipboard:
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


def read_clipboard_text() -> str | None:
    """Read current CLIPBOARD text without modifying PRIMARY selection."""
    session = _detect_session_type()

    if session == "wayland" and shutil.which("wl-paste"):
        clip = _run_read(["wl-paste", "--no-newline"])
        return clip if clip else None

    if shutil.which("xclip"):
        clip = _run_read(["xclip", "-o", "-selection", "clipboard"])
        return clip if clip else None

    if shutil.which("xsel"):
        clip = _run_read(["xsel", "-ob"])
        return clip if clip else None

    return None


def capture_selection_context(
    *,
    fallback_to_clipboard: bool = True,
    capture_previous_clipboard: bool = True,
) -> CaptureContext:
    """Capture selected text along with replacement metadata and clipboard snapshot."""
    capture = capture_selected_text(fallback_to_clipboard=fallback_to_clipboard)
    had_active = capture.source == "primary" and bool(capture.text.strip())

    prev_clip: str | None = None
    if capture_previous_clipboard:
        if capture.source == "clipboard":
            prev_clip = capture.text
        else:
            prev_clip = read_clipboard_text()

    return CaptureContext(
        text=capture.text,
        source=capture.source,
        had_active_selection=had_active,
        previous_clipboard=prev_clip,
    )


def copy_to_clipboard(text: str) -> bool:
    """Copy text to the Linux clipboard without hanging on forked Wayland/X11 helpers."""
    session = _detect_session_type()
    encoded = text.encode("utf-8")

    # Note: wl-copy and xclip fork background processes to serve clipboard requests;
    # stdout/stderr MUST be DEVNULL so subprocess.run does not block on open pipes.
    commands: list[list[str]] = []
    if session == "wayland" and shutil.which("wl-copy"):
        commands.append(["wl-copy", "--type", "text/plain;charset=utf-8"])
    if shutil.which("xclip"):
        commands.append(["xclip", "-selection", "clipboard"])
    if shutil.which("xsel"):
        commands.append(["xsel", "-ib"])
    if session != "wayland" and shutil.which("wl-copy"):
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


def trigger_cli_paste(backend: str, delay_seconds: float = 0.20) -> bool:
    """Simulate Ctrl+V using a CLI input tool ('wtype', 'xdotool', or 'ydotool')."""
    if delay_seconds > 0:
        time.sleep(delay_seconds)

    try:
        if backend == "wtype":
            proc = subprocess.run(
                ["wtype", "-M", "ctrl", "-k", "v", "-m", "ctrl"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.5,
                check=False,
            )
            return proc.returncode == 0
        if backend == "xdotool":
            proc = subprocess.run(
                ["xdotool", "key", "--clearmodifiers", "ctrl+v"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.5,
                check=False,
            )
            return proc.returncode == 0
        if backend == "ydotool":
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


def trigger_paste(
    delay_seconds: float = 0.20,
    *,
    restore_token: str = "",
    parent_window: str = "",
) -> bool:
    """Simulate Ctrl+V into the previously focused window using the best available backend."""
    caps = detect_capabilities()
    if not caps.paste_backend:
        return False

    if caps.paste_backend == "portal":
        session = None
        try:
            session = open_remote_desktop_session(
                restore_token=restore_token,
                parent_window=parent_window,
            )
            if delay_seconds > 0:
                time.sleep(delay_seconds)
            session.send_ctrl_v()
            time.sleep(0.06)
            return True
        except PortalPasteError:
            return False
        finally:
            if session is not None:
                session.close()

    return trigger_cli_paste(caps.paste_backend, delay_seconds=delay_seconds)
