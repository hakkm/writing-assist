"""Unit tests for word-level diffing and Pango markup escaping."""

from __future__ import annotations

import unittest

from writing_assist.diff_utils import (
    compute_word_diff,
    has_meaningful_diff,
    render_pango_diff,
)


class DiffUtilsTests(unittest.TestCase):
    def test_word_diff_identifies_replacement(self) -> None:
        segs = compute_word_diff("He go to school.", "He goes to school.")
        kinds = [(s.kind, s.text) for s in segs]
        self.assertIn(("delete", "go"), kinds)
        self.assertIn(("insert", "goes"), kinds)

    def test_pango_diff_escapes_xml_characters(self) -> None:
        markup = render_pango_diff("a < b & c", "a <= b & c")
        self.assertIn("&lt;", markup)
        self.assertIn("&amp;", markup)
        self.assertIn('strikethrough="true"', markup)
        self.assertIn('underline="single"', markup)

    def test_meaningful_diff_ignores_outer_whitespace(self) -> None:
        self.assertFalse(has_meaningful_diff("  Hello world  ", "Hello world"))
        self.assertTrue(has_meaningful_diff("Helo world", "Hello world"))


if __name__ == "__main__":
    unittest.main()
