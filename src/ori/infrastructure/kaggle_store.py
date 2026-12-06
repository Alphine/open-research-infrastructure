"""The leaderboard snapshot and the quota ledger on disk (Kaggle spec sections 2 and 4).

``quota.json`` is written atomically. ``submissions.jsonl`` is only ever appended to. Whatever is
read back is untrusted. One writer at a time is assumed.
"""

import hashlib
import json
import math
import os
import secrets
import stat
from contextlib import suppress
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from ori.domain.errors import DataError, InputError, RunStoreError
from ori.domain.issues import IssueCode
from ori.domain.kaggle import Quota, SubmissionRecord, check_slug
from ori.domain.values import parse_float
from ori.infrastructure.csv_reader import CsvLimits, CsvStop, open_csv

QUOTA_FILE = "quota.json"
LEDGER_FILE = "submissions.jsonl"
MAX_QUOTA_BYTES = 64 * 1024
MAX_LEDGER_BYTES = 16 * 1024 * 1024
MAX_LINE_BYTES = 64 * 1024
MAX_BAD_LINES = 20
_CHUNK = 1024 * 1024
_SAFE_OPEN = (
    getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
)

_Model = TypeVar("_Model", bound=BaseModel)


class _Invalid(Exception):
    """Why some bytes are not the document expected. Never holds their content."""


def _fail(path: Path, error: OSError) -> RunStoreError:
    return RunStoreError(f"{path}: {error.strerror or type(error).__name__}")


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    document = dict(pairs)
    if len(document) != len(pairs):
        raise _Invalid("a key is repeated")
    return document


def _no_constants(name: str) -> object:
    raise _Invalid("NaN and Infinity are not JSON")


def _parse(data: bytes, model: type[_Model]) -> _Model:
    try:
        document = json.loads(
            data.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_no_constants
        )
    except (ValueError, RecursionError) as error:
        raise _Invalid("not valid JSON") from error
    if not isinstance(document, dict):
        raise _Invalid("not a JSON object")
    try:
        return model.model_validate(document)
    except ValidationError as error:
        raise _Invalid("does not match the schema") from error


def _serialize(document: BaseModel, *, indent: bool) -> bytes:
    text = json.dumps(
        document.model_dump(mode="json"),
        ensure_ascii=False,
        allow_nan=False,
        indent=2 if indent else None,
    )
    return (text + "\n").encode("utf-8")


def file_digest(path: Path) -> tuple[str, int]:
    """Return the SHA-256 and size of a regular file, reading in chunks."""
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            raise DataError(IssueCode.FILE_NOT_FOUND, "file is missing or not a regular file")
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as handle:
            while chunk := handle.read(_CHUNK):
                digest.update(chunk)
                size += len(chunk)
    except (OSError, ValueError) as error:
        raise DataError(IssueCode.FILE_NOT_FOUND, "file cannot be read") from error
    return digest.hexdigest(), size


def read_scores(path: Path, column: str, *, limits: CsvLimits | None = None) -> list[float]:
    """Return the finite scores of a leaderboard CSV. Any defect is a ``DataError``."""
    scores: list[float] = []
    try:
        with open_csv(path, delimiter=",", limits=limits or CsvLimits()) as records:
            header = next(records, None)
            if not header:
                raise DataError(IssueCode.HEADER_MISSING, "file is empty; a header row is required")
            if len(set(header)) != len(header):
                raise DataError(IssueCode.HEADER_DUPLICATE, "column name is repeated")
            if column not in header:
                raise DataError(IssueCode.COLUMN_MISSING, f"no column {column[:80]!r}")
            index = header.index(column)
            for number, record in enumerate(records, start=1):
                if len(record) != len(header):
                    raise DataError(IssueCode.ROW_FIELD_COUNT, f"data row {number}")
                value = parse_float(record[index])
                if value is None:
                    raise DataError(IssueCode.TYPE_INVALID, f"data row {number}: not a number")
                if not math.isfinite(value):
                    raise DataError(IssueCode.NOT_FINITE, f"data row {number}")
                scores.append(value)
    except CsvStop as stop:
        raise DataError(stop.code.value, stop.message or "cannot be read") from stop
    if not scores:
        raise DataError(IssueCode.ROW_COUNT, "the leaderboard has no data rows")
    return scores


