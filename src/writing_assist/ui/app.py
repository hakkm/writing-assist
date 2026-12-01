"""Adw.Application single-instance entry point and CSS loader."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from writing_assist import __app_id__  # noqa: E402
from writing_assist.ui.window import WritingAssistWindow  # noqa: E402


@dataclass(frozen=True)
class _PresentationRequest:
    mode: str | None = None
    text: str | None = None
    capture_source: str | None = None
    previous_clipboard: str | None = None
    startup_id: str | None = None
    e2e_report_path: str | None = None
    e2e_replace_with: str | None = None
    e2e_dismiss: bool = False


class WritingAssistApp(Adw.Application):
    """Single-instance Libadwaita application supporting instant shortcut activation."""

    def __init__(
        self,
        *,
        initial_mode: str | None = None,
        initial_text: str | None = None,
        capture_source: str | None = None,
        previous_clipboard: str | None = None,
        daemon: bool = False,
    ) -> None:
        super().__init__(
            application_id=__app_id__,
            flags=(
                Gio.ApplicationFlags.HANDLES_COMMAND_LINE
                | Gio.ApplicationFlags.SEND_ENVIRONMENT
            ),
        )
        self._initial_mode = initial_mode
        self._initial_text = initial_text
        self._capture_source = capture_source
        self._previous_clipboard = previous_clipboard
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
            "source",
            ord("s"),
            GLib.OptionFlags.NONE,
            GLib.OptionArg.STRING,
            "Origin of pre-captured text (primary, clipboard, cli)",
            "SOURCE",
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

    def _present_window(self, req: _PresentationRequest) -> None:
        self._load_css()
        if self._window is None:
            self._window = WritingAssistWindow(self, daemon=self._daemon)
        self._window.prepare_for_presentation(
            mode=req.mode,
            initial_text=req.text,
            capture_source=req.capture_source,
            previous_clipboard=req.previous_clipboard,
        )
        if req.startup_id:
            try:
                self._window.set_startup_id(req.startup_id)
            except Exception:
                pass
        self._window.present()
        if req.e2e_report_path:
            self._window.schedule_e2e_probe(
                report_path=req.e2e_report_path,
                replace_with=req.e2e_replace_with,
                dismiss_after=req.e2e_dismiss,
            )

    def do_activate(self) -> None:  # noqa: N802 - GObject virtual override
        self._present_window(
            _PresentationRequest(
                mode=self._initial_mode,
                text=self._initial_text,
                capture_source=self._capture_source,
                previous_clipboard=self._previous_clipboard,
            )
        )

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:  # noqa: N802
        options = command_line.get_options_dict().end().unpack()
        is_remote = command_line.get_is_remote()
        mode = options.get("mode", None if is_remote else self._initial_mode)
        text = options.get("text", None if is_remote else self._initial_text)
        source = options.get("source", None if is_remote else self._capture_source)
        prev_clip = None if is_remote else self._previous_clipboard
        daemon = bool(options.get("daemon", self._daemon))
        startup_id = (
            command_line.getenv("XDG_ACTIVATION_TOKEN")
            or command_line.getenv("DESKTOP_STARTUP_ID")
            or None
        )
        e2e_report_path = command_line.getenv("WRITING_ASSIST_E2E_REPORT") or None
        e2e_replace_with = command_line.getenv("WRITING_ASSIST_E2E_REPLACE_WITH")
        e2e_dismiss = command_line.getenv("WRITING_ASSIST_E2E_DISMISS") == "1"

        if daemon:
            self._daemon = True
            if not self._held:
                self.hold()
                self._held = True

        self._present_window(
            _PresentationRequest(
                mode=mode,
                text=text,
                capture_source=source,
                previous_clipboard=prev_clip,
                startup_id=startup_id,
                e2e_report_path=e2e_report_path,
                e2e_replace_with=e2e_replace_with,
                e2e_dismiss=e2e_dismiss,
            )
        )
        return 0


def run_app(
    *,
    mode: str | None = None,
    initial_text: str | None = None,
    capture_source: str | None = None,
    previous_clipboard: str | None = None,
    daemon: bool = False,
) -> int:
    """Create and run the GTK4 / Libadwaita application."""
    app = WritingAssistApp(
        initial_mode=mode,
        initial_text=initial_text,
        capture_source=capture_source,
        previous_clipboard=previous_clipboard,
        daemon=daemon,
    )

    # Forward parsed flags through Gio command line so secondary instances
    # pass --mode / --text / --source cleanly to an already-running primary instance.
    # Use `--opt=value` syntax so captured text starting with `-` (e.g. markdown bullets)
    # is never misparsed by GLib GOptionContext as a separate CLI flag.
    gtk_argv = [sys.argv[0]]
    if mode:
        gtk_argv.append(f"--mode={mode}")
    if initial_text is not None:
        gtk_argv.append(f"--text={initial_text}")
    if capture_source:
        gtk_argv.append(f"--source={capture_source}")
    if daemon:
        gtk_argv.append("--daemon")
    return app.run(gtk_argv)
