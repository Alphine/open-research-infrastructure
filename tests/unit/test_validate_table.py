"""CSV validation rules and issue codes (spec section 5)."""

import tracemalloc
from pathlib import Path

import pytest

from ori.application.validate_table import (
    MAX_COLUMN_ISSUES,
    MAX_NAME_CHARS,
    validate_dataset,
    validate_submission,
)
from ori.domain.contracts import ColumnSpec, DatasetSpec, RowsSpec, SubmissionSpec
from ori.domain.issues import Issue, IssueCode, ValidationReport
from ori.infrastructure.csv_reader import CsvLimits

C = IssueCode


def write(tmp_path: Path, content: str | bytes, name: str = "data.csv") -> Path:
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def column(kind: str = "string", **extra: object) -> ColumnSpec:
    return ColumnSpec.model_validate({"type": kind, **extra})


def dataset(columns: dict[str, ColumnSpec] | None = None, **extra: object) -> DatasetSpec:
    return DatasetSpec.model_validate(
        {
            "path": "data.csv",
            "columns": columns or {"id": column("int"), "x": column("int")},
            **extra,
        }
    )


def check(
    tmp_path: Path, content: str | bytes, spec: DatasetSpec | None = None
) -> ValidationReport:
    return validate_dataset(write(tmp_path, content), spec or dataset())


def found(report: ValidationReport) -> list[tuple[IssueCode, str | None, tuple[int, ...], int]]:
    return [(i.code, i.column, i.rows, i.count) for i in report.issues]


def only(report: ValidationReport) -> Issue:
    assert len(report.issues) == 1, report.issues
    return report.issues[0]


def one_column(tmp_path: Path, kind: str, text: str, **extra: object) -> list[IssueCode]:
    """Validate one value, quoted so that it may hold anything."""
    quoted = '"' + text.replace('"', '""') + '"'
    report = check(tmp_path, f"v\n{quoted}\n", dataset({"v": column(kind, **extra)}))
    return [i.code for i in report.issues]


# --- the valid case ---


def test_valid_file_has_no_issues(tmp_path: Path) -> None:
    path = write(tmp_path, "id,x\n1,2\n3,4\n")

    report = validate_dataset(path, dataset())

    assert report.valid
    assert report.issues == ()
    assert report.rows_checked == 2
    assert report.kind == "dataset"
    assert report.file == str(path)
    assert report.schema_version == "1.0"


@pytest.mark.parametrize(
    ("content", "rows"),
    [
        (b"id,x\n", 0),
        (b"id,x", 0),
        (b"\xef\xbb\xbfid,x\r\n1,2\r\n", 1),
        (b"x,id\n2,1\n", 1),
        (b"id,x\n1,2\n3,4", 2),
    ],
    ids=["header-only", "header-without-newline", "bom-crlf", "column-order", "no-final-newline"],
)
def test_encoding_and_layout_variants_are_valid(tmp_path: Path, content: bytes, rows: int) -> None:
    report = check(tmp_path, content)

    assert report.valid
    assert report.issues == ()
    assert report.rows_checked == rows


def test_quoted_newline_is_one_row(tmp_path: Path) -> None:
    spec = dataset({"t": column(), "n": column("int")})

    report = check(tmp_path, 't,n\n"a\nb\nc",1\nz,bad\n', spec)

    assert report.rows_checked == 2
    assert found(report) == [(C.TYPE_INVALID, "n", (2,), 1)]


def test_column_names_are_matched_exactly(tmp_path: Path) -> None:
    report = check(tmp_path, "ID, x\n1,2\n")

    assert [(i.code, i.column) for i in report.issues] == [
        (C.COLUMN_MISSING, "id"),
        (C.COLUMN_MISSING, "x"),
        (C.COLUMN_UNEXPECTED, " x"),
        (C.COLUMN_UNEXPECTED, "ID"),
    ]


