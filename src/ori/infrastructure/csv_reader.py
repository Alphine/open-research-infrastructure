"""Stream an untrusted CSV file with bounded memory (spec section 5).

Every problem that ends validation is raised as ``CsvStop``, either on entry or while iterating,
after all earlier rows have been delivered.
"""

import csv
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from ori.domain.errors import OriError
from ori.domain.issues import IssueCode

MAX_FILE_BYTES = 1024 * 1024 * 1024
MAX_FIELD_BYTES = 1024 * 1024
# A row has no limit in the spec, but one endless line would otherwise be held in memory whole.
MAX_RECORD_CHARS = 8 * 1024 * 1024

_UTF8_MAX_BYTES = 4


@dataclass(frozen=True)
class CsvLimits:
    """Size limits. Injected so that boundaries can be tested with small files."""

    max_file_bytes: int = MAX_FILE_BYTES
    max_field_bytes: int = MAX_FIELD_BYTES
    max_record_chars: int = MAX_RECORD_CHARS


class CsvStop(OriError):
    """A problem that ends validation of the file."""

    def __init__(self, code: IssueCode, message: str | None = None) -> None:
        super().__init__(message or code.value)
        self.code = code
        # None selects the default message of the code. Never holds file content.
        self.message = message


def _unreadable() -> CsvStop:
    return CsvStop(IssueCode.FILE_NOT_FOUND, "file cannot be read")


class _Lines:
    """Lines of the file, checked before the csv module sees them."""

    def __init__(self, handle: TextIO, delimiter: str, max_record_chars: int) -> None:
        self._handle = handle
        self._delimiter = delimiter
        # Whether the next line starts inside a quoted field.
        self._quoted = False
        self._max = max_record_chars
        self._start = True
        # Characters in the current record; the row loop resets it.
        self.used = 0

    def __iter__(self) -> "_Lines":
        return self

    def __next__(self) -> str:
        try:
            line = self._handle.readline(self._max - self.used + 1)
        except OSError as error:
            raise _unreadable() from error
        if self._start:
            self._start = False
            # Not "utf-8-sig": that codec silently drops a file holding half a mark.
            line = line.removeprefix("﻿")
        if not line:
            raise StopIteration
        self.used += len(line)
        # Invalid bytes were decoded to lone surrogates, which valid UTF-8 never produces.
        # Decoding strictly would fail a whole buffer early and lose the rows before it.
        if not line.isascii():
            try:
                line.encode("utf-8")
            except UnicodeEncodeError as error:
                raise CsvStop(IssueCode.ENCODING_INVALID) from error
        if self.used > self._max:
            raise CsvStop(IssueCode.CSV_MALFORMED, f"row longer than {self._max} characters")
        if "\x00" in line:
            raise CsvStop(IssueCode.CSV_MALFORMED, "file contains a NUL character")
        if '"' in line:
            self._check_quotes(line)
        return line

    def _check_quotes(self, line: str) -> None:
        """Refuse a quote in an unquoted field, which csv's strict mode takes as text.

        Text after a closing quote and an unclosed field are left to the csv module.
        """
        quoted = self._quoted
        at = line.find('"')
        while at != -1:
            if not quoted:
                # Outside quotes, a line start or a delimiter is where a field starts.
                if at and line[at - 1] != self._delimiter:
                    raise CsvStop(IssueCode.CSV_MALFORMED)
                quoted = True
            elif line.startswith('"', at + 1):
                at += 1  # a doubled quote stands for one
            else:
                quoted = False
            at = line.find('"', at + 1)
        self._quoted = quoted


def _rows(handle: TextIO, delimiter: str, limits: CsvLimits) -> Iterator[list[str]]:
    lines = _Lines(handle, delimiter, limits.max_record_chars)
    reader = csv.reader(lines, delimiter=delimiter, strict=True)
    max_bytes = limits.max_field_bytes
    while True:
        lines.used = 0
        # The csv limit is global to the process, so it is held only while parsing one row.
        # It counts characters, which never outnumber bytes.
        previous = csv.field_size_limit(max_bytes)
        try:
            row = next(reader)
        except StopIteration:
            return
        except csv.Error as error:
            raise CsvStop(IssueCode.CSV_MALFORMED) from error
        finally:
            csv.field_size_limit(previous)
        # Only a long record can hold a field that is over the limit in bytes.
        if lines.used > max_bytes // _UTF8_MAX_BYTES and any(
            len(field.encode("utf-8")) > max_bytes for field in row
        ):
            raise CsvStop(IssueCode.CSV_MALFORMED)
        yield row


@contextmanager
def open_csv(path: Path, *, delimiter: str, limits: CsvLimits) -> Iterator[Iterator[list[str]]]:
    """Open ``path`` and yield its records, the header included. A blank line is ``[]``."""
    try:
        # Checked before opening: opening a pipe would block.
        info = path.stat()
    except (OSError, ValueError) as error:
        raise CsvStop(IssueCode.FILE_NOT_FOUND) from error
    if not stat.S_ISREG(info.st_mode):
        raise CsvStop(IssueCode.FILE_NOT_FOUND)
    if info.st_size > limits.max_file_bytes:
        raise CsvStop(IssueCode.FILE_TOO_LARGE)
    try:
        handle = path.open("r", encoding="utf-8", errors="surrogateescape", newline="")
    except OSError as error:
        raise _unreadable() from error
    with handle:
        yield _rows(handle, delimiter, limits)
