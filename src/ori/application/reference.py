"""Compare a submission's IDs with a reference file (spec section 5)."""

from pathlib import Path

from ori.domain.checks import check_value, key_digest
from ori.domain.contracts import SubmissionSpec
from ori.domain.errors import InputError
from ori.domain.issues import MAX_ISSUE_ROWS, IssueCode, IssueCollector
from ori.infrastructure.csv_reader import CsvLimits, CsvStop, open_csv


def read_reference(path: Path, spec: SubmissionSpec, *, limits: CsvLimits) -> dict[bytes, int]:
    """Return each reference ID's digest and position. Any defect is an ``InputError``."""

    def bad(problem: str) -> InputError:
        return InputError(f"reference {path}: {problem}")

    # An ID must be present and parse. The bounds are requirements on the submission only.
    rule = spec.columns[spec.id_column].model_copy(
        update={"nullable": False, "min": None, "max": None}
    )
    null_tokens = frozenset(spec.null_tokens)
    positions: dict[bytes, int] = {}  # grows with rows
    try:
        with open_csv(path, delimiter=spec.delimiter, limits=limits) as records:
            header = next(records, None)
            if not header:
                raise bad("has no header")
            if len(set(header)) != len(header):
                raise bad("repeats a column name")
            if spec.id_column not in header:
                raise bad(f"has no column {spec.id_column[:80]!r}")
            index = header.index(spec.id_column)
            for number, record in enumerate(records, start=1):
                if len(record) != len(header):
                    raise bad(f"data row {number} has the wrong number of fields")
                value, code = check_value(record[index], rule, null_tokens)
                if value is None:
                    raise bad(f"data row {number}: ID is rejected ({code})")
                digest = key_digest([value])
                if digest in positions:
                    raise bad(f"data row {number}: ID is repeated")
                positions[digest] = len(positions)
    except CsvStop as stop:
        raise bad(stop.message or stop.code.value) from stop
    # An empty reference would accept only an empty submission: most likely the wrong file.
    if not positions:
        raise bad("has no data rows")
    return positions


class _Found:
    """Occurrences kept until it is known whether they are to be reported."""

    def __init__(self) -> None:
        self.rows: list[int] = []
        self.count = 0

    def add(self, row: int) -> None:
        self.count += 1
        if len(self.rows) < MAX_ISSUE_ROWS:
            self.rows.append(row)


def _report(
    collector: IssueCollector,
    code: IssueCode,
    column: str,
    found: _Found,
    total: int,
    message: str | None = None,
) -> None:
    """Add ``total`` occurrences, of which ``found.rows`` have a row number."""
    for row in found.rows:
        collector.add(code, column=column, row=row, message=message)
    rest = total - len(found.rows)
    if rest:
        collector.add(code, column=column, count=rest, message=message)


class ReferenceCheck:
    """Set and order comparison, fed with each distinct submission ID in file order."""

    def __init__(self, positions: dict[bytes, int], *, require_order: bool) -> None:
        self._positions = positions
        self._require_order = require_order
        self._seen = 0
        self._matched = 0
        self._unexpected = _Found()
        self._disordered = _Found()

    def see(self, digest: bytes, row: int) -> None:
        """Take the first occurrence of an ID."""
        position = self._positions.get(digest)
        if position is None:
            self._unexpected.add(row)
        else:
            self._matched += 1
        if self._require_order and position != self._seen:
            self._disordered.add(row)
        self._seen += 1

    def finish(self, collector: IssueCollector, column: str, *, duplicates: bool) -> None:
        """Report after the whole file was read. ``column`` is the ID column."""
        missing = len(self._positions) - self._matched
        unexpected = self._unexpected.count
        if missing or unexpected:
            message = (
                f"{missing} reference IDs are missing; {unexpected} IDs are not in the reference"
            )
            _report(
                collector,
                IssueCode.ID_SET_MISMATCH,
                column,
                self._unexpected,
                missing + unexpected,
                message,
            )
        elif not duplicates and self._disordered.count:
            _report(
                collector,
                IssueCode.ID_ORDER_MISMATCH,
                column,
                self._disordered,
                self._disordered.count,
            )