def test_custom_delimiter_and_null_tokens(tmp_path: Path) -> None:
    spec = dataset(delimiter="\t", null_tokens=["NA"])

    report = check(tmp_path, "id\tx\n1\tNA\n2\t\n", spec)

    assert found(report) == [
        (C.NULL_NOT_ALLOWED, "x", (1,), 1),
        (C.TYPE_INVALID, "x", (2,), 1),
    ]


# --- file-level stopping codes ---


def stopping(report: ValidationReport, code: IssueCode, rows_checked: int) -> Issue:
    issue = only(report)
    assert issue.code is code
    assert issue.severity == "error"
    assert not report.valid
    assert report.rows_checked == rows_checked
    return issue


@pytest.mark.parametrize("name", ["absent.csv", "."])
def test_file_not_found(tmp_path: Path, name: str) -> None:
    stopping(validate_dataset(tmp_path / name, dataset()), C.FILE_NOT_FOUND, 0)


def test_file_too_large_and_boundary(tmp_path: Path) -> None:
    path = write(tmp_path, "id,x\n1,2\n")  # 9 bytes

    fits = validate_dataset(path, dataset(), limits=CsvLimits(max_file_bytes=9))
    over = validate_dataset(path, dataset(), limits=CsvLimits(max_file_bytes=8))

    assert fits.valid
    stopping(over, C.FILE_TOO_LARGE, 0)


@pytest.mark.parametrize(
    ("content", "code", "rows_checked", "rows"),
    [
        (b"id,\xff\n", C.ENCODING_INVALID, 0, ()),
        (b'id,"x\n', C.CSV_MALFORMED, 0, ()),
        (b"id,x\n\xff,1\n", C.ENCODING_INVALID, 0, (1,)),
        (b"id,x\n1,2\n3,\xff\n5,6\n", C.ENCODING_INVALID, 1, (2,)),
        (b"id,x\n" + b"1,2\n" * 5000 + b"\xff\n", C.ENCODING_INVALID, 5000, (5001,)),
        (b'id,x\n1,2\n"3"4,5\n', C.CSV_MALFORMED, 1, (2,)),
        (b'id,x\n1,2\n3,"4\n', C.CSV_MALFORMED, 1, (2,)),
        (b"id,x\n1,2\n3," + b"9" * (1024 * 1024 + 1) + b"\n", C.CSV_MALFORMED, 1, (2,)),
    ],
    ids=[
        "encoding-header",
        "quoting-header",
        "encoding-first-row",
        "encoding-second-row",
        "encoding-late",
        "quoting",
        "unterminated",
        "field-too-long",
    ],
)
def test_encoding_and_malformed_stop_the_report(
    tmp_path: Path, content: bytes, code: IssueCode, rows_checked: int, rows: tuple[int, ...]
) -> None:
    issue = stopping(check(tmp_path, content), code, rows_checked)

    assert issue.rows == rows
    assert issue.column is None
    assert len(issue.message) < 200


def test_stopping_issue_keeps_earlier_issues_and_skips_end_checks(tmp_path: Path) -> None:
    spec = dataset(rows={"min": 10})

    report = check(tmp_path, b"id,x\n1,bad\n\xff\n", spec)

    assert found(report) == [
        (C.ENCODING_INVALID, None, (2,), 1),
        (C.TYPE_INVALID, "x", (1,), 1),
    ]
    assert report.rows_checked == 1


# --- header ---


@pytest.mark.parametrize("content", [b"", b"\xef\xbb\xbf", b"\n", b"\nid,x\n1,2\n"])
def test_header_missing(tmp_path: Path, content: bytes) -> None:
    stopping(check(tmp_path, content, dataset(rows={"min": 1})), C.HEADER_MISSING, 0)


def test_header_duplicate_stops(tmp_path: Path) -> None:
    report = check(tmp_path, "x,id,x,x\nbad,bad,bad,bad\n")

    issue = stopping(report, C.HEADER_DUPLICATE, 0)
    assert (issue.column, issue.rows, issue.count) == ("x", (), 1)


