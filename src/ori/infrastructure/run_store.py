"""Run records on disk (spec section 6). One writer at a time is assumed.

``run.json`` is written atomically. ``external.jsonl`` is only ever appended to. Whatever is read
back is untrusted.
"""

import json
import os
import secrets
import stat
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar

from pydantic import ValidationError

from ori.domain.errors import InputError, RunStoreError
from ori.domain.runs import (
    NOT_CAPTURED,
    Annotation,
    RunRecord,
    format_timestamp,
    is_run_id,
)

RUN_FILE = "run.json"
EXTERNAL_FILE = "external.jsonl"

# Far above what ORI writes: a record holds at most a name and a note.
MAX_RECORD_BYTES = 64 * 1024
MAX_LINE_BYTES = 1024 * 1024
MAX_EXTERNAL_BYTES = 16 * 1024 * 1024
# A file of nothing but bad lines must not fill the memory with complaints.
MAX_BAD_LINES = 20
# An annotation with all its fields is longer than this. Shorter lines are refused unparsed,
# which keeps a file of millions of them from taking minutes.
MIN_LINE_BYTES = 100

_ID_ATTEMPTS = 100
# Seconds to wait between attempts; sync and antivirus tools lock files for a moment.
_BACKOFF = (0.05, 0.1, 0.2, 0.4)
# Absent on some systems. O_NONBLOCK keeps a pipe swapped in for a file from hanging ORI.
_SAFE_OPEN = (
    getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
)

Clock = Callable[[], datetime]
# Given a number of bytes, returns twice as many lowercase hex digits.
NewHex = Callable[[int], str]

_Result = TypeVar("_Result")
_Model = TypeVar("_Model", RunRecord, Annotation)


@dataclass(frozen=True)
class SkippedRun:
    """A subdirectory of the runs directory that is not a valid run."""

    name: str
    reason: str


@dataclass(frozen=True)
class BadLine:
    """A line of ``external.jsonl`` that cannot be parsed."""

    line: int
    reason: str


