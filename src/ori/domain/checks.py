"""Rules for one CSV value and the identity of a key (spec section 5)."""

import hashlib
import math
from collections.abc import Collection, Sequence

from ori.domain.contracts import ColumnSpec
from ori.domain.issues import IssueCode
from ori.domain.values import is_null, parse_value

Value = int | float | bool | str


def check_value(
    text: str, column: ColumnSpec, null_tokens: Collection[str]
) -> tuple[Value | None, IssueCode | None]:
    """Return the parsed value and the issue it raises, if any.

    The value is None for a null and for a rejected value, which key, set, and order checks
    leave out. A value that is only out of range is returned.
    """
    if is_null(text, null_tokens):
        return None, None if column.nullable else IssueCode.NULL_NOT_ALLOWED
    value = parse_value(text, column.type)
    if value is None:
        return None, IssueCode.TYPE_INVALID
    if isinstance(value, float) and not column.allow_non_finite and not math.isfinite(value):
        return None, IssueCode.NOT_FINITE
    if not isinstance(value, str):
        # Written as "not within" so that NaN is outside any bound. Bounds are never converted:
        # Python compares huge ints with floats exactly, and float() would overflow.
        below = column.min is not None and not value >= column.min
        above = column.max is not None and not value <= column.max
        if below or above:
            return value, IssueCode.OUT_OF_RANGE
    return value, None


def _canonical(value: Value) -> str:
    """Return one text per distinct value of a column type."""
    if isinstance(value, str):
        return value
    if isinstance(value, float):
        # Adding zero turns -0.0 into 0.0; every NaN prints as "nan".
        return (value + 0.0).hex()
    # Hexadecimal has no digit limit, unlike str() of an int. Also covers bool.
    return hex(value)


def key_digest(values: Sequence[Value]) -> bytes:
    """Return a fixed-size identity for a key, so that key memory does not depend on its text."""
    digest = hashlib.blake2b(digest_size=16)
    for value in values:
        part = _canonical(value).encode("utf-8")
        # The length keeps ("ab", "c") apart from ("a", "bc").
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    return digest.digest()
