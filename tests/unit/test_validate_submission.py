"""Submission duplicate policy and reference set and order checks (spec sections 4 and 5)."""

import tracemalloc
from pathlib import Path

import pytest

from ori.application.validate_table import validate_submission
from ori.domain.contracts import SubmissionSpec
from ori.domain.errors import InputError
from ori.domain.issues import IssueCode, ValidationReport
from ori.infrastructure.csv_reader import CsvLimits

C = IssueCode


def write(tmp_path: Path, content: str | bytes, name: str = "submission.csv") -> Path:
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def contract(
    kind: str = "int", id_extra: dict[str, object] | None = None, **extra: object
) -> SubmissionSpec:
    return SubmissionSpec.model_validate(
        {
            "id_column": "id",
            "columns": {"id": {"type": kind, **(id_extra or {})}, "p": {"type": "string"}},
            **extra,
        }
    )


def table(ids: list[str]) -> str:
    return "id,p\n" + "".join(f'"{value}",x\n' for value in ids)


def check(
    tmp_path: Path,
    ids: list[str],
    reference: list[str] | None = None,
    spec: SubmissionSpec | None = None,
) -> ValidationReport:
    path = write(tmp_path, table(ids))
    ref = None if reference is None else write(tmp_path, table(reference), "reference.csv")
    return validate_submission(path, spec or contract(), reference=ref)


def ordered(**extra: object) -> SubmissionSpec:
    return contract(require_order=True, **extra)


def found(report: ValidationReport) -> list[tuple[IssueCode, str | None, tuple[int, ...], int]]:
    return [(i.code, i.column, i.rows, i.count) for i in report.issues]


# --- duplicate policy ---


@pytest.mark.parametrize("policy", ["error", "warn", "allow"])
def test_unique_ids_pass_under_every_policy(tmp_path: Path, policy: str) -> None:
    report = check(tmp_path, ["1", "2"], spec=contract(duplicate_ids=policy))

    assert report.valid
    assert report.issues == ()


def test_duplicate_ids_are_an_error_by_default(tmp_path: Path) -> None:
    report = check(tmp_path, ["1", "1", "2", "1"])

    (issue,) = report.issues
    assert (issue.code, issue.column, issue.severity) == (C.KEY_DUPLICATE, "id", "error")
    assert (issue.rows, issue.count) == ((2, 4), 2)
    assert not report.valid


@pytest.mark.parametrize(
    ("policy", "severity", "valid"), [("error", "error", False), ("warn", "warning", True)]
)
def test_duplicate_policy_sets_the_severity(
    tmp_path: Path, policy: str, severity: str, valid: bool
) -> None:
    report = check(tmp_path, ["1", "1"], spec=contract(duplicate_ids=policy))

    assert [(i.code, i.severity, i.count) for i in report.issues] == [
        (C.KEY_DUPLICATE, severity, 1)
    ]
    assert report.valid is valid


def test_duplicate_policy_allow_reports_nothing(tmp_path: Path) -> None:
    report = check(tmp_path, ["1", "1", "1"], spec=contract(duplicate_ids="allow"))

    assert report.valid
    assert report.issues == ()


def test_ids_compare_after_parsing(tmp_path: Path) -> None:
    assert found(check(tmp_path, ["1", "01"])) == [(C.KEY_DUPLICATE, "id", (2,), 1)]


def test_string_ids_compare_as_written(tmp_path: Path) -> None:
    assert check(tmp_path, ["1", "01"], spec=contract("string")).issues == ()


def test_null_ids_are_not_compared(tmp_path: Path) -> None:
    spec = contract(id_extra={"nullable": True})

    assert check(tmp_path, ["", ""], spec=spec).issues == ()


def test_unparsable_ids_are_not_compared(tmp_path: Path) -> None:
    assert [i.code for i in check(tmp_path, ["a", "a"]).issues] == [C.TYPE_INVALID]


# --- reference set ---


@pytest.mark.parametrize("require_order", [False, True])
def test_matching_reference_passes(tmp_path: Path, require_order: bool) -> None:
    spec = contract(require_order=require_order)

    report = check(tmp_path, ["1", "2", "3"], ["1", "2", "3"], spec)

    assert report.valid
    assert report.issues == ()


def test_reference_ids_compare_after_parsing(tmp_path: Path) -> None:
    assert check(tmp_path, ["01", "+2"], ["1", "02"], ordered()).issues == ()


