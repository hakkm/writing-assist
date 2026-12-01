"""Unit tests for AIClient with mocked transport."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from writing_assist.ai_client import AIClient, AIClientError, _extract_error_detail
from writing_assist.config import AppConfig


class AIClientTests(unittest.TestCase):
    def _ollama_client(self) -> AIClient:
        cfg = AppConfig()
        cfg.apply_preset("ollama")
        return AIClient(cfg)

    def test_check_grammar_parses_completion(self) -> None:
        client = self._ollama_client()
        mock_response = {
            "choices": [
                {
                    "message": {
                        "content": '{"corrected": "This is fixed.", "changes": ["Fixed typo"]}'
                    }
                }
            ]
        }
        with patch.object(client, "_post_json", return_value=mock_response):
            result = client.check_grammar("Ths is fixed.")
        self.assertTrue(result.has_changes)
        self.assertEqual(result.corrected, "This is fixed.")
        self.assertEqual(result.changes, ["Fixed typo"])

    def test_rewrite_style_returns_variant(self) -> None:
        client = self._ollama_client()
        mock_response = {
            "choices": [{"message": {"content": "Please let me know at your earliest convenience."}}]
        }
        with patch.object(client, "_post_json", return_value=mock_response):
            variant = client.rewrite_style("tell me asap", "professional")
        self.assertEqual(variant.style_id, "professional")
        self.assertEqual(variant.label, "Professional")
        self.assertIn("earliest convenience", variant.text)

    def test_summarize_and_compose(self) -> None:
        client = self._ollama_client()
        with patch.object(
            client,
            "_post_json",
            return_value={"choices": [{"message": {"content": "• Key point one"}}]},
        ):
            summary = client.summarize("Long article text...", fmt="bullet_points")
            self.assertEqual(summary, "• Key point one")

        with patch.object(
            client,
            "_post_json",
            return_value={"choices": [{"message": {"content": "Subject: Friday Off\n\nHi..."}}]},
        ):
            draft = client.compose("Friday off", tone="polite", fmt="email", length="short")
            self.assertTrue(draft.startswith("Subject:"))

    def test_missing_api_key_raises_clean_error(self) -> None:
        cfg = AppConfig()
        cfg.apply_preset("openai")
        client = AIClient(cfg)
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(AIClientError):
                client.check_grammar("hello")

    def test_compose_accepts_other_dashes_on_first_attempt(self) -> None:
        client = self._ollama_client()
        clean = "The follow-up covers pages 3–5."
        with patch.object(client, "chat", return_value=clean) as chat:
            self.assertEqual(client.compose("Draft a note"), clean)
        chat.assert_called_once()

    def test_retries_each_draft_with_original_instructions_until_clean(self) -> None:
        client = self._ollama_client()
        drafts = ["First\u2014draft.", "Second\u2014draft.", "Final draft."]
        with patch.object(client, "chat", side_effect=drafts) as chat:
            self.assertEqual(client.summarize("Article", language="en"), "Final draft.")
        original, retry, last = [call.args[0] for call in chat.call_args_list]
        for messages, rejected in ((retry, drafts[0]), (last, drafts[1])):
            self.assertEqual(messages[:-2], original)
            self.assertEqual(messages[-2], {"role": "assistant", "content": rejected})
            self.assertIn("remove every em dash", messages[-1]["content"])

    def test_grammar_checks_decoded_correction_and_change_notes(self) -> None:
        client = self._ollama_client()
        replies = [
            r'{"corrected":"Yes\u2014please.","changes":[]}',
            r'{"corrected":"Yes, please.","changes":["Fixed\u2014punctuation."]}',
            '{"corrected":"Yes, please.","changes":["Added a comma."]}',
        ]
        with patch.object(client, "chat", side_effect=replies) as chat:
            result = client.check_grammar("Yes\u2014please.")
        self.assertEqual(result.corrected, "Yes, please.")
        self.assertTrue(result.has_changes)
        self.assertEqual(result.changes, ["Added a comma."])
        for call in chat.call_args_list:
            self.assertTrue(call.kwargs["json_mode"])
            self.assertEqual(call.kwargs["temperature"], min(client.config.temperature, 0.2))

    def test_all_styles_retries_for_em_dash_in_later_variant(self) -> None:
        client = self._ollama_client()
        replies = [
            r'''```json
{"professional":"Yes.","polite":"Yes\u2014please."}
```''',
            '{"professional":"Yes.","polite":"Yes, please."}',
        ]
        with patch.object(client, "chat", side_effect=replies):
            variants = client.rewrite_all_styles("Yes please")
        self.assertEqual([v.text for v in variants], ["Yes.", "Yes, please."])

    def test_persistent_em_dashes_become_hyphens_in_final_draft(self) -> None:
        client = self._ollama_client()
        drafts = ["One\u2014two.", "Three\u2014four.", "Follow-up \u2014 pages 3–5\u2014please."]
        with patch.object(client, "chat", side_effect=drafts) as chat:
            variant = client.rewrite_style("Yes please", "polite")
        self.assertEqual(variant.text, "Follow-up - pages 3–5-please.")
        self.assertEqual(chat.call_count, 3)

    def test_grammar_fallback_updates_correction_notes_and_change_flag(self) -> None:
        client = self._ollama_client()
        reply = r'{"corrected":"Yes\u2014please.","changes":["Punctuation\u2014updated."]}'
        for original, changed in (("Yes\u2014please.", True), ("Yes-please.", False)):
            with self.subTest(original=original), patch.object(client, "chat", return_value=reply):
                result = client.check_grammar(original)
                self.assertEqual(result.corrected, "Yes-please.")
                self.assertEqual(result.changes, ["Punctuation-updated."])
                self.assertEqual(result.has_changes, changed)

    def test_all_styles_fallback_replaces_em_dashes_in_each_variant(self) -> None:
        client = self._ollama_client()
        reply = r'{"professional":"All\u2014set.","casual":"Ready!","polite":"Yes\u2014please."}'
        with patch.object(client, "chat", return_value=reply):
            variants = client.rewrite_all_styles("Ready")
        self.assertEqual(
            [(v.style_id, v.text) for v in variants],
            [("professional", "All-set."), ("casual", "Ready!"), ("polite", "Yes-please.")],
        )

    def test_extract_error_detail(self) -> None:
        self.assertEqual(
            _extract_error_detail('{"error": {"message": "Invalid API key"}}'),
            "Invalid API key",
        )
        self.assertEqual(_extract_error_detail("Bad Gateway"), "Bad Gateway")

    def test_compose_includes_or_skips_profile_based_on_flag(self) -> None:
        cfg = AppConfig(
            use_profile_in_compose=True,
            user_name="Alex Khabir",
            user_role="Engineer",
        )
        cfg.apply_preset("ollama")
        client = AIClient(cfg)
        captured_payloads: list[dict] = []

        def fake_post(_url: str, payload: dict) -> dict:
            captured_payloads.append(payload)
            return {"choices": [{"message": {"content": "Draft body"}}]}

        with patch.object(client, "_post_json", side_effect=fake_post):
            client.compose("Write an email", fmt="email")
            client.compose("Write an email", fmt="email", include_profile=False)
            client.check_grammar("Ths is a test.")
            client.summarize("Some long text.")

        self.assertIn("Alex Khabir", captured_payloads[0]["messages"][0]["content"])
        self.assertNotIn("Alex Khabir", captured_payloads[1]["messages"][0]["content"])
        self.assertNotIn("Alex Khabir", captured_payloads[2]["messages"][0]["content"])
        self.assertNotIn("Alex Khabir", captured_payloads[3]["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
