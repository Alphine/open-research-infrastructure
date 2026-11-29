"""The table of external values across runs (spec 0.2 section 2)."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ori.domain.errors import InputError, UnknownColumnError
from ori.domain.runs import RunRecord, check_label, is_metric_name


@dataclass(frozen=True, order=True)
class Column:
    """The values of one metric from one source."""

    source: str
    name: str


@dataclass(frozen=True)
class ColumnRef:
    """A column as the user names it. ``source`` is None when only the name was given."""

    source: str | None
    name: str


@dataclass(frozen=True)
class Row:
    """One run. ``values`` follows the columns of the comparison."""

    record: RunRecord
    values: tuple[float | None, ...]
    gap: float | None


@dataclass(frozen=True)
class Comparison:
    """The columns, the pair whose difference is shown, and the runs in their order."""

    columns: tuple[Column, ...]
    gap: tuple[Column, Column] | None
    rows: tuple[Row, ...]


def parse_column(text: str, option: str) -> ColumnRef:
    """Read ``[SOURCE:]NAME``, splitting at the last colon."""
    source, separator, name = text.rpartition(":")
    if not is_metric_name(name):
        raise InputError(f"{option} needs [SOURCE:]NAME with a valid metric name: {text[:80]!r}")
    return ColumnRef(check_label(source, f"{option} source") if separator else None, name)


def _resolve(reference: ColumnRef, known: Sequence[Column]) -> Column:
    found = [
        column
        for column in known
        if column.name == reference.name and reference.source in (None, column.source)
    ]
    if not found:
        parts = [part for part in (reference.source, reference.name) if part is not None]
        raise UnknownColumnError(f"no run has the column {':'.join(parts)[:80]!r}")
    if len(found) > 1:
        raise InputError(f"{reference.name!r} has more than one source; give SOURCE:NAME")
    return found[0]


def _difference(minuend: float | None, subtrahend: float | None) -> float | None:
    if minuend is None or subtrahend is None:
        return None
    result = minuend - subtrahend
    return result if math.isfinite(result) else None


def compare(
    runs: Sequence[tuple[RunRecord, Mapping[Column, float]]],
    *,
    metrics: Sequence[ColumnRef],
    sort: ColumnRef | None,
    ascending: bool,
    gap: tuple[ColumnRef, ColumnRef] | None,
) -> Comparison:
    """Build the table from ``runs``, given newest first.

    With no runs there is no column to resolve, and the result is empty.
    """
    if not runs:
        return Comparison((), None, ())
    known = sorted({column for _, values in runs for column in values})
    columns = [_resolve(reference, known) for reference in metrics] if metrics else known
    if len(set(columns)) != len(columns):
        raise InputError("--metric names one column twice")
    pair = None if gap is None else (_resolve(gap[0], known), _resolve(gap[1], known))
    ordered = list(runs)
    if sort is not None:
        by = _resolve(sort, known)
        # Both sorts are stable, so equal and missing values stay newest first.
        present = [item for item in ordered if by in item[1]]
        present.sort(key=lambda item: item[1][by], reverse=not ascending)
        ordered = present + [item for item in ordered if by not in item[1]]
    rows = tuple(
        Row(
            record,
            tuple(values.get(column) for column in columns),
            None if pair is None else _difference(values.get(pair[0]), values.get(pair[1])),
        )
        for record, values in ordered
    )
    return Comparison(tuple(columns), pair, rows)