def test_header_duplicate_reports_each_repeated_name(tmp_path: Path) -> None:
    report = check(tmp_path, "b,a,b,a,,\n")

    assert [(i.code, i.column) for i in report.issues] == [
        (C.HEADER_DUPLICATE, ""),
        (C.HEADER_DUPLICATE, "a"),
        (C.HEADER_DUPLICATE, "b"),
    ]


def test_header_names_differing_in_case_are_not_duplicates(tmp_path: Path) -> None:
    report = check(tmp_path, "id,x,X\n1,2,3\n")

    assert [i.code for i in report.issues] == [C.COLUMN_UNEXPECTED]


# --- columns ---


def test_column_missing_is_reported_once_and_others_are_checked(tmp_path: Path) -> None:
    report = check(tmp_path, "x\nbad\n2\nbad\n")

    assert found(report) == [
        (C.COLUMN_MISSING, "id", (), 1),
        (C.TYPE_INVALID, "x", (1, 3), 2),
    ]
    assert report.rows_checked == 3
    assert not report.valid


def test_column_missing_is_reported_for_a_header_only_file(tmp_path: Path) -> None:
    report = check(tmp_path, "id\n")

    assert found(report) == [(C.COLUMN_MISSING, "x", (), 1)]


def test_extra_column_in_a_dataset_is_a_warning(tmp_path: Path) -> None:
    report = check(tmp_path, "id,x,extra\n1,2,anything\n")

    issue = only(report)
    assert (issue.code, issue.column, issue.severity) == (C.COLUMN_UNEXPECTED, "extra", "warning")
    assert report.valid


def test_extra_column_in_a_submission_is_an_error(tmp_path: Path) -> None:
    spec = SubmissionSpec.model_validate({"id_column": "id", "columns": {"id": column("int")}})

    report = validate_submission(write(tmp_path, "id,extra\n1,2\n"), spec)

    issue = only(report)
    assert (issue.code, issue.column, issue.severity) == (C.COLUMN_UNEXPECTED, "extra", "error")
    assert not report.valid
    assert report.kind == "submission"


@pytest.mark.parametrize("extra", [MAX_COLUMN_ISSUES, MAX_COLUMN_ISSUES + 1, 5000])
def test_unexpected_columns_are_listed_up_to_a_cap_and_then_summed(
    tmp_path: Path, extra: int
) -> None:
    names = [f"e{n:05d}" for n in range(extra)]
    header = ",".join(["id", "x", *reversed(names)])

    report = check(tmp_path, header + "\n")

    listed = [i for i in report.issues if i.column is not None]
    summed = [i for i in report.issues if i.column is None]
    assert [i.column for i in listed] == names[:MAX_COLUMN_ISSUES]
    assert [i.count for i in summed] == ([] if extra <= MAX_COLUMN_ISSUES else [extra - 100])
    assert all(i.severity == "warning" for i in report.issues)
    assert report.valid


def test_duplicate_columns_are_capped(tmp_path: Path) -> None:
    names = [f"d{n:05d}" for n in range(1000)]

    report = check(tmp_path, ",".join(names + names) + "\n")

    assert len(report.issues) == MAX_COLUMN_ISSUES + 1
    assert sum(i.count for i in report.issues) == 1000


def test_summed_unexpected_columns_of_a_submission_still_fail_it(tmp_path: Path) -> None:
    spec = SubmissionSpec.model_validate({"id_column": "id", "columns": {"id": column("int")}})
    header = ",".join(["id", *(f"e{n}" for n in range(500))])

    report = validate_submission(write(tmp_path, header + "\n"), spec)

    assert all(i.severity == "error" for i in report.issues)
    assert not report.valid


@pytest.mark.parametrize("length", [MAX_NAME_CHARS, MAX_NAME_CHARS + 1, 100_000])
def test_long_header_names_are_shortened_in_the_report(tmp_path: Path, length: int) -> None:
    name = "n" * length

    report = check(tmp_path, f"id,x,{name}\n")

    expected = name if length <= MAX_NAME_CHARS else "n" * MAX_NAME_CHARS + "..."
    assert only(report).column == expected


