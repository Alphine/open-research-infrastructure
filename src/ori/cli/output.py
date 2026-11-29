"""Everything ORI prints. Text from files, paths, and arguments is untrusted."""

import errno
import json
import os
import sys
import unicodedata
from collections.abc import Iterable, Mapping
from typing import TextIO

import typer

from ori.domain.issues import ValidationReport, escape_surrogates

# Controls, invisible format characters such as bidi overrides, surrogates, line separators.
_UNSAFE = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})
_SPACING = str.maketrans("\t\r\n", "   ")


def clean(text: str) -> str:
    """Return ``text`` as one line that cannot control a terminal."""
    spaced = escape_surrogates(text).translate(_SPACING)
    return "".join(char for char in spaced if unicodedata.category(char) not in _UNSAFE)


def is_closed_pipe(error: OSError, *, platform: str = sys.platform) -> bool:
    """Tell whether writing failed because the reader of the pipe has gone."""
    # Windows reports EINVAL for this; elsewhere EINVAL is a real failure.
    return error.errno == errno.EPIPE or (platform == "win32" and error.errno == errno.EINVAL)


def discard(stream: TextIO) -> None:
    """Point a stream whose reader has gone at the null device.

    Without this, Python fails again when it flushes at exit and prints about it.
    """
    try:
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, stream.fileno())
        os.close(null)
    except (OSError, ValueError):
        # No file descriptor to redirect; there is nowhere left to report this.
        return


def _encodable(text: str, encoding: str) -> str:
    return text.encode(encoding, "backslashreplace").decode(encoding)


def printable(text: str) -> str:
    """Return ``text`` as ``emit`` will write it to standard output."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return _encodable(clean(text), encoding)


def width(text: str) -> int:
    """Return how many terminal cells ``text`` takes."""
    return sum(
        0
        if unicodedata.category(char) in ("Mn", "Me")
        else 2
        if unicodedata.east_asian_width(char) in ("W", "F")
        else 1
        for char in text
    )


def emit(lines: Iterable[str], *, err: bool = False) -> None:
    """Print lines, cleaned and limited to what the stream's encoding can represent.

    A reader that closed the pipe, or a stream that was never open, is not an error: the exit
    code still tells the result.
    """
    # Python sets a standard stream to None when its descriptor is closed at start.
    stream: TextIO | None = sys.stderr if err else sys.stdout
    if stream is None:
        return
    encoding = stream.encoding or "utf-8"
    text = "\n".join(clean(line) for line in lines)
    try:
        typer.echo(_encodable(text, encoding), err=err)
    except OSError as error:
        if not is_closed_pipe(error):
            raise
        discard(stream)


def emit_json(document: Mapping[str, object]) -> None:
    """Print one JSON document as ASCII, so that any console can carry it unchanged."""
    # json escapes every other control character itself, but leaves DEL as it is.
    emit([json.dumps(document).replace("\x7f", "\\u007f")])


def report_lines(report: ValidationReport) -> list[str]:
    """Return the human form of a report."""
    status = "VALID" if report.valid else "INVALID"
    lines = [f"{status} {report.kind}: {report.file}", f"Rows checked: {report.rows_checked}"]
    for issue in report.issues:
        column = ""
        if issue.column is not None:
            # Quoted, so that an empty name shows and a name cannot pose as the message.
            column = f" column {json.dumps(clean(issue.column), ensure_ascii=False)}"
        detail = f"count {issue.count}"
        if issue.rows:
            more = ", ..." if issue.count > len(issue.rows) else ""
            detail += f"; rows {', '.join(str(row) for row in issue.rows)}{more}"
        lines.append(f"  {issue.severity} {issue.code}{column}: {issue.message} [{detail}]")
    return lines
