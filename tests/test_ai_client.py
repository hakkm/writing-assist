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