def test_long_duplicate_header_name_is_shortened(tmp_path: Path) -> None:
    name = "n" * 100_000

    report = check(tmp_path, f"{name},{name}\n")

    assert only(report).column == "n" * MAX_NAME_CHARS + "..."


def test_hostile_header_and_values_give_a_small_report(tmp_path: Path) -> None:
    names = [f"{n}-" + "z" * 1000 for n in range(2000)]
    huge = "7" * 500_000
    content = ",".join(["id", "x", *names]) + "\n" + ",".join([huge, huge, *["v"] * 2000]) + "\n"

    report = check(tmp_path, content)

    assert len(report.model_dump_json()) < 100_000


# --- row shape ---


@pytest.mark.parametrize("line", ["", "1", "1,2,3", "bad", '""'])
def test_row_with_the_wrong_field_count(tmp_path: Path, line: str) -> None:
    report = check(tmp_path, f"id,x\n{line}\n5,6\n", dataset(rows={"exact": 2}))

    assert found(report) == [(C.ROW_FIELD_COUNT, None, (1,), 1)]
    assert report.rows_checked == 2
    assert not report.valid


def test_trailing_blank_line_is_a_row(tmp_path: Path) -> None:
    report = check(tmp_path, "id,x\n1,2\n\n")

    assert found(report) == [(C.ROW_FIELD_COUNT, None, (2,), 1)]
    assert report.rows_checked == 2


def test_blank_line_in_a_one_column_file_is_a_wrong_field_count(tmp_path: Path) -> None:
    spec = dataset({"v": column(nullable=True)})

    report = check(tmp_path, 'v\n\n""\n', spec)

    assert found(report) == [(C.ROW_FIELD_COUNT, None, (1,), 1)]


def test_issue_rows_are_capped_at_twenty(tmp_path: Path) -> None:
    report = check(tmp_path, "id,x\n" + "1\n" * 25)

    issue = only(report)
    assert issue.rows == tuple(range(1, 21))
    assert issue.count == 25


# --- values ---


@pytest.mark.parametrize(
    ("kind", "text"),
    [("int", "0"), ("float", "0"), ("bool", "false"), ("string", " "), ("string", "NaN")],
)
def test_non_null_value_is_accepted(tmp_path: Path, kind: str, text: str) -> None:
    assert one_column(tmp_path, kind, text) == []


@pytest.mark.parametrize("kind", ["int", "float", "bool", "string"])
def test_null_in_a_non_nullable_column(tmp_path: Path, kind: str) -> None:
    assert one_column(tmp_path, kind, "") == [C.NULL_NOT_ALLOWED]


@pytest.mark.parametrize("kind", ["int", "float", "bool", "string"])
def test_null_in_a_nullable_column(tmp_path: Path, kind: str) -> None:
    assert one_column(tmp_path, kind, "", nullable=True) == []


def test_null_is_checked_before_type(tmp_path: Path) -> None:
    spec = dataset({"v": column("int", nullable=True, min=5)}, null_tokens=["0"])

    assert check(tmp_path, "v\n0\n", spec).valid


def test_null_tokens_are_matched_exactly(tmp_path: Path) -> None:
    spec = dataset({"v": column("int", nullable=True)}, null_tokens=["NA"])

    report = check(tmp_path, 'v\nNA\nna\n NA\n""\n', spec)

    assert found(report) == [(C.TYPE_INVALID, "v", (2, 3, 4), 3)]


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("int", "1.0"),
        ("int", " 1"),
        ("int", "1_000"),
        ("int", "9" * 4301),
        ("float", "1,5"),
        ("float", "+"),
        ("bool", "yes"),
        ("bool", "2"),
    ],
)
def test_wrong_type(tmp_path: Path, kind: str, text: str) -> None:
    # A wrong type is not also reported against the bounds.
    extra = {"min": 100} if kind != "bool" else {}

    assert one_column(tmp_path, kind, text, **extra) == [C.TYPE_INVALID]


