"""Adw.Application single-instance entry point and CSS loader."""

from __future__ import annotations

from pathlib import Path
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from writing_assist import __app_id__  # noqa: E402
from writing_assist.ui.window import WritingAssistWindow  # noqa: E402


class WritingAssistApp(Adw.Application):
    """Single-instance Libadwaita application supporting instant shortcut activation."""

    def __init__(
        self,
        *,
        initial_mode: str | None = None,
        initial_text: str | None = None,
        daemon: bool = False,
    ) -> None:
        super().__init__(
            application_id=__app_id__,
            flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE,
        )
        self._initial_mode = initial_mode
        self._initial_text = initial_text
        self._daemon = daemon
        self._held = False
        self._window: WritingAssistWindow | None = None
        self._css_loaded = False

        self.add_main_option(
            "mode",
            ord("m"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.STRING,
            "Open directly in a specific mode (grammar, style, summarize, compose)",
            "MODE",
        )
        self.add_main_option(
            "text",
            ord("t"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.STRING,
            "Seed the input editor with text",
            "TEXT",
        )
        self.add_main_option(
            "daemon",
            ord("d"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            "Keep running in the background for instant shortcut popup",
            None,
        )

    def _load_css(self) -> None:
        if self._css_loaded:
            return
        css_path = Path(__file__).resolve().parent.parent / "assets" / "style.css"
        if css_path.exists():
            provider = Gtk.CssProvider()
            provider.load_from_path(str(css_path))
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display,
                    provider,
                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
                )
        self._css_loaded = True

    def _present_window(
        self,
        *,
        mode: str | None = None,
        text: str | None = None,
    ) -> None:
        self._load_css()
        if self._window is None:
            self._window = WritingAssistWindow(self, daemon=self._daemon)
        self._window.prepare_for_presentation(mode=mode, initial_text=text)
        self._window.present()

    def do_activate(self) -> None:  # noqa: N802 - GObject virtual override
        self._present_window(mode=self._initial_mode, text=self._initial_text)

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:  # noqa: N802
        options = command_line.get_options_dict().end().unpack()
        mode = options.get("mode", self._initial_mode)
        text = options.get("text", self._initial_text)
        daemon = bool(options.get("daemon", self._daemon))

        if daemon:
            self._daemon = True
            if not self._held:
                self.hold()
                self._held = True

        self._present_window(mode=mode, text=text)
        return 0


def run_app(
    *,
    mode: str | None = None,
    initial_text: str | None = None,
    daemon: bool = False,
) -> int:
    """Create and run the GTK4 / Libadwaita application."""
    app = WritingAssistApp(
        initial_mode=mode,
        initial_text=initial_text,
        daemon=daemon,
    )

    # Forward parsed flags through Gio command line so secondary instances
    # pass --mode / --text cleanly to an already-running primary instance.
    gtk_argv = [sys.argv[0]]
    if mode:
        gtk_argv.extend(["--mode", mode])
    if initial_text is not None:
        gtk_argv.extend(["--text", initial_text])
    if daemon:
        gtk_argv.append("--daemon")
    return app.run(gtk_argv)