class KaggleStore:
    """The ledgers under one directory. Every method checks the slug before touching a path."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def _directory(self, slug: str) -> Path:
        check_slug(slug)
        directory = self._root / slug
        if not directory.resolve().is_relative_to(self._root.resolve()):
            raise InputError("--competition resolves outside --kaggle-dir")
        return directory

    def set_quota(self, slug: str, quota: Quota) -> None:
        """Create or replace ``quota.json``. The only call that creates directories."""
        directory = self._directory(slug)
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise _fail(directory, error) from error
        self._write_atomically(directory / QUOTA_FILE, _serialize(quota, indent=True))

    def load_quota(self, slug: str) -> Quota:
        """Return the quota of a competition. Missing is an ``InputError``; damaged is exit 5."""
        path = self._directory(slug) / QUOTA_FILE
        data = self._read(path, MAX_QUOTA_BYTES)
        if data is None:
            raise InputError(f"no quota set for {slug}; run 'ori kaggle quota set' first")
        try:
            return _parse(data, Quota)
        except _Invalid as error:
            raise RunStoreError(f"{path}: {error}") from error

    def append(self, slug: str, record: SubmissionRecord) -> None:
        """Append one record. The ledger is created on first use."""
        path = self._directory(slug) / LEDGER_FILE
        line = _serialize(record, indent=False)
        self._regular_file_exists(path)
        flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | _SAFE_OPEN
        try:
            descriptor = os.open(path, flags, 0o666)
            try:
                size = os.fstat(descriptor).st_size
                if size:
                    os.lseek(descriptor, size - 1, os.SEEK_SET)
                    if os.read(descriptor, 1) != b"\n":
                        line = b"\n" + line
                if size + len(line) > MAX_LEDGER_BYTES:
                    raise RunStoreError(f"{path}: file would become too large")
                view = memoryview(line)
                while view:
                    view = view[os.write(descriptor, view) :]
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        except OSError as error:
            raise _fail(path, error) from error

    def read_records(self, slug: str) -> tuple[list[SubmissionRecord], list[str]]:
        """Return the records in file order, and the first lines that cannot be parsed."""
        data = self._read(self._directory(slug) / LEDGER_FILE, MAX_LEDGER_BYTES)
        records: list[SubmissionRecord] = []
        problems: list[str] = []
        if data is None:
            return records, problems
        lines = data.split(b"\n")
        if lines[-1] == b"":
            del lines[-1]
        for number, line in enumerate(lines, start=1):
            try:
                if len(line) >= MAX_LINE_BYTES:
                    raise _Invalid("line is too long")
                records.append(_parse(line, SubmissionRecord))
            except _Invalid as error:
                if len(problems) < MAX_BAD_LINES:
                    problems.append(f"line {number} ({error})")
        return records, problems

    def _regular_file_exists(self, path: Path) -> bool:
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return False
        except OSError as error:
            raise _fail(path, error) from error
        if not stat.S_ISREG(info.st_mode):
            raise RunStoreError(f"{path}: not a regular file")
        return True

    def _read(self, path: Path, limit: int) -> bytes | None:
        if not self._regular_file_exists(path):
            return None
        try:
            with os.fdopen(os.open(path, os.O_RDONLY | _SAFE_OPEN), "rb") as handle:
                data = handle.read(limit + 1)
        except OSError as error:
            raise _fail(path, error) from error
        if len(data) > limit:
            raise RunStoreError(f"{path}: file is too large")
        return data

    def _write_atomically(self, path: Path, data: bytes) -> None:
        temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}.tmp")
        try:
            descriptor = os.open(
                temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _SAFE_OPEN, 0o666
            )
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(descriptor, view) :]
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            temporary.replace(path)
        except OSError as error:
            raise _fail(path, error) from error
        finally:
            with suppress(OSError):
                temporary.unlink()


def new_record_id() -> str:
    """Return 8 random lowercase hex digits."""
    return secrets.token_hex(4)
