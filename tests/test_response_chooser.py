"""Unit tests for ResponseChooser UI/UX widget and keyboard navigation."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gdk, Gtk  # noqa: E402

from writing_assist.config import AppConfig  # noqa: E402
from writing_assist.prompts import (  # noqa: E402
    StyleVariant,
    build_all_styles_messages,
    build_compose_messages,
    build_grammar_messages,
    build_style_messages,
    build_summarize_messages,
)
from writing_assist.ui.widgets import (  # noqa: E402
    ResponseChooser,
    ResponseOption,
    format_word_delta,
)
from writing_assist.ui.window import WritingAssistWindow  # noqa: E402


class ResponseChooserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        Gtk.init()

    def test_format_word_delta_handles_shorter_longer_and_equal(self) -> None:
        self.assertEqual(format_word_delta("one two three four", "one two"), "2 words (-50%)")
        self.assertEqual(format_word_delta("one two", "one two three four"), "4 words (+100%)")
        self.assertEqual(format_word_delta("one two", "alpha beta"), "2 words")
        self.assertEqual(format_word_delta(None, "hello"), "1 word")
        self.assertIsNone(format_word_delta("hello", "   "))

    def test_select_index_and_relative_navigation_update_selection_callback(self) -> None:
        selected_history: list[str] = []
        options = [
            ResponseOption("professional", "Professional", "Good morning, team.", original_text="hey guys"),
            ResponseOption("casual", "Casual", "Hey everyone!", original_text="hey guys"),
            ResponseOption("polite", "Polite", "Hello, hope you're well.", original_text="hey guys"),
        ]
        chooser = ResponseChooser(
            options,
            on_selection_changed=selected_history.append,
        )

        self.assertEqual(chooser.selected_index, 0)
        self.assertEqual(chooser.selected_text, "Good morning, team.")
        self.assertEqual(selected_history, ["Good morning, team."])

        self.assertTrue(chooser.select_index(2))
        self.assertEqual(chooser.selected_text, "Hello, hope you're well.")
        self.assertEqual(selected_history[-1], "Hello, hope you're well.")

        # Wrap-around forward
        self.assertTrue(chooser.select_relative(1))
        self.assertEqual(chooser.selected_index, 0)
        self.assertEqual(chooser.selected_text, "Good morning, team.")

        # Wrap-around backward
        self.assertTrue(chooser.select_relative(-1))
        self.assertEqual(chooser.selected_index, 2)
        self.assertFalse(chooser.select_index(99))

    def test_add_option_preserves_previous_answers_and_selects_new_one(self) -> None:
        selected: list[str] = []
        chooser = ResponseChooser(
            [ResponseOption("draft-1", "Draft", "First draft")],
            on_selection_changed=selected.append,
        )
        self.assertFalse(chooser._chooser_bar.get_visible())

        idx = chooser.add_option(ResponseOption("draft-2", "Draft 2", "Second draft"))
        self.assertEqual(idx, 1)
        self.assertTrue(chooser._chooser_bar.get_visible())
        self.assertEqual(len(chooser.options), 2)
        self.assertEqual(chooser.selected_index, 1)
        self.assertEqual(chooser.selected_text, "Second draft")
        self.assertEqual(selected[-1], "Second draft")

        # Can switch back to first draft at any time
        chooser.select_index(0)
        self.assertEqual(chooser.selected_text, "First draft")

    def test_inline_edit_and_diff_and_view_mode_toggles(self) -> None:
        selected: list[str] = []
        chooser = ResponseChooser(
            [
                ResponseOption("p", "Professional", "Please review this.", original_text="check this"),
                ResponseOption("c", "Casual", "Take a look at this!", original_text="check this"),
            ],
            on_selection_changed=selected.append,
        )

        # Toggle diff on and off
        self.assertTrue(chooser.toggle_diff())
        self.assertEqual(chooser._body_stack.get_visible_child_name(), "diff")
        self.assertFalse(chooser.toggle_diff())
        self.assertEqual(chooser._body_stack.get_visible_child_name(), "read")

        # Toggle inline edit and modify text
        self.assertTrue(chooser.toggle_edit())
        self.assertEqual(chooser._body_stack.get_visible_child_name(), "edit")
        chooser._edit_buffer.set_text("Please review this ASAP.")
        self.assertEqual(chooser.selected_text, "Please review this ASAP.")
        self.assertEqual(selected[-1], "Please review this ASAP.")

        # Toggle Deck <-> Compare List view
        self.assertEqual(chooser.toggle_view_mode(), "list")
        self.assertEqual(chooser._view_stack.get_visible_child_name(), "list")
        self.assertEqual(chooser.toggle_view_mode(), "deck")
        self.assertEqual(chooser._view_stack.get_visible_child_name(), "deck")

    def test_window_keyboard_shortcuts_drive_chooser_and_replace_selected_option(self) -> None:
        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._active_mode = "style"
        win._primary_result_text = ""
        win._results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        win._response_chooser = None
        win._append_variation_callback = None
        win._capture_context = MagicMock(had_active_selection=True)
        win._copy_text = MagicMock()
        win._replace_text = MagicMock()
        win.get_source_text = MagicMock(return_value="hey there")
        win._add_variation_for_selected_style = MagicMock()

        variants = [
            StyleVariant("professional", "Professional", "Good day."),
            StyleVariant("casual", "Casual", "Heya!"),
            StyleVariant("polite", "Polite", "Hello, pleased to meet you."),
        ]
        win._render_all_styles("hey there", variants)
        self.assertEqual(win._primary_result_text, "Good day.")

        # Alt+2 chooses Casual
        handled = win._on_key_pressed(None, Gdk.KEY_2, 0, Gdk.ModifierType.ALT_MASK)
        self.assertTrue(handled)
        self.assertEqual(win._primary_result_text, "Heya!")

        # Alt+Right moves to Polite
        handled = win._on_key_pressed(None, Gdk.KEY_Right, 0, Gdk.ModifierType.ALT_MASK)
        self.assertTrue(handled)
        self.assertEqual(win._primary_result_text, "Hello, pleased to meet you.")

        # Ctrl+Shift+Enter replaces with the currently chosen option (Polite, not index 0!)
        handled = win._on_key_pressed(
            None,
            Gdk.KEY_Return,
            0,
            Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK,
        )
        self.assertTrue(handled)
        win._replace_text.assert_called_once_with(
            "Hello, pleased to meet you.", from_keyboard_shortcut=True
        )

        # Ctrl+R triggers + Another variation
        handled = win._on_key_pressed(None, Gdk.KEY_r, 0, Gdk.ModifierType.CONTROL_MASK)
        self.assertTrue(handled)
        win._add_variation_for_selected_style.assert_called_once()

        # Ctrl+D toggles diff ON then OFF
        self.assertTrue(win._on_key_pressed(None, Gdk.KEY_d, 0, Gdk.ModifierType.CONTROL_MASK))
        self.assertTrue(win._response_chooser._diff_enabled)
        self.assertTrue(win._on_key_pressed(None, Gdk.KEY_d, 0, Gdk.ModifierType.CONTROL_MASK))
        self.assertFalse(win._response_chooser._diff_enabled)

    def test_language_prompts_inject_english_and_french_rules(self) -> None:
        for builder in (
            lambda lang: build_grammar_messages("bonjour", language=lang),
            lambda lang: build_style_messages("bonjour", "professional", language=lang),
            lambda lang: build_all_styles_messages("bonjour", language=lang),
            lambda lang: build_summarize_messages("bonjour", language=lang),
            lambda lang: build_compose_messages("write a note", language=lang),
        ):
            en_sys = builder("en")[0]["content"]
            fr_sys = builder("fr")[0]["content"]
            auto_sys = builder("auto")[0]["content"]
            self.assertIn("Output language: English", en_sys)
            self.assertIn("Output language: French", fr_sys)
            self.assertNotIn("Output language:", auto_sys)

    def test_window_language_switcher_alt_l_toggles_en_fr_and_reruns_when_results_present(self) -> None:
        win = WritingAssistWindow.__new__(WritingAssistWindow)
        win._config = AppConfig(response_language="auto")
        win._response_language = "auto"
        win._lang_buttons = {}
        win._suppress_lang_signal = False
        win._response_chooser = MagicMock()
        win.run_active_mode = MagicMock()

        switcher = win._build_language_switcher()
        self.assertIsNotNone(switcher)
        self.assertEqual(set(win._lang_buttons.keys()), {"auto", "en", "fr"})
        self.assertTrue(win._lang_buttons["auto"].get_active())

        with patch("writing_assist.ui.window.save_config") as mock_save:
            # Alt+L from auto -> EN
            handled = win._on_key_pressed(None, Gdk.KEY_l, 0, Gdk.ModifierType.ALT_MASK)
            self.assertTrue(handled)
            self.assertEqual(win._response_language, "en")
            self.assertTrue(win._lang_buttons["en"].get_active())
            self.assertEqual(win._config.response_language, "en")
            win.run_active_mode.assert_called_once()

            # Alt+L from EN -> FR
            handled = win._on_key_pressed(None, Gdk.KEY_l, 0, Gdk.ModifierType.ALT_MASK)
            self.assertTrue(handled)
            self.assertEqual(win._response_language, "fr")
            self.assertTrue(win._lang_buttons["fr"].get_active())
            self.assertEqual(win._config.response_language, "fr")
            self.assertEqual(win.run_active_mode.call_count, 2)
            self.assertEqual(mock_save.call_count, 2)

    def test_long_output_never_widens_chooser_and_uses_inner_vertical_scrollers(self) -> None:
        long_email = (
            "Subject: Weekly Project Updates and Planning Briefing\n\n"
            "Our team has made significant progress on the Q3 deliverables, with the "
            "primary design phase now successfully completed and moving into final review. "
            "Additionally, we have scheduled a cross-functional alignment meeting for "
            "tomorrow afternoon to discuss resource allocation and ensure everyone is "
            "aligned on our upcoming milestones.\n\n"
            "https://example.com/" + ("segment-" * 60)
        )
        changes = [
            f"Clarified sentence {i} with a much longer explanation that must wrap cleanly."
            for i in range(1, 7)
        ]
        chooser = ResponseChooser(
            [
                ResponseOption(
                    "draft-1",
                    "Draft",
                    long_email,
                    subtitle="Professional · Email · Long",
                    original_text="morning what is new",
                    changes=changes,
                ),
                ResponseOption(
                    "draft-2",
                    "Draft 2",
                    long_email,
                    subtitle="Professional · Email · Long",
                    original_text="morning what is new",
                ),
            ],
            on_copy=lambda _t: None,
            on_replace=lambda _t: None,
            on_add_variation=lambda: None,
        )

        for scroller in (
            chooser._read_scroller,
            chooser._diff_scroller,
            chooser._edit_scroller,
            chooser._compare_scroller,
        ):
            hpol, vpol = scroller.get_policy()
            self.assertEqual(hpol, Gtk.PolicyType.NEVER)
            self.assertEqual(vpol, Gtk.PolicyType.AUTOMATIC)
            self.assertFalse(scroller.get_propagate_natural_width())
            self.assertFalse(scroller.get_propagate_natural_height())

        # Read, Diff, Edit, and Compare List views must all stay horizontally bounded
        for action in (
            lambda: None,
            chooser.toggle_diff,
            chooser.toggle_edit,
            chooser.toggle_view_mode,
        ):
            action()
            mh = chooser.measure(Gtk.Orientation.HORIZONTAL, -1)
            self.assertLessEqual(
                mh.minimum,
                600,
                f"Chooser minimum width expanded to {mh.minimum}",
            )
            self.assertLessEqual(
                mh.natural,
                600,
                f"Chooser natural width expanded to {mh.natural}",
            )

        # Switching options resets vertical scroll position to the top
        chooser.toggle_view_mode()  # back to deck
        vadj = chooser._read_scroller.get_vadjustment()
        vadj.set_upper(500.0)
        vadj.set_page_size(120.0)
        vadj.set_value(200.0)
        chooser.select_index(1)
        self.assertEqual(vadj.get_value(), 0.0)

    def test_grammar_changes_render_in_header_popover_without_inflating_card(self) -> None:
        changes = [f"Fix description {i}" for i in range(1, 9)]
        chooser = ResponseChooser(
            [
                ResponseOption(
                    "grammar-1",
                    "Corrected",
                    "You have stated task_board T16 is already taken.",
                    subtitle="8 fixes",
                    original_text="you have state task_barod T16 is already taken.",
                    changes=changes,
                    show_diff_by_default=True,
                ),
                ResponseOption(
                    "style-1",
                    "Professional",
                    "Task board T16 is already assigned.",
                    subtitle="Professional · Email",
                    original_text="you have state task_barod T16 is already taken.",
                    changes=None,
                ),
            ],
            on_copy=lambda _t: None,
            on_replace=lambda _t: None,
        )

        # Fixes pill button is shown, static duplicate subtitle pill is hidden
        self.assertTrue(chooser._changes_btn.get_visible())
        self.assertEqual(chooser._changes_btn_lbl.get_text(), "8 fixes")
        self.assertFalse(chooser._stage_subtitle_lbl.get_visible())
        self.assertEqual(chooser._changes_popover_title.get_text(), "Corrections (8)")

        # All 8 items are present inside the popover (no 6-item truncation)
        count = 0
        child = chooser._changes_box.get_first_child()
        while child is not None:
            count += 1
            child = child.get_next_sibling()
        self.assertEqual(count, 8)

        # Changes box lives in the popover, not directly in the deck card
        self.assertNotEqual(chooser._changes_box.get_parent(), chooser._deck_card)

        # Popover content has a comfortable readable width (doesn't collapse to title width)
        popover_w = chooser._changes_popover.get_child().measure(Gtk.Orientation.HORIZONTAL, -1)
        self.assertGreaterEqual(popover_w.natural, 360)

        # Switching to an option without changes hides the fixes button and shows its subtitle
        chooser.select_index(1)
        self.assertFalse(chooser._changes_btn.get_visible())
        self.assertTrue(chooser._stage_subtitle_lbl.get_visible())
        self.assertEqual(chooser._stage_subtitle_lbl.get_text(), "Professional · Email")


if __name__ == "__main__":
    unittest.main()