def test_longest_allowed_int_is_accepted(tmp_path: Path) -> None:
    assert one_column(tmp_path, "int", "9" * 4300) == []


@pytest.mark.parametrize("text", ["nan", "NaN", "inf", "-Infinity", "1e999", "-1e999"])
def test_non_finite_value(tmp_path: Path, text: str) -> None:
    assert one_column(tmp_path, "float", text, min=0, max=1) == [C.NOT_FINITE]
    assert one_column(tmp_path, "float", text, allow_non_finite=True) == []


def test_largest_finite_float_is_accepted(tmp_path: Path) -> None:
    assert one_column(tmp_path, "float", "1.7976931348623157e308") == []


@pytest.mark.parametrize(
    ("text", "bounds", "expected"),
    [
        ("nan", {"min": 0}, [C.OUT_OF_RANGE]),
        ("nan", {"max": 0}, [C.OUT_OF_RANGE]),
        ("inf", {"min": 0}, []),
        ("inf", {"max": 0}, [C.OUT_OF_RANGE]),
        ("-inf", {"min": 0}, [C.OUT_OF_RANGE]),
        ("-inf", {"max": 0}, []),
    ],
)
def test_allowed_non_finite_values_are_still_range_checked(
    tmp_path: Path, text: str, bounds: dict[str, int], expected: list[IssueCode]
) -> None:
    assert one_column(tmp_path, "float", text, allow_non_finite=True, **bounds) == expected


@pytest.mark.parametrize("kind", ["int", "float"])
@pytest.mark.parametrize(
    ("text", "ok"), [("1", False), ("2", True), ("3", True), ("5", True), ("6", False)]
)
def test_range_is_inclusive(tmp_path: Path, kind: str, text: str, ok: bool) -> None:
    assert one_column(tmp_path, kind, text, min=2, max=5) == ([] if ok else [C.OUT_OF_RANGE])


@pytest.mark.parametrize(("text", "ok"), [("0.5", True), ("0.4999999", False)])
def test_float_bound_boundary(tmp_path: Path, text: str, ok: bool) -> None:
    assert one_column(tmp_path, "float", text, min=0.5) == ([] if ok else [C.OUT_OF_RANGE])


@pytest.mark.parametrize(
    ("kind", "text", "bounds", "ok"),
    [
        ("float", "1e308", {"max": 10**400}, True),
        ("float", "1e308", {"min": 10**400}, False),
        ("float", "-1e308", {"min": -(10**400)}, True),
        ("int", str(10**400), {"max": 10**400}, True),
        ("int", str(10**400 + 1), {"max": 10**400}, False),
        # Exact comparison: converting either side to float would lose the 1.
        ("int", str(2**53 + 1), {"max": 2**53}, False),
        ("float", "9007199254740992", {"min": 2**53 + 1}, False),
    ],
)
def test_huge_bounds_are_compared_exactly(
    tmp_path: Path, kind: str, text: str, bounds: dict[str, int], ok: bool
) -> None:
    assert one_column(tmp_path, kind, text, **bounds) == ([] if ok else [C.OUT_OF_RANGE])


# --- row count ---


@pytest.mark.parametrize(
    ("rows", "count", "ok"),
    [
        ({"exact": 2}, 1, False),
        ({"exact": 2}, 2, True),
        ({"exact": 2}, 3, False),
        ({"exact": 0}, 0, True),
        ({"min": 2}, 1, False),
        ({"min": 2}, 2, True),
        ({"min": 2}, 3, True),
        ({"max": 2}, 2, True),
        ({"max": 2}, 3, False),
        ({"min": 1, "max": 2}, 0, False),
        ({"min": 1, "max": 2}, 1, True),
        ({"min": 1, "max": 2}, 2, True),
        ({"min": 1, "max": 2}, 3, False),
        ({"min": 10**900}, 1, False),
        ({"exact": 10**900}, 1, False),
    ],
)
def test_row_count(tmp_path: Path, rows: dict[str, int], count: int, ok: bool) -> None:
    spec = dataset(rows=RowsSpec.model_validate(rows))

    report = check(tmp_path, "id,x\n" + "1,2\n" * count, spec)

    assert found(report) == ([] if ok else [(C.ROW_COUNT, None, (), 1)])
    assert report.valid is ok
    assert all(len(i.message) < 200 for i in report.issues)


