"""Word-level diff and Pango markup rendering for Spelling & Grammar highlights."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import re
from xml.sax.saxutils import escape

_TOKEN_RE = re.compile(r"\s+|[^\s\w]+|\w+", re.UNICODE)


@dataclass(frozen=True)
class DiffSegment:
    """A single contiguous diff span."""

    kind: str  # "equal" | "delete" | "insert"
    text: str


def tokenize(text: str) -> list[str]:
    """Split text into words, punctuation runs, and whitespace tokens."""
    return _TOKEN_RE.findall(text)


def compute_word_diff(original: str, corrected: str) -> list[DiffSegment]:
    """Compute a word-level diff between original and corrected strings."""
    old_tokens = tokenize(original)
    new_tokens = tokenize(corrected)
    matcher = SequenceMatcher(None, old_tokens, new_tokens, autojunk=False)
    segments: list[DiffSegment] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            segments.append(DiffSegment("equal", "".join(old_tokens[i1:i2])))
        elif tag == "delete":
            segments.append(DiffSegment("delete", "".join(old_tokens[i1:i2])))
        elif tag == "insert":
            segments.append(DiffSegment("insert", "".join(new_tokens[j1:j2])))
        elif tag == "replace":
            segments.append(DiffSegment("delete", "".join(old_tokens[i1:i2])))
            segments.append(DiffSegment("insert", "".join(new_tokens[j1:j2])))

    return [seg for seg in segments if seg.text]


def render_pango_diff(original: str, corrected: str) -> str:
    """Render a word-level diff as safe Pango markup for GTK labels."""
    segments = compute_word_diff(original, corrected)
    parts: list[str] = []

    for seg in segments:
        safe = escape(seg.text)
        if seg.kind == "equal":
            parts.append(safe)
        elif seg.kind == "delete":
            parts.append(
                f'<span strikethrough="true" foreground="#e01b24" alpha="75%">{safe}</span>'
            )
        elif seg.kind == "insert":
            parts.append(
                f'<span foreground="#26a269" weight="semibold" underline="single">{safe}</span>'
            )

    return "".join(parts)


def has_meaningful_diff(original: str, corrected: str) -> bool:
    """Return True if corrected text differs from original after outer trimming."""
    return original.strip() != corrected.strip()
