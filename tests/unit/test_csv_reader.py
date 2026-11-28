"""Streaming CSV reading: encoding, quoting, and limits (spec section 5)."""

import contextlib
import csv
import tracemalloc
from pathlib import Path

import pytest

from ori.domain.issues import IssueCode
from ori.infrastructure.csv_reader import (
    MAX_FIELD_BYTES,
    MAX_FILE_BYTES,
    MAX_RECORD_CHARS,
    CsvLimits,
    CsvStop,
    open_csv,
)

MIB = 1024 * 1024


def write(tmp_path: Path, content: str | bytes, name: str = "data.csv") -> Path:
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def read(path: Path, limits: CsvLimits | None = None, delimiter: str = ",") -> list[list[str]]:
    with open_csv(path, delimiter=delimiter, limits=limits or CsvLimits()) as rows:
        return list(rows)


def read_until_stop(
    path: Path, limits: CsvLimits | None = None
) -> tuple[list[list[str]], IssueCode]:
    """Return the rows yielded before the stopping problem, and its code."""
    seen: list[list[str]] = []
    with (
        pytest.raises(CsvStop) as caught,
        open_csv(path, delimiter=",", limits=limits or CsvLimits()) as rows,
    ):
        for row in rows:
            seen.append(row)
    return seen, caught.value.code


def test_default_limits_match_spec() -> None:
    assert MAX_FILE_BYTES == 1024 * MIB
    assert MAX_FIELD_BYTES == MIB
    assert MAX_RECORD_CHARS == 8 * MIB
    assert CsvLimits() == CsvLimits(MAX_FILE_BYTES, MAX_FIELD_BYTES, MAX_RECORD_CHARS)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"a,b\n1,2\n", [["a", "b"], ["1", "2"]]),
        (b"a,b\r\n1,2\r\n", [["a", "b"], ["1", "2"]]),
        (b"a,b\r1,2\r", [["a", "b"], ["1", "2"]]),
        (b"a,b\n1,2", [["a", "b"], ["1", "2"]]),
        (b"\xef\xbb\xbfa,b\n1,2\n", [["a", "b"], ["1", "2"]]),
        (b'\xef\xbb\xbf"a",b\n', [["a", "b"]]),
        # Only the first byte order mark is a mark.
        (b"\xef\xbb\xbf\xef\xbb\xbfa\n", [["﻿a"]]),
        ("n\ncafé\n\U0001f600\n".encode(), [["n"], ["café"], ["\U0001f600"]]),
        (b'a\n"x\ny"\n', [["a"], ["x\ny"]]),
        (b'a\r\n"x\r\ny"\r\n', [["a"], ["x\r\ny"]]),
        (b'a\n"say ""hi"", ok"\n', [["a"], ['say "hi", ok']]),
        (b'a\n\n""\n', [["a"], [], [""]]),
        (b"", []),
        (b"\xef\xbb\xbf", []),
        (b"\n", [[]]),
    ],
)
def test_read_valid_content(tmp_path: Path, content: bytes, expected: list[list[str]]) -> None:
    assert read(write(tmp_path, content)) == expected


def test_read_uses_the_given_delimiter(tmp_path: Path) -> None:
    assert read(write(tmp_path, "a;b\n1,5;2\n"), delimiter=";") == [["a", "b"], ["1,5", "2"]]


@pytest.mark.parametrize(
    "content",
    [
        b'a\n"x"y\n',
        b'a\n"unterminated\n',
        b'a\n"unterminated',
        b"a\nx\x00y\n",
        # UTF-16 without a mark is valid UTF-8 full of NULs.
        "a\n1\n".encode("utf-16-le"),
    ],
    ids=["text-after-quote", "unterminated", "unterminated-eof", "nul", "utf-16-le"],
)
def test_read_stops_on_malformed_csv(tmp_path: Path, content: bytes) -> None:
    _, code = read_until_stop(write(tmp_path, content))

    assert code is IssueCode.CSV_MALFORMED


