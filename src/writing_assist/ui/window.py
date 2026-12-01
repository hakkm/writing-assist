"""Main Galaxy AI-style floating GTK4 / Libadwaita window for Writing Assist."""

from __future__ import annotations

from collections.abc import Callable
import json
from pathlib import Path
import threading
import time
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

from writing_assist.ai_client import AIClient, AIClientError  # noqa: E402
from writing_assist.clipboard import (  # noqa: E402
    CaptureContext,
    capture_selection_context,
    copy_to_clipboard,
    detect_capabilities,
    read_clipboard_text,
    trigger_cli_paste,
)
from writing_assist.config import AppConfig, load_config, save_config  # noqa: E402
from writing_assist.diff_utils import render_pango_diff  # noqa: E402
from writing_assist.portal_paste import (  # noqa: E402
    PortalPasteError,
    PortalSession,
    export_gtk_parent_window_handle,
    open_remote_desktop_session,
)
from writing_assist.prompts import (  # noqa: E402
    COMPOSE_FORMATS,
    COMPOSE_LENGTHS,
    COMPOSE_TONES,
    MODES,
    RESPONSE_LANGUAGES,
    SUMMARIZE_FORMATS,
    WRITING_STYLES,
    GrammarResult,
    StyleVariant,
)
from writing_assist.ui.preferences import PreferencesDialog  # noqa: E402
from writing_assist.ui.widgets import (  # noqa: E402
    ChipGroup,
    ResponseChooser,
    ResponseOption,
)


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
        self._response_language: str = self._normalize_language(
            getattr(self._config, "response_language", "auto")
        )
        self._request_seq: int = 0
        self._primary_result_text: str = ""
        self._response_chooser: ResponseChooser | None = None
        self._append_variation_callback: Callable[[], None] | None = None
        self._mode_buttons: dict[str, Gtk.ToggleButton] = {}
        self._lang_buttons: dict[str, Gtk.ToggleButton] = {}
        self._suppress_mode_signal = False
        self._suppress_lang_signal = False
        self._replacing: bool = False
        self._authorizing_portal: bool = False
        self._cached_portal_session: PortalSession | None = None
        self._capture_context: CaptureContext = CaptureContext(
            text="",
            source="manual",
            had_active_selection=False,
            previous_clipboard=None,
        )
        self._pending_gtk_capture: bool = False

        self.set_size_request(480, 520)
        self._build_ui()
        self._install_shortcuts()
        self.connect("destroy", lambda _w: self._close_cached_portal_session())
        self.connect("notify::is-active", self._on_window_active_changed)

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

        toolbar_view.add_top_bar(self._build_header_bar())

        self._portal_banner = Adw.Banner(
            title="Enable one-time keyboard access for automatic in-place Replace",
            button_label="Enable",
        )
        self._portal_banner.connect("button-clicked", self._on_portal_banner_clicked)
        toolbar_view.add_top_bar(self._portal_banner)
        self._refresh_portal_banner()

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(10)
        outer.set_margin_bottom(14)
        outer.set_margin_start(14)
        outer.set_margin_end(14)

        outer.append(self._build_mode_bar())

        self._source_card = self._build_source_card()
        outer.append(self._source_card)

        self._controls_stack = self._build_controls_stack()
        outer.append(self._controls_stack)

        self._loading_box = self._build_loading_box()
        outer.append(self._loading_box)

        self._results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._results_box.set_vexpand(True)
        self._results_box.set_hexpand(True)
        self._results_box.set_margin_bottom(6)
        outer.append(self._results_box)

        outer.append(self._build_footer_hint())

        toolbar_view.set_content(outer)
        self._toast_overlay.set_child(toolbar_view)
        self.set_content(self._toast_overlay)

        self.set_mode(self._active_mode)
        self._show_empty_hint()

    def _build_header_bar(self) -> Adw.HeaderBar:
        header = Adw.HeaderBar()
        title_lbl = Gtk.Label(label="Writing Assist")
        title_lbl.add_css_class("heading")
        header.set_title_widget(title_lbl)

        self._provider_btn = Gtk.Button()
        self._provider_btn.add_css_class("flat")
        self._provider_btn.set_tooltip_text("Configure AI provider & model (Ctrl+,)")
        self._provider_btn.connect("clicked", lambda _b: self.open_preferences())
        header.pack_start(self._provider_btn)
        self._refresh_provider_badge()

        settings_btn = Gtk.Button(icon_name="emblem-system-symbolic")
        settings_btn.set_tooltip_text("Settings (Ctrl+,)")
        settings_btn.connect("clicked", lambda _b: self.open_preferences())
        header.pack_end(settings_btn)

        grab_btn = Gtk.Button(icon_name="edit-paste-symbolic")
        grab_btn.set_tooltip_text("Grab selected text / clipboard")
        grab_btn.connect("clicked", lambda _b: self.refresh_from_selection(show_toast=True))
        header.pack_end(grab_btn)

        header.pack_end(self._build_language_switcher())
        return header

    def _build_controls_stack(self) -> Gtk.Stack:
        stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE,
            transition_duration=140,
        )
        stack.set_vhomogeneous(False)
        stack.add_named(self._build_grammar_controls(), "grammar")
        stack.add_named(self._build_style_controls(), "style")
        stack.add_named(self._build_summarize_controls(), "summarize")
        stack.add_named(self._build_compose_controls(), "compose")
        return stack

    def _build_loading_box(self) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_halign(Gtk.Align.CENTER)
        box.set_margin_top(6)
        self._loading_spinner = Gtk.Spinner()
        self._loading_label = Gtk.Label(label="Working...")
        self._loading_label.add_css_class("dim-label")
        box.append(self._loading_spinner)
        box.append(self._loading_label)
        box.set_visible(False)
        return box

    @staticmethod
    def _build_footer_hint() -> Gtk.Label:
        footer = Gtk.Label(
            label=(
                "Ctrl+Enter Run  •  Alt+L EN/FR  •  Alt+1–9 Choose  •  "
                "Ctrl+Shift+Enter Replace  •  Esc Close"
            ),
            xalign=0.5,
        )
        footer.add_css_class("dim-label")
        footer.add_css_class("caption")
        return footer

    @staticmethod
    def _normalize_language(lang: str | None) -> str:
        valid = {lang_id for lang_id, _, _ in RESPONSE_LANGUAGES}
        cleaned = (lang or "auto").strip().lower()
        return cleaned if cleaned in valid else "auto"

    def _build_language_switcher(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        box.add_css_class("lang-switcher")
        box.set_valign(Gtk.Align.CENTER)

        leader: Gtk.ToggleButton | None = None
        self._suppress_lang_signal = True
        try:
            for lang_id, short_label, tooltip in RESPONSE_LANGUAGES:
                btn = Gtk.ToggleButton(label=short_label)
                btn.add_css_class("lang-pill")
                btn.add_css_class("flat")
                hint = f"{tooltip} (Alt+L to toggle EN/FR)" if lang_id in {"en", "fr"} else tooltip
                btn.set_tooltip_text(hint)
                if leader is None:
                    leader = btn
                else:
                    btn.set_group(leader)
                if lang_id == self._response_language:
                    btn.set_active(True)
                btn.connect("toggled", self._on_lang_toggled, lang_id)
                self._lang_buttons[lang_id] = btn
                box.append(btn)
        finally:
            self._suppress_lang_signal = False
        return box

    def _on_lang_toggled(self, button: Gtk.ToggleButton, lang_id: str) -> None:
        if self._suppress_lang_signal or not button.get_active():
            return
        self.set_response_language(lang_id, persist=True, rerun_if_results=True)

    def set_response_language(
        self,
        lang_id: str,
        *,
        persist: bool = True,
        rerun_if_results: bool = False,
    ) -> None:
        normalized = self._normalize_language(lang_id)
        changed = normalized != getattr(self, "_response_language", "auto")
        self._response_language = normalized

        buttons = getattr(self, "_lang_buttons", None)
        if buttons and normalized in buttons:
            self._suppress_lang_signal = True
            try:
                buttons[normalized].set_active(True)
            finally:
                self._suppress_lang_signal = False

        if persist:
            self._config.response_language = normalized
            save_config(self._config)

        if changed:
            names = {"auto": "Auto (match input)", "en": "English", "fr": "French"}
            if rerun_if_results and getattr(self, "_response_chooser", None) is not None:
                self.run_active_mode()
            elif persist and hasattr(self, "_toast_overlay"):
                self.show_toast(f"Response language: {names.get(normalized, normalized)}")

    def toggle_en_fr_language(self) -> str:
        """Quick-flip between English and French (Alt+L)."""
        current = getattr(self, "_response_language", "auto")
        target = "fr" if current == "en" else "en"
        self.set_response_language(target, persist=True, rerun_if_results=True)
        return target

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

        self._source_replace_btn = Gtk.Button(label="Replace")
        self._source_replace_btn.add_css_class("suggested-action")
        self._source_replace_btn.add_css_class("caption")
        self._source_replace_btn.add_css_class("pill")
        self._source_replace_btn.set_tooltip_text(
            "Replace selected text with the editor text directly (Ctrl+Shift+Enter)"
        )
        self._source_replace_btn.set_sensitive(False)
        self._source_replace_btn.connect("clicked", self._on_replace_from_source)
        top.append(self._source_replace_btn)

        clear_btn = Gtk.Button(label="Clear")
        clear_btn.add_css_class("flat")
        clear_btn.add_css_class("caption")
        clear_btn.connect("clicked", self._on_clear_source)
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
        hint.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        hint.set_max_width_chars(1)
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

        self._append_compose_option_rows(card)
        card.append(self._build_compose_action_row())
        return card

    def _append_compose_option_rows(self, card: Gtk.Box) -> None:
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

    def _build_compose_action_row(self) -> Gtk.Box:
        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        btn_row.set_hexpand(True)

        self._compose_profile_toggle = Gtk.ToggleButton()
        self._compose_profile_toggle.add_css_class("chip-button")
        self._compose_profile_toggle.set_valign(Gtk.Align.CENTER)
        btn_row.append(self._compose_profile_toggle)

        self._compose_profile_setup_btn = Gtk.Button(label="Add profile…")
        self._compose_profile_setup_btn.add_css_class("flat")
        self._compose_profile_setup_btn.add_css_class("pill")
        self._compose_profile_setup_btn.add_css_class("dim-label")
        self._compose_profile_setup_btn.set_valign(Gtk.Align.CENTER)
        self._compose_profile_setup_btn.set_tooltip_text(
            "Add your name and sign-off details in Settings for personalized drafts"
        )
        self._compose_profile_setup_btn.connect(
            "clicked", lambda _b: self.open_preferences(initial_page="profile")
        )
        btn_row.append(self._compose_profile_setup_btn)
        self._refresh_compose_profile_controls()

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        btn_row.append(spacer)

        clear_btn = Gtk.Button(label="Clear")
        clear_btn.add_css_class("flat")
        clear_btn.add_css_class("pill")
        clear_btn.connect("clicked", lambda _b: self._compose_buffer.set_text(""))
        btn_row.append(clear_btn)

        gen_btn = Gtk.Button(label="✦ Generate Draft")
        gen_btn.add_css_class("ai-action-button")
        gen_btn.connect("clicked", lambda _b: self.run_compose())
        btn_row.append(gen_btn)
        return btn_row

    def _refresh_compose_profile_controls(self) -> None:
        toggle = getattr(self, "_compose_profile_toggle", None)
        setup_btn = getattr(self, "_compose_profile_setup_btn", None)
        if toggle is None or setup_btn is None:
            return

        profile = self._config.get_user_profile()
        has_details = profile.has_details()
        toggle.set_visible(has_details)
        setup_btn.set_visible(not has_details)

        if has_details:
            short_name = profile.name.split()[0] if profile.name else ""
            if len(short_name) > 16:
                short_name = short_name[:15] + "…"
            toggle.set_label(f"Profile: {short_name}" if short_name else "Use profile")
            toggle.set_active(bool(self._config.use_profile_in_compose))
            toggle.set_tooltip_text(
                "Include your saved profile details in this draft (click to skip for one-off drafts)"
            )

    def _install_shortcuts(self) -> None:
        key_ctrl = Gtk.EventControllerKey()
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
        alt = bool(state & Gdk.ModifierType.ALT_MASK)

        if keyval == Gdk.KEY_Escape:
            self._dismiss_window()
            return True

        chooser = getattr(self, "_response_chooser", None)
        if alt and not ctrl and self._handle_alt_shortcut(keyval, chooser):
            return True
        if ctrl and self._handle_ctrl_shortcut(keyval, shift, chooser):
            return True
        return False

    def _handle_alt_shortcut(self, keyval: int, chooser: ResponseChooser | None) -> bool:
        if keyval in (Gdk.KEY_L, Gdk.KEY_l):
            self.toggle_en_fr_language()
            return True
        if chooser is None:
            return False
        if Gdk.KEY_1 <= keyval <= Gdk.KEY_9:
            return chooser.select_index(keyval - Gdk.KEY_1)
        if keyval == Gdk.KEY_Left:
            return chooser.select_relative(-1)
        if keyval == Gdk.KEY_Right:
            return chooser.select_relative(1)
        return False

    def _handle_ctrl_shortcut(
        self,
        keyval: int,
        shift: bool,
        chooser: ResponseChooser | None,
    ) -> bool:
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            return self._handle_ctrl_enter(shift)
        if shift:
            return self._handle_ctrl_shift_shortcut(keyval)
        return self._handle_ctrl_plain_shortcut(keyval, chooser)

    def _handle_ctrl_enter(self, shift: bool) -> bool:
        if shift:
            target_text = self._primary_result_text or (
                self.get_source_text() if self._active_mode != "compose" else ""
            )
            if target_text.strip():
                self._replace_text(target_text, from_keyboard_shortcut=True)
                return True
            return False
        self.run_active_mode()
        return True

    def _handle_ctrl_shift_shortcut(self, keyval: int) -> bool:
        if keyval in (Gdk.KEY_C, Gdk.KEY_c) and self._primary_result_text:
            self._copy_text(self._primary_result_text)
            return True
        return False

    def _handle_ctrl_plain_shortcut(
        self,
        keyval: int,
        chooser: ResponseChooser | None,
    ) -> bool:
        if keyval in (Gdk.KEY_R, Gdk.KEY_r):
            append_cb = getattr(self, "_append_variation_callback", None)
            if append_cb is not None:
                append_cb()
                return True
        elif keyval in (Gdk.KEY_D, Gdk.KEY_d):
            if chooser is not None and chooser.selected_option is not None:
                before = chooser._diff_enabled
                return chooser.toggle_diff() != before
        elif keyval == Gdk.KEY_comma:
            self.open_preferences()
            return True
        elif keyval in (Gdk.KEY_1, Gdk.KEY_2, Gdk.KEY_3, Gdk.KEY_4):
            idx = keyval - Gdk.KEY_1
            if 0 <= idx < len(MODES):
                self.set_mode(MODES[idx][0])
                return True
        return False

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

    def _replace_button_label(self) -> str:
        ctx = getattr(self, "_capture_context", None)
        if ctx is not None and ctx.had_active_selection:
            return "Replace"
        return "Insert"

    def _refresh_source_replace_button(self) -> None:
        btn = getattr(self, "_source_replace_btn", None)
        if btn is not None:
            btn.set_label(self._replace_button_label())
            btn.set_sensitive(bool(self.get_source_text().strip()))
        chooser = getattr(self, "_response_chooser", None)
        if chooser is not None and self._active_mode != "compose":
            chooser.set_replace_label(self._replace_button_label())

    def _on_replace_from_source(self, _button: Gtk.Button) -> None:
        text = self.get_source_text()
        if not text.strip():
            self.show_toast("Enter or select some text to replace first")
            return
        self._replace_text(text, from_keyboard_shortcut=False)

    def _on_source_changed(self, _buf: Gtk.TextBuffer) -> None:
        text = self.get_source_text()
        self._char_count_lbl.set_text(f"{len(text)} chars")
        self._refresh_source_replace_button()

    def get_source_text(self) -> str:
        start = self._source_buffer.get_start_iter()
        end = self._source_buffer.get_end_iter()
        return self._source_buffer.get_text(start, end, True)

    def set_source_text(self, text: str, *, source_label: str = "Manual") -> None:
        self._source_buffer.set_text(text)
        self._source_badge.set_text(source_label)
        self._refresh_source_replace_button()

    def get_compose_prompt(self) -> str:
        start = self._compose_buffer.get_start_iter()
        end = self._compose_buffer.get_end_iter()
        return self._compose_buffer.get_text(start, end, True)

    def _on_clear_source(self, _button: Gtk.Button) -> None:
        self._capture_context = CaptureContext(
            text="",
            source="manual",
            had_active_selection=False,
            previous_clipboard=self._capture_context.previous_clipboard,
        )
        self.set_source_text("", source_label="Manual")

    @staticmethod
    def _source_label_for(source: str) -> str:
        mapping = {
            "primary": "Selection",
            "clipboard": "Clipboard",
            "cli": "CLI",
            "manual": "Manual",
        }
        return mapping.get(source, "Manual")

    def _current_input_text(self) -> str:
        if self._active_mode == "compose" and hasattr(self, "_compose_buffer"):
            return self.get_compose_prompt()
        if hasattr(self, "_source_buffer"):
            return self.get_source_text()
        return ""

    def _clear_stale_results(self) -> None:
        if hasattr(self, "_results_box"):
            self._show_empty_hint()
        else:
            self._primary_result_text = ""

    def _apply_captured_context(
        self,
        ctx: CaptureContext,
        previous_text: str,
        has_existing_result: bool,
    ) -> bool:
        self._capture_context = ctx
        same_input_with_result = (
            has_existing_result
            and bool(ctx.text.strip())
            and ctx.text.strip() == previous_text.strip()
        )
        label = self._source_label_for(ctx.source)
        if not same_input_with_result:
            self._clear_stale_results()
            if self._active_mode == "compose":
                self._compose_buffer.set_text(ctx.text)
            else:
                self.set_source_text(ctx.text, source_label=label)
        elif self._active_mode != "compose":
            if hasattr(self, "_source_badge"):
                self._source_badge.set_text(label)
            self._refresh_source_replace_button()
        return same_input_with_result

    def _build_initial_capture_context(
        self,
        initial_text: str,
        capture_source: str | None,
        previous_clipboard: str | None,
    ) -> CaptureContext:
        resolved_source = capture_source or "cli"
        had_selection = resolved_source == "primary" and bool(initial_text.strip())
        prev_clip = previous_clipboard
        if prev_clip is None and resolved_source == "clipboard":
            prev_clip = initial_text
        return CaptureContext(
            text=initial_text,
            source=resolved_source,
            had_active_selection=had_selection,
            previous_clipboard=prev_clip,
        )

    def _reset_empty_capture_context(self) -> None:
        self._clear_stale_results()
        self._capture_context = CaptureContext(
            text="",
            source="manual",
            had_active_selection=False,
            previous_clipboard=None,
        )
        if self._active_mode != "compose":
            self.set_source_text("", source_label="Manual")
        self._pending_gtk_capture = True

    def prepare_for_presentation(
        self,
        *,
        mode: str | None = None,
        initial_text: str | None = None,
        capture_source: str | None = None,
        previous_clipboard: str | None = None,
    ) -> None:
        """Refresh config, apply early capture or read selection, and switch mode."""
        self._config = load_config()
        self.set_response_language(
            getattr(self._config, "response_language", "auto"),
            persist=False,
            rerun_if_results=False,
        )
        self._refresh_provider_badge()
        self._refresh_portal_banner()
        self._pending_gtk_capture = False

        if mode:
            self.set_mode(mode)

        previous_text = self._current_input_text()
        has_existing_result = bool(getattr(self, "_primary_result_text", ""))
        same_input_with_result = False

        if initial_text is not None:
            ctx = self._build_initial_capture_context(
                initial_text,
                capture_source,
                previous_clipboard,
            )
            same_input_with_result = self._apply_captured_context(
                ctx, previous_text, has_existing_result
            )
        elif self._config.auto_capture_selection:
            ctx = capture_selection_context(
                fallback_to_clipboard=True,
                capture_previous_clipboard=False,
            )
            if ctx.text:
                same_input_with_result = self._apply_captured_context(
                    ctx, previous_text, has_existing_result
                )
            else:
                self._reset_empty_capture_context()

        if (
            not same_input_with_result
            and self._active_mode == "grammar"
            and self._config.auto_run_grammar
            and self.get_source_text().strip()
        ):
            self.run_grammar()

    def _on_window_active_changed(self, _window: Gtk.Window, _pspec: object) -> None:
        """Fallback to GTK4 primary/clipboard read once Wayland grants window focus."""
        if not self._pending_gtk_capture or not self.is_active():
            return
        self._pending_gtk_capture = False
        self._capture_via_gtk_clipboard()

    def _capture_via_gtk_clipboard(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        primary = display.get_primary_clipboard()
        if primary is not None:
            primary.read_text_async(None, self._on_gtk_primary_read, display)
            return
        clipboard = display.get_clipboard()
        if clipboard is not None:
            clipboard.read_text_async(None, self._on_gtk_clipboard_read, None)

    def _on_gtk_primary_read(self, clipboard: Any, res: Any, display: Any) -> None:
        text = ""
        try:
            text = clipboard.read_text_finish(res) or ""
        except Exception:
            text = ""
        if text.strip():
            self._capture_context = CaptureContext(
                text=text,
                source="primary",
                had_active_selection=True,
                previous_clipboard=read_clipboard_text(),
            )
            if self._active_mode == "compose":
                self._compose_buffer.set_text(text)
            else:
                self.set_source_text(text, source_label="Selection")
            if self._active_mode == "grammar" and self._config.auto_run_grammar:
                self.run_grammar()
            return

        sys_clip = display.get_clipboard() if display is not None else None
        if sys_clip is not None:
            sys_clip.read_text_async(None, self._on_gtk_clipboard_read, None)

    def _on_gtk_clipboard_read(self, clipboard: Any, res: Any, _user_data: Any) -> None:
        text = ""
        try:
            text = clipboard.read_text_finish(res) or ""
        except Exception:
            text = ""
        if text.strip():
            self._capture_context = CaptureContext(
                text=text,
                source="clipboard",
                had_active_selection=False,
                previous_clipboard=text,
            )
            if self._active_mode == "compose":
                self._compose_buffer.set_text(text)
            else:
                self.set_source_text(text, source_label="Clipboard")
            if self._active_mode == "grammar" and self._config.auto_run_grammar:
                self.run_grammar()

    def refresh_from_selection(self, *, show_toast: bool = False) -> bool:
        ctx = capture_selection_context(
            fallback_to_clipboard=True,
            capture_previous_clipboard=True,
        )
        if ctx.text:
            self._capture_context = ctx
            label = self._source_label_for(ctx.source)
            self.set_source_text(ctx.text, source_label=label)
            if show_toast:
                self.show_toast(f"Captured text from {label.lower()}")
            return True
        if show_toast:
            self.show_toast("No highlighted text or clipboard text found")
        return False

    def show_toast(self, message: str) -> None:
        toast = Adw.Toast(title=message, timeout=2)
        self._toast_overlay.add_toast(toast)

    def open_preferences(self, *, initial_page: str | None = None) -> None:
        dialog = PreferencesDialog(
            self._config,
            on_saved=self._on_config_saved,
            initial_page=initial_page,
        )
        dialog.present(self)

    def _on_config_saved(self, updated: AppConfig) -> None:
        if updated.portal_restore_token != self._config.portal_restore_token:
            self._close_cached_portal_session()
        self._config = updated
        self._refresh_provider_badge()
        self._refresh_portal_banner()
        self._refresh_compose_profile_controls()
        self.show_toast("Settings saved")

    def _clear_results(self) -> None:
        self._primary_result_text = ""
        self._response_chooser = None
        self._append_variation_callback = None
        child = self._results_box.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            self._results_box.remove(child)
            child = next_child

    def _on_chooser_selection_changed(self, text: str) -> None:
        self._primary_result_text = text

    def _show_response_chooser(
        self,
        options: list[ResponseOption],
        *,
        replace_label: str | None = None,
        on_add_variation: Callable[[], None] | None = None,
        extra_actions: list[tuple[str, Callable[[str], None]]] | None = None,
    ) -> ResponseChooser:
        self._clear_results()
        chooser = ResponseChooser(
            options,
            replace_label=replace_label or self._replace_button_label(),
            on_copy=self._copy_text,
            on_replace=self._replace_text,
            on_add_variation=on_add_variation,
            on_selection_changed=self._on_chooser_selection_changed,
            extra_actions=extra_actions,
        )
        self._response_chooser = chooser
        self._append_variation_callback = on_add_variation
        self._primary_result_text = chooser.selected_text
        self._results_box.append(chooser)
        return chooser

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
        status.set_vexpand(True)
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
        body.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        body.set_max_width_chars(1)
        body.set_hexpand(True)
        body.set_valign(Gtk.Align.START)

        err_scroller = Gtk.ScrolledWindow()
        err_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        err_scroller.set_propagate_natural_width(False)
        err_scroller.set_propagate_natural_height(True)
        err_scroller.set_max_content_height(180)
        err_scroller.set_child(body)
        card.append(err_scroller)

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
    def run_grammar(self, *, append: bool = False) -> None:
        text = self.get_source_text().strip()
        if not text:
            self.show_toast("Enter or select some text to check first")
            return

        lang = getattr(self, "_response_language", "auto")
        self._run_async(
            loading_text=(
                "Generating another grammar take..."
                if append
                else "Checking spelling & grammar..."
            ),
            worker=lambda client: client.check_grammar(text, language=lang),
            on_success=lambda res: self._render_grammar_result(text, res, append=append),
        )

    def _render_grammar_result(
        self,
        original: str,
        result: GrammarResult,
        *,
        append: bool = False,
    ) -> None:
        if not result.has_changes:
            if append and self._response_chooser is not None:
                self.show_toast("No additional grammar changes suggested")
                return
            self._clear_results()
            self._primary_result_text = result.corrected
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.add_css_class("success-card")
            title = Gtk.Label(label="✓ Looks great!", xalign=0.0)
            title.add_css_class("card-title")
            body = Gtk.Label(
                label="No spelling or grammar issues were found in your text.",
                xalign=0.0,
                wrap=True,
            )
            body.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            body.set_max_width_chars(1)
            body.set_hexpand(True)
            card.append(title)
            card.append(body)
            self._results_box.append(card)
            return

        diff_markup = render_pango_diff(original, result.corrected)
        subtitle = (
            f"{len(result.changes)} fix{'es' if len(result.changes) != 1 else ''}"
            if result.changes
            else "Corrected"
        )
        if append and self._response_chooser is not None:
            take_num = len(self._response_chooser.options) + 1
            self._response_chooser.add_option(
                ResponseOption(
                    option_id=f"grammar-{take_num}",
                    label=f"Take {take_num}",
                    subtitle=subtitle,
                    text=result.corrected,
                    original_text=original,
                    pango_markup=diff_markup,
                    changes=result.changes,
                    show_diff_by_default=True,
                ),
                select=True,
            )
            return

        self._show_response_chooser(
            [
                ResponseOption(
                    option_id="grammar-1",
                    label="Corrected",
                    subtitle=subtitle,
                    text=result.corrected,
                    original_text=original,
                    pango_markup=diff_markup,
                    changes=result.changes,
                    show_diff_by_default=True,
                )
            ],
            on_add_variation=lambda: self.run_grammar(append=True),
        )

    # ── Mode 2: Writing Style ────────────────────────────────────────────
    def run_single_style(
        self,
        *,
        append: bool = False,
        style_id_override: str | None = None,
    ) -> None:
        text = self.get_source_text().strip()
        if not text:
            self.show_toast("Enter or select some text to rewrite first")
            return
        style_id = style_id_override or self._style_chips.active_id
        lang = getattr(self, "_response_language", "auto")
        self._run_async(
            loading_text=(
                f"Generating another {style_id.title()} take..."
                if append
                else f"Rewriting in {style_id.title()} style..."
            ),
            worker=lambda client: client.rewrite_style(text, style_id, language=lang),
            on_success=lambda variant: self._render_single_style(
                text, variant, append=append
            ),
        )

    def _render_single_style(
        self,
        original: str,
        variant: StyleVariant,
        *,
        append: bool = False,
    ) -> None:
        if append and self._response_chooser is not None:
            take_num = len(self._response_chooser.options) + 1
            self._response_chooser.add_option(
                ResponseOption(
                    option_id=f"{variant.style_id}-{take_num}",
                    label=f"{variant.label} #{take_num}",
                    subtitle="Writing Style",
                    text=variant.text,
                    original_text=original,
                ),
                select=True,
            )
            return

        self._show_response_chooser(
            [
                ResponseOption(
                    option_id=variant.style_id,
                    label=variant.label,
                    subtitle="Writing Style",
                    text=variant.text,
                    original_text=original,
                )
            ],
            on_add_variation=lambda: self.run_single_style(
                append=True, style_id_override=variant.style_id
            ),
        )

    def run_all_styles(self) -> None:
        text = self.get_source_text().strip()
        if not text:
            self.show_toast("Enter or select some text to rewrite first")
            return
        lang = getattr(self, "_response_language", "auto")
        self._run_async(
            loading_text="Generating all 5 Galaxy AI writing styles...",
            worker=lambda client: client.rewrite_all_styles(text, language=lang),
            on_success=lambda variants: self._render_all_styles(text, variants),
        )

    def _add_variation_for_selected_style(self) -> None:
        chooser = self._response_chooser
        selected_id = (
            chooser.selected_option.option_id.split("-")[0]
            if chooser is not None and chooser.selected_option is not None
            else self._style_chips.active_id
        )
        valid_ids = {sid for sid, _, _ in WRITING_STYLES}
        style_id = selected_id if selected_id in valid_ids else self._style_chips.active_id
        self.run_single_style(append=True, style_id_override=style_id)

    def _render_all_styles(self, original: str, variants: list[StyleVariant]) -> None:
        if not variants:
            self._show_error("The model did not return any style variations.")
            return

        options = [
            ResponseOption(
                option_id=variant.style_id,
                label=variant.label,
                subtitle="Writing Style",
                text=variant.text,
                original_text=original,
            )
            for variant in variants
        ]
        self._show_response_chooser(
            options,
            on_add_variation=self._add_variation_for_selected_style,
        )

    # ── Mode 3: Summarize ────────────────────────────────────────────────
    def run_summarize(self, *, append: bool = False) -> None:
        text = self.get_source_text().strip()
        if not text:
            self.show_toast("Enter or select some text to summarize first")
            return
        fmt = self._summarize_chips.active_id
        fmt_label = next((lbl for fid, lbl, _ in SUMMARIZE_FORMATS if fid == fmt), "Standard")
        lang = getattr(self, "_response_language", "auto")
        self._run_async(
            loading_text=(
                f"Generating another summary ({fmt_label})..."
                if append
                else f"Summarizing ({fmt_label})..."
            ),
            worker=lambda client: client.summarize(text, fmt=fmt, language=lang),
            on_success=lambda summary: self._render_summary(
                text, summary, fmt_label, append=append
            ),
        )

    def _render_summary(
        self,
        original: str,
        summary: str,
        fmt_label: str,
        *,
        append: bool = False,
    ) -> None:
        if append and self._response_chooser is not None:
            take_num = len(self._response_chooser.options) + 1
            self._response_chooser.add_option(
                ResponseOption(
                    option_id=f"summary-{take_num}",
                    label=f"Take {take_num}",
                    subtitle=fmt_label,
                    text=summary,
                    original_text=original,
                ),
                select=True,
            )
            return

        self._show_response_chooser(
            [
                ResponseOption(
                    option_id="summary-1",
                    label="Summary",
                    subtitle=fmt_label,
                    text=summary,
                    original_text=original,
                )
            ],
            on_add_variation=lambda: self.run_summarize(append=True),
        )

    # ── Mode 4: Compose ──────────────────────────────────────────────────
    def run_compose(self, *, append: bool = False) -> None:
        prompt = self.get_compose_prompt().strip()
        if not prompt:
            self.show_toast("Describe what you want to compose first")
            return

        tone = self._compose_tone_chips.active_id
        fmt = self._compose_format_chips.active_id
        length = self._compose_length_chips.active_id
        subtitle = f"{tone.title()} · {fmt.replace('_', ' ').title()} · {length.title()}"

        lang = getattr(self, "_response_language", "auto")
        toggle = getattr(self, "_compose_profile_toggle", None)
        include_profile = (
            bool(toggle.get_active())
            if toggle is not None and self._config.get_user_profile().has_details()
            else False
        )
        self._run_async(
            loading_text="Composing another draft..." if append else "Composing draft...",
            worker=lambda client: client.compose(
                prompt,
                tone=tone,
                fmt=fmt,
                length=length,
                language=lang,
                include_profile=include_profile,
            ),
            on_success=lambda draft: self._render_compose(
                draft, subtitle, append=append
            ),
        )

    def _render_compose(
        self,
        draft: str,
        subtitle: str,
        *,
        append: bool = False,
    ) -> None:
        if append and self._response_chooser is not None:
            take_num = len(self._response_chooser.options) + 1
            self._response_chooser.add_option(
                ResponseOption(
                    option_id=f"draft-{take_num}",
                    label=f"Draft {take_num}",
                    subtitle=subtitle,
                    text=draft,
                ),
                select=True,
            )
            return

        self._show_response_chooser(
            [
                ResponseOption(
                    option_id="draft-1",
                    label="Draft",
                    subtitle=subtitle,
                    text=draft,
                )
            ],
            replace_label="Insert",
            on_add_variation=lambda: self.run_compose(append=True),
            extra_actions=[
                ("Check Grammar", self._handoff_to_grammar),
                ("Change Style", self._handoff_to_style),
            ],
        )

    def _handoff_to_grammar(self, text: str) -> None:
        self.set_source_text(text, source_label="Draft")
        self.set_mode("grammar")
        self.run_grammar()

    def _handoff_to_style(self, text: str) -> None:
        self.set_source_text(text, source_label="Draft")
        self.set_mode("style")
        self.run_single_style()

    # ── Clipboard & Replace Actions ──────────────────────────────────────
    def _should_show_portal_banner(self) -> bool:
        if not self._config.auto_paste_on_replace:
            return False
        if self._config.portal_restore_token:
            return False
        return detect_capabilities().paste_backend == "portal"

    def _refresh_portal_banner(self) -> None:
        banner = getattr(self, "_portal_banner", None)
        if banner is not None:
            banner.set_revealed(self._should_show_portal_banner())

    def _on_portal_banner_clicked(self, _banner: Adw.Banner) -> None:
        if self._replacing or self._authorizing_portal:
            return
        self._authorizing_portal = True
        self._portal_banner.set_title("Waiting for desktop permission dialog...")
        self._set_loading(True, "Approve keyboard access for in-place Replace...")

        def _on_handle(parent_window: str, cleanup: Callable[[], None]) -> None:
            def _worker() -> None:
                token = ""
                err: PortalPasteError | None = None
                try:
                    session = open_remote_desktop_session(
                        restore_token=self._config.portal_restore_token,
                        parent_window=parent_window,
                    )
                    token = session.restore_token
                    session.close()
                except PortalPasteError as exc:
                    err = exc
                except Exception as exc:
                    err = PortalPasteError(str(exc))
                GLib.idle_add(self._finish_proactive_portal_auth, token, err, cleanup)

            threading.Thread(target=_worker, daemon=True).start()

        export_gtk_parent_window_handle(self, _on_handle)

    def _finish_proactive_portal_auth(
        self,
        token: str,
        error: PortalPasteError | None,
        cleanup: Callable[[], None],
    ) -> bool:
        cleanup()
        self._authorizing_portal = False
        self._set_loading(False)
        self._portal_banner.set_title(
            "Enable one-time keyboard access for automatic in-place Replace"
        )
        if error is not None:
            if error.cancelled:
                self.show_toast("Permission cancelled — Replace will copy to clipboard")
            elif error.reason == "timeout":
                self.show_toast("Permission dialog timed out — try again from Settings")
            else:
                self.show_toast("Could not enable automatic paste — Replace will copy to clipboard")
            self._refresh_portal_banner()
            return False

        if token:
            self._config.portal_restore_token = token
            save_config(self._config)
            self._refresh_portal_banner()
            self.show_toast("In-place Replace enabled")
        else:
            self._portal_banner.set_revealed(False)
            self.show_toast("Authorized for this session")
        return False

    def _close_cached_portal_session(self) -> None:
        session = self._cached_portal_session
        self._cached_portal_session = None
        if session is not None and not session.closed:
            session.close()

    def _copy_to_system_clipboard(self, text: str) -> bool:
        """Copy text using a persistent CLI clipboard owner when available.

        Avoids overwriting a successful wl-copy/xclip selection with Gdk.Clipboard,
        which would drop clipboard contents as soon as this window hides or closes.
        """
        if copy_to_clipboard(text):
            return True
        display = Gdk.Display.get_default()
        if display is not None:
            display.get_clipboard().set(text)
            return True
        return False

    def _copy_text(self, text: str) -> None:
        ok = self._copy_to_system_clipboard(text)
        self.show_toast("Copied to clipboard" if ok else "Failed to copy to clipboard")

    def _compute_paste_delay_seconds(self, *, from_keyboard_shortcut: bool = False) -> float:
        """Compute focus-return delay plus extra settle time for Ctrl+Shift+Enter release."""
        raw_ms = getattr(self._config, "paste_focus_delay_ms", 220)
        base_delay = max(0.05, min(2.0, float(raw_ms) / 1000.0))
        modifier_settle = 0.18 if from_keyboard_shortcut else 0.0
        return base_delay + modifier_settle

    def _snapshot_clipboard_for_restore(self, replacement_text: str) -> str | None:
        if not getattr(self._config, "restore_clipboard_after_replace", True):
            return None
        ctx = getattr(self, "_capture_context", None)
        prev = ctx.previous_clipboard if ctx is not None else None
        if prev is None:
            prev = read_clipboard_text()
        if prev is None or prev == replacement_text:
            return None
        return prev

    @staticmethod
    def _restore_clipboard_if_needed(previous_clipboard: str | None) -> None:
        if previous_clipboard is None:
            return
        # Give the target application time to consume the pasted clipboard before restoring.
        time.sleep(0.40)
        copy_to_clipboard(previous_clipboard)

    def _replace_text(self, text: str, *, from_keyboard_shortcut: bool = False) -> None:
        if self._replacing:
            return

        caps = detect_capabilities()
        should_paste = self._config.auto_paste_on_replace and bool(caps.paste_backend)

        if not should_paste:
            self._copy_to_system_clipboard(text)
            self._dismiss_window()
            return

        self._replacing = True
        previous_clipboard = self._snapshot_clipboard_for_restore(text)
        paste_delay = self._compute_paste_delay_seconds(
            from_keyboard_shortcut=from_keyboard_shortcut
        )

        app = self.get_application()
        if app is not None:
            # Keep non-daemon application alive while the window hides and paste completes.
            app.hold()

        if caps.paste_backend == "portal":
            self._replace_via_portal(
                text,
                paste_delay=paste_delay,
                previous_clipboard=previous_clipboard,
            )
            return

        self._copy_to_system_clipboard(text)
        time.sleep(0.04)
        self.set_visible(False)
        backend = caps.paste_backend or ""
        threading.Thread(
            target=self._run_cli_paste_worker,
            args=(backend, paste_delay, previous_clipboard),
            daemon=True,
        ).start()

    def _run_cli_paste_worker(
        self,
        backend: str,
        paste_delay: float = 0.22,
        previous_clipboard: str | None = None,
    ) -> None:
        ok = trigger_cli_paste(backend, delay_seconds=paste_delay)
        if ok:
            time.sleep(0.05)
            self._restore_clipboard_if_needed(previous_clipboard)
        GLib.idle_add(self._finish_replace, ok, None, None)

    def _replace_via_portal(
        self,
        text: str,
        *,
        paste_delay: float = 0.22,
        previous_clipboard: str | None = None,
    ) -> None:
        cached = self._cached_portal_session
        if cached is not None and not cached.closed:
            self._cached_portal_session = None
            self._begin_portal_paste(
                text,
                cached,
                paste_delay=paste_delay,
                previous_clipboard=previous_clipboard,
            )
            return

        if not self._config.portal_restore_token:
            self._set_loading(True, "Approve keyboard access to replace in-place...")

        restore_token = self._config.portal_restore_token

        def _on_handle_ready(parent_window: str, cleanup_handle: Callable[[], None]) -> None:
            def _open_worker() -> None:
                try:
                    session = open_remote_desktop_session(
                        restore_token=restore_token,
                        parent_window=parent_window,
                    )
                    GLib.idle_add(
                        self._on_portal_session_ready,
                        text,
                        session,
                        cleanup_handle,
                        paste_delay,
                        previous_clipboard,
                    )
                except PortalPasteError as exc:
                    GLib.idle_add(
                        self._on_portal_open_failed,
                        text,
                        exc,
                        cleanup_handle,
                    )
                except Exception as exc:  # pragma: no cover - defensive UI guard
                    GLib.idle_add(
                        self._on_portal_open_failed,
                        text,
                        PortalPasteError(str(exc)),
                        cleanup_handle,
                    )

            threading.Thread(target=_open_worker, daemon=True).start()

        # When a saved restore_token exists, RemoteDesktop starts silently without
        # a modal dialog — skip Wayland handle export to avoid re-mapped surface hangs
        # in --daemon mode.
        if restore_token:
            _on_handle_ready("", lambda: None)
        else:
            export_gtk_parent_window_handle(self, _on_handle_ready)

    def _on_portal_session_ready(
        self,
        text: str,
        session: PortalSession,
        cleanup_handle: Callable[[], None],
        paste_delay: float = 0.22,
        previous_clipboard: str | None = None,
    ) -> bool:
        cleanup_handle()
        self._set_loading(False)

        if session.restore_token and session.restore_token != self._config.portal_restore_token:
            self._config.portal_restore_token = session.restore_token
            save_config(self._config)
        elif session.stale_token_cleared and not session.restore_token and self._config.portal_restore_token:
            self._config.portal_restore_token = ""
            save_config(self._config)
        self._refresh_portal_banner()

        self._begin_portal_paste(
            text,
            session,
            paste_delay=paste_delay,
            previous_clipboard=previous_clipboard,
        )
        return False

    def _begin_portal_paste(
        self,
        text: str,
        session: PortalSession,
        *,
        paste_delay: float = 0.22,
        previous_clipboard: str | None = None,
    ) -> None:
        self._copy_to_system_clipboard(text)
        # Allow wl-copy/xclip to claim clipboard ownership cleanly before unmapping.
        time.sleep(0.04)
        self.set_visible(False)
        keep_for_daemon = self._daemon and not session.restore_token

        def _paste_worker() -> None:
            ok = False
            error: str | None = None
            kept_session: PortalSession | None = None
            try:
                # Allow compositor focus to return to the target window with selection intact.
                time.sleep(paste_delay)
                session.send_ctrl_v()
                time.sleep(0.06)
                ok = True
                if keep_for_daemon:
                    kept_session = session
            except PortalPasteError as exc:
                error = str(exc)
            finally:
                if kept_session is None:
                    session.close()
            if ok:
                self._restore_clipboard_if_needed(previous_clipboard)
            GLib.idle_add(self._finish_replace, ok, error, kept_session)

        threading.Thread(target=_paste_worker, daemon=True).start()

    def _on_portal_open_failed(
        self,
        text: str,
        exc: PortalPasteError,
        cleanup_handle: Callable[[], None],
    ) -> bool:
        cleanup_handle()
        self._set_loading(False)
        self._copy_to_system_clipboard(text)
        self._replacing = False

        app = self.get_application()
        if app is not None:
            app.release()

        if exc.cancelled:
            self.show_toast("Copied to clipboard — press Ctrl+V to paste")
        elif exc.reason == "timeout":
            self.show_toast("Permission dialog timed out — copied to clipboard (press Ctrl+V)")
        else:
            self.show_toast("Copied to clipboard — in-place paste unavailable (press Ctrl+V)")
        return False

    def _finish_replace(
        self,
        ok: bool,
        _error: str | None,
        kept_session: PortalSession | None,
    ) -> bool:
        self._replacing = False
        if kept_session is not None:
            self._cached_portal_session = kept_session

        app = self.get_application()
        if ok:
            if not self._daemon:
                self.close()
        else:
            self.present()
            self.show_toast("Copied to clipboard — press Ctrl+V to paste")

        if app is not None:
            app.release()
        return False

    def schedule_e2e_probe(
        self,
        *,
        report_path: str,
        replace_with: str | None = None,
        dismiss_after: bool = False,
    ) -> None:
        """Test-only hook used by scripts/e2e_replace_test.py to inspect capture & trigger Replace."""
        started = time.time()

        def _check_and_run() -> bool:
            # Wait briefly if GTK async fallback capture is still pending (up to 600ms).
            if self._pending_gtk_capture and (time.time() - started) < 0.60:
                return True
            payload = {
                "captured_text": self.get_source_text(),
                "capture_source": self._capture_context.source,
                "had_active_selection": self._capture_context.had_active_selection,
                "source_badge": self._source_badge.get_text(),
                "visible": bool(self.get_visible()),
                "is_active": bool(self.is_active()),
                "replacing_before": bool(self._replacing),
                "presented_at": time.time(),
            }
            Path(report_path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            if replace_with is not None:
                self._replace_text(replace_with, from_keyboard_shortcut=False)
            elif dismiss_after:
                self._dismiss_window()
            return False

        GLib.timeout_add(60, _check_and_run)