# --- keys ---


def keyed(kind: str = "int", **extra: object) -> DatasetSpec:
    return dataset({"k": column(kind, nullable=True, **extra), "v": column()}, unique_key=["k"])


def keys(tmp_path: Path, values: list[str], spec: DatasetSpec) -> ValidationReport:
    return check(tmp_path, "k,v\n" + "".join(f'"{value}",z\n' for value in values), spec)


def test_unique_keys_pass(tmp_path: Path) -> None:
    assert keys(tmp_path, ["1", "2", "3"], keyed()).valid


def test_key_duplicate_counts_every_occurrence_after_the_first(tmp_path: Path) -> None:
    report = keys(tmp_path, ["1", "2", "1", "1", "2"], keyed())

    issue = only(report)
    assert (issue.code, issue.column, issue.severity) == (C.KEY_DUPLICATE, "k", "error")
    assert (issue.rows, issue.count) == ((3, 4, 5), 3)


@pytest.mark.parametrize(
    ("kind", "first", "second"),
    [
        ("int", "1", "01"),
        ("int", "1", "+1"),
        ("int", "0", "-0"),
        ("int", "9" * 4300, "9" * 4300),
        ("float", "1", "1.0"),
        ("float", "100", "1e2"),
        ("float", "0", "-0.0"),
        ("bool", "true", "1"),
        ("bool", "False", "0"),
        ("string", "a", "a"),
    ],
)
def test_keys_compare_after_parsing(tmp_path: Path, kind: str, first: str, second: str) -> None:
    report = keys(tmp_path, [first, second], keyed(kind))

    assert [(i.code, i.rows) for i in report.issues] == [(C.KEY_DUPLICATE, (2,))]


@pytest.mark.parametrize(
    ("kind", "first", "second"),
    [
        ("int", "1", "-1"),
        ("int", str(2**53), str(2**53 + 1)),
        ("float", "1", "1.0000000000000002"),
        ("bool", "true", "false"),
        ("string", "1", "01"),
        ("string", "a", "A"),
        ("string", "a", " a"),
        ("string", "é", "é"),
    ],
)
def test_keys_that_differ_are_not_duplicates(
    tmp_path: Path, kind: str, first: str, second: str
) -> None:
    assert keys(tmp_path, [first, second], keyed(kind)).issues == ()


def test_allowed_nan_keys_are_duplicates(tmp_path: Path) -> None:
    report = keys(tmp_path, ["nan", "NaN"], keyed("float", allow_non_finite=True))

    assert [i.code for i in report.issues] == [C.KEY_DUPLICATE]


def test_null_keys_are_not_compared(tmp_path: Path) -> None:
    assert keys(tmp_path, ["", "", "1"], keyed()).issues == ()


def test_null_keys_in_a_non_nullable_column_are_not_compared(tmp_path: Path) -> None:
    spec = dataset({"k": column("int"), "v": column()}, unique_key=["k"])

    report = keys(tmp_path, ["", ""], spec)

    assert [i.code for i in report.issues] == [C.NULL_NOT_ALLOWED]


@pytest.mark.parametrize(
    ("kind", "value", "code"),
    [("int", "bad", C.TYPE_INVALID), ("float", "inf", C.NOT_FINITE)],
)
def test_rejected_key_values_are_not_compared(
    tmp_path: Path, kind: str, value: str, code: IssueCode
) -> None:
    report = keys(tmp_path, [value, value], keyed(kind))

    assert [i.code for i in report.issues] == [code]