@pytest.mark.parametrize(
    "content",
    [
        b"a\ncaf\xe9\n",
        b"a\n\xff\n",
        # A multi-byte character cut off by the end of the file.
        b"a\n\xe2\x82",
        # An encoded surrogate is not UTF-8.
        b"a\n\xed\xa0\x80\n",
        # Half a byte order mark.
        b"\xef\xbb",
        b'a\n"x\n\xff"\n',
        "﻿a\n".encode("utf-16"),
    ],
    ids=["latin-1", "stray-byte", "truncated", "surrogate", "half-bom", "quoted", "utf-16"],
)
def test_read_stops_on_invalid_utf8(tmp_path: Path, content: bytes) -> None:
    _, code = read_until_stop(write(tmp_path, content))

    assert code is IssueCode.ENCODING_INVALID


# Far past any read-ahead buffer, the rows before the bad one must all be delivered.
@pytest.mark.parametrize("good_rows", [0, 1, 5000])
@pytest.mark.parametrize(
    ("bad", "code"),
    [
        (b"\xff\n", IssueCode.ENCODING_INVALID),
        (b'"x"y\n', IssueCode.CSV_MALFORMED),
    ],
)
def test_read_yields_every_row_before_the_problem(
    tmp_path: Path, good_rows: int, bad: bytes, code: IssueCode
) -> None:
    path = write(tmp_path, b"a\n" + b"1\n" * good_rows + bad + b"2\n")

    seen, found = read_until_stop(path)

    assert found is code
    assert len(seen) == good_rows + 1