def test_string_reference_ids_compare_as_written(tmp_path: Path) -> None:
    report = check(tmp_path, ["1"], ["01"], contract("string"))

    assert found(report) == [(C.ID_SET_MISMATCH, "id", (1,), 2)]


@pytest.mark.parametrize(
    ("ids", "reference", "rows", "count"),
    [
        (["1"], ["1", "2"], (), 1),
        (["1", "2"], ["1"], (2,), 1),
        (["1", "4", "5"], ["1", "2", "3"], (2, 3), 4),
        ([], ["1", "2"], (), 2),
        # An unknown ID counts once; its repeat is a duplicate.
        (["1", "9", "9"], ["1"], (2,), 1),
    ],
    ids=["missing", "unexpected", "both", "empty-submission", "repeated-unexpected"],
)
def test_id_set_mismatch(
    tmp_path: Path, ids: list[str], reference: list[str], rows: tuple[int, ...], count: int
) -> None:
    report = check(tmp_path, ids, reference)

    mismatch = [i for i in report.issues if i.code is C.ID_SET_MISMATCH]
    assert [(i.column, i.severity, i.rows, i.count) for i in mismatch] == [
        ("id", "error", rows, count)
    ]
    assert not report.valid


def test_id_set_mismatch_lists_twenty_rows_and_counts_all(tmp_path: Path) -> None:
    report = check(tmp_path, [str(n) for n in range(100, 125)], ["1", "2"])

    (issue,) = report.issues
    assert issue.rows == tuple(range(1, 21))
    assert issue.count == 27


@pytest.mark.parametrize("policy", ["warn", "allow"])
def test_repeated_ids_do_not_change_the_set(tmp_path: Path, policy: str) -> None:
    report = check(tmp_path, ["1", "2", "2"], ["1", "2"], contract(duplicate_ids=policy))

    assert report.valid
    assert [i.code for i in report.issues] == ([C.KEY_DUPLICATE] if policy == "warn" else [])


def test_allowed_duplicates_still_find_a_set_mismatch(tmp_path: Path) -> None:
    report = check(tmp_path, ["1", "1"], ["1", "2"], contract(duplicate_ids="allow"))

    assert found(report) == [(C.ID_SET_MISMATCH, "id", (), 1)]


def test_rejected_submission_ids_are_left_out_of_the_set(tmp_path: Path) -> None:
    report = check(tmp_path, ["1", "bad", "2"], ["1", "2"], ordered())

    assert [i.code for i in report.issues] == [C.TYPE_INVALID]


def test_null_submission_ids_are_left_out_of_the_set(tmp_path: Path) -> None:
    spec = contract(id_extra={"nullable": True})

    assert check(tmp_path, ["1", "", "2"], ["1", "2"], spec).issues == ()


def test_wrong_field_count_rows_are_left_out_of_set_and_order(tmp_path: Path) -> None:
    path = write(tmp_path, "id,p\n1,x\n2\n3,x\n")
    reference = write(tmp_path, table(["1", "3"]), "reference.csv")

    report = validate_submission(path, ordered(), reference=reference)

    assert [i.code for i in report.issues] == [C.ROW_FIELD_COUNT]


def test_set_check_is_skipped_when_the_id_column_is_missing(tmp_path: Path) -> None:
    path = write(tmp_path, "p\nx\n")
    reference = write(tmp_path, table(["1"]), "reference.csv")

    report = validate_submission(path, ordered(), reference=reference)

    assert [i.code for i in report.issues] == [C.COLUMN_MISSING]


def test_stopping_issue_skips_set_and_order_checks(tmp_path: Path) -> None:
    path = write(tmp_path, b"id,p\n2,x\n\xff\n")
    reference = write(tmp_path, table(["1", "2"]), "reference.csv")

    report = validate_submission(path, ordered(), reference=reference)

    assert [i.code for i in report.issues] == [C.ENCODING_INVALID]


def test_missing_submission_file_with_a_good_reference_is_an_issue(tmp_path: Path) -> None:
    reference = write(tmp_path, table(["1"]), "reference.csv")

    report = validate_submission(tmp_path / "absent.csv", contract(), reference=reference)

    assert [i.code for i in report.issues] == [C.FILE_NOT_FOUND]


# --- reference order ---


