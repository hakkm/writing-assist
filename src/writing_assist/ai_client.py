"""OpenAI-compatible and Ollama HTTP client for Writing Assist."""

from __future__ import annotations

import json
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request

from writing_assist.config import AppConfig
from writing_assist.prompts import (
    GrammarResult,
    StyleVariant,
    build_all_styles_messages,
    build_compose_messages,
    build_grammar_messages,
    build_style_messages,
    build_summarize_messages,
    parse_all_styles_response,
    parse_grammar_response,
    parse_plain_response,
)

try:
    import httpx
except ImportError:  # pragma: no cover - fallback when httpx is not installed
    httpx = None  # type: ignore[assignment]


class AIClientError(RuntimeError):
    """Raised when an AI provider request fails or returns invalid data."""


class AIClient:
    """Thin client speaking the OpenAI Chat Completions API (including Ollama)."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        api_key = self.config.resolve_api_key()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        elif self.config.provider == "ollama":
            headers["Authorization"] = "Bearer ollama"
        return headers

    def _endpoint(self, path: str) -> str:
        base = self.config.base_url.rstrip("/")
        return f"{base}/{path.lstrip('/')}"

    def _post_json(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        timeout = float(self.config.timeout_seconds)
        headers = self._headers()

        if httpx is not None:
            try:
                with httpx.Client(timeout=timeout) as client:
                    response = client.post(url, headers=headers, json=payload)
            except httpx.ConnectError as exc:
                raise AIClientError(
                    f"Could not connect to {url}. "
                    "Check your network connection or make sure Ollama is running."
                ) from exc
            except httpx.TimeoutException as exc:
                raise AIClientError(
                    f"Request timed out after {timeout:.0f}s."
                ) from exc
            except httpx.HTTPError as exc:
                raise AIClientError(f"HTTP error: {exc}") from exc

            if response.status_code >= 400:
                detail = _extract_error_detail(response.text)
                raise AIClientError(f"API error ({response.status_code}): {detail}")

            try:
                data = response.json()
            except ValueError as exc:
                raise AIClientError("Provider returned invalid JSON.") from exc
            if not isinstance(data, dict):
                raise AIClientError("Provider returned an unexpected response format.")
            return data

        # Standard-library fallback when httpx is unavailable
        req = urllib_request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib_error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise AIClientError(
                f"API error ({exc.code}): {_extract_error_detail(body)}"
            ) from exc
        except urllib_error.URLError as exc:
            raise AIClientError(
                f"Could not connect to {url}: {exc.reason}"
            ) from exc

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AIClientError("Provider returned invalid JSON.") from exc
        if not isinstance(data, dict):
            raise AIClientError("Provider returned an unexpected response format.")
        return data

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        json_mode: bool = False,
    ) -> str:
        """Send a chat completion request and return assistant text."""
        validation_error = self.config.validate_ready()
        if validation_error:
            raise AIClientError(validation_error)

        payload: dict[str, Any] = {
            "model": self.config.model.strip(),
            "messages": messages,
            "temperature": (
                self.config.temperature if temperature is None else temperature
            ),
        }
        if json_mode and self.config.provider in {"openai", "groq", "ollama"}:
            payload["response_format"] = {"type": "json_object"}

        url = self._endpoint("chat/completions")
        data = self._post_json(url, payload)

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AIClientError("Provider returned no completion choices.")

        message = choices[0].get("message", {})
        content = message.get("content")
        if isinstance(content, list):
            # Some OpenAI-compatible gateways return structured content parts
            text_parts = [
                part.get("text", "")
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            ]
            content = "".join(text_parts)

        if not isinstance(content, str) or not content.strip():
            raise AIClientError("Provider returned an empty response.")
        return content.strip()

    def _resolve_language(self, language: str | None) -> str:
        if language is not None:
            return language
        return getattr(self.config, "response_language", "auto") or "auto"

    def check_grammar(self, text: str, *, language: str | None = None) -> GrammarResult:
        """Run Mode 1: Spelling & Grammar."""
        raw = self.chat(
            build_grammar_messages(text, language=self._resolve_language(language)),
            temperature=min(self.config.temperature, 0.2),
            json_mode=True,
        )
        return parse_grammar_response(raw, text)

    def rewrite_style(
        self,
        text: str,
        style_id: str,
        *,
        language: str | None = None,
    ) -> StyleVariant:
        """Run Mode 2: Writing Style for a single chosen style."""
        from writing_assist.prompts import WRITING_STYLES

        label = next((lbl for sid, lbl, _ in WRITING_STYLES if sid == style_id), style_id.title())
        raw = self.chat(
            build_style_messages(text, style_id, language=self._resolve_language(language))
        )
        return StyleVariant(style_id=style_id, label=label, text=parse_plain_response(raw))

    def rewrite_all_styles(
        self,
        text: str,
        *,
        language: str | None = None,
    ) -> list[StyleVariant]:
        """Run Mode 2: Writing Style for all 5 Galaxy AI tones at once."""
        raw = self.chat(
            build_all_styles_messages(text, language=self._resolve_language(language)),
            json_mode=True,
        )
        return parse_all_styles_response(raw)

    def summarize(
        self,
        text: str,
        fmt: str = "standard",
        *,
        language: str | None = None,
    ) -> str:
        """Run Mode 3: Summarize."""
        raw = self.chat(
            build_summarize_messages(text, fmt=fmt, language=self._resolve_language(language))
        )
        return parse_plain_response(raw)

    def compose(
        self,
        prompt: str,
        *,
        tone: str = "standard",
        fmt: str = "standard",
        length: str = "medium",
        language: str | None = None,
        include_profile: bool | None = None,
    ) -> str:
        """Run Mode 4: Compose."""
        use_profile = (
            bool(getattr(self.config, "use_profile_in_compose", True))
            if include_profile is None
            else bool(include_profile)
        )
        profile = self.config.get_user_profile() if use_profile else None
        raw = self.chat(
            build_compose_messages(
                prompt,
                tone=tone,
                fmt=fmt,
                length=length,
                language=self._resolve_language(language),
                user_profile=profile,
            )
        )
        return parse_plain_response(raw)

    def test_connection(self) -> str:
        """Verify provider connectivity with a minimal chat request."""
        reply = self.chat(
            [
                {"role": "system", "content": "Reply with exactly: OK"},
                {"role": "user", "content": "ping"},
            ],
            temperature=0.0,
        )
        return reply


def _extract_error_detail(body: str) -> str:
    """Pull a readable error message from an OpenAI-compatible error JSON body."""
    try:
        parsed = json.loads(body)
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])
            if isinstance(err, str) and err:
                return err
            if parsed.get("message"):
                return str(parsed["message"])
    except json.JSONDecodeError:
        pass
    snippet = body.strip().replace("\n", " ")
    return snippet[:240] if snippet else "Unknown error"