@pytest.mark.parametrize(
    "field",
    ["x" * MIB, "é" * (MIB // 2), "\U0001f600" * (MIB // 4)],
    ids=["ascii", "two-byte", "four-byte"],
)
@pytest.mark.parametrize("quoted", [False, True])
def test_read_accepts_a_field_of_exactly_the_limit(
    tmp_path: Path, field: str, quoted: bool
) -> None:
    text = f'"{field}"' if quoted else field

    assert read(write(tmp_path, f"a\n{text}\n"))[1] == [field]


@pytest.mark.parametrize(
    "field",
    ["x" * (MIB + 1), "é" * (MIB // 2) + "x", "\U0001f600" * (MIB // 4) + "x"],
    ids=["ascii", "two-byte", "four-byte"],
)
def test_read_stops_on_a_field_over_the_limit_in_bytes(tmp_path: Path, field: str) -> None:
    seen, code = read_until_stop(write(tmp_path, f"a\n1\n{field}\n"))

    assert code is IssueCode.CSV_MALFORMED
    assert seen == [["a"], ["1"]]


@pytest.mark.parametrize("content", ["a\n1\n", "a\n" + "x" * 11 + "\n"], ids=["ok", "stopped"])
def test_read_restores_the_global_field_size_limit(tmp_path: Path, content: str) -> None:
    before = csv.field_size_limit()
    csv.field_size_limit(7)
    try:
        with contextlib.suppress(CsvStop):
            read(write(tmp_path, content), CsvLimits(max_field_bytes=10))
        assert csv.field_size_limit() == 7
    finally:
        csv.field_size_limit(before)


def test_read_ignores_a_smaller_global_field_size_limit(tmp_path: Path) -> None:
    before = csv.field_size_limit(3)
    try:
        assert read(write(tmp_path, "a\nabcdefgh\n"))[1] == ["abcdefgh"]
    finally:
        csv.field_size_limit(before)


# "ab,cd\n" is six characters.
@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("ab,cd\n", [["ab", "cd"]]),
        ("ab,cd\nef,gh\nij,kl\n", [["ab", "cd"], ["ef", "gh"], ["ij", "kl"]]),
        ('"a\nb"\n', [["a\nb"]]),
    ],
    ids=["exact", "limit-is-per-row", "multi-line-exact"],
)
def test_read_accepts_rows_within_the_row_limit(
    tmp_path: Path, content: str, expected: list[list[str]]
) -> None:
    assert read(write(tmp_path, content), CsvLimits(max_record_chars=6)) == expected


@pytest.mark.parametrize(
    "content",
    ["abc,de\n", '"a\nbcd"\n', ",,,,,,,,,,,,"],
    ids=["one-over", "multi-line", "many-fields"],
)
def test_read_stops_on_a_row_over_the_row_limit(tmp_path: Path, content: str) -> None:
    _, code = read_until_stop(write(tmp_path, content), CsvLimits(max_record_chars=6))

    assert code is IssueCode.CSV_MALFORMED


def test_read_does_not_load_a_huge_line_into_memory(tmp_path: Path) -> None:
    path = write(tmp_path, "a\n" + "," * (4 * MIB))
    tracemalloc.start()
    try:
        _, code = read_until_stop(path, CsvLimits(max_record_chars=1000))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert code is IssueCode.CSV_MALFORMED
    assert peak < MIB


def test_read_streams_rows_with_bounded_memory(tmp_path: Path) -> None:
    path = write(tmp_path, "a,b\n" + "0123456789,0123456789\n" * 200_000)  # about 4 MiB
    tracemalloc.start()
    try:
        with open_csv(path, delimiter=",", limits=CsvLimits()) as rows:
            count = sum(1 for _ in rows)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert count == 200_001
    assert peak < MIB


@pytest.mark.parametrize("size", [9, 10])
def test_read_accepts_a_file_up_to_the_size_limit(tmp_path: Path, size: int) -> None:
    path = write(tmp_path, "a" * (size - 1) + "\n")

    assert read(path, CsvLimits(max_file_bytes=10)) == [["a" * (size - 1)]]


def test_read_stops_on_a_file_over_the_size_limit(tmp_path: Path) -> None:
    path = write(tmp_path, "a" * 10 + "\n")

    seen, code = read_until_stop(path, CsvLimits(max_file_bytes=10))

    assert code is IssueCode.FILE_TOO_LARGE
    assert seen == []


@pytest.mark.parametrize("name", ["absent.csv", ".", "nul\x00.csv"])
def test_read_stops_on_a_path_that_is_not_a_regular_file(tmp_path: Path, name: str) -> None:
    _, code = read_until_stop(tmp_path / name)

    assert code is IssueCode.FILE_NOT_FOUND


def test_read_stops_on_a_file_that_cannot_be_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write(tmp_path, "a\n")

    def refuse(*args: object, **kwargs: object) -> None:
        raise PermissionError("locked")

    monkeypatch.setattr(Path, "open", refuse)

    _, code = read_until_stop(path)

    assert code is IssueCode.FILE_NOT_FOUND


def test_read_stops_on_a_failure_while_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write(tmp_path, "a\n")

    class Broken:
        def readline(self, size: int) -> str:
            raise OSError("device gone")

        def close(self) -> None:
            pass

        def __enter__(self) -> "Broken":
            return self

        def __exit__(self, *args: object) -> None:
            pass

    monkeypatch.setattr(Path, "open", lambda *args, **kwargs: Broken())

    _, code = read_until_stop(path)

    assert code is IssueCode.FILE_NOT_FOUND


def test_open_csv_does_not_swallow_the_callers_errors(tmp_path: Path) -> None:
    path = write(tmp_path, "a\n")

    with pytest.raises(OSError, match="mine"), open_csv(path, delimiter=",", limits=CsvLimits()):
        raise OSError("mine")


def test_byte_order_mark_does_not_count_toward_the_row_limit(tmp_path: Path) -> None:
    path = write(tmp_path, b"\xef\xbb\xbfab,cd\nef,gh\n")

    assert read(path, CsvLimits(max_record_chars=6)) == [["ab", "cd"], ["ef", "gh"]]


# Rows of 7 characters put CR and LF on both sides of every read buffer boundary.
def test_read_never_splits_a_crlf_across_buffers(tmp_path: Path) -> None:
    path = write(tmp_path, b"abcde\r\n" * 20_000)

    assert read(path) == [["abcde"]] * 20_000


# A quote may only open a field, or appear inside a quoted one (doubled, or closing it).
@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b'"a","b"\n', [["a", "b"]]),
        (b'1,""\n"",2\n', [["1", ""], ["", "2"]]),
        (b'""""\n', [['"']]),
        (b'"x""",""""""\n', [['x"', '""']]),
        (b'"a,""b",c\n', [['a,"b', "c"]]),
        (b'a,"b\n""c""\nd",e\nf,g,h\n', [["a", 'b\n"c"\nd', "e"], ["f", "g", "h"]]),
        (b'"x\r\n,""",y\r\n"z",w\r\n', [['x\r\n,"', "y"], ["z", "w"]]),
        (b'"x\ry",z\r"w",v\r', [["x\ry", "z"], ["w", "v"]]),
        (b'\xef\xbb\xbf"a","b"\n', [["a", "b"]]),
        (b'a,"b"', [["a", "b"]]),
    ],
)
def test_read_accepts_well_formed_quoting(
    tmp_path: Path, content: bytes, expected: list[list[str]]
) -> None:
    assert read(write(tmp_path, content)) == expected


