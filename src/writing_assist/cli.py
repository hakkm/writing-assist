"""CLI entry point for Writing Assist."""

from __future__ import annotations

import argparse
import sys

from writing_assist import __version__
from writing_assist.clipboard import (
    CaptureContext,
    capture_selection_context,
    detect_capabilities,
)
from writing_assist.config import DEFAULT_SHORTCUT, get_config_path, load_config, save_config
from writing_assist.shortcut import (
    default_launch_command,
    get_gnome_shortcut_status,
    install_gnome_shortcut,
    uninstall_gnome_shortcut,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="writing-assist",
        description="Galaxy AI-style Writing Assist for Linux (GTK4 / Libadwaita).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--mode",
        choices=("grammar", "style", "summarize", "compose"),
        default=None,
        help="Open directly in a specific mode.",
    )
    parser.add_argument(
        "--text",
        default=None,
        help="Seed the input box with text instead of reading selection/clipboard.",
    )
    parser.add_argument(
        "--daemon",
        action="store_true",
        help="Keep running in the background so subsequent shortcut triggers open instantly.",
    )

    subparsers = parser.add_subparsers(dest="command")

    install_cmd = subparsers.add_parser(
        "install-shortcut",
        help="Register a global GNOME keyboard shortcut for Writing Assist.",
    )
    install_cmd.add_argument(
        "--binding",
        default=None,
        help=f"Keybinding accelerator (default: {DEFAULT_SHORTCUT}).",
    )
    install_cmd.add_argument(
        "--cmd",
        default=None,
        help="Override the command invoked by the shortcut.",
    )
    install_cmd.add_argument(
        "--daemon",
        action="store_true",
        help="Keep Writing Assist running in the background for instant shortcut popups.",
    )

    subparsers.add_parser(
        "uninstall-shortcut",
        help="Remove the Writing Assist GNOME keyboard shortcut.",
    )

    subparsers.add_parser(
        "status",
        help="Show detected Linux environment, AI config, and shortcut status.",
    )

    return parser


def _print_status() -> int:
    cfg = load_config()
    caps = detect_capabilities()
    shortcut = get_gnome_shortcut_status()
    preset = cfg.get_preset()
    ready_err = cfg.validate_ready()

    paste_desc = caps.paste_tool or "none (will copy to clipboard)"
    if caps.paste_backend == "portal":
        auth_state = "authorized" if cfg.portal_restore_token else "asks permission once"
        paste_desc = f"{paste_desc} [{auth_state}]"

    print(f"Writing Assist v{__version__}")
    print(f"  Session:        {caps.session_type} ({caps.desktop})")
    print(f"  Clipboard read: {caps.clipboard_read_tool or 'none'}")
    print(f"  Clipboard copy: {caps.clipboard_write_tool or 'none'}")
    print(f"  Auto-paste:     {paste_desc}")
    print(f"  Config file:    {get_config_path()}")
    print(f"  Provider:       {preset.label} ({cfg.base_url})")
    print(f"  Model:          {cfg.model}")
    print(f"  Theme:          {cfg.theme}")
    print(f"  AI Ready:       {'yes' if ready_err is None else 'no — ' + ready_err}")
    print(f"  GNOME Shortcut: {shortcut.message}")
    print(f"  Launch Command: {default_launch_command()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "status":
        return _print_status()

    if args.command == "install-shortcut":
        cfg = load_config()
        binding = args.binding or cfg.shortcut_binding or DEFAULT_SHORTCUT
        status = install_gnome_shortcut(
            binding=binding,
            command=args.cmd,
            daemon=bool(getattr(args, "daemon", False)),
        )
        print(status.message)
        if status.installed:
            cfg.shortcut_binding = binding
            save_config(cfg)
            return 0
        return 1

    if args.command == "uninstall-shortcut":
        status = uninstall_gnome_shortcut()
        print(status.message)
        return 0 if not status.installed else 1

    # Capture selection early (before GTK4/Libadwaita startup) while the source
    # app is still cleanly focused, unless explicit --text was provided.
    initial_text = args.text
    capture_context: CaptureContext | None = None
    if initial_text is not None:
        capture_context = CaptureContext(
            text=initial_text,
            source="cli",
            had_active_selection=False,
            previous_clipboard=None,
        )
    else:
        cfg = load_config()
        if cfg.auto_capture_selection:
            # Skip reading previous_clipboard here (saves 1-2 extra wl-paste calls
            # on every shortcut trigger; clipboard is snapshotted lazily on Replace).
            ctx = capture_selection_context(
                fallback_to_clipboard=True,
                capture_previous_clipboard=False,
            )
            if ctx.text:
                capture_context = ctx
                initial_text = ctx.text

    # Launch GTK4 / Libadwaita GUI
    try:
        from writing_assist.ui.app import run_app
    except ImportError as exc:
        print(
            "Failed to load GTK4 / Libadwaita UI dependencies.\n"
            "Make sure python3-gi, gir1.2-gtk-4.0, and gir1.2-adw-1 are installed.\n"
            f"Details: {exc}",
            file=sys.stderr,
        )
        return 1

    return run_app(
        mode=args.mode,
        initial_text=initial_text,
        capture_source=capture_context.source if capture_context else None,
        previous_clipboard=capture_context.previous_clipboard if capture_context else None,
        daemon=args.daemon,
    )
