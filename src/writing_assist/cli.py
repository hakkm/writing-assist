"""CLI entry point for Writing Assist."""

from __future__ import annotations

import argparse
import sys

from writing_assist import __version__
from writing_assist.clipboard import detect_capabilities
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

    print(f"Writing Assist v{__version__}")
    print(f"  Session:        {caps.session_type} ({caps.desktop})")
    print(f"  Clipboard read: {caps.clipboard_read_tool or 'none'}")
    print(f"  Clipboard copy: {caps.clipboard_write_tool or 'none'}")
    print(f"  Auto-paste:     {caps.paste_tool or 'none (will copy to clipboard)'}")
    print(f"  Config file:    {get_config_path()}")
    print(f"  Provider:       {preset.label} ({cfg.base_url})")
    print(f"  Model:          {cfg.model}")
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
        status = install_gnome_shortcut(binding=binding, command=args.cmd)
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

    from writing_assist.readiness import check_ui_dependencies
    _name, status, detail = check_ui_dependencies(require_display=True)
    if status == "fail":
        print("Cannot launch Writing Assist: " + detail, file=sys.stderr)
        return 1

    # Launch GTK4 / Libadwaita GUI
    try:
        from writing_assist.ui.app import run_app
    except (ImportError, ValueError) as exc:
        print(
            "Failed to load GTK4 / Libadwaita UI dependencies.\n"
            "Make sure python3-gi, gir1.2-gtk-4.0, and gir1.2-adw-1 are installed.\n"
            f"Details: {exc}",
            file=sys.stderr,
        )
        return 1

    return run_app(mode=args.mode, initial_text=args.text, daemon=args.daemon)