@pytest.mark.parametrize("delimiter", [";", "\t", " ", "|", "§"])
def test_read_accepts_a_quoted_field_after_the_configured_delimiter(
    tmp_path: Path, delimiter: str
) -> None:
    path = write(tmp_path, f'"a"{delimiter}"b{delimiter}c"{delimiter}d\n')

    assert read(path, delimiter=delimiter) == [["a", f"b{delimiter}c", "d"]]


@pytest.mark.parametrize(
    "line",
    [
        b'1,x"y\n',
        b'1, "x"\n',
        b'1,a"\n',
        b'x"y,1\n',
        b' "x",1\n',
        b'1,a""\n',
        b'1,a""b\n',
        b'"a",b"\n',
        b'"a""",b"c"\n',
        b'1,x"y\r\n',
        b'1,x"y\r',
        b'1,x"y',
        # The bad quote is on the line that closes an earlier quoted field.
        b'"x\ny",z"w\n',
        b'"x\n""y",z,w"\n',
    ],
)
def test_read_stops_on_a_quote_in_an_unquoted_field(tmp_path: Path, line: bytes) -> None:
    seen, code = read_until_stop(write(tmp_path, b"a,b\n1,2\n" + line))

    assert code is IssueCode.CSV_MALFORMED
    assert seen == [["a", "b"], ["1", "2"]]


@pytest.mark.parametrize(
    "content",
    [b'a"\n', b'id, "p"\n', b'\xef\xbb\xbfa"b\n', b'\xef\xbb\xbf "a"\n'],
)
def test_read_stops_on_a_bad_quote_in_the_header(tmp_path: Path, content: bytes) -> None:
    seen, code = read_until_stop(write(tmp_path, content))

    assert code is IssueCode.CSV_MALFORMED
    assert seen == []


# A comma does not start a field when the delimiter is something else.
def test_read_stops_on_a_quote_after_a_character_that_is_not_the_delimiter(tmp_path: Path) -> None:
    path = write(tmp_path, 'a,"b"\n')

    with pytest.raises(CsvStop):
        read(path, delimiter=";")


def test_read_finds_a_bad_quote_far_into_the_file(tmp_path: Path) -> None:
    path = write(tmp_path, "a\n" + '"q"\n' * 5000 + 'x"\n')

    seen, code = read_until_stop(path)

    assert code is IssueCode.CSV_MALFORMED
    assert len(seen) == 5001
