"""Derive a short display title from a draft (Phase 6.5, ADR 0035). No model is involved."""

import re

MAX_TITLE = 80
_SENTENCE_END = re.compile(r"(?<=[.!?])\s")


def derive_title(text: str) -> str:
    """The first line when it reads as a headline, otherwise the first sentence.

    A headline is a short first line (at most MAX_TITLE characters) that does not end with
    a full stop and is followed by more text. Either way the result is cut to MAX_TITLE
    characters at a word boundary, with an ellipsis when cut.
    """
    stripped = text.strip()
    if not stripped:
        return "Untitled draft"
    first_line, _, rest = stripped.partition("\n")
    first_line = first_line.strip().lstrip("#").strip()
    if (
        first_line
        and rest.strip()
        and len(first_line) <= MAX_TITLE
        and not first_line.endswith(".")
    ):
        return first_line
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
