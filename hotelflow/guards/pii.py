"""Mask phone numbers before anything is logged or traced (SEC-08, CLAUDE.md §5.6).

Guests type phone numbers into chat messages and the model copies them into tool arguments, so
every Langfuse observation (input, output, metadata) and every ``tool_calls`` row goes through
:func:`mask_phone_numbers`. A run of at least 10 digits (spaces, dashes, dots, parentheses and a
leading ``+`` allowed) keeps only its last 4 digits. ISO dates and times are left alone.
"""

from __future__ import annotations

import re
from typing import Any

# Not inside a longer token (UUIDs, references): no word char or dash on either side.
# Separators: up to two of space, dash, dot or parentheses between digits ("(98765) 43210",
# "98765.43210", "+91 (987) 654-3210"), the formats normalize_phone accepts.
_CANDIDATE = re.compile(r"(?<![\w-])\+?\(?\d(?:[ .\-()]{0,2}\d){9,}\)?(?![\w-])")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
MIN_DIGITS = 10


def _mask(match: re.Match[str]) -> str:
    text = match.group()
    if _ISO_DATE.search(text):
        return text
    digits = re.sub(r"\D", "", text)
    return "***" + digits[-4:] if len(digits) >= MIN_DIGITS else text


def mask_phone_numbers(value: Any) -> Any:
    """Mask phone numbers in a string or anywhere inside dicts/lists/tuples."""
    if isinstance(value, str):
        return _CANDIDATE.sub(_mask, value)
    if isinstance(value, dict):
        return {k: mask_phone_numbers(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [mask_phone_numbers(v) for v in value]
    return value


def langfuse_mask(*, data: Any, **_: Any) -> Any:
    """``Langfuse(mask=...)`` hook: applied to every observation's input, output and metadata."""
    return mask_phone_numbers(data)
