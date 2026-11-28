"""Validation issues and the versioned report (spec section 5)."""

import bisect
import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator
from pydantic.json_schema import GenerateJsonSchema

MAX_ISSUE_ROWS = 20

Severity = Literal["error", "warning"]
ReportKind = Literal["dataset", "submission"]


class IssueCode(StrEnum):
    """Stable issue codes."""

    FILE_NOT_FOUND = "FILE_NOT_FOUND"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    ENCODING_INVALID = "ENCODING_INVALID"
    CSV_MALFORMED = "CSV_MALFORMED"
    HEADER_MISSING = "HEADER_MISSING"
    HEADER_DUPLICATE = "HEADER_DUPLICATE"
    COLUMN_MISSING = "COLUMN_MISSING"
    COLUMN_UNEXPECTED = "COLUMN_UNEXPECTED"
    ROW_FIELD_COUNT = "ROW_FIELD_COUNT"
    NULL_NOT_ALLOWED = "NULL_NOT_ALLOWED"
    TYPE_INVALID = "TYPE_INVALID"
    NOT_FINITE = "NOT_FINITE"
    OUT_OF_RANGE = "OUT_OF_RANGE"
    ROW_COUNT = "ROW_COUNT"
    KEY_DUPLICATE = "KEY_DUPLICATE"
    ID_SET_MISMATCH = "ID_SET_MISMATCH"
    ID_ORDER_MISMATCH = "ID_ORDER_MISMATCH"


# {s} is the plural suffix for {count}.
_MESSAGES: dict[IssueCode, str] = {
    IssueCode.FILE_NOT_FOUND: "file is missing or not a regular file",
    IssueCode.FILE_TOO_LARGE: "file is over the size limit",
    IssueCode.ENCODING_INVALID: "file is not valid UTF-8",
    IssueCode.CSV_MALFORMED: "bad quoting or oversized field",
    IssueCode.HEADER_MISSING: "file is empty; a header row is required",
    IssueCode.HEADER_DUPLICATE: "column name is repeated in the header",
    IssueCode.COLUMN_MISSING: "required column is missing",
    IssueCode.COLUMN_UNEXPECTED: "column is not declared",
    IssueCode.ROW_FIELD_COUNT: "{count} row{s} with the wrong number of fields",
    IssueCode.NULL_NOT_ALLOWED: "{count} null value{s} in a non-nullable column",
    IssueCode.TYPE_INVALID: "{count} value{s} of the wrong type",
    IssueCode.NOT_FINITE: "{count} non-finite value{s}",
    IssueCode.OUT_OF_RANGE: "{count} value{s} out of range",
    IssueCode.ROW_COUNT: "row count does not satisfy the contract",
    IssueCode.KEY_DUPLICATE: "{count} duplicate key{s}",
    IssueCode.ID_SET_MISMATCH: "IDs differ from the reference",
    IssueCode.ID_ORDER_MISMATCH: "ID order differs from the reference",
}


def escape_surrogates(text: str) -> str:
    """Spell out lone surrogates as escape text, so that the result can be encoded and serialized.

    A file name need not be valid Unicode.
    """
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


class Issue(BaseModel):
    """All occurrences of one code in one column."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    code: IssueCode
    severity: Severity
    column: str | None
    rows: tuple[int, ...]
    count: int
    message: str


class ValidationReport(BaseModel):
    """Result of validating one file."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    schema_version: Literal["1.0"]
    kind: ReportKind
    file: str
    valid: bool
    rows_checked: int
    issues: tuple[Issue, ...]

    @field_validator("file")
    @classmethod
    def _escape_file(cls, value: str) -> str:
        return escape_surrogates(value)


def validation_report_json_schema() -> str:
    """Return the text of ``schemas/validation-report-v1.schema.json``."""
    schema = {
        "$schema": GenerateJsonSchema.schema_dialect,
        **ValidationReport.model_json_schema(),
    }
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


@dataclass
class _Tally:
    severity: Severity
    message: str | None
    count: int = 0
    rows: list[int] = field(default_factory=list)


class IssueCollector:
    """Accumulate occurrences into issues.

    Memory depends on the number of distinct (code, column) pairs, not on the number of rows.
    """

    def __init__(self) -> None:
        self._tallies: dict[tuple[IssueCode, str | None], _Tally] = {}

    def add(
        self,
        code: IssueCode,
        *,
        column: str | None = None,
        row: int | None = None,
        severity: Severity = "error",
        message: str | None = None,
        count: int = 1,
    ) -> None:
        """Record ``count`` occurrences, by default one.

        ``row`` is the 1-based data row, if the occurrence has one. ``message`` replaces the
        default text of the code; the latest one given wins.
        """
        tally = self._tallies.get((code, column))
        if tally is None:
            tally = self._tallies[(code, column)] = _Tally(severity, message)
        elif severity == "error":
            tally.severity = severity
        if message is not None:
            tally.message = message
        tally.count += count
        if row is not None and (len(tally.rows) < MAX_ISSUE_ROWS or row < tally.rows[-1]):
            bisect.insort(tally.rows, row)
            del tally.rows[MAX_ISSUE_ROWS:]

    def report(self, *, kind: ReportKind, file: str, rows_checked: int) -> ValidationReport:
        """Build the report with issues in their defined order."""
        # The last key part separates "no column" from a column whose name is empty.
        ordered = sorted(
            self._tallies.items(),
            key=lambda item: (item[0][0], item[0][1] or "", item[0][1] is not None),
        )
        issues = tuple(
            Issue(
                code=code,
                severity=tally.severity,
                column=column,
                rows=tuple(tally.rows),
                count=tally.count,
                message=tally.message
                if tally.message is not None
                else _MESSAGES[code].format(count=tally.count, s="" if tally.count == 1 else "s"),
            )
            for (code, column), tally in ordered
        )
        return ValidationReport(
            schema_version="1.0",
            kind=kind,
            file=file,
            valid=all(issue.severity != "error" for issue in issues),
            rows_checked=rows_checked,
            issues=issues,
        )
