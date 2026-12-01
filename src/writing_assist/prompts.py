"""Prompt templates and structured response parsers for all 4 Galaxy AI modes."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any

from writing_assist.config import UserProfile

# Mode identifiers matching Galaxy AI Writing Assist
MODES: tuple[tuple[str, str, str], ...] = (
    ("grammar", "Spelling & Grammar", "Fix typos, grammar, and punctuation"),
    ("style", "Writing Style", "Rewrite in Professional, Casual, Social, Polite, or Emojify"),
    ("summarize", "Summarize", "Condense text into a clear summary or bullet points"),
    ("compose", "Compose", "Generate messages, emails, posts, or comments from a prompt"),
)

WRITING_STYLES: tuple[tuple[str, str, str], ...] = (
    ("professional", "Professional", "Clear, polished, workplace-ready tone"),
    ("casual", "Casual", "Relaxed, friendly, everyday conversational tone"),
    ("social", "Social", "Engaging social media style with relevant hashtags and light emojis"),
    ("polite", "Polite", "Warm, courteous, respectful phrasing"),
    ("emojify", "Emojify", "Keep meaning natural while adding expressive, fitting emojis"),
)

SUMMARIZE_FORMATS: tuple[tuple[str, str, str], ...] = (
    ("standard", "Standard", "Concise 1-3 sentence summary"),
    ("detailed", "Detailed", "Thorough summary preserving key details"),
    ("bullet_points", "Bullet points", "Scannable bulleted key takeaways"),
)

COMPOSE_TONES: tuple[tuple[str, str], ...] = (
    ("standard", "Standard"),
    ("professional", "Professional"),
    ("casual", "Casual"),
    ("polite", "Polite"),
)

COMPOSE_FORMATS: tuple[tuple[str, str], ...] = (
    ("standard", "Standard"),
    ("email", "Email"),
    ("social_post", "Social post"),
    ("comment", "Comment"),
)

COMPOSE_LENGTHS: tuple[tuple[str, str], ...] = (
    ("short", "Short"),
    ("medium", "Medium"),
    ("long", "Long"),
)

RESPONSE_LANGUAGES: tuple[tuple[str, str, str], ...] = (
    ("auto", "Auto", "Match input language"),
    ("en", "EN", "Respond in English"),
    ("fr", "FR", "Respond in French"),
)


def _language_instruction(language: str, *, default_rule: str) -> str:
    """Return an explicit output-language instruction for EN/FR or default auto behavior."""
    lang = (language or "auto").strip().lower()
    if lang == "en":
        return (
            "Output language: English. Write the final response in natural, fluent English "
            "(translate naturally if the input is in another language)."
        )
    if lang == "fr":
        return (
            "Output language: French. Write the final response in natural, fluent French "
            "(translate naturally if the input is in another language)."
        )
    return default_rule


@dataclass(frozen=True)
class GrammarResult:
    """Parsed output of Spelling & Grammar check."""

    corrected: str
    changes: list[str]
    has_changes: bool


@dataclass(frozen=True)
class StyleVariant:
    """A single rewritten writing-style variant."""

    style_id: str
    label: str
    text: str


def _writing_messages(system: str, text: str) -> list[dict[str, str]]:
    punctuation_rule = (
        "Do not use em dashes in any part of your response. "
        "Rephrase or use suitable punctuation, including where the input uses an em dash."
    )
    return [
        {"role": "system", "content": f"{system}\n{punctuation_rule}"},
        {"role": "user", "content": text},
    ]


def build_grammar_messages(text: str, language: str = "auto") -> list[dict[str, str]]:
    """Build chat messages for Spelling & Grammar mode."""
    lang_rule = _language_instruction(
        language,
        default_rule="Preserve the user's original language.",
    )
    system = (
        "You are a precise proofreading assistant identical to Samsung Galaxy AI's "
        "Spelling and Grammar feature. Fix spelling, grammar, punctuation, and obvious "
        "word-choice errors while preserving the user's original meaning, tone, "
        "and formatting as closely as possible. Do not rewrite sentences unnecessarily.\n"
        f"{lang_rule}\n\n"
        "Respond ONLY with a valid JSON object matching this exact schema:\n"
        '{"corrected": "<corrected text>", "changes": ["<brief description of each fix>"]}\n'
        "If the text needs no corrections, em dash replacements, or language changes, return the original text unchanged and an empty changes list."
    )
    return _writing_messages(system, text)


def build_style_messages(
    text: str,
    style_id: str,
    language: str = "auto",
) -> list[dict[str, str]]:
    """Build chat messages for rewriting text in a single writing style."""
    style_map = {sid: (label, desc) for sid, label, desc in WRITING_STYLES}
    label, desc = style_map.get(style_id, ("Professional", "Clear, polished tone"))
    lang_rule = _language_instruction(
        language,
        default_rule="Preserve the language of the original text.",
    )
    system = (
        "You are a writing style assistant identical to Samsung Galaxy AI's Writing Style "
        f"feature. Rewrite the user's text in the '{label}' style ({desc}).\n"
        "Rules:\n"
        "- Preserve the core meaning of the original text.\n"
        f"- {lang_rule}\n"
        "- Output ONLY the rewritten text, with no preamble, quotes, or explanation."
    )
    return _writing_messages(system, text)


def build_all_styles_messages(text: str, language: str = "auto") -> list[dict[str, str]]:
    """Build chat messages to generate all 5 Galaxy AI writing styles at once."""
    style_lines = "\n".join(
        f'- "{sid}": {label} ({desc})' for sid, label, desc in WRITING_STYLES
    )
    lang_rule = _language_instruction(
        language,
        default_rule="Preserve the language of the original text.",
    )
    system = (
        "You are a writing style assistant identical to Samsung Galaxy AI's Writing Style "
        "feature. Rewrite the user's text into ALL 5 styles below while preserving the core "
        "meaning of the original text:\n"
        f"{style_lines}\n"
        f"{lang_rule}\n\n"
        "Respond ONLY with a valid JSON object containing these exact string keys:\n"
        '{"professional": "...", "casual": "...", "social": "...", "polite": "...", "emojify": "..."}'
    )
    return _writing_messages(system, text)


def build_summarize_messages(
    text: str,
    fmt: str = "standard",
    language: str = "auto",
) -> list[dict[str, str]]:
    """Build chat messages for Summarize mode."""
    instructions = {
        "standard": "Provide a clear, concise summary in 1 to 3 sentences.",
        "detailed": (
            "Provide a thorough, well-structured summary that retains all important facts, "
            "decisions, and context without fluff."
        ),
        "bullet_points": (
            "Summarize the key takeaways as crisp bullet points starting with '• '. "
            "Keep each bullet concise and scannable."
        ),
    }
    mode_hint = instructions.get(fmt, instructions["standard"])
    lang_rule = _language_instruction(
        language,
        default_rule="Match the language of the input text.",
    )
    system = (
        "You are a summarization assistant identical to Samsung Galaxy AI's Summarize feature.\n"
        f"{mode_hint}\n"
        f"{lang_rule} Output ONLY the summary with no preamble."
    )
    return _writing_messages(system, text)


def _user_profile_instruction(user_profile: UserProfile | None, *, fmt: str) -> str:
    """Format user profile details as LLM-guided instructions for Compose mode."""
    if user_profile is None or not user_profile.has_details():
        return ""

    details: list[str] = []
    if user_profile.name.strip():
        details.append(f"- Name: {user_profile.name.strip()}")
    if user_profile.role.strip():
        details.append(f"- Role / Title: {user_profile.role.strip()}")
    if user_profile.organization.strip():
        details.append(f"- Organization: {user_profile.organization.strip()}")
    if user_profile.sign_off.strip():
        details.append(f"- Preferred sign-off: {user_profile.sign_off.strip()}")
    if user_profile.context.strip():
        details.append(f"- Additional context: {user_profile.context.strip()}")

    if fmt == "email":
        guidance = (
            "Use these sender details naturally when relevant, especially for the email "
            "sign-off at the bottom (do not leave placeholders like [Your Name] when the "
            "sender's name is provided). Adapt the sign-off to the requested tone and "
            "output language, and include role or organization only when fitting. "
            "If the user's request explicitly writes on behalf of someone else, follow "
            "the request instead."
        )
    else:
        guidance = (
            "Use these author details only when naturally relevant to the draft (do not "
            "force an email signature into casual posts or comments). Adapt to the "
            "requested tone and output language, and if the user's request explicitly "
            "writes on behalf of someone else, follow the request instead."
        )

    lines = "\n".join(details)
    return f"Sender / author profile:\n{lines}\n{guidance}"


def build_compose_messages(
    prompt: str,
    tone: str = "standard",
    fmt: str = "standard",
    length: str = "medium",
    language: str = "auto",
    user_profile: UserProfile | None = None,
) -> list[dict[str, str]]:
    """Build chat messages for Compose mode."""
    length_guide = {
        "short": "Keep it brief and direct (2-4 sentences).",
        "medium": "Use a balanced, natural length (1-2 short paragraphs).",
        "long": "Write a comprehensive, well-developed response (2-4 paragraphs).",
    }
    format_guide = {
        "standard": "Write as a natural standalone message or text.",
        "email": "Format as a ready-to-send email including a Subject line, greeting, body, and sign-off.",
        "social_post": "Format as an engaging social media post with tasteful hashtags if helpful.",
        "comment": "Format as a natural, thoughtful reply or comment.",
    }
    lang_rule = _language_instruction(
        language,
        default_rule="Match the language of the user's request.",
    )
    profile_block = _user_profile_instruction(user_profile, fmt=fmt)
    system = (
        "You are a composition assistant identical to Samsung Galaxy AI's Composer feature.\n"
        f"Tone: {tone}.\n"
        f"Format: {format_guide.get(fmt, format_guide['standard'])}\n"
        f"Length: {length_guide.get(length, length_guide['medium'])}\n"
        f"{lang_rule} Output ONLY the drafted text with no preamble."
    )
    if profile_block:
        system = f"{system}\n\n{profile_block}"
    return _writing_messages(system, prompt)


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    """Extract a JSON object from raw LLM output (handling markdown code fences)."""
    cleaned = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]

    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


def _strip_outer_quotes_or_fences(raw: str) -> str:
    """Clean accidental markdown fences from plain-text LLM output."""
    text = raw.strip()
    fence = re.match(r"^```[a-zA-Z0-9_-]*\n(.*)\n```$", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    return text


def parse_grammar_response(raw: str, original: str) -> GrammarResult:
    """Parse JSON grammar response with resilient fallback for plain-text models."""
    obj = _extract_json_object(raw)
    if obj and isinstance(obj.get("corrected"), str):
        corrected = obj["corrected"].strip()
        raw_changes = obj.get("changes", [])
        changes = (
            [str(item).strip() for item in raw_changes if str(item).strip()]
            if isinstance(raw_changes, list)
            else []
        )
        has_changes = corrected != original.strip()
        return GrammarResult(corrected=corrected, changes=changes, has_changes=has_changes)

    corrected = _strip_outer_quotes_or_fences(raw)
    has_changes = bool(corrected) and corrected != original.strip()
    return GrammarResult(
        corrected=corrected or original,
        changes=["Applied spelling and grammar corrections."] if has_changes else [],
        has_changes=has_changes,
    )


def parse_all_styles_response(raw: str) -> list[StyleVariant]:
    """Parse JSON multi-style response into ordered StyleVariant items."""
    obj = _extract_json_object(raw)
    variants: list[StyleVariant] = []
    if obj:
        for style_id, label, _ in WRITING_STYLES:
            value = obj.get(style_id)
            if isinstance(value, str) and value.strip():
                variants.append(StyleVariant(style_id=style_id, label=label, text=value.strip()))
    if variants:
        return variants

    # Fallback if a model ignores JSON formatting
    cleaned = _strip_outer_quotes_or_fences(raw)
    if cleaned:
        return [StyleVariant(style_id="professional", label="Rewritten", text=cleaned)]
    return []


def parse_plain_response(raw: str) -> str:
    """Clean plain-text response for Single Style, Summarize, and Compose modes."""
    return _strip_outer_quotes_or_fences(raw)
