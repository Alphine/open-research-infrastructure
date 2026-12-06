"""Leaderboard rank estimate and submission quota (Kaggle spec sections 2 and 4).

Pure rules only. Nothing here reads a file or the clock; callers pass what they have.
"""

import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import GenerateJsonSchema

from ori.domain.errors import InputError
from ori.domain.runs import Note, Timestamp, format_timestamp, parse_observed_at

Direction = Literal["higher", "lower"]

CAVEAT = (
    "Estimate against a public snapshot. Not the private score. "
    "ORI does not check that the score was computed with the competition metric."
)

_SLUG = r"[a-z0-9][a-z0-9-]{0,99}"
_RECORD_ID = r"[0-9a-f]{8}"
_SHA256 = r"[0-9a-f]{64}"
MAX_FILE_NAME = 255


class KaggleCode(StrEnum):
    """Codes of the Kaggle commands that are not 0.1 validation codes."""

    DUPLICATE_SUBMISSION = "DUPLICATE_SUBMISSION"
    QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"


def check_slug(text: str) -> str:
    """Return ``text`` if it may name a competition directory. Check before building a path."""
    if re.fullmatch(_SLUG, text) is None:
        raise InputError(f"--competition needs lowercase letters, digits and '-': {text[:80]!r}")
    return text


def parse_moment(text: str, option: str) -> datetime:
    """Read an ISO 8601 date and time with a UTC offset and convert it to UTC."""
    # Same rules as --observed-at, so that one form is taught.
    try:
        return parse_observed_at(text)
    except InputError as error:
        raise InputError(
            f"{option} needs a date and time with a UTC offset, such as "
            f"2026-01-31T12:00:00+07:00: {text[:80]!r}"
        ) from error


# ---------------------------------------------------------------------------------- rank


@dataclass(frozen=True)
class RankEstimate:
    """Where a score would stand among the scores of a snapshot."""

    direction: Direction
    score: float
    rank: int
    of: int
    percentile: float
    above: float | None
    below: float | None
    beats_best: bool


def estimate_rank(board: Sequence[float], score: float, direction: Direction) -> RankEstimate:
    """Estimate the rank of ``score``: 1 plus the rows strictly better. Ties share a rank.

    ``board`` must be non-empty and finite, and ``score`` finite.
    """
    if not board:
        raise ValueError("the snapshot has no rows")
    sign = 1.0 if direction == "higher" else -1.0
    better = [value for value in board if sign * value > sign * score]
    worse = [value for value in board if sign * value < sign * score]
    # Nearest in the board: the weakest of those that beat the score, the best of those it beats.
    above = min(better, key=lambda value: sign * value) if better else None
    below = max(worse, key=lambda value: sign * value) if worse else None
    rank = 1 + len(better)
    equal = len(board) - len(better) - len(worse)
    return RankEstimate(
        direction=direction,
        score=score,
        rank=rank,
        of=len(board),
        percentile=round(100 * (rank - 1) / len(board), 2),
        above=above,
        below=below,
        beats_best=not better and equal == 0,
    )


# ---------------------------------------------------------------------------------- quota


class _Stored(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)


class Quota(_Stored):
    """``quota.json``: the limits the user states for one competition."""

    schema_version: Literal["1.0"]
    daily: Annotated[int, Field(ge=1, le=1_000_000)]
    total: Annotated[int, Field(ge=1, le=1_000_000)] | None
    ends_at: Timestamp | None


class SubmissionRecord(_Stored):
    """One line of ``submissions.jsonl``: a submission the user says they made."""

    schema_version: Literal["1.0"]
    record_id: Annotated[str, Field(pattern=f"^{_RECORD_ID}$")]
    submitted_at: Timestamp
    file_name: Annotated[str, Field(min_length=1, max_length=MAX_FILE_NAME)]
    size: Annotated[int, Field(ge=0)]
    sha256: Annotated[str, Field(pattern=f"^{_SHA256}$")]
    score: Annotated[float, Field(allow_inf_nan=False)] | None
    counted: bool
    note: Note | None

    @model_validator(mode="after")
    def _name_is_plain(self) -> "SubmissionRecord":
        if any(ord(char) < 32 or ord(char) == 127 for char in self.file_name):
            raise ValueError("file name holds control characters")
        return self


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text.removesuffix("Z") + "+00:00")


@dataclass(frozen=True)
class QuotaStatus:
    """What is left, and what to do about it. ``suggested_today`` is advice, not a limit."""

    used_today: int
    daily: int
    remaining_today: int
    used_total: int
    total: int | None
    remaining_total: int | None
    resets_at: datetime
    seconds_to_reset: int
    days_left: int | None
    suggested_today: int


def quota_status(quota: Quota, records: Sequence[SubmissionRecord], now: datetime) -> QuotaStatus:
    """Count the submissions that used quota, per UTC day and overall, as of ``now`` (UTC)."""
    now = now.astimezone(UTC)
    today = now.date()
    counted = [_moment(record.submitted_at) for record in records if record.counted]
    used_today = sum(1 for moment in counted if moment.date() == today)
    remaining_today = max(quota.daily - used_today, 0)
    remaining_total = None if quota.total is None else max(quota.total - len(counted), 0)
    resets_at = datetime.combine(today + timedelta(days=1), datetime.min.time(), tzinfo=UTC)

    days_left: int | None = None
    if quota.ends_at is not None:
        ends = _moment(quota.ends_at)
        days_left = 0 if now >= ends else (ends.date() - today).days + 1

    suggested = remaining_today
    if remaining_total is not None:
        suggested = min(suggested, remaining_total)
        if days_left is not None:
            suggested = (
                0 if days_left == 0 else min(suggested, math.ceil(remaining_total / days_left))
            )
    elif days_left == 0:
        suggested = 0
    return QuotaStatus(
        used_today=used_today,
        daily=quota.daily,
        remaining_today=remaining_today,
        used_total=len(counted),
        total=quota.total,
        remaining_total=remaining_total,
        resets_at=resets_at,
        seconds_to_reset=int((resets_at - now).total_seconds()),
        days_left=days_left,
        suggested_today=suggested,
    )


def find_duplicate(records: Sequence[SubmissionRecord], sha256: str) -> SubmissionRecord | None:
    """Return the first counted record with this hash. A failed submission may be sent again."""
    return next((r for r in records if r.counted and r.sha256 == sha256), None)


def check_submission(
    status: QuotaStatus, duplicate: SubmissionRecord | None
) -> tuple[KaggleCode, ...]:
    """Return the reasons not to submit now, in a fixed order. Empty means clear to go."""
    reasons: list[KaggleCode] = []
    if duplicate is not None:
        reasons.append(KaggleCode.DUPLICATE_SUBMISSION)
    if status.remaining_today == 0 or status.remaining_total == 0:
        reasons.append(KaggleCode.QUOTA_EXHAUSTED)
    return tuple(reasons)


def stamp(moment: datetime) -> str:
    """Return the stored form of a moment."""
    return format_timestamp(moment)


def _schema_text(schema: dict[str, Any]) -> str:  # Any: a JSON Schema document
    document = {"$schema": GenerateJsonSchema.schema_dialect, **schema}
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def quota_json_schema() -> str:
    """Return the text of ``schemas/kaggle-quota-v1.schema.json``."""
    return _schema_text(Quota.model_json_schema())


def submission_record_json_schema() -> str:
    """Return the text of ``schemas/kaggle-submission-record-v1.schema.json``."""
    return _schema_text(SubmissionRecord.model_json_schema())
