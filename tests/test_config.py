"""Unit tests for configuration loading, saving, and provider presets."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from writing_assist.config import (
    DEFAULT_THEME,
    PROVIDER_PRESETS,
    AppConfig,
    UserProfile,
    load_config,
    normalize_theme,
    save_config,
)


class ConfigTests(unittest.TestCase):
    def test_apply_preset_updates_url_and_model(self) -> None:
        cfg = AppConfig()
        cfg.apply_preset("gemini")
        self.assertEqual(cfg.provider, "gemini")
        self.assertIn("generativelanguage.googleapis.com", cfg.base_url)
        self.assertEqual(cfg.model, PROVIDER_PRESETS["gemini"].default_model)

    def test_save_and_load_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            original = AppConfig(
                provider="openai",
                base_url="https://api.openai.com/v1",
                api_key="sk-test-123",
                model="gpt-4o-mini",
                temperature=0.4,
                auto_run_grammar=True,
                portal_restore_token="portal-tok-abc",
                shortcut_binding="<Alt><Shift>a",
            )
            save_config(original, path)
            loaded = load_config(path)
            self.assertEqual(loaded, original)
            mode = os.stat(path).st_mode & 0o777
            self.assertEqual(mode, 0o600)

    def test_env_var_fallback_for_api_key(self) -> None:
        cfg = AppConfig()
        cfg.apply_preset("openai")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-from-env"}, clear=True):
            self.assertEqual(cfg.resolve_api_key(), "sk-from-env")
            self.assertIsNone(cfg.validate_ready())

    def test_validate_ready_requires_key_for_cloud_presets(self) -> None:
        cfg = AppConfig()
        cfg.apply_preset("openai")
        with patch.dict(os.environ, {}, clear=True):
            err = cfg.validate_ready()
            self.assertIsNotNone(err)
            self.assertIn("OpenAI", err or "")

    def test_ollama_ready_without_api_key(self) -> None:
        cfg = AppConfig()
        cfg.apply_preset("ollama")
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(cfg.validate_ready())

    def test_user_profile_roundtrip_and_trimming(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            original = AppConfig(
                use_profile_in_compose=False,
                user_name="  Alex Khabir ",
                user_role=" Staff Engineer ",
                user_organization=" Acme Corp ",
                user_sign_off=" Best, Alex ",
                user_context=" Keep emails concise. ",
            )
            save_config(original, path)
            loaded = load_config(path)
            self.assertEqual(loaded, original)
            profile = loaded.get_user_profile()
            self.assertEqual(
                profile,
                UserProfile(
                    name="Alex Khabir",
                    role="Staff Engineer",
                    organization="Acme Corp",
                    sign_off="Best, Alex",
                    context="Keep emails concise.",
                ),
            )
            self.assertTrue(profile.has_details())

    def test_empty_user_profile_has_no_details(self) -> None:
        cfg = AppConfig(user_name="   ", user_context="\n\t")
        self.assertFalse(cfg.get_user_profile().has_details())

    def test_legacy_config_without_profile_fields_loads_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text('{"provider": "ollama", "model": "llama3.2"}\n', encoding="utf-8")
            loaded = load_config(path)
            self.assertTrue(loaded.use_profile_in_compose)
            self.assertFalse(loaded.get_user_profile().has_details())
            self.assertEqual(loaded.theme, DEFAULT_THEME)

    def test_theme_normalization_and_roundtrip(self) -> None:
        self.assertEqual(normalize_theme("system"), "system")
        self.assertEqual(normalize_theme("light"), "light")
        self.assertEqual(normalize_theme("dark"), "dark")
        self.assertEqual(normalize_theme("  DARK  "), "dark")
        self.assertEqual(normalize_theme("invalid"), "system")
        self.assertEqual(normalize_theme(None), "system")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            for mode in ("system", "light", "dark"):
                save_config(AppConfig(theme=mode), path)
                loaded = load_config(path)
                self.assertEqual(loaded.theme, mode)

            path.write_text('{"theme": "neon"}\n', encoding="utf-8")
            self.assertEqual(load_config(path).theme, "system")


if __name__ == "__main__":
    unittest.main()
