"""Main Galaxy AI-style floating GTK4 / Libadwaita window for Writing Assist."""

from __future__ import annotations

from collections.abc import Callable
import threading
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from writing_assist.ai_client import AIClient, AIClientError  # noqa: E402
from writing_assist.clipboard import (  # noqa: E402
    capture_selected_text,
    copy_to_clipboard,
    detect_capabilities,
    trigger_paste,
)
from writing_assist.config import AppConfig, load_config  # noqa: E402
from writing_assist.diff_utils import render_pango_diff  # noqa: E402
from writing_assist.prompts import (  # noqa: E402
    COMPOSE_FORMATS,
    COMPOSE_LENGTHS,
    COMPOSE_TONES,
    MODES,
    SUMMARIZE_FORMATS,
    WRITING_STYLES,
    GrammarResult,
    StyleVariant,
)
from writing_assist.ui.preferences import PreferencesDialog  # noqa: E402
from writing_assist.ui.widgets import ChipGroup, ResultCard  # noqa: E402


class WritingAssistWindow(Adw.ApplicationWindow):
    """Floating Writing Assist window implementing all 4 Galaxy AI modes."""

    def __init__(
        self,
        application: Adw.Application,
        *,
        daemon: bool = False,
    ) -> None:
        super().__init__(
            application=application,
            title="Writing Assist",
            default_width=600,
            default_height=680,
        )
        self._daemon = daemon
        self._config: AppConfig = load_config()
        self._active_mode: str = self._config.default_mode or "grammar"
        self._request_seq: int = 0
        self._primary_result_text: str = ""
        self._mode_buttons: dict[str, Gtk.ToggleButton] = {}
        self._suppress_mode_signal = False

        self.set_size_request(480, 520)
        self._build_ui()
        self._install_shortcuts()

        if self._daemon:
            self.connect("close-request", self._on_daemon_close_request)

    def _on_daemon_close_request(self, _window: Gtk.Window) -> bool:
        self.set_visible(False)
        return True

    def _dismiss_window(self) -> None:
        if self._daemon:
            self.set_visible(False)
        else:
            self.close()

    def _build_ui(self) -> None:
        self._toast_overlay = Adw.ToastOverlay()
        toolbar_view = Adw.ToolbarView()

        # Header bar
        header = Adw.HeaderBar()
        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        badge = Gtk.Label(label="✦ AI")
        badge.add_css_class("sparkle-badge")
        title_lbl = Gtk.Label(label="Writing Assist")
        title_lbl.add_css_class("heading")
        title_box.append(badge)
        title_box.append(title_lbl)
        header.set_title_widget(title_box)

        # Left header button: provider badge / quick settings
        self._provider_btn = Gtk.Button()
        self._provider_btn.add_css_class("flat")
        self._provider_btn.set_tooltip_text("Configure AI provider & model (Ctrl+,)")
        self._provider_btn.connect("clicked", lambda _b: self.open_preferences())
        header.pack_start(self._provider_btn)
        self._refresh_provider_badge()

        # Right header buttons: grab selection + settings
        grab_btn = Gtk.Button(icon_name="edit-paste-symbolic")
        grab_btn.set_tooltip_text("Grab selected text / clipboard (Ctrl+Shift+V)")
        grab_btn.connect("clicked", lambda _b: self.refresh_from_selection(show_toast=True))
        header.pack_end(grab_btn)

        settings_btn = Gtk.Button(icon_name="emblem-system-symbolic")
        settings_btn.set_tooltip_text("Settings (Ctrl+,)")
        settings_btn.connect("clicked", lambda _b: self.open_preferences())
        header.pack_end(settings_btn)

        help_btn = Gtk.Button(icon_name="input-keyboard-symbolic")
        help_btn.set_tooltip_text("Keyboard shortcuts (Ctrl+?)")
        help_btn.connect("clicked", lambda _b: self.show_shortcut_help())
        header.pack_end(help_btn)

        toolbar_view.add_top_bar(header)

        # Main vertical content layout
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(10)
        outer.set_margin_bottom(14)
        outer.set_margin_start(14)
        outer.set_margin_end(14)

        # 1. Galaxy AI 4-mode segmented pill bar
        outer.append(self._build_mode_bar())

        # 2. Shared Source Text Card (shown for Grammar, Style, Summarize)
        self._source_card = self._build_source_card()
        outer.append(self._source_card)

        # 3. Mode-specific control bar (Style chips / Summarize format / Compose form)
        self._controls_stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE,
            transition_duration=140,
        )
        self._controls_stack.set_vhomogeneous(False)
        self._controls_stack.add_named(self._build_grammar_controls(), "grammar")
        self._controls_stack.add_named(self._build_style_controls(), "style")
        self._controls_stack.add_named(self._build_summarize_controls(), "summarize")
        self._controls_stack.add_named(self._build_compose_controls(), "compose")
        outer.append(self._controls_stack)

        # 4. Loading indicator row (hidden when idle)
        self._loading_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._loading_box.set_halign(Gtk.Align.CENTER)
        self._loading_box.set_margin_top(6)
        self._loading_spinner = Gtk.Spinner()
        self._loading_label = Gtk.Label(label="Working...")
        self._loading_label.add_css_class("dim-label")
        self._loading_box.append(self._loading_spinner)
        self._loading_box.append(self._loading_label)
        self._loading_box.set_visible(False)
        outer.append(self._loading_box)

        # 5. Scrollable results container
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._results_box.set_margin_bottom(6)
        scrolled.set_child(self._results_box)
        outer.append(scrolled)

        # 6. Footer keyboard hint bar
        footer = Gtk.Label(
            label="Ctrl+Enter Run  •  Ctrl+1–4 Switch Mode  •  Ctrl+Shift+C Copy  •  Esc Close",
            xalign=0.5,
        )
        footer.add_css_class("dim-label")
        footer.add_css_class("caption")
        outer.append(footer)

        toolbar_view.set_content(outer)
        self._toast_overlay.set_child(toolbar_view)
        self.set_content(self._toast_overlay)

        self.set_mode(self._active_mode)
        self._show_empty_hint()

    def _build_mode_bar(self) -> Gtk.Widget:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4, homogeneous=True)
        bar.add_css_class("mode-bar")

        short_labels = {
            "grammar": "Grammar",
            "style": "Writing Style",
            "summarize": "Summarize",
            "compose": "Compose",
        }

        leader: Gtk.ToggleButton | None = None
        for idx, (mode_id, full_label, tooltip) in enumerate(MODES, start=1):
            btn = Gtk.ToggleButton(label=short_labels[mode_id])
            btn.add_css_class("mode-tab")
            btn.add_css_class("flat")
            btn.set_tooltip_text(f"{full_label} (Ctrl+{idx}) — {tooltip}")
            if leader is None:
                leader = btn
            else:
                btn.set_group(leader)
            btn.connect("toggled", self._on_mode_toggled, mode_id)
            self._mode_buttons[mode_id] = btn
            bar.append(btn)

        return bar

    def _build_source_card(self) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        card.add_css_class("source-card")

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label="Input Text", xalign=0.0)
        lbl.add_css_class("card-title")
        top.append(lbl)

        self._source_badge = Gtk.Label(label="Manual")
        self._source_badge.add_css_class("source-pill")
        top.append(self._source_badge)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        top.append(spacer)

        self._char_count_lbl = Gtk.Label(label="0 chars")
        self._char_count_lbl.add_css_class("dim-label")
        self._char_count_lbl.add_css_class("caption")
        top.append(self._char_count_lbl)

        clear_btn = Gtk.Button(label="Clear")
        clear_btn.add_css_class("flat")
        clear_btn.add_css_class("caption")
        clear_btn.connect("clicked", lambda _b: self.set_source_text("", source_label="Manual"))
        top.append(clear_btn)
        card.append(top)

        scroller = Gtk.ScrolledWindow()
        scroller.set_min_content_height(88)
        scroller.set_max_content_height(150)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._source_view = Gtk.TextView()
        self._source_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._source_view.add_css_class("input-editor")
        self._source_buffer = self._source_view.get_buffer()
        self._source_buffer.connect("changed", self._on_source_changed)
        scroller.set_child(self._source_view)
        card.append(scroller)

        return card

    def _build_grammar_controls(self) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hint = Gtk.Label(
            label="Checks spelling, grammar, and punctuation with inline diff highlights.",
            xalign=0.0,
            wrap=True,
        )
        hint.add_css_class("dim-label")
        hint.add_css_class("caption")
        hint.set_hexpand(True)
        row.append(hint)

        btn = Gtk.Button(label="✦ Check Grammar")
        btn.add_css_class("ai-action-button")
        btn.connect("clicked", lambda _b: self.run_grammar())
        row.append(btn)
        return row

    def _build_style_controls(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        style_opts = [(sid, label) for sid, label, _ in WRITING_STYLES]
        self._style_chips = ChipGroup(style_opts, initial="professional")
        box.append(self._style_chips)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.END)

        all_btn = Gtk.Button(label="Compare All 5")
        all_btn.add_css_class("pill")
        all_btn.set_tooltip_text("Generate Professional, Casual, Social, Polite, and Emojify at once")
        all_btn.connect("clicked", lambda _b: self.run_all_styles())
        actions.append(all_btn)

        one_btn = Gtk.Button(label="✦ Rewrite Style")
        one_btn.add_css_class("ai-action-button")
        one_btn.connect("clicked", lambda _b: self.run_single_style())
        actions.append(one_btn)

        box.append(actions)
        return box

    def _build_summarize_controls(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        fmt_opts = [(fid, label) for fid, label, _ in SUMMARIZE_FORMATS]
        self._summarize_chips = ChipGroup(fmt_opts, initial="standard")
        self._summarize_chips.set_hexpand(True)
        box.append(self._summarize_chips)

        btn = Gtk.Button(label="✦ Summarize")
        btn.add_css_class("ai-action-button")
        btn.set_valign(Gtk.Align.CENTER)
        btn.connect("clicked", lambda _b: self.run_summarize())
        box.append(btn)
        return box

    def _build_compose_controls(self) -> Gtk.Widget:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        card.add_css_class("source-card")

        lbl = Gtk.Label(label="What would you like to compose?", xalign=0.0)
        lbl.add_css_class("card-title")
        card.append(lbl)

        scroller = Gtk.ScrolledWindow()
        scroller.set_min_content_height(78)
        scroller.set_max_content_height(130)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._compose_view = Gtk.TextView()
        self._compose_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._compose_view.add_css_class("input-editor")
        self._compose_buffer = self._compose_view.get_buffer()
        scroller.set_child(self._compose_view)
        card.append(scroller)

        # Tone / Format / Length rows matching Galaxy AI Composer
        self._compose_tone_chips = ChipGroup(COMPOSE_TONES, initial="standard")
        self._compose_format_chips = ChipGroup(COMPOSE_FORMATS, initial="standard")
        self._compose_length_chips = ChipGroup(COMPOSE_LENGTHS, initial="medium")

        for caption, widget in (
            ("Tone", self._compose_tone_chips),
            ("Format", self._compose_format_chips),
            ("Length", self._compose_length_chips),
        ):
            opt_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            cap = Gtk.Label(label=caption, xalign=0.0)
            cap.add_css_class("dim-label")
            cap.add_css_class("caption")
            cap.set_size_request(54, -1)
            cap.set_valign(Gtk.Align.CENTER)
            opt_row.append(cap)
            widget.set_hexpand(True)
            opt_row.append(widget)
            card.append(opt_row)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_row.set_halign(Gtk.Align.END)

        clear_btn = Gtk.Button(label="Clear")
        clear_btn.add_css_class("flat")
        clear_btn.add_css_class("pill")
        clear_btn.connect("clicked", lambda _b: self._compose_buffer.set_text(""))
        btn_row.append(clear_btn)

        gen_btn = Gtk.Button(label="✦ Generate Draft")
        gen_btn.add_css_class("ai-action-button")
        gen_btn.connect("clicked", lambda _b: self.run_compose())
        btn_row.append(gen_btn)

        card.append(btn_row)
        return card

    def _install_shortcuts(self) -> None:
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key_ctrl.connect("key-pressed", self._on_key_pressed)
        self.add_controller(key_ctrl)

    def _on_key_pressed(
        self,
        _controller: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        state: Gdk.ModifierType,
    ) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)

        if state & (Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK
                    | Gdk.ModifierType.META_MASK | Gdk.ModifierType.HYPER_MASK):
            return False

        if ctrl and keyval == Gdk.KEY_question:
            self.show_shortcut_help()
            return True

        if ctrl and not shift and keyval in (Gdk.KEY_l, Gdk.KEY_L):
            view = self._compose_view if self._active_mode == "compose" else self._source_view
            view.grab_focus()
            return True

        if ctrl and shift and keyval in (Gdk.KEY_v, Gdk.KEY_V):
            self.refresh_from_selection(show_toast=True)
            return True

        if keyval == Gdk.KEY_Escape and not ctrl and not shift:
            self._dismiss_window()
            return True

        if ctrl and not shift and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.run_active_mode()
            return True

        if ctrl and not shift and keyval == Gdk.KEY_comma:
            self.open_preferences()
            return True

        if ctrl and shift and keyval in (Gdk.KEY_C, Gdk.KEY_c):
            if self._primary_result_text:
                self._copy_text(self._primary_result_text)
                return True

        if ctrl and not shift and keyval in (Gdk.KEY_1, Gdk.KEY_2, Gdk.KEY_3, Gdk.KEY_4):
            idx = keyval - Gdk.KEY_1
            if 0 <= idx < len(MODES):
                self.set_mode(MODES[idx][0])
                return True

        return False

    def show_shortcut_help(self) -> None:
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Keyboard shortcuts",
            body=("Ctrl+Enter — Run active mode\n"
                  "Ctrl+1–4 — Grammar, Style, Summarize, Compose\n"
                  "Ctrl+L — Focus editor\n"
                  "Ctrl+Shift+V — Grab selection / clipboard\n"
                  "Ctrl+Shift+C — Copy primary result\n"
                  "Ctrl+, — Settings\n"
                  "Ctrl+? — Keyboard shortcuts\n"
                  "Escape — Dismiss window"),
        )
        dialog.add_response("close", "Close")
        dialog.set_default_response("close")
        dialog.set_close_response("close")
        dialog.present()

    def _refresh_provider_badge(self) -> None:
        preset = self._config.get_preset()
        short_model = self._config.model
        if len(short_model) > 18:
            short_model = short_model[:16] + "…"
        self._provider_btn.set_label(f"{preset.label.split()[0]} · {short_model}")

    def _on_mode_toggled(self, button: Gtk.ToggleButton, mode_id: str) -> None:
        if self._suppress_mode_signal or not button.get_active():
            return
        self.set_mode(mode_id)

    def set_mode(self, mode_id: str) -> None:
        if mode_id not in self._mode_buttons:
            mode_id = "grammar"
        self._active_mode = mode_id

        self._suppress_mode_signal = True
        try:
            self._mode_buttons[mode_id].set_active(True)
        finally:
            self._suppress_mode_signal = False

        self._controls_stack.set_visible_child_name(mode_id)
        self._source_card.set_visible(mode_id != "compose")

        if mode_id == "compose":
            self._compose_view.grab_focus()
        else:
            self._source_view.grab_focus()

    def _on_source_changed(self, _buf: Gtk.TextBuffer) -> None:
        text = self.get_source_text()
        self._char_count_lbl.set_text(f"{len(text)} chars")

    def get_source_text(self) -> str:
        start = self._source_buffer.get_start_iter()
        end = self._source_buffer.get_end_iter()
        return self._source_buffer.get_text(start, end, True)

    def set_source_text(self, text: str, *, source_label: str = "Manual") -> None:
        self._source_buffer.set_text(text)
        self._source_badge.set_text(source_label)

    def get_compose_prompt(self) -> str:
        start = self._compose_buffer.get_start_iter()
        end = self._compose_buffer.get_end_iter()
        return self._compose_buffer.get_text(start, end, True)

    def prepare_for_presentation(
        self,
        *,
        mode: str | None = None,
        initial_text: str | None = None,
    ) -> None:
        """Refresh config, capture selection if requested, and switch to target mode."""
        self._config = load_config()
        self._refresh_provider_badge()

        if mode:
            self.set_mode(mode)

        if initial_text is not None:
            if self._active_mode == "compose":
                self._compose_buffer.set_text(initial_text)
            else:
                self.set_source_text(initial_text, source_label="CLI")
        elif self._config.auto_capture_selection:
            self.refresh_from_selection(show_toast=False)

        if (
            self._active_mode == "grammar"
            and self._config.auto_run_grammar
            and self.get_source_text().strip()
        ):
            self.run_grammar()

    def refresh_from_selection(self, *, show_toast: bool = False) -> None:
        capture = capture_selected_text(fallback_to_clipboard=True)
        if capture.text:
            label = "Selection" if capture.source == "primary" else "Clipboard"
            self.set_source_text(capture.text, source_label=label)
            if show_toast:
                self.show_toast(f"Captured text from {label.lower()}")
        elif show_toast:
            self.show_toast("No highlighted text or clipboard text found")

    def show_toast(self, message: str) -> None:
        toast = Adw.Toast(title=message, timeout=2)
        self._toast_overlay.add_toast(toast)

    def open_preferences(self) -> None:
        dialog = PreferencesDialog(self._config, on_saved=self._on_config_saved)
        dialog.present(self)

    def _on_config_saved(self, updated: AppConfig) -> None:
        self._config = updated
        self._refresh_provider_badge()
        self.show_toast("Settings saved")

    def _clear_results(self) -> None:
        self._primary_result_text = ""
        child = self._results_box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            self._results_box.remove(child)
            child = next_child

    def _show_empty_hint(self) -> None:
        self._clear_results()
        status = Adw.StatusPage(
            icon_name="document-edit-symbolic",
            title="Ready to Assist",
            description=(
                "Highlight text in any app and trigger your shortcut, or type above.\n"
                "Press Ctrl+Enter to run the active mode."
            ),
        )
        status.add_css_class("compact")
        self._results_box.append(status)

    def _set_loading(self, active: bool, label: str = "Generating...") -> None:
        self._loading_box.set_visible(active)
        self._loading_label.set_text(label)
        if active:
            self._loading_spinner.start()
        else:
            self._loading_spinner.stop()

    def _show_error(self, message: str) -> None:
        self._clear_results()
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("error-card")

        title = Gtk.Label(label="Couldn't complete request", xalign=0.0)
        title.add_css_class("card-title")
        card.append(title)

        body = Gtk.Label(label=message, xalign=0.0, wrap=True, selectable=True)
        card.append(body)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        settings_btn = Gtk.Button(label="Open Settings")
        settings_btn.add_css_class("pill")
        settings_btn.connect("clicked", lambda _b: self.open_preferences())
        btn_row.append(settings_btn)

        retry_btn = Gtk.Button(label="Retry")
        retry_btn.add_css_class("pill")
        retry_btn.add_css_class("suggested-action")
        retry_btn.connect("clicked", lambda _b: self.run_active_mode())
        btn_row.append(retry_btn)

        card.append(btn_row)
        self._results_box.append(card)

    def _run_async(
        self,
        *,
        loading_text: str,
        worker: Callable[[AIClient], Any],
        on_success: Callable[[Any], None],
    ) -> None:
        self._request_seq += 1
        req_id = self._request_seq
        self._set_loading(True, loading_text)

        client = AIClient(self._config)

        def _thread_fn() -> None:
            try:
                result = worker(client)
                GLib.idle_add(self._finish_request, req_id, result, None, on_success)
            except AIClientError as exc:
                GLib.idle_add(self._finish_request, req_id, None, str(exc), on_success)
            except Exception as exc:  # pragma: no cover - defensive UI guard
                GLib.idle_add(self._finish_request, req_id, None, str(exc), on_success)

        threading.Thread(target=_thread_fn, daemon=True).start()

    def _finish_request(
        self,
        req_id: int,
        result: Any,
        error: str | None,
        on_success: Callable[[Any], None],
    ) -> bool:
        if req_id != self._request_seq:
            return False
        self._set_loading(False)
        if error is not None:
            self._show_error(error)
        else:
            on_success(result)
        return False

    def run_active_mode(self) -> None:
        if self._active_mode == "grammar":
            self.run_grammar()
        elif self._active_mode == "style":
            self.run_single_style()
        elif self._active_mode == "summarize":
            self.run_summarize()
        elif self._active_mode == "compose":
            self.run_compose()

    # ── Mode 1: Spelling & Grammar ───────────────────────────────────────
    def run_grammar(self) -> None:
        text = self.get_source_text().strip()
        if not text:
            self.show_toast("Enter or select some text to check first")
            return

        self._run_async(
            loading_text="Checking spelling & grammar...",
            worker=lambda client: client.check_grammar(text),
            on_success=lambda res: self._render_grammar_result(text, res),
        )

    def _render_grammar_result(self, original: str, result: GrammarResult) -> None:
        self._clear_results()
        self._primary_result_text = result.corrected

        if not result.has_changes:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.add_css_class("success-card")
            title = Gtk.Label(label="✓ Looks great!", xalign=0.0)
            title.add_css_class("card-title")
            body = Gtk.Label(
                label="No spelling or grammar issues were found in your text.",
                xalign=0.0,
                wrap=True,
            )
            card.append(title)
            card.append(body)
            self._results_box.append(card)
            return

        diff_markup = render_pango_diff(original, result.corrected)
        card = ResultCard(
            title="Spelling & Grammar",
            subtitle=f"{len(result.changes)} fix{'es' if len(result.changes) != 1 else ''}"
            if result.changes
            else "Corrected",
            text=result.corrected,
            pango_markup=diff_markup,
            changes=result.changes,
            accent=True,
            on_copy=self._copy_text,
            on_replace=self._replace_text,
            on_regenerate=self.run_grammar,
        )
        self._results_box.append(card)

    # ── Mode 2: Writing Style ────────────────────────────────────────────
    def run_single_style(self) -> None:
        text = self.get_source_text().strip()
        if not text:
            self.show_toast("Enter or select some text to rewrite first")
            return
        style_id = self._style_chips.active_id
        self._run_async(
            loading_text=f"Rewriting in {style_id.title()} style...",
            worker=lambda client: client.rewrite_style(text, style_id),
            on_success=self._render_single_style,
        )

    def _render_single_style(self, variant: StyleVariant) -> None:
        self._clear_results()
        self._primary_result_text = variant.text
        card = ResultCard(
            title=variant.label,
            subtitle="Writing Style",
            text=variant.text,
            accent=True,
            on_copy=self._copy_text,
            on_replace=self._replace_text,
            on_regenerate=self.run_single_style,
        )
        self._results_box.append(card)

    def run_all_styles(self) -> None:
        text = self.get_source_text().strip()
        if not text:
            self.show_toast("Enter or select some text to rewrite first")
            return
        self._run_async(
            loading_text="Generating all 5 Galaxy AI writing styles...",
            worker=lambda client: client.rewrite_all_styles(text),
            on_success=lambda variants: self._render_all_styles(text, variants),
        )

    def _render_all_styles(self, original: str, variants: list[StyleVariant]) -> None:
        self._clear_results()
        if not variants:
            self._show_error("The model did not return any style variations.")
            return

        self._primary_result_text = variants[0].text

        # Reference Original card (just like Galaxy AI Writing Style)
        orig_card = ResultCard(
            title="Original",
            text=original,
            on_copy=self._copy_text,
        )
        self._results_box.append(orig_card)

        for idx, variant in enumerate(variants):
            card = ResultCard(
                title=variant.label,
                text=variant.text,
                accent=(idx == 0),
                on_copy=self._copy_text,
                on_replace=self._replace_text,
                on_regenerate=self.run_all_styles if idx == 0 else None,
            )
            self._results_box.append(card)

    # ── Mode 3: Summarize ────────────────────────────────────────────────
    def run_summarize(self) -> None:
        text = self.get_source_text().strip()
        if not text:
            self.show_toast("Enter or select some text to summarize first")
            return
        fmt = self._summarize_chips.active_id
        fmt_label = next((lbl for fid, lbl, _ in SUMMARIZE_FORMATS if fid == fmt), "Standard")
        self._run_async(
            loading_text=f"Summarizing ({fmt_label})...",
            worker=lambda client: client.summarize(text, fmt=fmt),
            on_success=lambda summary: self._render_summary(summary, fmt_label),
        )

    def _render_summary(self, summary: str, fmt_label: str) -> None:
        self._clear_results()
        self._primary_result_text = summary
        card = ResultCard(
            title="Summary",
            subtitle=fmt_label,
            text=summary,
            accent=True,
            on_copy=self._copy_text,
            on_replace=self._replace_text,
            on_regenerate=self.run_summarize,
        )
        self._results_box.append(card)

    # ── Mode 4: Compose ──────────────────────────────────────────────────
    def run_compose(self) -> None:
        prompt = self.get_compose_prompt().strip()
        if not prompt:
            self.show_toast("Describe what you want to compose first")
            return

        tone = self._compose_tone_chips.active_id
        fmt = self._compose_format_chips.active_id
        length = self._compose_length_chips.active_id
        subtitle = f"{tone.title()} · {fmt.replace('_', ' ').title()} · {length.title()}"

        self._run_async(
            loading_text="Composing draft...",
            worker=lambda client: client.compose(
                prompt, tone=tone, fmt=fmt, length=length
            ),
            on_success=lambda draft: self._render_compose(draft, subtitle),
        )

    def _render_compose(self, draft: str, subtitle: str) -> None:
        self._clear_results()
        self._primary_result_text = draft
        card = ResultCard(
            title="Draft",
            subtitle=subtitle,
            text=draft,
            accent=True,
            replace_label="Insert",
            on_copy=self._copy_text,
            on_replace=self._replace_text,
            on_regenerate=self.run_compose,
            extra_actions=[
                ("Check Grammar", self._handoff_to_grammar),
                ("Change Style", self._handoff_to_style),
            ],
        )
        self._results_box.append(card)

    def _handoff_to_grammar(self, text: str) -> None:
        self.set_source_text(text, source_label="Draft")
        self.set_mode("grammar")
        self.run_grammar()

    def _handoff_to_style(self, text: str) -> None:
        self.set_source_text(text, source_label="Draft")
        self.set_mode("style")
        self.run_single_style()

    # ── Clipboard & Replace Actions ──────────────────────────────────────
    def _copy_text(self, text: str) -> None:
        ok = copy_to_clipboard(text)
        # Also set GTK display clipboard as a native backup
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(text)
            ok = True
        self.show_toast("Copied to clipboard" if ok else "Failed to copy to clipboard")

    def _replace_text(self, text: str) -> None:
        copy_to_clipboard(text)
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(text)

        caps = detect_capabilities()
        should_paste = self._config.auto_paste_on_replace and bool(caps.paste_tool)
        self._dismiss_window()

        if should_paste:
            threading.Thread(
                target=trigger_paste,
                kwargs={"delay_seconds": 0.18},
                daemon=True,
            ).start()
