"""Mask recognizable personal identifiers in telemetry copies."""

import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel

_PATTERNS = (
    (re.compile(r"\b(?:https?://|www\.)[^\s<>\"']+", re.I), "[URL]"),
    (re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", re.I), "[EMAIL]"),
    (re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"), "[ID]"),
    (re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)"), "[CARD]"),
    (
        re.compile(r"(?<![\w\d])(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4}(?!\d)"),
        "[PHONE]",
    ),
    (re.compile(r"(?<!\w)\+[1-9]\d{0,2}(?:[ .-]\d{1,4}){2,5}(?!\d)"), "[PHONE]"),
)


def mask_text(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def mask_value(value: Any) -> Any:
    """Copy structured telemetry while preserving IDs, timestamps and numeric metrics."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, BaseModel):
        return mask_value(value.model_dump(mode="json"))
    if isinstance(value, Mapping):
        return {
            mask_text(key) if isinstance(key, str) else key: mask_value(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [mask_value(item) for item in value]
    return value
