"""Strict parsers for CSV and metric values (spec section 3)."""

import re
import sys
from collections.abc import Collection
from typing import Literal

ColumnType = Literal["int", "float", "bool", "string"]

MAX_INT_DIGITS = 4300

# Explicit [0-9] rather than \d, and re.ASCII so that ignoring case never folds non-ASCII
# letters (dotless i, long s) onto ASCII ones.
_INT = re.compile(r"[+-]?([0-9]+)")
_FLOAT = re.compile(
    r"[+-]?(?:(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:e[+-]?[0-9]+)?|nan|inf|infinity)",
    re.ASCII | re.IGNORECASE,
)
_BOOL = re.compile(r"(true|1)|false|0", re.ASCII | re.IGNORECASE)


def parse_int(text: str) -> int | None:
    """Return the integer written in ``text``, or None if it is not a strict ``int``."""
    match = _INT.fullmatch(text)
    if match is None or len(match[1]) > MAX_INT_DIGITS:
        return None
    # PYTHONINTMAXSTRDIGITS can make int() refuse long text that the spec accepts. It cannot be
    # set below this threshold, so blocks of that size always convert. Decimal is no way around
    # it: builds without the C module convert through int() and hit the same limit.
    size = sys.int_info.str_digits_check_threshold
    digits = match[1]
    if len(digits) <= size:
        return int(text)
    value = 0
    for start in range(0, len(digits), size):
        block = digits[start : start + size]
        value = value * 10 ** len(block) + int(block)
    return -value if text.startswith("-") else value


def parse_float(text: str) -> float | None:
    """Return the number written in ``text``, or None if it is not a strict ``float``.

    The result may be NaN or infinite, including for a decimal that overflows; callers that
    require a finite value must check it.
    """
    if _FLOAT.fullmatch(text) is None:
        return None
    return float(text)


def parse_bool(text: str) -> bool | None:
    """Return the boolean written in ``text``, or None if it is not a strict ``bool``."""
    match = _BOOL.fullmatch(text)
    if match is None:
        return None
    return match[1] is not None


def parse_value(text: str, column_type: ColumnType) -> int | float | bool | str | None:
    """Parse a non-null field as ``column_type``; None means the text has the wrong type."""
    match column_type:
        case "int":
            return parse_int(text)
        case "float":
            return parse_float(text)
        case "bool":
            return parse_bool(text)
        case "string":
            return text


def is_null(text: str, null_tokens: Collection[str]) -> bool:
    """Tell whether a field equals a null token. Check this before parsing the type."""
    return text in null_tokens
