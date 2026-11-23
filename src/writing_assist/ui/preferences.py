"""Libadwaita PreferencesDialog for AI provider, behavior, and shortcut setup."""

from __future__ import annotations

from collections.abc import Callable
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from writing_assist.ai_client import AIClient, AIClientError  # noqa: E402
from writing_assist.clipboard import detect_capabilities  # noqa: E402
from writing_assist.config import (  # noqa: E402
    DEFAULT_SHORTCUT,
    PROVIDER_PRESETS,
    AppConfig,
    save_config,
)
from writing_assist.shortcut import (  # noqa: E402
    get_gnome_shortcut_status,
    install_gnome_shortcut,
    uninstall_gnome_shortcut,
)


class PreferencesDialog(Adw.PreferencesDialog):
    """Settings dialog for provider presets, API keys, behavior, and GNOME shortcut."""

    def __init__(
        self,
        config: AppConfig,
        on_saved: Callable[[AppConfig], None] | None = None,
    ) -> None:
        super().__init__(title="Writing Assist Settings")
        self._config = config
        self._on_saved = on_saved
        self._preset_ids = list(PROVIDER_PRESETS.keys())
        self._suppress_preset_signal = False

        self._build_ai_page()
        self._build_behavior_page()

        self.connect("closed", self._handle_closed)

    def _build_ai_page(self) -> None:
        page = Adw.PreferencesPage(title="AI Provider", icon_name="network-server-symbolic")

        provider_group = Adw.PreferencesGroup(
            title="Model &amp; Endpoint",
            description=(
                "Works with OpenAI, Google Gemini, OpenRouter, Groq, local Ollama, "
                "or any OpenAI-compatible server."
            ),
        )

        # Preset dropdown
        labels = [PROVIDER_PRESETS[pid].label for pid in self._preset_ids]
        self._preset_row = Adw.ComboRow(title="Provider Preset")
        self._preset_row.set_model(Gtk.StringList.new(labels))
        if self._config.provider in self._preset_ids:
            self._suppress_preset_signal = True
            self._preset_row.set_selected(self._preset_ids.index(self._config.provider))
            self._suppress_preset_signal = False
        self._preset_row.connect("notify::selected", self._on_preset_changed)
        provider_group.add(self._preset_row)

        # Base URL
        self._base_url_row = Adw.EntryRow(title="Base URL")
        self._base_url_row.set_text(self._config.base_url)
        provider_group.add(self._base_url_row)

        # API Key
        self._api_key_row = Adw.PasswordEntryRow(title="API Key")
        self._api_key_row.set_text(self._config.api_key)
        provider_group.add(self._api_key_row)

        # Model name
        self._model_row = Adw.EntryRow(title="Model")
        self._model_row.set_text(self._config.model)
        provider_group.add(self._model_row)

        # Temperature
        adj = Gtk.Adjustment(
            value=self._config.temperature,
            lower=0.0,
            upper=1.5,
            step_increment=0.1,
            page_increment=0.2,
        )
        self._temp_row = Adw.SpinRow(
            title="Temperature",
            subtitle="Lower values keep grammar fixes precise; higher values add creativity",
            adjustment=adj,
            digits=1,
        )
        provider_group.add(self._temp_row)

        # Test Connection row
        self._test_row = Adw.ActionRow(
            title="Connection Check",
            subtitle="Verify your endpoint, API key, and model respond correctly",
            use_markup=False,
        )
        self._test_spinner = Gtk.Spinner()
        self._test_btn = Gtk.Button(label="Test Connection")
        self._test_btn.set_valign(Gtk.Align.CENTER)
        self._test_btn.add_css_class("pill")
        self._test_btn.connect("clicked", self._on_test_connection)
        self._test_row.add_suffix(self._test_spinner)
        self._test_row.add_suffix(self._test_btn)
        provider_group.add(self._test_row)

        page.add(provider_group)
        self.add(page)

    def _build_behavior_page(self) -> None:
        page = Adw.PreferencesPage(
            title="Shortcut & Behavior",
            icon_name="preferences-desktop-keyboard-shortcuts-symbolic",
        )

        # Behavior group
        behavior_group = Adw.PreferencesGroup(title="Workflow")

        self._capture_row = Adw.SwitchRow(
            title="Auto-capture selected text",
            subtitle="Grab highlighted text (or clipboard) automatically when opened",
            use_markup=False,
        )
        self._capture_row.set_active(self._config.auto_capture_selection)
        behavior_group.add(self._capture_row)

        self._autorun_row = Adw.SwitchRow(
            title="Auto-check Spelling & Grammar on open",
            subtitle="Immediately analyze captured text when launched in Grammar mode",
            use_markup=False,
        )
        self._autorun_row.set_active(self._config.auto_run_grammar)
        behavior_group.add(self._autorun_row)

        caps = detect_capabilities()
        paste_hint = (
            f"Uses {caps.paste_tool} to paste automatically after hiding the popup"
            if caps.paste_tool
            else "No paste tool (wtype/ydotool/xdotool) detected — Replace copies to clipboard for Ctrl+V"
        )
        self._autopaste_row = Adw.SwitchRow(
            title="Auto-paste on Replace",
            subtitle=paste_hint,
            use_markup=False,
        )
        self._autopaste_row.set_active(self._config.auto_paste_on_replace)
        behavior_group.add(self._autopaste_row)

        page.add(behavior_group)

        # Shortcut group
        shortcut_group = Adw.PreferencesGroup(
            title="Global Shortcut (GNOME)",
            description=(
                "Register a system-wide shortcut to summon Writing Assist from any app. "
                "Use GNOME accelerator syntax like &lt;Super&gt;&lt;Shift&gt;w or "
                "&lt;Alt&gt;&lt;Shift&gt;a."
            ),
        )

        self._binding_row = Adw.EntryRow(title="Keybinding")
        self._binding_row.set_text(self._config.shortcut_binding or DEFAULT_SHORTCUT)
        shortcut_group.add(self._binding_row)

        status = get_gnome_shortcut_status()
        self._shortcut_status_row = Adw.ActionRow(
            title="GNOME Keybinding Status",
            subtitle=status.message,
            use_markup=False,
        )

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        btn_box.set_valign(Gtk.Align.CENTER)

        install_btn = Gtk.Button(label="Install / Update")
        install_btn.add_css_class("suggested-action")
        install_btn.add_css_class("pill")
        install_btn.connect("clicked", self._on_install_shortcut)
        btn_box.append(install_btn)

        remove_btn = Gtk.Button(label="Remove")
        remove_btn.add_css_class("pill")
        remove_btn.connect("clicked", self._on_uninstall_shortcut)
        btn_box.append(remove_btn)

        self._shortcut_status_row.add_suffix(btn_box)
        shortcut_group.add(self._shortcut_status_row)

        page.add(shortcut_group)
        self.add(page)

    def _on_preset_changed(self, combo: Adw.ComboRow, _pspec: object) -> None:
        if self._suppress_preset_signal:
            return
        idx = combo.get_selected()
        if 0 <= idx < len(self._preset_ids):
            preset = PROVIDER_PRESETS[self._preset_ids[idx]]
            self._base_url_row.set_text(preset.base_url)
            self._model_row.set_text(preset.default_model)

    def _collect_config(self) -> AppConfig:
        idx = self._preset_row.get_selected()
        provider_id = (
            self._preset_ids[idx]
            if 0 <= idx < len(self._preset_ids)
            else self._config.provider
        )
        return AppConfig(
            provider=provider_id,
            base_url=self._base_url_row.get_text().strip(),
            api_key=self._api_key_row.get_text().strip(),
            model=self._model_row.get_text().strip(),
            temperature=round(float(self._temp_row.get_value()), 2),
            timeout_seconds=self._config.timeout_seconds,
            default_mode=self._config.default_mode,
            auto_capture_selection=self._capture_row.get_active(),
            auto_run_grammar=self._autorun_row.get_active(),
            auto_paste_on_replace=self._autopaste_row.get_active(),
            shortcut_binding=self._binding_row.get_text().strip() or DEFAULT_SHORTCUT,
        )

    def _on_test_connection(self, _button: Gtk.Button) -> None:
        candidate = self._collect_config()
        self._test_btn.set_sensitive(False)
        self._test_spinner.start()
        self._test_row.set_subtitle(f"Testing {candidate.model}...")

        def _worker() -> None:
            try:
                reply = AIClient(candidate).test_connection()
                msg = f"Connected successfully ({candidate.model} replied: {reply[:40]})"
            except AIClientError as exc:
                msg = f"Failed: {exc}"
            GLib.idle_add(self._finish_test, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_test(self, message: str) -> bool:
        self._test_spinner.stop()
        self._test_btn.set_sensitive(True)
        self._test_row.set_subtitle(message)
        return False

    def _on_install_shortcut(self, _button: Gtk.Button) -> None:
        binding = self._binding_row.get_text().strip() or DEFAULT_SHORTCUT
        status = install_gnome_shortcut(binding=binding)
        self._shortcut_status_row.set_subtitle(status.message)

    def _on_uninstall_shortcut(self, _button: Gtk.Button) -> None:
        status = uninstall_gnome_shortcut()
        self._shortcut_status_row.set_subtitle(status.message)

    def _handle_closed(self, _dialog: Adw.PreferencesDialog) -> None:
        updated = self._collect_config()
        save_config(updated)
        if self._on_saved is not None:
            self._on_saved(updated)