@pytest.mark.parametrize(
    ("ids", "rows"),
    [
        (["2", "1", "3"], (1, 2)),
        (["1", "3", "2"], (2, 3)),
        (["3", "1", "2"], (1, 2, 3)),
    ],
)
def test_id_order_mismatch(tmp_path: Path, ids: list[str], rows: tuple[int, ...]) -> None:
    report = check(tmp_path, ids, ["1", "2", "3"], ordered())

    (issue,) = report.issues
    assert (issue.code, issue.column, issue.severity) == (C.ID_ORDER_MISMATCH, "id", "error")
    assert (issue.rows, issue.count) == (rows, len(rows))
    assert not report.valid


def test_id_order_mismatch_lists_twenty_rows_and_counts_all(tmp_path: Path) -> None:
    ids = [str(n) for n in range(30)]

    report = check(tmp_path, ids[::-1], ids, ordered())

    (issue,) = report.issues
    assert issue.rows == tuple(range(1, 21))
    assert issue.count == 30


def test_order_is_not_checked_unless_required(tmp_path: Path) -> None:
    assert check(tmp_path, ["2", "1"], ["1", "2"]).issues == ()


@pytest.mark.parametrize(
    "ids", [["2", "1", "9"], ["2"], ["3", "2", "1", "9"]], ids=["swapped", "short", "long"]
)
def test_order_is_skipped_when_the_sets_differ(tmp_path: Path, ids: list[str]) -> None:
    report = check(tmp_path, ids, ["1", "2", "3"], ordered())

    assert [i.code for i in report.issues] == [C.ID_SET_MISMATCH]


@pytest.mark.parametrize(
    ("policy", "codes"),
    [("error", [C.KEY_DUPLICATE]), ("warn", [C.KEY_DUPLICATE]), ("allow", [])],
)
def test_order_is_skipped_when_there_are_duplicates(
    tmp_path: Path, policy: str, codes: list[IssueCode]
) -> None:
    report = check(tmp_path, ["2", "1", "1"], ["1", "2"], ordered(duplicate_ids=policy))

    assert [i.code for i in report.issues] == codes


def test_require_order_without_a_reference_is_an_input_error(tmp_path: Path) -> None:
    with pytest.raises(InputError):
        check(tmp_path, ["1"], spec=ordered())


def test_require_order_without_a_reference_is_refused_before_reading(tmp_path: Path) -> None:
    with pytest.raises(InputError):
        validate_submission(tmp_path / "absent.csv", ordered())


# --- the reference file itself ---


def with_reference(
    tmp_path: Path, content: str | bytes, spec: SubmissionSpec | None = None
) -> ValidationReport:
    path = write(tmp_path, table(["1", "2"]))
    reference = write(tmp_path, content, "reference.csv")
    return validate_submission(path, spec or contract(), reference=reference)


@pytest.mark.parametrize(
    "content",
    [
        b"\xef\xbb\xbfid\r\n1\r\n2\r\n",
        b"feature,id\nz,1\nz,2\n",
        b'note,id\n"a\nb",1\nz,2\n',
        "id,café\n1,\U0001f600\n2,\n".encode(),
        # Only the ID column of the reference has rules.
        b"id,p\n1,\n2,\n",
    ],
    ids=["bom-crlf", "column-order", "quoted-newline", "non-ascii", "nulls-elsewhere"],
)
def test_reference_layout_variants_are_accepted(tmp_path: Path, content: bytes) -> None:
    assert with_reference(tmp_path, content).issues == ()


def test_reference_uses_the_contract_delimiter_and_null_tokens(tmp_path: Path) -> None:
    spec = contract(delimiter=";", null_tokens=["NA"])
    path = write(tmp_path, "id;p\n1;x\n")
    good = write(tmp_path, "id;q\n1;NA\n", "good.csv")
    bad = write(tmp_path, "id;q\nNA;1\n", "bad.csv")

    assert validate_submission(path, spec, reference=good).issues == ()
    with pytest.raises(InputError):
        validate_submission(path, spec, reference=bad)


