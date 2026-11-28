import json
import tracemalloc

import pytest
from pydantic import ValidationError

from ori.domain import issues
from ori.domain.issues import IssueCode, IssueCollector, ValidationReport

SPEC_CODES = [
    "FILE_NOT_FOUND",
    "FILE_TOO_LARGE",
    "ENCODING_INVALID",
    "CSV_MALFORMED",
    "HEADER_MISSING",
    "HEADER_DUPLICATE",
    "COLUMN_MISSING",
    "COLUMN_UNEXPECTED",
    "ROW_FIELD_COUNT",
    "NULL_NOT_ALLOWED",
    "TYPE_INVALID",
    "NOT_FINITE",
    "OUT_OF_RANGE",
    "ROW_COUNT",
    "KEY_DUPLICATE",
    "ID_SET_MISMATCH",
    "ID_ORDER_MISMATCH",
]


def build(collector: IssueCollector, rows_checked: int = 0) -> ValidationReport:
    return collector.report(kind="submission", file="submission.csv", rows_checked=rows_checked)


def test_issue_codes_are_exactly_those_of_the_spec() -> None:
    assert [code.value for code in IssueCode] == SPEC_CODES


@pytest.mark.parametrize("code", list(IssueCode))
def test_every_code_has_a_default_message(code: IssueCode) -> None:
    collector = IssueCollector()
    collector.add(code)

    assert build(collector).issues[0].message


def test_report_without_issues_is_valid_and_has_the_spec_shape() -> None:
    report = build(IssueCollector(), rows_checked=1000)

    assert report.model_dump(mode="json") == {
        "schema_version": "1.0",
        "kind": "submission",
        "file": "submission.csv",
        "valid": True,
        "rows_checked": 1000,
        "issues": [],
    }


def test_report_serializes_an_issue_with_the_spec_keys() -> None:
    collector = IssueCollector()
    for row in (3, 17):
        collector.add(IssueCode.NULL_NOT_ALLOWED, column="prediction", row=row)

    document = json.loads(build(collector, rows_checked=1000).model_dump_json())

    assert list(document) == ["schema_version", "kind", "file", "valid", "rows_checked", "issues"]
    (issue,) = document["issues"]
    assert list(issue) == ["code", "severity", "column", "rows", "count", "message"]
    assert issue["code"] == "NULL_NOT_ALLOWED"
    assert issue["severity"] == "error"
    assert issue["column"] == "prediction"
    assert issue["rows"] == [3, 17]
    assert issue["count"] == 2


def test_report_round_trips_through_json() -> None:
    collector = IssueCollector()
    collector.add(IssueCode.TYPE_INVALID, column="x", row=1)
    report = build(collector, rows_checked=1)

    assert ValidationReport.model_validate_json(report.model_dump_json()) == report


def test_report_rejects_unknown_fields() -> None:
    document = build(IssueCollector()).model_dump(mode="json") | {"extra": 1}

    with pytest.raises(ValidationError):
        ValidationReport.model_validate_json(json.dumps(document))


def test_report_cannot_be_modified() -> None:
    report = build(IssueCollector())

    with pytest.raises(ValidationError):
        report.valid = False


def test_issue_without_a_row_has_no_rows_and_counts_once() -> None:
    collector = IssueCollector()
    collector.add(IssueCode.COLUMN_MISSING, column="id")

    (issue,) = build(collector).issues

    assert (issue.column, issue.rows, issue.count) == ("id", (), 1)


def test_occurrences_group_by_code_and_column() -> None:
    collector = IssueCollector()
    collector.add(IssueCode.TYPE_INVALID, column="a", row=1)
    collector.add(IssueCode.TYPE_INVALID, column="b", row=1)
    collector.add(IssueCode.NOT_FINITE, column="a", row=2)
    collector.add(IssueCode.TYPE_INVALID, column="a", row=3)

    found = [(i.code, i.column, i.rows, i.count) for i in build(collector).issues]

    assert found == [
        (IssueCode.NOT_FINITE, "a", (2,), 1),
        (IssueCode.TYPE_INVALID, "a", (1, 3), 2),
        (IssueCode.TYPE_INVALID, "b", (1,), 1),
    ]


@pytest.mark.parametrize(("total", "kept"), [(19, 19), (20, 20), (21, 20), (500, 20)])
def test_rows_are_capped_at_20_while_count_is_total(total: int, kept: int) -> None:
    collector = IssueCollector()
    for row in range(1, total + 1):
        collector.add(IssueCode.ROW_FIELD_COUNT, row=row)

    (issue,) = build(collector).issues

    assert issue.rows == tuple(range(1, kept + 1))
    assert issue.count == total


def test_rows_are_the_first_20_in_file_order_even_if_added_out_of_order() -> None:
    collector = IssueCollector()
    for row in range(100, 0, -1):
        collector.add(IssueCode.KEY_DUPLICATE, column="id", row=row)

    (issue,) = build(collector).issues

    assert issue.rows == tuple(range(1, 21))
    assert issue.count == 100


