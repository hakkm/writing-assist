"""Unit tests for prompt builders and resilient response parsers."""

from __future__ import annotations

import unittest

from writing_assist.prompts import (
    build_all_styles_messages,
    build_compose_messages,
    build_grammar_messages,
    build_style_messages,
    build_summarize_messages,
    parse_all_styles_response,
    parse_grammar_response,
    parse_plain_response,
)


class PromptsTests(unittest.TestCase):
    def test_parse_grammar_json_response(self) -> None:
        raw = '{"corrected": "I went to the store.", "changes": ["Changed \'goed\' to \'went\'"]}'
        res = parse_grammar_response(raw, "I goed to the store.")
        self.assertTrue(res.has_changes)
        self.assertEqual(res.corrected, "I went to the store.")
        self.assertEqual(res.changes, ["Changed 'goed' to 'went'"])

    def test_parse_grammar_fenced_json(self) -> None:
        raw = '```json\n{"corrected": "Hello, world!", "changes": ["Added comma"]}\n```'
        res = parse_grammar_response(raw, "Hello world!")
        self.assertTrue(res.has_changes)
        self.assertEqual(res.corrected, "Hello, world!")

    def test_parse_grammar_plain_fallback(self) -> None:
        res = parse_grammar_response("She doesn't like it.", "She don't like it.")
        self.assertTrue(res.has_changes)
        self.assertEqual(res.corrected, "She doesn't like it.")

    def test_parse_grammar_no_changes(self) -> None:
        raw = '{"corrected": "Looks clean.", "changes": []}'
        res = parse_grammar_response(raw, "Looks clean.")
        self.assertFalse(res.has_changes)
        self.assertEqual(res.changes, [])

    def test_parse_all_styles_response_preserves_order(self) -> None:
        raw = """```json
        {
          "professional": "Could you please share the report?",
          "casual": "Hey, can you send over the report?",
          "social": "Waiting on that report! #work",
          "polite": "Would you kindly share the report when convenient?",
          "emojify": "Can you send the report? 📄✨"
        }
        ```"""
        variants = parse_all_styles_response(raw)
        self.assertEqual(
            [v.style_id for v in variants],
            ["professional", "casual", "social", "polite", "emojify"],
        )

    def test_message_builders_return_system_and_user(self) -> None:
        for msgs in (
            build_grammar_messages("hi"),
            build_style_messages("hi", "polite"),
            build_all_styles_messages("hi"),
            build_summarize_messages("hi", fmt="bullet_points"),
            build_compose_messages("ask for friday off", tone="polite", fmt="email", length="short"),
        ):
            self.assertEqual(len(msgs), 2)
            self.assertEqual(msgs[0]["role"], "system")
            self.assertEqual(msgs[1]["role"], "user")

    def test_parse_plain_response_strips_code_fence(self) -> None:
        self.assertEqual(parse_plain_response("```text\nHello there\n```"), "Hello there")


if __name__ == "__main__":
    unittest.main()