class _Invalid(Exception):
    """Why some bytes are not the document expected. Never holds their content."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    document = dict(pairs)
    if len(document) != len(pairs):
        raise _Invalid("a key is repeated")
    return document


def _no_constants(name: str) -> object:
    raise _Invalid("NaN and Infinity are not JSON")


def _parse(data: bytes, model: type[_Model]) -> _Model:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise _Invalid("not valid UTF-8") from error
    try:
        document = json.loads(text, object_pairs_hook=_unique_keys, parse_constant=_no_constants)
    except (ValueError, RecursionError) as error:
        raise _Invalid("not valid JSON") from error
    if not isinstance(document, dict):
        raise _Invalid("not a JSON object")
    if document.get("schema_version") != "1.0":
        raise _Invalid("unknown schema_version")
    try:
        return model.model_validate(document)
    except ValidationError as error:
        raise _Invalid("does not match the schema") from error


def _serialize(document: RunRecord | Annotation) -> bytes:
    # One line: JSON escapes every line feed inside a string.
    text = json.dumps(document.model_dump(mode="json"), ensure_ascii=False, allow_nan=False)
    return (text + "\n").encode("utf-8")


def _failed(path: Path, error: OSError) -> RunStoreError:
    return RunStoreError(f"{path}: {error.strerror or type(error).__name__}")


def _write_all(descriptor: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(descriptor, view) :]


class RunStore:
    """The runs under one directory.

    Every method takes only a well-formed run ID, and checks it before touching the file system.
    """

    def __init__(
        self,
        root: Path,
        *,
        clock: Clock = _utc_now,
        new_hex: NewHex = secrets.token_hex,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._root = root
        self._clock = clock
        self._new_hex = new_hex
        self._sleep = sleep

    def register(self, name: str, note: str | None) -> RunRecord:
        """Create a run that ORI did not execute. Only this creates the runs directory."""
        moment = self._clock()
        registered_at = format_timestamp(moment)
        try:
            # Windows can refuse to create a directory through a junction, so resolve first.
            root = Path(os.path.realpath(self._root))
            root.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise _failed(self._root, error) from error
        run_id = self._create_run_directory(root, moment.astimezone(UTC))
        directory = root / run_id
        written = False
        try:
            record = RunRecord(
                schema_version="1.0",
                run_id=run_id,
                origin="registered",
                status="unknown",
                name=name,
                note=note,
                registered_at=registered_at,
                not_captured=NOT_CAPTURED,
            )
            self._write_atomically(directory / RUN_FILE, _serialize(record))
            written = True
        finally:
            if not written:
                # Removes the directory only if it is empty.
                with suppress(OSError):
                    directory.rmdir()
        return record

    def load(self, run_id: str) -> RunRecord:
        """Read one record. An unknown run is an ``InputError``, a bad one a ``RunStoreError``."""
        path = self._run_directory(run_id) / RUN_FILE
        data = self._read(path, MAX_RECORD_BYTES)
        if data is None:
            raise RunStoreError(f"{path}: file is missing")
        try:
            record = _parse(data, RunRecord)
        except _Invalid as error:
            raise RunStoreError(f"{path}: {error}") from error
        if record.run_id != run_id:
            raise RunStoreError(f"{path}: run_id does not match its directory")
        return record

    def list_runs(self) -> tuple[list[RunRecord], list[SkippedRun]]:
        """Return the valid runs, newest first, and the subdirectories that were skipped."""
        records: list[RunRecord] = []
        skipped: list[SkippedRun] = []
        if not self._root_exists():
            return records, skipped
        try:
            with os.scandir(self._root) as entries:
                found = sorted(entries, key=lambda entry: entry.name)
        except OSError as error:
            raise _failed(self._root, error) from error
        for entry in found:
            try:
                if not entry.is_dir():
                    continue
                if not is_run_id(entry.name):
                    skipped.append(SkippedRun(entry.name, "name is not a run ID"))
                    continue
                records.append(self.load(entry.name))
            except (OSError, InputError, RunStoreError) as error:
                skipped.append(SkippedRun(entry.name, str(error)))
        # Timestamps have one fixed form, so their order as text is their order in time.
        records.sort(key=lambda record: (record.registered_at, record.run_id), reverse=True)
        return records, skipped

    def annotate(
        self,
        run_id: str,
        *,
        source: str,
        metrics: Mapping[str, float],
        observed_at: datetime | None,
        note: str | None,
    ) -> Annotation:
        """Append one annotation to a valid run. Nothing already written changes."""
        # Reading the record proves that the run exists and is sound.
        self.load(run_id)
        annotation = Annotation(
            schema_version="1.0",
            annotation_id=self._new_hex(4),
            recorded_at=format_timestamp(self._clock()),
            source=source,
            metrics=dict(metrics),
            observed_at=None if observed_at is None else format_timestamp(observed_at),
            note=note,
        )
        line = _serialize(annotation)
        if len(line) > MAX_LINE_BYTES:
            raise InputError("the annotation is too large; use fewer metrics")
        self._append(self._root / run_id / EXTERNAL_FILE, line)
        return annotation

    def read_annotations(self, run_id: str) -> tuple[list[Annotation], list[BadLine]]:
        """Return the annotations in file order, and the first lines that cannot be parsed."""
        path = self._run_directory(run_id) / EXTERNAL_FILE
        data = self._read(path, MAX_EXTERNAL_BYTES)
        annotations: list[Annotation] = []
        problems: list[BadLine] = []
        if data is None:
            return annotations, problems
        lines = data.split(b"\n")
        if lines[-1] == b"":
            del lines[-1]
        for number, line in enumerate(lines, start=1):
            if len(line) < MIN_LINE_BYTES:
                if len(problems) < MAX_BAD_LINES:
                    problems.append(BadLine(number, "too short to be an annotation"))
                continue
            try:
                if len(line) >= MAX_LINE_BYTES:
                    raise _Invalid("line is too long")
                annotations.append(_parse(line, Annotation))
            except _Invalid as error:
                if len(problems) < MAX_BAD_LINES:
                    problems.append(BadLine(number, str(error)))
        return annotations, problems

    def _root_exists(self) -> bool:
        try:
            info = self._root.stat()
        except FileNotFoundError:
            return False
        except OSError as error:
            raise _failed(self._root, error) from error
        if not stat.S_ISDIR(info.st_mode):
            raise RunStoreError(f"{self._root}: not a directory")
        return True

    def _run_directory(self, run_id: str) -> Path:
        """Return the directory of an existing run, confirmed to lie in the runs directory."""
        if not is_run_id(run_id):
            raise InputError(f"not a run ID: {run_id[:80]!r}")
        unknown = InputError(f"unknown run: {run_id}")
        if not self._root_exists():
            raise unknown
        path = self._root / run_id
        try:
            info = os.lstat(path)
            # Follows symbolic links and Windows junctions, so a redirected directory shows.
            real = Path(os.path.realpath(path))
            root = os.path.realpath(self._root)
        except FileNotFoundError as error:
            raise unknown from error
        except OSError as error:
            raise _failed(path, error) from error
        inside = os.path.normcase(real.parent) == os.path.normcase(root) and real.name == run_id
        if not stat.S_ISDIR(info.st_mode) or not inside:
            raise RunStoreError(f"{path}: not a directory, or a link")
        return path

    def _create_run_directory(self, root: Path, moment: datetime) -> str:
        stamp = (
            f"{moment.year:04d}{moment.month:02d}{moment.day:02d}T"
            f"{moment.hour:02d}{moment.minute:02d}{moment.second:02d}Z"
        )
        for _ in range(_ID_ATTEMPTS):
            run_id = f"{stamp}-{self._new_hex(3)}"
            if not is_run_id(run_id):
                raise ValueError("the ID generator did not return hex digits")
            path = root / run_id
            try:
                path.mkdir()
            except OSError as error:
                # Only a name that is really taken is a collision.
                if isinstance(error, FileExistsError) and os.path.lexists(path):
                    continue
                raise _failed(path, error) from error
            return run_id
        raise RunStoreError(f"{self._root}: no free run ID")

    def _retry(self, action: Callable[[], _Result]) -> _Result:
        for pause in _BACKOFF:
            try:
                return action()
            except PermissionError:
                self._sleep(pause)
        return action()

    def _write_atomically(self, path: Path, data: bytes) -> None:
        temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
        try:
            descriptor = os.open(
                temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _SAFE_OPEN, 0o666
            )
            try:
                _write_all(descriptor, data)
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            self._retry(lambda: temporary.replace(path))
        except OSError as error:
            raise _failed(path, error) from error
        finally:
            # Gone already after a successful replace.
            with suppress(OSError):
                temporary.unlink()

    def _regular_file_exists(self, path: Path) -> bool:
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return False
        except OSError as error:
            raise _failed(path, error) from error
        if not stat.S_ISREG(info.st_mode):
            raise RunStoreError(f"{path}: not a regular file")
        return True

    def _read(self, path: Path, limit: int) -> bytes | None:
        """Return the content of a regular file of at most ``limit`` bytes, or None if absent."""
        if not self._regular_file_exists(path):
            return None
        try:
            descriptor = self._retry(lambda: os.open(path, os.O_RDONLY | _SAFE_OPEN))
            with os.fdopen(descriptor, "rb") as handle:
                data = handle.read(limit + 1)
        except OSError as error:
            raise _failed(path, error) from error
        if len(data) > limit:
            raise RunStoreError(f"{path}: file is too large")
        return data

    def _append(self, path: Path, line: bytes) -> None:
        self._regular_file_exists(path)
        flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | _SAFE_OPEN
        try:
            # Only opening is retried: writing twice could record the annotation twice.
            descriptor = self._retry(lambda: os.open(path, flags, 0o666))
            try:
                size = os.fstat(descriptor).st_size
                if size:
                    os.lseek(descriptor, size - 1, os.SEEK_SET)
                    # An earlier write was cut short: keep its remains on their own line.
                    if os.read(descriptor, 1) != b"\n":
                        line = b"\n" + line
                if size + len(line) > MAX_EXTERNAL_BYTES:
                    raise RunStoreError(f"{path}: file would become too large")
                _write_all(descriptor, line)
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        except OSError as error:
            raise _failed(path, error) from error
