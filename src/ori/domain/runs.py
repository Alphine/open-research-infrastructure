"""Run records, annotations, and the rules for their values (spec section 6).

The same rules apply to arguments given now and to records read back later.
"""

import json
import math
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import GenerateJsonSchema

from ori.domain.errors import InputError
from ori.domain.values import parse_float

LATEST = "latest"
MAX_LABEL = 200
MAX_NOTE = 2000

NotCaptured = tuple[
    Literal["parameters"],
    Literal["seed"],
    Literal["code"],
    Literal["datasets"],
    Literal["environment"],
    Literal["artifacts"],
]
# What ORI cannot know about a run it did not execute.
NOT_CAPTURED: NotCaptured = ("parameters", "seed", "code", "datasets", "environment", "artifacts")

_RUN_ID = r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}"
_ANNOTATION_ID = r"[0-9a-f]{8}"
_METRIC_NAME = r"[A-Za-z][A-Za-z0-9_.-]{0,63}"
# The one form ORI writes: UTC with microseconds.
_TIMESTAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z"
_OBSERVED_AT = re.compile(
    # The hour is bounded here because newer Pythons read 24:00 as the next day.
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
# A prefix counts only at the start of a word, or "task-2" would match "sk-".
_CREDENTIAL = re.compile(r"(?<![A-Za-z0-9])(?:sk-|ghp_|AKIA)|-----BEGIN")
# Controls, surrogates, line and paragraph separators.
_CONTROL = frozenset({"Cc", "Cs", "Zl", "Zp"})


def is_run_id(text: str) -> bool:
    """Tell whether ``text`` has the form of a run ID, the only form used to build a path."""
    return re.fullmatch(_RUN_ID, text) is not None


def is_metric_name(text: str) -> bool:
    """Tell whether ``text`` may name a metric."""
    return re.fullmatch(_METRIC_NAME, text) is not None


def check_run_reference(text: str) -> str:
    """Return ``text`` if it is a run ID or ``latest``."""
    if text != LATEST and not is_run_id(text):
        raise InputError(f"not a run ID or 'latest': {text[:80]!r}")
    return text


def _has_controls(text: str) -> bool:
    return any(unicodedata.category(char) in _CONTROL for char in text)


def _label_problem(text: str) -> str | None:
    if _has_controls(text):
        return "must not contain control characters"
    if not 1 <= len(text.strip()) <= MAX_LABEL:
        return f"must have 1 to {MAX_LABEL} characters"
    return None


def _note_problem(text: str) -> str | None:
    # A carriage return is allowed only as part of a line break; alone it overwrites a line.
    rest = text.replace("\r\n", "\n").replace("\n", "").replace("\t", "")
    if _has_controls(rest):
        return "must not contain control characters other than newlines and tabs"
    if not text.strip():
        return "must not be blank"
    if len(text) > MAX_NOTE:
        return f"must have at most {MAX_NOTE} characters"
    return None


def check_label(text: str, option: str) -> str:
    """Return a ``name`` or ``source`` trimmed, or raise ``InputError``."""
    problem = _label_problem(text)
    if problem is not None:
        raise InputError(f"{option} {problem}")
    return text.strip()


def check_note(text: str) -> str:
    """Return a note unchanged, or raise ``InputError``."""
    problem = _note_problem(text)
    if problem is not None:
        raise InputError(f"--note {problem}")
    return text


def parse_metrics(items: Sequence[str]) -> dict[str, float]:
    """Read ``NAME=VALUE`` arguments, keeping their order."""
    metrics: dict[str, float] = {}
    for item in items:
        name, separator, text = item.partition("=")
        if not separator or re.fullmatch(_METRIC_NAME, name) is None:
            raise InputError(f"--metric needs NAME=VALUE with a valid name: {item[:80]!r}")
        value = parse_float(text)
        if value is None or not math.isfinite(value):
            raise InputError(f"--metric value must be a finite number: {item[:80]!r}")
        if name in metrics:
            raise InputError(f"--metric name is given twice: {name!r}")
        metrics[name] = value
    return metrics


def parse_observed_at(text: str) -> datetime:
    """Read an ISO 8601 date and time with a UTC offset and convert it to UTC."""
    if _OBSERVED_AT.fullmatch(text) is not None:
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)
        except (ValueError, OverflowError):
            pass  # a date that does not exist, or that UTC cannot express
    raise InputError(
        f"--observed-at needs a date and time with a UTC offset, such as "
        f"2026-01-31T12:00:00+07:00: {text[:80]!r}"
    )