def test_reference_ids_outside_the_bounds_are_accepted(tmp_path: Path) -> None:
    spec = contract(id_extra={"max": 1})

    report = with_reference(tmp_path, "id\n1\n2\n", spec)

    assert [i.code for i in report.issues] == [C.OUT_OF_RANGE]


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"\n",
        b"id\n",
        b"other\n1\n",
        b"id,id\n1,1\n",
        b"id,p,p\n1,x,x\n",
        b"id\n1\n\n2\n",
        b"id,p\n1\n",
        b"id\nbad\n",
        b"id\n 1\n",
        b"id,p\n,x\n",
        b"id\n1\n1\n",
        b"id\n1\n01\n",
        b"id\n\xff\n",
        b'id\n"1\n',
        b"id\n1\n" + b"9" * 4301 + b"\n",
    ],
    ids=[
        "empty",
        "blank-header",
        "header-only",
        "no-id-column",
        "repeated-id-column",
        "repeated-other-column",
        "blank-line",
        "short-row",
        "unparsable",
        "padded",
        "null",
        "duplicate",
        "duplicate-after-parsing",
        "encoding",
        "quoting",
        "too-many-digits",
    ],
)
def test_bad_reference_is_an_input_error(tmp_path: Path, content: bytes) -> None:
    with pytest.raises(InputError):
        with_reference(tmp_path, content)


@pytest.mark.parametrize("policy", ["warn", "allow"])
def test_reference_must_be_unique_whatever_the_policy(tmp_path: Path, policy: str) -> None:
    with pytest.raises(InputError):
        with_reference(tmp_path, "id\n1\n1\n", contract(duplicate_ids=policy))


def test_reference_ids_must_be_non_null_even_for_a_nullable_id(tmp_path: Path) -> None:
    with pytest.raises(InputError):
        with_reference(tmp_path, "id,p\n,x\n", contract(id_extra={"nullable": True}))


def test_reference_non_finite_ids_follow_the_contract(tmp_path: Path) -> None:
    path = write(tmp_path, table(["nan"]))
    reference = write(tmp_path, table(["NaN"]), "reference.csv")
    allowed = contract("float", id_extra={"allow_non_finite": True})

    assert validate_submission(path, allowed, reference=reference).issues == ()
    with pytest.raises(InputError):
        validate_submission(path, contract("float"), reference=reference)


@pytest.mark.parametrize("name", ["absent.csv", "."])
def test_missing_reference_is_an_input_error(tmp_path: Path, name: str) -> None:
    path = write(tmp_path, table(["1"]))

    with pytest.raises(InputError):
        validate_submission(path, contract(), reference=tmp_path / name)


def test_bad_reference_is_reported_even_if_the_submission_is_missing(tmp_path: Path) -> None:
    with pytest.raises(InputError):
        validate_submission(
            tmp_path / "absent.csv", contract(), reference=tmp_path / "absent-too.csv"
        )


def test_reference_over_the_size_limit_is_an_input_error(tmp_path: Path) -> None:
    path = write(tmp_path, "id,p\n")  # 5 bytes
    reference = write(tmp_path, "id\n1\n2\n", "reference.csv")  # 7 bytes

    validate_submission(path, contract(), reference=reference, limits=CsvLimits(7))
    with pytest.raises(InputError):
        validate_submission(path, contract(), reference=reference, limits=CsvLimits(6))


def test_reference_error_names_the_row_and_does_not_echo_values(tmp_path: Path) -> None:
    secret = "9" * 100_000

    with pytest.raises(InputError) as caught:
        with_reference(tmp_path, f"id\n1\n{secret}\n")

    assert "row 2" in str(caught.value)
    assert len(str(caught.value)) < 1000


# --- determinism and memory ---


def test_same_input_gives_an_identical_report(tmp_path: Path) -> None:
    arguments = (["3", "9", "1", "1", "x"], ["1", "2", "3"], ordered())

    first = check(tmp_path, *arguments).model_dump_json()
    second = check(tmp_path, *arguments).model_dump_json()

    assert first == second


def test_id_memory_does_not_grow_with_value_size(tmp_path: Path) -> None:
    content = "id,p\n" + "".join(f"{n:06d}{'k' * 5000},x\n" for n in range(1000))  # 5 MB
    path = write(tmp_path, content)
    reference = write(tmp_path, content, "reference.csv")
    spec = contract("string", require_order=True)
    tracemalloc.start()
    try:
        report = validate_submission(path, spec, reference=reference)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert report.issues == ()
    assert peak < 1024 * 1024


@pytest.mark.parametrize(
    "content",
    ['id,p\n1,x"y\n2,x\n', 'id,p\n1,x\n2, "x"\n', 'id,p"\n1,x\n2,x\n', 'id\n1\n2"\n'],
    ids=["first-row", "other-column", "header", "id"],
)
def test_reference_with_bad_quoting_is_an_input_error(tmp_path: Path, content: str) -> None:
    with pytest.raises(InputError):
        with_reference(tmp_path, content)
