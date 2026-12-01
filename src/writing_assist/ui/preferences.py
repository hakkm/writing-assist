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
    THEME_OPTIONS,
    AppConfig,
    normalize_theme,
    save_config,
)
from writing_assist.portal_paste import (  # noqa: E402
    PortalPasteError,
    export_gtk_parent_window_handle,
    open_remote_desktop_session,
)
from writing_assist.shortcut import (  # noqa: E402
    get_gnome_shortcut_status,
    install_gnome_shortcut,
    uninstall_gnome_shortcut,
)
from writing_assist.ui.theme import apply_theme  # noqa: E402


class PreferencesDialog(Adw.PreferencesDialog):
    """Settings dialog for provider presets, API keys, behavior, and GNOME shortcut."""

    def __init__(
        self,
        config: AppConfig,
        on_saved: Callable[[AppConfig], None] | None = None,
        *,
        initial_page: str | None = None,
    ) -> None:
        super().__init__(title="Writing Assist Settings")
        self._config = config
        self._on_saved = on_saved
        self._preset_ids = list(PROVIDER_PRESETS.keys())
        self._theme_ids = [theme_id for theme_id, _ in THEME_OPTIONS]
        self._suppress_preset_signal = False
        self._suppress_theme_signal = False

        self._build_ai_page()
        self._build_profile_page()
        self._build_behavior_page()

        if initial_page:
            self.set_visible_page_name(initial_page)

        self.connect("closed", self._handle_closed)

    def _build_ai_page(self) -> None:
        page = Adw.PreferencesPage(
            name="ai",
            title="AI Provider",
            icon_name="network-server-symbolic",
        )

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

    def _build_profile_page(self) -> None:
        page = Adw.PreferencesPage(
            name="profile",
            title="Profile",
            icon_name="avatar-default-symbolic",
        )

        identity_group = Adw.PreferencesGroup(
            title="About You",
            description=(
                "Optionally shared with Compose mode so emails and drafts use your "
                "real name, sign-off, and context naturally."
            ),
        )

        self._use_profile_row = Adw.SwitchRow(
            title="Include profile in Compose",
            subtitle="Adapt sign-offs and context automatically to tone and EN/FR language",
            use_markup=False,
        )
        self._use_profile_row.set_active(self._config.use_profile_in_compose)
        identity_group.add(self._use_profile_row)

        self._user_name_row = Adw.EntryRow(title="Full Name")
        self._user_name_row.set_text(self._config.user_name)
        identity_group.add(self._user_name_row)

        self._user_role_row = Adw.EntryRow(title="Role / Title (optional)")
        self._user_role_row.set_text(self._config.user_role)
        identity_group.add(self._user_role_row)

        self._user_org_row = Adw.EntryRow(title="Organization / Company (optional)")
        self._user_org_row.set_text(self._config.user_organization)
        identity_group.add(self._user_org_row)

        self._user_sign_off_row = Adw.EntryRow(title="Preferred Sign-off (optional)")
        self._user_sign_off_row.set_text(self._config.user_sign_off)
        self._user_sign_off_row.set_tooltip_text(
            "Optional closing style hint, e.g. 'Best, Alex' or 'First name only'"
        )
        identity_group.add(self._user_sign_off_row)

        page.add(identity_group)

        context_group = Adw.PreferencesGroup(
            title="Additional Context",
            description=(
                "Optional free-text notes for Compose mode (e.g. writing preferences, "
                "pronouns, team or project background)."
            ),
        )

        context_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        context_box.add_css_class("card")

        scroller = Gtk.ScrolledWindow()
        scroller.set_min_content_height(96)
        scroller.set_max_content_height(180)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._user_context_view = Gtk.TextView()
        self._user_context_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._user_context_view.set_top_margin(10)
        self._user_context_view.set_bottom_margin(10)
        self._user_context_view.set_left_margin(12)
        self._user_context_view.set_right_margin(12)
        self._user_context_view.add_css_class("input-editor")
        self._user_context_buffer = self._user_context_view.get_buffer()
        self._user_context_buffer.set_text(self._config.user_context)

        scroller.set_child(self._user_context_view)
        context_box.append(scroller)
        context_group.add(context_box)

        page.add(context_group)
        self.add(page)

    def _build_behavior_page(self) -> None:
        page = Adw.PreferencesPage(
            name="behavior",
            title="Appearance & Behavior",
            icon_name="preferences-desktop-keyboard-shortcuts-symbolic",
        )
        page.add(self._build_appearance_group())
        page.add(self._build_workflow_group())
        page.add(self._build_shortcut_group())
        self.add(page)

    def _build_appearance_group(self) -> Adw.PreferencesGroup:
        appearance_group = Adw.PreferencesGroup(title="Appearance")

        labels = [label for _, label in THEME_OPTIONS]
        self._theme_row = Adw.ComboRow(
            title="Theme",
            subtitle="Follow the system style or force Light or Dark mode",
            use_markup=False,
        )
        self._theme_row.set_model(Gtk.StringList.new(labels))
        current_theme = normalize_theme(self._config.theme)
        self._suppress_theme_signal = True
        self._theme_row.set_selected(self._theme_ids.index(current_theme))
        self._suppress_theme_signal = False
        self._theme_row.connect("notify::selected", self._on_theme_changed)
        appearance_group.add(self._theme_row)

        return appearance_group

    def _paste_hint_for_capabilities(self, caps: object) -> str:
        paste_backend = getattr(caps, "paste_backend", None)
        paste_tool = getattr(caps, "paste_tool", None)
        if paste_backend == "portal":
            if self._config.portal_restore_token:
                return (
                    "Uses Wayland Remote Desktop portal (authorized) to replace "
                    "selected text in-place"
                )
            return (
                "Uses Wayland Remote Desktop portal (asks permission once) to "
                "replace selected text in-place"
            )
        if paste_tool:
            return f"Uses {paste_tool} to replace selected text in-place after hiding the popup"
        return "No paste backend detected — Replace copies to clipboard for Ctrl+V"

    def _build_workflow_group(self) -> Adw.PreferencesGroup:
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
        self._autopaste_row = Adw.SwitchRow(
            title="Auto-paste on Replace",
            subtitle=self._paste_hint_for_capabilities(caps),
            use_markup=False,
        )
        self._autopaste_row.set_active(self._config.auto_paste_on_replace)
        behavior_group.add(self._autopaste_row)

        self._restore_clip_row = Adw.SwitchRow(
            title="Restore previous clipboard after Replace",
            subtitle="Keep your earlier clipboard contents intact after in-place replacement",
            use_markup=False,
        )
        self._restore_clip_row.set_active(self._config.restore_clipboard_after_replace)
        behavior_group.add(self._restore_clip_row)

        self._portal_auth_row: Adw.ActionRow | None = None
        if caps.paste_backend == "portal":
            self._portal_auth_row = self._build_portal_auth_row()
            behavior_group.add(self._portal_auth_row)

        return behavior_group

    def _build_portal_auth_row(self) -> Adw.ActionRow:
        row = Adw.ActionRow(
            title="In-Place Replace Permission",
            subtitle=self._portal_permission_subtitle(),
            use_markup=False,
        )
        portal_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        portal_btns.set_valign(Gtk.Align.CENTER)

        self._portal_auth_spinner = Gtk.Spinner()
        portal_btns.append(self._portal_auth_spinner)

        self._portal_auth_btn = Gtk.Button(label="Authorize")
        self._portal_auth_btn.add_css_class("pill")
        self._portal_auth_btn.add_css_class("suggested-action")
        self._portal_auth_btn.connect("clicked", self._on_authorize_portal)
        portal_btns.append(self._portal_auth_btn)

        self._portal_reset_btn = Gtk.Button(label="Reset")
        self._portal_reset_btn.add_css_class("pill")
        self._portal_reset_btn.set_sensitive(bool(self._config.portal_restore_token))
        self._portal_reset_btn.connect("clicked", self._on_reset_portal)
        portal_btns.append(self._portal_reset_btn)

        row.add_suffix(portal_btns)
        return row

    def _build_shortcut_group(self) -> Adw.PreferencesGroup:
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
        return shortcut_group

    def _selected_theme(self) -> str:
        idx = self._theme_row.get_selected()
        if 0 <= idx < len(self._theme_ids):
            return self._theme_ids[idx]
        return normalize_theme(self._config.theme)

    def _on_theme_changed(self, _combo: Adw.ComboRow, _pspec: object) -> None:
        if self._suppress_theme_signal:
            return
        apply_theme(self._selected_theme())

    def _on_preset_changed(self, combo: Adw.ComboRow, _pspec: object) -> None:
        if self._suppress_preset_signal:
            return
        idx = combo.get_selected()
        if 0 <= idx < len(self._preset_ids):
            preset = PROVIDER_PRESETS[self._preset_ids[idx]]
            self._base_url_row.set_text(preset.base_url)
            self._model_row.set_text(preset.default_model)

    def _get_user_context_text(self) -> str:
        start = self._user_context_buffer.get_start_iter()
        end = self._user_context_buffer.get_end_iter()
        return self._user_context_buffer.get_text(start, end, False).strip()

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
            response_language=self._config.response_language,
            theme=self._selected_theme(),
            auto_capture_selection=self._capture_row.get_active(),
            auto_run_grammar=self._autorun_row.get_active(),
            auto_paste_on_replace=self._autopaste_row.get_active(),
            restore_clipboard_after_replace=self._restore_clip_row.get_active(),
            paste_focus_delay_ms=self._config.paste_focus_delay_ms,
            portal_restore_token=self._config.portal_restore_token,
            shortcut_binding=self._binding_row.get_text().strip() or DEFAULT_SHORTCUT,
            use_profile_in_compose=self._use_profile_row.get_active(),
            user_name=self._user_name_row.get_text().strip(),
            user_role=self._user_role_row.get_text().strip(),
            user_organization=self._user_org_row.get_text().strip(),
            user_sign_off=self._user_sign_off_row.get_text().strip(),
            user_context=self._get_user_context_text(),
        )

    def _portal_permission_subtitle(self) -> str:
        if self._config.portal_restore_token:
            return "Authorized — remembers permission across runs via restore token"
        return "Grant keyboard access once so clicking Replace pastes immediately"

    def _on_authorize_portal(self, _button: Gtk.Button) -> None:
        if self._portal_auth_row is None:
            return
        self._portal_auth_btn.set_sensitive(False)
        self._portal_auth_spinner.start()
        self._portal_auth_row.set_subtitle("Waiting for desktop permission dialog...")

        parent_win = self.get_root()

        def _on_handle(parent_window: str, cleanup: Callable[[], None]) -> None:
            def _worker() -> None:
                token = ""
                err: str | None = None
                try:
                    session = open_remote_desktop_session(
                        restore_token=self._config.portal_restore_token,
                        parent_window=parent_window,
                    )
                    token = session.restore_token
                    session.close()
                except PortalPasteError as exc:
                    err = "Permission cancelled" if exc.cancelled else str(exc)
                except Exception as exc:
                    err = str(exc)
                GLib.idle_add(self._finish_portal_authorize, token, err, cleanup)

            threading.Thread(target=_worker, daemon=True).start()

        export_gtk_parent_window_handle(parent_win, _on_handle)

    def _finish_portal_authorize(
        self,
        token: str,
        error: str | None,
        cleanup: Callable[[], None],
    ) -> bool:
        cleanup()
        if self._portal_auth_row is None:
            return False
        self._portal_auth_spinner.stop()
        self._portal_auth_btn.set_sensitive(True)
        if error is not None:
            self._portal_auth_row.set_subtitle(f"Not authorized: {error}")
            return False

        if token:
            self._config.portal_restore_token = token
            save_config(self._collect_config())
            self._portal_reset_btn.set_sensitive(True)
            self._portal_auth_row.set_subtitle(self._portal_permission_subtitle())
            self._autopaste_row.set_subtitle(
                "Uses Wayland Remote Desktop portal (authorized) to replace selected text in-place"
            )
        else:
            self._portal_auth_row.set_subtitle(
                "Authorized for this desktop, though no persistent restore token was returned"
            )
        return False

    def _on_reset_portal(self, _button: Gtk.Button) -> None:
        self._config.portal_restore_token = ""
        save_config(self._collect_config())
        if self._portal_auth_row is not None:
            self._portal_reset_btn.set_sensitive(False)
            self._portal_auth_row.set_subtitle(self._portal_permission_subtitle())
            self._autopaste_row.set_subtitle(
                "Uses Wayland Remote Desktop portal (asks permission once) to replace selected text in-place"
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
