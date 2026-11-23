"""Reusable GTK4 / Libadwaita widgets for Writing Assist."""

from __future__ import annotations

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk  # noqa: E402


class ChipGroup(Gtk.FlowBox):
    """A compact horizontal group of mutually exclusive pill toggle buttons."""

    def __init__(
        self,
        options: tuple[tuple[str, str], ...] | list[tuple[str, str]],
        initial: str | None = None,
        on_changed: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=False,
            column_spacing=6,
            row_spacing=6,
            max_children_per_line=10,
        )
        self._on_changed = on_changed
        self._buttons: dict[str, Gtk.ToggleButton] = {}
        self._active_id: str = initial or (options[0][0] if options else "")
        self._updating = False

        group_leader: Gtk.ToggleButton | None = None
        for item_id, label in options:
            btn = Gtk.ToggleButton(label=label)
            btn.add_css_class("chip-button")
            btn.add_css_class("flat")
            if group_leader is None:
                group_leader = btn
            else:
                btn.set_group(group_leader)

            if item_id == self._active_id:
                btn.set_active(True)

            btn.connect("toggled", self._handle_toggled, item_id)
            self._buttons[item_id] = btn
            self.append(btn)

    def _handle_toggled(self, button: Gtk.ToggleButton, item_id: str) -> None:
        if self._updating or not button.get_active():
            return
        self._active_id = item_id
        if self._on_changed is not None:
            self._on_changed(item_id)

    @property
    def active_id(self) -> str:
        return self._active_id

    def set_active_id(self, item_id: str) -> None:
        btn = self._buttons.get(item_id)
        if btn is None:
            return
        self._updating = True
        try:
            btn.set_active(True)
            self._active_id = item_id
        finally:
            self._updating = False


class ResultCard(Gtk.Box):
    """Galaxy AI-style output card with Copy, Replace, and optional extra actions."""

    def __init__(
        self,
        *,
        title: str,
        text: str,
        subtitle: str | None = None,
        pango_markup: str | None = None,
        changes: list[str] | None = None,
        accent: bool = False,
        replace_label: str = "Replace",
        on_copy: Callable[[str], None] | None = None,
        on_replace: Callable[[str], None] | None = None,
        on_regenerate: Callable[[], None] | None = None,
        extra_actions: list[tuple[str, Callable[[str], None]]] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add_css_class("result-card")
        if accent:
            self.add_css_class("result-card-accent")

        self.result_text = text

        # Header row
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title_lbl = Gtk.Label(label=title, xalign=0.0)
        title_lbl.add_css_class("card-title")
        title_lbl.set_hexpand(True)
        header.append(title_lbl)

        if subtitle:
            sub_lbl = Gtk.Label(label=subtitle)
            sub_lbl.add_css_class("source-pill")
            header.append(sub_lbl)

        self.append(header)

        # Optional inline Pango diff preview
        if pango_markup is not None:
            diff_lbl = Gtk.Label(xalign=0.0, wrap=True, selectable=True)
            diff_lbl.set_markup(pango_markup)
            diff_lbl.add_css_class("diff-preview")
            self.append(diff_lbl)

            sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
            self.append(sep)

            clean_heading = Gtk.Label(label="Corrected text", xalign=0.0)
            clean_heading.add_css_class("dim-label")
            clean_heading.add_css_class("caption")
            self.append(clean_heading)

        # Clean selectable result text
        body_lbl = Gtk.Label(label=text, xalign=0.0, wrap=True, selectable=True)
        body_lbl.add_css_class("result-body")
        self.append(body_lbl)

        # Optional list of grammar change descriptions
        if changes:
            changes_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            for item in changes[:6]:
                bullet = Gtk.Label(label=f"• {item}", xalign=0.0, wrap=True)
                bullet.add_css_class("change-item")
                bullet.add_css_class("dim-label")
                changes_box.append(bullet)
            self.append(changes_box)

        # Action row
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        actions.set_margin_top(4)

        if on_copy is not None:
            copy_btn = Gtk.Button(label="Copy")
            copy_btn.set_icon_name("edit-copy-symbolic")
            copy_btn.add_css_class("pill")
            copy_btn.connect("clicked", lambda _b: on_copy(self.result_text))
            actions.append(copy_btn)

        if on_replace is not None:
            replace_btn = Gtk.Button(label=replace_label)
            replace_btn.add_css_class("suggested-action")
            replace_btn.add_css_class("pill")
            replace_btn.connect("clicked", lambda _b: on_replace(self.result_text))
            actions.append(replace_btn)

        if extra_actions:
            for label, callback in extra_actions:
                extra_btn = Gtk.Button(label=label)
                extra_btn.add_css_class("flat")
                extra_btn.add_css_class("pill")
                extra_btn.connect("clicked", lambda _b, cb=callback: cb(self.result_text))
                actions.append(extra_btn)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        actions.append(spacer)

        if on_regenerate is not None:
            regen_btn = Gtk.Button()
            regen_btn.set_icon_name("view-refresh-symbolic")
            regen_btn.set_tooltip_text("Regenerate")
            regen_btn.add_css_class("flat")
            regen_btn.add_css_class("circular")
            regen_btn.connect("clicked", lambda _b: on_regenerate())
            actions.append(regen_btn)

        self.append(actions)