def test_out_of_range_keys_are_still_compared(tmp_path: Path) -> None:
    report = keys(tmp_path, ["9", "9"], keyed("int", max=5))

    assert [i.code for i in report.issues] == [C.KEY_DUPLICATE, C.OUT_OF_RANGE]


def test_composite_key(tmp_path: Path) -> None:
    spec = dataset({"a": column("int"), "b": column(nullable=True)}, unique_key=["b", "a"])

    report = check(tmp_path, "a,b\n1,x\n2,x\n1,y\n01,x\n1,\n1,\nbad,x\nbad,x\n", spec)

    assert found(report) == [
        (C.KEY_DUPLICATE, "b,a", (4,), 1),
        (C.TYPE_INVALID, "a", (7, 8), 2),
    ]


def test_composite_key_parts_do_not_run_together(tmp_path: Path) -> None:
    spec = dataset({"a": column(), "b": column()}, unique_key=["a", "b"])

    report = check(tmp_path, 'a,b\n"1:2",3\n1,"2:3"\n"ab",c\na,"bc"\n', spec)

    assert report.issues == ()


def test_key_check_is_skipped_when_a_key_column_is_missing(tmp_path: Path) -> None:
    spec = dataset({"a": column(), "b": column()}, unique_key=["a", "b"])

    report = check(tmp_path, "a\n1\n1\n", spec)

    assert [i.code for i in report.issues] == [C.COLUMN_MISSING]


def test_key_memory_does_not_grow_with_value_size(tmp_path: Path) -> None:
    rows = "".join(f"{n:06d}{'k' * 5000},z\n" for n in range(1000))  # about 5 MB of keys
    path = write(tmp_path, "k,v\n" + rows)
    tracemalloc.start()
    try:
        report = validate_dataset(path, keyed("string"))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert report.issues == ()
    assert peak < 1024 * 1024


# --- the report as a whole ---


def test_issues_are_sorted_by_code_then_column(tmp_path: Path) -> None:
    spec = dataset({"b": column("int"), "a": column("int"), "c": column()}, rows={"exact": 1})

    report = check(tmp_path, "b,a,d\nz,z,z\n,,\n1\n", spec)

    assert [(i.code, i.column) for i in report.issues] == [
        (C.COLUMN_MISSING, "c"),
        (C.COLUMN_UNEXPECTED, "d"),
        (C.NULL_NOT_ALLOWED, "a"),
        (C.NULL_NOT_ALLOWED, "b"),
        (C.ROW_COUNT, None),
        (C.ROW_FIELD_COUNT, None),
        (C.TYPE_INVALID, "a"),
        (C.TYPE_INVALID, "b"),
    ]


def test_same_input_gives_an_identical_report(tmp_path: Path) -> None:
    path = write(tmp_path, "id,x,z,y\n1,bad\n1,2,3,4\n1,,3,4\n\n")
    spec = dataset(unique_key=["id"])

    first = validate_dataset(path, spec).model_dump_json()
    second = validate_dataset(path, spec).model_dump_json()

    assert first == second


def test_file_name_that_is_not_utf8_can_still_be_serialized(tmp_path: Path) -> None:
    report = validate_dataset(tmp_path / "a\udcff.csv", dataset())

    assert "\\udcff" in report.file
    assert report.model_dump_json()


@pytest.mark.parametrize("line", ['1,x"y', '1, "x"', '1,a"'])
def test_bad_quoting_makes_a_submission_invalid(tmp_path: Path, line: str) -> None:
    spec = SubmissionSpec.model_validate(
        {"id_column": "id", "columns": {"id": column("int"), "p": column()}}
    )

    report = validate_submission(write(tmp_path, f"id,p\n{line}\n"), spec)

    issue = stopping(report, C.CSV_MALFORMED, 0)
    assert issue.rows == (1,)


def test_bad_quoting_in_the_header_stops_at_row_zero(tmp_path: Path) -> None:
    issue = stopping(check(tmp_path, 'id,x"\n1,2\n'), C.CSV_MALFORMED, 0)

    assert issue.rows == ()
