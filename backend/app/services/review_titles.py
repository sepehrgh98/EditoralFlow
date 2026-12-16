"""Derive a short display title from a draft (Phase 6.5, ADR 0035). No model is involved."""

import re

MAX_TITLE = 80
_SENTENCE_END = re.compile(r"(?<=[.!?])\s")


def headline(text: str) -> str | None:
    """A short first line (at most MAX_TITLE characters) without a full stop, if text follows."""
    first_line, _, rest = text.strip().partition("\n")
    first_line = first_line.strip().lstrip("#").strip()
    if (
        first_line
        and rest.strip()
        and len(first_line) <= MAX_TITLE
        and not first_line.endswith(".")
    ):
        return first_line
    return None


def derive_title(text: str) -> str:
    """The first line when it reads as a headline, otherwise the first sentence.

    The result is cut to MAX_TITLE characters at a word boundary, with an ellipsis when cut.
    """
    stripped = text.strip()
    if not stripped:
        return "Untitled draft"
    if (title := headline(stripped)) is not None:
        return title
    flat = " ".join(stripped.split())
    sentence = _SENTENCE_END.split(flat, maxsplit=1)[0]
    return _shorten(sentence)


def _shorten(text: str) -> str:
    if len(text) <= MAX_TITLE:
        return text
    cut = text[: MAX_TITLE - 1]
    if " " in cut:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:") + "…"
