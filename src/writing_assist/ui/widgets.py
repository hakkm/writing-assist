"""Reusable GTK4 / Libadwaita widgets for Writing Assist."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Pango  # noqa: E402

from writing_assist.diff_utils import has_meaningful_diff, render_pango_diff  # noqa: E402


@dataclass
class ResponseOption:
    """A selectable AI response candidate inside ResponseChooser."""

    option_id: str
    label: str
    text: str
    subtitle: str | None = None
    original_text: str | None = None
    pango_markup: str | None = None
    changes: list[str] | None = None
    show_diff_by_default: bool = False


def _make_wrapping_label(
    text: str = "",
    *,
    selectable: bool = False,
    css_classes: tuple[str, ...] = (),
) -> Gtk.Label:
    """Create a wrapping Gtk.Label that never widens its parent container.

    In GTK4, a wrapping Gtk.Label without ``max_width_chars`` reports its full
    unwrapped single-line width as its natural width, which can cause parent
    ``Gtk.Stack`` / ``Gtk.ScrolledWindow`` / ``Gtk.Window`` widgets to expand
    horizontally on long outputs. Setting ``max_width_chars=1`` with
    ``WORD_CHAR`` wrap mode and ``hexpand=True`` lets the label fill the
    allocated width and wrap cleanly without ever widening the window.
    """
    lbl = Gtk.Label(label=text, xalign=0.0, wrap=True, selectable=selectable)
    lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    lbl.set_max_width_chars(1)
    lbl.set_hexpand(True)
    for cls in css_classes:
        lbl.add_css_class(cls)
    return lbl


def _make_vertical_scroller(child: Gtk.Widget) -> Gtk.ScrolledWindow:
    """Create a vertically-scrollable container that never expands horizontally."""
    scroller = Gtk.ScrolledWindow()
    scroller.set_vexpand(True)
    scroller.set_hexpand(True)
    scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    scroller.set_propagate_natural_width(False)
    scroller.set_propagate_natural_height(False)
    scroller.set_child(child)
    return scroller


def format_word_delta(original: str | None, candidate: str) -> str | None:
    """Return a compact word count (and percentage delta vs original) badge."""
    cand_words = len(candidate.split())
    if cand_words == 0:
        return None
    unit = "word" if cand_words == 1 else "words"
    if not original or not original.strip():
        return f"{cand_words} {unit}"
    orig_words = len(original.split())
    if orig_words <= 0 or orig_words == cand_words:
        return f"{cand_words} {unit}"
    pct = round(((cand_words - orig_words) / orig_words) * 100)
    sign = "+" if pct > 0 else ""
    return f"{cand_words} {unit} ({sign}{pct}%)"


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
            min_children_per_line=max(1, len(options)),
            max_children_per_line=max(10, len(options)),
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
            diff_lbl = _make_wrapping_label(selectable=True, css_classes=("diff-preview",))
            diff_lbl.set_markup(pango_markup)
            self.append(diff_lbl)

            sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
            self.append(sep)

            clean_heading = Gtk.Label(label="Corrected text", xalign=0.0)
            clean_heading.add_css_class("dim-label")
            clean_heading.add_css_class("caption")
            self.append(clean_heading)

        # Clean selectable result text
        body_lbl = _make_wrapping_label(text, selectable=True, css_classes=("result-body",))
        self.append(body_lbl)

        # Optional list of grammar change descriptions
        if changes:
            changes_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            for item in changes[:6]:
                bullet = _make_wrapping_label(
                    f"• {item}",
                    css_classes=("change-item", "dim-label"),
                )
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


class ResponseChooser(Gtk.Box):
    """Interactive response deck & compare-list chooser for picking an AI answer.

    Features:
    - Numbered pill bar (`Alt+1`..`Alt+9`) and `‹ 1 / N ›` pager (`Alt+Left` / `Alt+Right`)
    - Non-destructive `+ Another` variation generation (`Ctrl+R`) that appends takes
    - Deck view (focused stage with inline Diff & Edit toggles) + Compare List view
    - Pinned bottom action dock wired to the currently chosen response
    """

    def __init__(
        self,
        options: list[ResponseOption],
        *,
        replace_label: str = "Replace",
        on_copy: Callable[[str], None] | None = None,
        on_replace: Callable[[str], None] | None = None,
        on_add_variation: Callable[[], None] | None = None,
        on_selection_changed: Callable[[str], None] | None = None,
        extra_actions: list[tuple[str, Callable[[str], None]]] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add_css_class("response-chooser")
        self.set_vexpand(True)
        self.set_hexpand(True)

        self._options: list[ResponseOption] = list(options)
        self._selected_index: int = 0
        self._replace_label = replace_label
        self._on_copy = on_copy
        self._on_replace = on_replace
        self._on_add_variation = on_add_variation
        self._on_selection_changed = on_selection_changed
        self._extra_actions = list(extra_actions or [])

        self._view_mode: str = "deck"  # "deck" | "list"
        self._diff_enabled: bool = (
            bool(self._options[0].show_diff_by_default) if self._options else False
        )
        self._edit_enabled: bool = False
        self._suppress_signals: bool = False
        self._pill_buttons: list[Gtk.ToggleButton] = []
        self._compare_cards: list[Gtk.Box] = []

        self._build_ui()
        self._rebuild_option_controls()
        self._render_selected_option(notify=True)

    # ── Public state & navigation API ────────────────────────────────────
    @property
    def options(self) -> list[ResponseOption]:
        return list(self._options)

    @property
    def selected_index(self) -> int:
        return self._selected_index

    @property
    def selected_option(self) -> ResponseOption | None:
        if 0 <= self._selected_index < len(self._options):
            return self._options[self._selected_index]
        return None

    @property
    def selected_text(self) -> str:
        opt = self.selected_option
        return opt.text if opt is not None else ""

    def select_index(self, index: int) -> bool:
        if not self._options or index < 0 or index >= len(self._options):
            return False
        if index == self._selected_index:
            return True
        self._selected_index = index
        self._edit_enabled = False
        opt = self._options[index]
        if opt.show_diff_by_default and self._can_diff(opt):
            self._diff_enabled = True
        elif not self._can_diff(opt):
            self._diff_enabled = False
        self._sync_pill_selection()
        self._sync_compare_card_selection()
        self._render_selected_option(notify=True)
        return True

    def select_relative(self, delta: int) -> bool:
        if len(self._options) <= 1:
            return False
        target = (self._selected_index + delta) % len(self._options)
        return self.select_index(target)

    def add_option(self, option: ResponseOption, *, select: bool = True) -> int:
        self._options.append(option)
        new_idx = len(self._options) - 1
        if select:
            self._selected_index = new_idx
            self._edit_enabled = False
            if option.show_diff_by_default and self._can_diff(option):
                self._diff_enabled = True
        self._rebuild_option_controls()
        self._render_selected_option(notify=select)
        return new_idx

    def toggle_diff(self) -> bool:
        opt = self.selected_option
        if opt is None or not self._can_diff(opt):
            return False
        self._diff_enabled = not self._diff_enabled
        if self._diff_enabled:
            self._edit_enabled = False
        self._render_selected_option(notify=False)
        return self._diff_enabled

    def toggle_edit(self) -> bool:
        opt = self.selected_option
        if opt is None:
            return False
        self._edit_enabled = not self._edit_enabled
        if self._edit_enabled:
            self._diff_enabled = False
        self._render_selected_option(notify=False)
        if self._edit_enabled:
            self._edit_view.grab_focus()
        return self._edit_enabled

    def toggle_view_mode(self) -> str:
        if len(self._options) <= 1:
            self._view_mode = "deck"
            return self._view_mode
        self._view_mode = "list" if self._view_mode == "deck" else "deck"
        self._apply_view_mode()
        return self._view_mode

    def set_replace_label(self, label: str) -> None:
        self._replace_label = label
        if hasattr(self, "_replace_btn") and self._replace_btn is not None:
            self._replace_btn.set_label(label)
        self._rebuild_compare_list()

    # ── UI construction ──────────────────────────────────────────────────
    def _build_ui(self) -> None:
        # 1. Top option chooser bar (shown when >1 option)
        self._chooser_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._chooser_bar.add_css_class("chooser-bar")

        pill_scroller = Gtk.ScrolledWindow()
        pill_scroller.set_hexpand(True)
        pill_scroller.set_propagate_natural_height(True)
        pill_scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self._pills_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        pill_scroller.set_child(self._pills_box)
        self._chooser_bar.append(pill_scroller)

        # Compact prev / counter / next pager
        pager = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        pager.add_css_class("chooser-pager")

        self._prev_btn = Gtk.Button(icon_name="go-previous-symbolic")
        self._prev_btn.add_css_class("flat")
        self._prev_btn.add_css_class("circular")
        self._prev_btn.set_tooltip_text("Previous answer (Alt+Left)")
        self._prev_btn.connect("clicked", lambda _b: self.select_relative(-1))
        pager.append(self._prev_btn)

        self._counter_lbl = Gtk.Label(label="1 / 1")
        self._counter_lbl.add_css_class("caption")
        self._counter_lbl.add_css_class("dim-label")
        self._counter_lbl.set_margin_start(2)
        self._counter_lbl.set_margin_end(2)
        pager.append(self._counter_lbl)

        self._next_btn = Gtk.Button(icon_name="go-next-symbolic")
        self._next_btn.add_css_class("flat")
        self._next_btn.add_css_class("circular")
        self._next_btn.set_tooltip_text("Next answer (Alt+Right)")
        self._next_btn.connect("clicked", lambda _b: self.select_relative(1))
        pager.append(self._next_btn)
        self._chooser_bar.append(pager)

        # Deck vs Compare List toggle
        self._view_toggle_btn = Gtk.ToggleButton()
        self._view_toggle_btn.set_icon_name("view-list-symbolic")
        self._view_toggle_btn.add_css_class("flat")
        self._view_toggle_btn.add_css_class("circular")
        self._view_toggle_btn.set_tooltip_text("Compare all answers in a list")
        self._view_toggle_btn.connect("toggled", self._on_view_toggle_clicked)
        self._chooser_bar.append(self._view_toggle_btn)

        self.append(self._chooser_bar)

        # 2. Content stack: focused Deck stage vs Compare List
        self._view_stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE,
            transition_duration=120,
        )
        self._view_stack.set_vhomogeneous(False)
        self._view_stack.set_hhomogeneous(False)
        self._view_stack.set_vexpand(True)
        self._view_stack.set_hexpand(True)

        self._deck_card = self._build_deck_stage()
        self._view_stack.add_named(self._deck_card, "deck")

        self._compare_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._compare_scroller = _make_vertical_scroller(self._compare_list_box)
        self._view_stack.add_named(self._compare_scroller, "list")

        self.append(self._view_stack)

        # 3. Pinned bottom action dock
        self._dock = self._build_action_dock()
        self.append(self._dock)

    def _build_deck_stage(self) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("result-card")
        card.add_css_class("result-card-accent")
        card.set_vexpand(True)
        card.set_hexpand(True)

        # Card header row
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

        self._stage_title_lbl = Gtk.Label(xalign=0.0)
        self._stage_title_lbl.add_css_class("card-title")
        header.append(self._stage_title_lbl)

        self._stage_subtitle_lbl = Gtk.Label()
        self._stage_subtitle_lbl.add_css_class("source-pill")
        self._stage_subtitle_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        self._stage_subtitle_lbl.set_max_width_chars(32)
        header.append(self._stage_subtitle_lbl)

        # Interactive fixes pill + popover (replaces tall inline bullet list)
        self._changes_btn = Gtk.MenuButton()
        self._changes_btn.add_css_class("fixes-pill")
        self._changes_btn.add_css_class("flat")
        self._changes_btn.set_tooltip_text("View correction details")
        self._changes_btn.set_visible(False)

        changes_btn_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._changes_btn_lbl = Gtk.Label()
        changes_btn_inner.append(self._changes_btn_lbl)
        changes_chevron = Gtk.Image.new_from_icon_name("pan-down-symbolic")
        changes_chevron.set_pixel_size(12)
        changes_btn_inner.append(changes_chevron)
        self._changes_btn.set_child(changes_btn_inner)

        self._changes_popover = Gtk.Popover()
        self._changes_popover.add_css_class("changes-popover")
        self._changes_popover.set_has_arrow(True)
        self._changes_popover.set_autohide(True)

        popover_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        popover_content.add_css_class("changes-popover-content")
        popover_content.set_size_request(380, -1)
        self._changes_popover_title = Gtk.Label(xalign=0.0)
        self._changes_popover_title.add_css_class("caption-heading")
        self._changes_popover_title.add_css_class("dim-label")
        popover_content.append(self._changes_popover_title)

        self._changes_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._changes_box.set_margin_end(10)
        self._changes_scroller = Gtk.ScrolledWindow()
        self._changes_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._changes_scroller.set_propagate_natural_width(False)
        self._changes_scroller.set_propagate_natural_height(True)
        self._changes_scroller.set_max_content_height(260)
        self._changes_scroller.set_child(self._changes_box)
        popover_content.append(self._changes_scroller)

        self._changes_popover.set_child(popover_content)
        self._changes_btn.set_popover(self._changes_popover)
        header.append(self._changes_btn)

        self._delta_lbl = Gtk.Label()
        self._delta_lbl.add_css_class("delta-pill")
        header.append(self._delta_lbl)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        header.append(spacer)

        self._diff_btn = Gtk.ToggleButton(label="Diff")
        self._diff_btn.add_css_class("flat")
        self._diff_btn.add_css_class("caption")
        self._diff_btn.add_css_class("pill")
        self._diff_btn.set_tooltip_text("Toggle inline diff against original text (Ctrl+D)")
        self._diff_btn.connect("toggled", self._on_diff_toggled)
        header.append(self._diff_btn)

        self._edit_btn = Gtk.ToggleButton(label="Edit")
        self._edit_btn.add_css_class("flat")
        self._edit_btn.add_css_class("caption")
        self._edit_btn.add_css_class("pill")
        self._edit_btn.set_tooltip_text("Edit this answer inline before applying")
        self._edit_btn.connect("toggled", self._on_edit_toggled)
        header.append(self._edit_btn)

        card.append(header)

        # Body stack: plain selectable label / Pango diff preview / inline editor
        self._body_stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.CROSSFADE,
            transition_duration=100,
        )
        self._body_stack.set_vhomogeneous(False)
        self._body_stack.set_hhomogeneous(False)
        self._body_stack.set_vexpand(True)
        self._body_stack.set_hexpand(True)

        self._body_lbl = _make_wrapping_label(selectable=True, css_classes=("result-body",))
        self._body_lbl.set_valign(Gtk.Align.START)
        self._read_scroller = _make_vertical_scroller(self._body_lbl)
        self._body_stack.add_named(self._read_scroller, "read")

        diff_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._diff_lbl = _make_wrapping_label(selectable=True, css_classes=("diff-preview",))
        diff_box.append(self._diff_lbl)

        diff_sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        diff_box.append(diff_sep)

        clean_heading = Gtk.Label(label="Clean result", xalign=0.0)
        clean_heading.add_css_class("dim-label")
        clean_heading.add_css_class("caption")
        diff_box.append(clean_heading)

        self._diff_clean_lbl = _make_wrapping_label(
            selectable=True, css_classes=("result-body",)
        )
        diff_box.append(self._diff_clean_lbl)
        self._diff_scroller = _make_vertical_scroller(diff_box)
        self._body_stack.add_named(self._diff_scroller, "diff")

        self._edit_view = Gtk.TextView()
        self._edit_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._edit_view.set_vexpand(True)
        self._edit_view.set_hexpand(True)
        self._edit_view.add_css_class("inline-edit-view")
        self._edit_buffer = self._edit_view.get_buffer()
        self._edit_buffer.connect("changed", self._on_edit_buffer_changed)
        self._edit_scroller = _make_vertical_scroller(self._edit_view)
        self._body_stack.add_named(self._edit_scroller, "edit")

        card.append(self._body_stack)

        return card

    def _build_action_dock(self) -> Gtk.Box:
        dock = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        dock.add_css_class("chooser-dock")

        self._replace_btn: Gtk.Button | None = None
        if self._on_replace is not None:
            replace_btn = Gtk.Button(label=self._replace_label)
            replace_btn.add_css_class("suggested-action")
            replace_btn.add_css_class("pill")
            replace_btn.set_tooltip_text("Apply the selected answer (Ctrl+Shift+Enter)")
            replace_btn.connect("clicked", lambda _b: self._trigger_replace())
            dock.append(replace_btn)
            self._replace_btn = replace_btn

        if self._on_copy is not None:
            copy_btn = Gtk.Button(label="Copy")
            copy_btn.set_icon_name("edit-copy-symbolic")
            copy_btn.add_css_class("pill")
            copy_btn.set_tooltip_text("Copy the selected answer (Ctrl+Shift+C)")
            copy_btn.connect("clicked", lambda _b: self._trigger_copy())
            dock.append(copy_btn)

        for label, callback in self._extra_actions:
            extra_btn = Gtk.Button(label=label)
            extra_btn.add_css_class("flat")
            extra_btn.add_css_class("pill")
            extra_btn.connect(
                "clicked",
                lambda _b, cb=callback: cb(self.selected_text) if self.selected_text else None,
            )
            dock.append(extra_btn)

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        dock.append(spacer)

        if self._on_add_variation is not None:
            more_btn = Gtk.Button(label="+ Another")
            more_btn.add_css_class("pill")
            more_btn.set_tooltip_text("Generate another answer and keep current options (Ctrl+R)")
            more_btn.connect("clicked", lambda _b: self._on_add_variation())
            dock.append(more_btn)

        return dock

    # ── Internal sync & rendering ────────────────────────────────────────
    @staticmethod
    def _can_diff(option: ResponseOption) -> bool:
        if option.pango_markup:
            return True
        if option.original_text and has_meaningful_diff(option.original_text, option.text):
            return True
        return False

    def _clear_box(self, box: Gtk.Box) -> None:
        child = box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            box.remove(child)
            child = nxt

    def _rebuild_option_controls(self) -> None:
        self._clear_box(self._pills_box)
        self._pill_buttons = []

        multi = len(self._options) > 1
        self._chooser_bar.set_visible(multi)
        if not multi:
            self._view_mode = "deck"

        leader: Gtk.ToggleButton | None = None
        self._suppress_signals = True
        try:
            for idx, opt in enumerate(self._options):
                btn = Gtk.ToggleButton()
                btn.add_css_class("option-pill")
                btn.add_css_class("flat")
                shortcut_hint = f" (Alt+{idx + 1})" if idx < 9 else ""
                btn.set_tooltip_text(f"Choose {opt.label}{shortcut_hint}")

                inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
                num_lbl = Gtk.Label(label=str(idx + 1))
                num_lbl.add_css_class("option-index-badge")
                inner.append(num_lbl)

                name_lbl = Gtk.Label(label=opt.label)
                inner.append(name_lbl)
                btn.set_child(inner)

                if leader is None:
                    leader = btn
                else:
                    btn.set_group(leader)
                if idx == self._selected_index:
                    btn.set_active(True)
                btn.connect("toggled", self._on_pill_toggled, idx)
                self._pills_box.append(btn)
                self._pill_buttons.append(btn)
        finally:
            self._suppress_signals = False

        self._rebuild_compare_list()
        self._apply_view_mode()

    def _rebuild_compare_list(self) -> None:
        self._clear_box(self._compare_list_box)
        self._compare_cards = []

        for idx, opt in enumerate(self._options):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.add_css_class("compare-card")
            if idx == self._selected_index:
                card.add_css_class("compare-card-selected")

            top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            num_lbl = Gtk.Label(label=str(idx + 1))
            num_lbl.add_css_class("option-index-badge")
            top.append(num_lbl)

            title_lbl = Gtk.Label(label=opt.label, xalign=0.0)
            title_lbl.add_css_class("card-title")
            title_lbl.set_hexpand(True)
            top.append(title_lbl)

            delta = format_word_delta(opt.original_text, opt.text)
            if delta:
                d_lbl = Gtk.Label(label=delta)
                d_lbl.add_css_class("delta-pill")
                top.append(d_lbl)

            if self._on_replace is not None:
                use_btn = Gtk.Button(label=self._replace_label)
                use_btn.add_css_class("flat")
                use_btn.add_css_class("caption")
                use_btn.add_css_class("pill")
                use_btn.connect("clicked", lambda _b, i=idx: self._use_option_at(i))
                top.append(use_btn)

            card.append(top)

            preview = _make_wrapping_label(opt.text, css_classes=("result-body",))
            preview.set_ellipsize(Pango.EllipsizeMode.END)
            preview.set_lines(3)
            card.append(preview)

            click = Gtk.GestureClick()
            click.connect("pressed", self._on_compare_card_pressed, idx)
            card.add_controller(click)

            self._compare_list_box.append(card)
            self._compare_cards.append(card)

    def _sync_pill_selection(self) -> None:
        self._suppress_signals = True
        try:
            if 0 <= self._selected_index < len(self._pill_buttons):
                self._pill_buttons[self._selected_index].set_active(True)
        finally:
            self._suppress_signals = False

    def _sync_compare_card_selection(self) -> None:
        for idx, card in enumerate(self._compare_cards):
            if idx == self._selected_index:
                card.add_css_class("compare-card-selected")
            else:
                card.remove_css_class("compare-card-selected")

    def _apply_view_mode(self) -> None:
        self._view_stack.set_visible_child_name(self._view_mode)
        self._suppress_signals = True
        try:
            self._view_toggle_btn.set_active(self._view_mode == "list")
        finally:
            self._suppress_signals = False

    def _render_selected_option(self, *, notify: bool) -> None:
        opt = self.selected_option
        total = len(self._options)
        self._counter_lbl.set_text(f"{self._selected_index + 1} / {max(1, total)}")

        if opt is None:
            return

        self._stage_title_lbl.set_text(opt.label)
        fixes_label = (
            f"{len(opt.changes)} fix{'es' if len(opt.changes) != 1 else ''}"
            if opt.changes
            else None
        )
        if opt.subtitle and opt.subtitle != fixes_label:
            self._stage_subtitle_lbl.set_text(opt.subtitle)
            self._stage_subtitle_lbl.set_visible(True)
        else:
            self._stage_subtitle_lbl.set_visible(False)

        delta = format_word_delta(opt.original_text, opt.text)
        if delta:
            self._delta_lbl.set_text(delta)
            self._delta_lbl.set_visible(True)
        else:
            self._delta_lbl.set_visible(False)

        can_diff = self._can_diff(opt)
        self._diff_btn.set_visible(can_diff)
        if not can_diff:
            self._diff_enabled = False

        self._suppress_signals = True
        try:
            self._diff_btn.set_active(self._diff_enabled)
            self._edit_btn.set_active(self._edit_enabled)
            self._body_lbl.set_text(opt.text)
            self._diff_clean_lbl.set_text(opt.text)
            if can_diff:
                markup = opt.pango_markup or render_pango_diff(opt.original_text or "", opt.text)
                self._diff_lbl.set_markup(markup)
            self._edit_buffer.set_text(opt.text)
        finally:
            self._suppress_signals = False

        if self._edit_enabled:
            self._body_stack.set_visible_child_name("edit")
        elif self._diff_enabled and can_diff:
            self._body_stack.set_visible_child_name("diff")
        else:
            self._body_stack.set_visible_child_name("read")

        # Reset inner scroll position to the top when displaying an option
        for scroller in (self._read_scroller, self._diff_scroller):
            vadj = scroller.get_vadjustment()
            if vadj is not None:
                vadj.set_value(0.0)

        # Update grammar change bullets inside the header popover
        self._clear_box(self._changes_box)
        if opt.changes and fixes_label is not None:
            self._changes_btn_lbl.set_text(fixes_label)
            self._changes_popover_title.set_text(f"Corrections ({len(opt.changes)})")
            for item in opt.changes:
                row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                dot = Gtk.Label(label="•", valign=Gtk.Align.START)
                dot.add_css_class("change-bullet")
                row.append(dot)
                bullet = _make_wrapping_label(
                    item,
                    css_classes=("change-item",),
                )
                row.append(bullet)
                self._changes_box.append(row)
            vadj = self._changes_scroller.get_vadjustment()
            if vadj is not None:
                vadj.set_value(0.0)
            self._changes_btn.set_visible(True)
        else:
            self._changes_popover.popdown()
            self._changes_btn.set_visible(False)

        if notify and self._on_selection_changed is not None:
            self._on_selection_changed(opt.text)

    # ── Event handlers ───────────────────────────────────────────────────
    def _on_pill_toggled(self, button: Gtk.ToggleButton, idx: int) -> None:
        if self._suppress_signals or not button.get_active():
            return
        self.select_index(idx)

    def _on_view_toggle_clicked(self, button: Gtk.ToggleButton) -> None:
        if self._suppress_signals:
            return
        self._view_mode = "list" if button.get_active() else "deck"
        self._view_stack.set_visible_child_name(self._view_mode)

    def _on_diff_toggled(self, button: Gtk.ToggleButton) -> None:
        if self._suppress_signals:
            return
        self._diff_enabled = button.get_active()
        if self._diff_enabled:
            self._edit_enabled = False
        self._render_selected_option(notify=False)

    def _on_edit_toggled(self, button: Gtk.ToggleButton) -> None:
        if self._suppress_signals:
            return
        self._edit_enabled = button.get_active()
        if self._edit_enabled:
            self._diff_enabled = False
        self._render_selected_option(notify=False)
        if self._edit_enabled:
            self._edit_view.grab_focus()

    def _on_edit_buffer_changed(self, buf: Gtk.TextBuffer) -> None:
        if self._suppress_signals:
            return
        opt = self.selected_option
        if opt is None:
            return
        start = buf.get_start_iter()
        end = buf.get_end_iter()
        updated = buf.get_text(start, end, True)
        opt.text = updated
        opt.pango_markup = None  # recompute diff dynamically from updated text
        self._body_lbl.set_text(updated)
        self._diff_clean_lbl.set_text(updated)
        delta = format_word_delta(opt.original_text, updated)
        if delta:
            self._delta_lbl.set_text(delta)
            self._delta_lbl.set_visible(True)
        else:
            self._delta_lbl.set_visible(False)
        if self._on_selection_changed is not None:
            self._on_selection_changed(updated)

    def _on_compare_card_pressed(
        self,
        _gesture: Gtk.GestureClick,
        n_press: int,
        _x: float,
        _y: float,
        idx: int,
    ) -> None:
        self.select_index(idx)
        if n_press >= 2:
            self._trigger_replace()

    def _use_option_at(self, idx: int) -> None:
        self.select_index(idx)
        self._trigger_replace()

    def _trigger_copy(self) -> None:
        if self._on_copy is not None and self.selected_text:
            self._on_copy(self.selected_text)

    def _trigger_replace(self) -> None:
        if self._on_replace is not None and self.selected_text:
            self._on_replace(self.selected_text)