def test_issues_sort_by_code_then_column_with_no_column_as_empty_string() -> None:
    collector = IssueCollector()
    collector.add(IssueCode.TYPE_INVALID, column="b")
    collector.add(IssueCode.TYPE_INVALID, column="a,b")
    collector.add(IssueCode.TYPE_INVALID, column="a")
    collector.add(IssueCode.TYPE_INVALID, column="B")
    collector.add(IssueCode.TYPE_INVALID)
    collector.add(IssueCode.COLUMN_MISSING, column="z")
    collector.add(IssueCode.ROW_COUNT)

    found = [(i.code.value, i.column) for i in build(collector).issues]

    assert found == [
        ("COLUMN_MISSING", "z"),
        ("ROW_COUNT", None),
        ("TYPE_INVALID", None),
        ("TYPE_INVALID", "B"),
        ("TYPE_INVALID", "a"),
        ("TYPE_INVALID", "a,b"),
        ("TYPE_INVALID", "b"),
    ]


@pytest.mark.parametrize("columns", [[None, ""], ["", None]])
def test_no_column_sorts_before_an_empty_column_name_in_any_add_order(
    columns: list[str | None],
) -> None:
    collector = IssueCollector()
    for column in columns:
        collector.add(IssueCode.TYPE_INVALID, column=column)

    assert [i.column for i in build(collector).issues] == [None, ""]


def test_report_is_invalid_when_any_issue_is_an_error() -> None:
    collector = IssueCollector()
    collector.add(IssueCode.COLUMN_UNEXPECTED, column="extra", severity="warning")
    collector.add(IssueCode.ROW_COUNT)

    assert build(collector).valid is False


def test_report_with_only_warnings_is_valid() -> None:
    collector = IssueCollector()
    collector.add(IssueCode.COLUMN_UNEXPECTED, column="extra", severity="warning")
    collector.add(IssueCode.KEY_DUPLICATE, column="id", row=2, severity="warning")

    report = build(collector)

    assert report.valid is True
    assert [i.severity for i in report.issues] == ["warning", "warning"]


@pytest.mark.parametrize("severities", [("warning", "error"), ("error", "warning")])
def test_mixed_severities_in_one_issue_resolve_to_error(
    severities: tuple[issues.Severity, issues.Severity],
) -> None:
    collector = IssueCollector()
    for severity in severities:
        collector.add(IssueCode.KEY_DUPLICATE, column="id", severity=severity)

    report = build(collector)

    assert report.issues[0].severity == "error"
    assert report.valid is False


def test_caller_message_replaces_the_default() -> None:
    collector = IssueCollector()
    collector.add(IssueCode.ROW_COUNT, message="expected 5 rows, found 4")

    assert build(collector).issues[0].message == "expected 5 rows, found 4"


def test_collector_memory_does_not_grow_with_the_number_of_rows() -> None:
    collector = IssueCollector()

    def add_rows(start: int, stop: int) -> None:
        for row in range(start, stop):
            collector.add(IssueCode.TYPE_INVALID, column="x", row=row)

    def allocated() -> int:
        snapshot = tracemalloc.take_snapshot()
        only_issues = snapshot.filter_traces([tracemalloc.Filter(True, issues.__file__)])
        return sum(stat.size for stat in only_issues.statistics("filename"))

    tracemalloc.start()
    try:
        add_rows(1, 1_000)
        before = allocated()
        add_rows(1_000, 51_000)
        growth = allocated() - before
    finally:
        tracemalloc.stop()

    # 50,000 retained rows would cost well over 400 kB.
    assert growth < 10_000
    assert build(collector).issues[0].count == 50_999


@pytest.mark.parametrize("count", [1, 7])
def test_collector_adds_several_occurrences_at_once(count: int) -> None:
    collector = IssueCollector()
    collector.add(IssueCode.COLUMN_UNEXPECTED, count=count)
    collector.add(IssueCode.COLUMN_UNEXPECTED, row=3)

    (issue,) = collector.report(kind="dataset", file="f.csv", rows_checked=3).issues

    assert (issue.count, issue.rows) == (count + 1, (3,))


@pytest.mark.parametrize(
    ("name", "written"),
    [("a\udcff.csv", "a\\udcff.csv"), ("\ud800", "\\ud800"), ("data é 中.csv", "data é 中.csv")],
    ids=["undecodable-byte", "lone-surrogate", "ordinary-non-ascii"],
)
def test_report_with_a_file_name_that_is_not_utf8_still_serializes(name: str, written: str) -> None:
    report = IssueCollector().report(kind="dataset", file=name, rows_checked=0)

    assert report.file == written
    assert json.loads(report.model_dump_json())["file"] == written
