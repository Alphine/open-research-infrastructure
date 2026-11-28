"""Validate one CSV file against a dataset or submission contract (spec section 5)."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ori.application.reference import ReferenceCheck, read_reference
from ori.domain.checks import check_value, key_digest
from ori.domain.contracts import ColumnSpec, DatasetSpec, RowsSpec, SubmissionSpec
from ori.domain.errors import InputError
from ori.domain.issues import IssueCode, IssueCollector, ReportKind, Severity, ValidationReport
from ori.infrastructure.csv_reader import CsvLimits, CsvStop, open_csv

# A header is untrusted and may hold millions of names; these bound what reaches the report.
MAX_COLUMN_ISSUES = 100
MAX_NAME_CHARS = 200


@dataclass(frozen=True)
class _Table:
    """What both kinds of contract require of a file."""

    columns: Mapping[str, ColumnSpec]
    rows: RowsSpec | None
    null_tokens: tuple[str, ...]
    delimiter: str
    # Columns compared for duplicates; empty for none.
    key: tuple[str, ...]
    # None: duplicates are allowed.
    duplicate_severity: Severity | None
    extra_severity: Severity


def _add_names(
    collector: IssueCollector,
    code: IssueCode,
    names: Sequence[str],
    *,
    severity: Severity,
    rest: str,
) -> None:
    """Report header names one by one up to the cap, and the others as one count."""
    ordered = sorted(names)  # column order is irrelevant
    for name in ordered[:MAX_COLUMN_ISSUES]:
        short = name if len(name) <= MAX_NAME_CHARS else name[:MAX_NAME_CHARS] + "..."
        collector.add(code, column=short, severity=severity)
    hidden = len(ordered) - MAX_COLUMN_ISSUES
    if hidden > 0:
        message = f"{hidden} more {rest}"
        collector.add(code, severity=severity, count=hidden, message=message)


def _row_count_ok(rows: RowsSpec, count: int) -> bool:
    if rows.exact is not None:
        return count == rows.exact
    below = rows.min is not None and count < rows.min
    above = rows.max is not None and count > rows.max
    return not (below or above)


def _validate(
    path: Path,
    table: _Table,
    *,
    kind: ReportKind,
    limits: CsvLimits,
    reference: ReferenceCheck | None = None,
) -> ValidationReport:
    collector = IssueCollector()
    name = str(path)
    header: list[str] | None = None
    number = 0
    try:
        with open_csv(path, delimiter=table.delimiter, limits=limits) as records:
            header = next(records, None)
            if not header:
                raise CsvStop(IssueCode.HEADER_MISSING)
            repeated = [column for column, times in Counter(header).items() if times > 1]
            if repeated:
                _add_names(
                    collector,
                    IssueCode.HEADER_DUPLICATE,
                    repeated,
                    severity="error",
                    rest="column names are repeated",
                )
                return collector.report(kind=kind, file=name, rows_checked=0)

            position = {column: index for index, column in enumerate(header)}
            _add_names(
                collector,
                IssueCode.COLUMN_UNEXPECTED,
                [column for column in header if column not in table.columns],
                severity=table.extra_severity,
                rest="columns are not declared",
            )
            for column in table.columns:
                if column not in position:
                    collector.add(IssueCode.COLUMN_MISSING, column=column)
            checked = [
                (column, position[column], spec)
                for column, spec in table.columns.items()
                if column in position
            ]
            key = table.key if all(column in position for column in table.key) else ()
            key_name = ",".join(key)
            severity = table.duplicate_severity
            track = bool(key) and (severity is not None or reference is not None)
            duplicates = False
            null_tokens = frozenset(table.null_tokens)
            width = len(header)
            seen: set[bytes] = set()  # grows with rows; fixed 16 bytes per distinct key

            for record in records:
                number += 1
                if len(record) != width:
                    collector.add(IssueCode.ROW_FIELD_COUNT, row=number)
                    continue
                values = {}
                for column, index, spec in checked:
                    value, code = check_value(record[index], spec, null_tokens)
                    values[column] = value
                    if code is not None:
                        collector.add(code, column=column, row=number)
                if track:
                    parts = [part for column in key if (part := values[column]) is not None]
                    if len(parts) < len(key):
                        continue
                    digest = key_digest(parts)
                    if digest in seen:
                        duplicates = True
                        if severity is not None:
                            collector.add(
                                IssueCode.KEY_DUPLICATE,
                                column=key_name,
                                row=number,
                                severity=severity,
                            )
                    else:
                        seen.add(digest)
                        if reference is not None:
                            reference.see(digest, number)
    except CsvStop as stop:
        # Reading stops inside the data row after the last one read, once there is a header.
        row = None
        if header and stop.code in (IssueCode.CSV_MALFORMED, IssueCode.ENCODING_INVALID):
            row = number + 1
        collector.add(stop.code, row=row, message=stop.message)
        return collector.report(kind=kind, file=name, rows_checked=number)

    # Only a file read to its end can be compared; without the ID column there is nothing to.
    if reference is not None and key:
        reference.finish(collector, key_name, duplicates=duplicates)
    if table.rows is not None and not _row_count_ok(table.rows, number):
        message = f"{number} data rows do not satisfy the contract"
        collector.add(IssueCode.ROW_COUNT, message=message)
    return collector.report(kind=kind, file=name, rows_checked=number)


def validate_dataset(
    path: Path, spec: DatasetSpec, *, limits: CsvLimits | None = None
) -> ValidationReport:
    """Validate a dataset file. ``path`` is already resolved; ``spec.path`` is not read."""
    table = _Table(
        columns=spec.columns,
        rows=spec.rows,
        null_tokens=spec.null_tokens,
        delimiter=spec.delimiter,
        key=spec.unique_key or (),
        duplicate_severity="error",
        extra_severity="warning",
    )
    return _validate(path, table, kind="dataset", limits=limits or CsvLimits())


def validate_submission(
    path: Path,
    spec: SubmissionSpec,
    *,
    reference: Path | None = None,
    limits: CsvLimits | None = None,
) -> ValidationReport:
    """Validate a submission file, against the IDs of ``reference`` if given.

    Raises ``InputError`` for an unusable reference, or if the contract requires an order and
    there is no reference. Problems in the submission itself are issues in the report.
    """
    if spec.require_order and reference is None:
        raise InputError("require_order needs a reference file")
    limits = limits or CsvLimits()
    check = None
    if reference is not None:
        positions = read_reference(reference, spec, limits=limits)
        check = ReferenceCheck(positions, require_order=spec.require_order)
    severities: dict[str, Severity | None] = {"error": "error", "warn": "warning", "allow": None}
    table = _Table(
        columns=spec.columns,
        rows=spec.rows,
        null_tokens=spec.null_tokens,
        delimiter=spec.delimiter,
        key=(spec.id_column,),
        duplicate_severity=severities[spec.duplicate_ids],
        extra_severity="error",
    )
    return _validate(path, table, kind="submission", limits=limits, reference=check)