def format_timestamp(moment: datetime) -> str:
    """Return the stored form of a timezone-aware moment."""
    if moment.utcoffset() is None:
        raise ValueError("the moment must be timezone-aware")
    return moment.astimezone(UTC).replace(tzinfo=None).isoformat(timespec="microseconds") + "Z"


def looks_like_credential(text: str) -> bool:
    """Tell whether ``text`` seems to hold a secret."""
    return _CREDENTIAL.search(text) is not None


def _stored_label(value: str) -> str:
    problem = _label_problem(value)
    if problem is None and value != value.strip():
        problem = "must be trimmed"
    if problem is not None:
        raise ValueError(problem)
    return value


def _stored_note(value: str) -> str:
    problem = _note_problem(value)
    if problem is not None:
        raise ValueError(problem)
    return value


def _real_moment(value: str) -> str:
    datetime.fromisoformat(value.removesuffix("Z"))  # refuses month 13 and the like
    return value


RunId = Annotated[str, Field(pattern=f"^{_RUN_ID}$")]
Label = Annotated[str, Field(min_length=1, max_length=MAX_LABEL), AfterValidator(_stored_label)]
Note = Annotated[str, Field(min_length=1, max_length=MAX_NOTE), AfterValidator(_stored_note)]
Timestamp = Annotated[str, Field(pattern=f"^{_TIMESTAMP}$"), AfterValidator(_real_moment)]
MetricKey = Annotated[str, Field(pattern=f"^{_METRIC_NAME}$")]
MetricValue = Annotated[float, Field(allow_inf_nan=False)]


class _Stored(BaseModel):
    """Base of every persisted document: all fields present, nothing unknown, no coercion."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)


class RunRecord(_Stored):
    """``run.json`` of a registered run."""

    schema_version: Literal["1.0"]
    run_id: RunId
    origin: Literal["registered"]
    status: Literal["unknown"]
    name: Label
    note: Note | None
    registered_at: Timestamp
    # A JSON array arrives as a list, which strict mode would refuse for a tuple.
    not_captured: Annotated[NotCaptured, Field(strict=False)]


class Annotation(_Stored):
    """One line of ``external.jsonl``: values observed outside ORI, reported by the user."""

    schema_version: Literal["1.0"]
    annotation_id: Annotated[str, Field(pattern=f"^{_ANNOTATION_ID}$")]
    recorded_at: Timestamp
    source: Label
    metrics: dict[MetricKey, MetricValue]
    observed_at: Timestamp | None
    note: Note | None

    @model_validator(mode="after")
    def _says_something(self) -> Self:
        if not self.metrics and self.note is None:
            raise ValueError("an annotation needs a metric or a note")
        return self


@dataclass(frozen=True)
class CurrentValue:
    """The value of one (source, name) that is in force."""

    name: str
    value: float
    annotation: Annotation


def current_values(annotations: Iterable[Annotation]) -> tuple[CurrentValue, ...]:
    """Return the last value in file order of each (source, name), sorted by that pair."""
    latest: dict[tuple[str, str], CurrentValue] = {}
    for annotation in annotations:
        for name, value in annotation.metrics.items():
            latest[(annotation.source, name)] = CurrentValue(name, value, annotation)
    return tuple(latest[key] for key in sorted(latest))


def _schema_text(schema: dict[str, Any]) -> str:  # Any: a JSON Schema document
    document = {"$schema": GenerateJsonSchema.schema_dialect, **schema}
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def run_record_json_schema() -> str:
    """Return the text of ``schemas/run-record-v1.schema.json``."""
    return _schema_text(RunRecord.model_json_schema())


def annotation_json_schema() -> str:
    """Return the text of ``schemas/annotation-v1.schema.json``."""
    return _schema_text(Annotation.model_json_schema())
