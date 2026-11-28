"""The run store on a real file system (spec section 6, task T7)."""

import errno
import json
import os
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from ori.domain.errors import InputError, RunStoreError
from ori.domain.runs import NOT_CAPTURED
from ori.infrastructure import run_store as module
from ori.infrastructure.run_store import RunStore

START = datetime(2026, 11, 27, 12, 0, 0, tzinfo=UTC)
FIRST = "20261127T120000Z-aaaaaa"


class Clock:
    """Each call is one second after the previous one."""

    def __init__(self, start: datetime = START) -> None:
        self.next = start

    def __call__(self) -> datetime:
        now = self.next
        self.next += timedelta(seconds=1)
        return now


def hexes(*values: str) -> Callable[[int], str]:
    remaining: Iterator[str] = iter(values)

    def draw(size: int) -> str:
        value = next(remaining)
        assert len(value) == 2 * size
        return value

    return draw


def numbered() -> Callable[[int], str]:
    count = 0

    def draw(size: int) -> str:
        nonlocal count
        count += 1
        return f"{count:0{2 * size}x}"

    return draw


def make(root: Path, new_hex: Callable[[int], str] | None = None, **kwargs: Any) -> RunStore:
    kwargs.setdefault("clock", Clock())
    kwargs.setdefault("sleep", lambda seconds: None)
    return RunStore(root, new_hex=new_hex or numbered(), **kwargs)


def read_json(path: Path) -> Any:  # Any: parsed JSON
    return json.loads(path.read_text(encoding="utf-8"))


def annotate(store: RunStore, run_id: str, value: float = 0.5, note: str | None = None) -> str:
    return store.annotate(
        run_id, source="kaggle", metrics={"score": value}, observed_at=None, note=note
    ).annotation_id


def files(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "ori-runs"


# register


def test_register_writes_the_record_of_the_spec(root: Path) -> None:
    record = make(root, hexes("aaaaaa")).register("notebook v3 \u00e9", "line one\nline two")

    assert record.run_id == FIRST
    assert files(root) == [FIRST]
    assert files(root / FIRST) == ["run.json"]
    assert read_json(root / FIRST / "run.json") == {
        "schema_version": "1.0",
        "run_id": FIRST,
        "origin": "registered",
        "status": "unknown",
        "name": "notebook v3 \u00e9",
        "note": "line one\nline two",
        "registered_at": "2026-11-27T12:00:00.000000Z",
        "not_captured": list(NOT_CAPTURED),
    }


def test_register_creates_the_runs_directory_and_its_parents(tmp_path: Path) -> None:
    root = tmp_path / "a" / "b"

    make(root).register("x", None)

    assert len(files(root)) == 1


def test_a_colliding_run_id_draws_a_new_suffix(root: Path) -> None:
    make(root, hexes("aaaaaa")).register("first", None)
    before = (root / FIRST / "run.json").read_bytes()

    second = make(root, hexes("aaaaaa", "aaaaaa", "bbbbbb")).register("second", None)

    assert second.run_id == "20261127T120000Z-bbbbbb"
    assert (root / FIRST / "run.json").read_bytes() == before


def test_endless_collisions_are_a_store_error(root: Path) -> None:
    make(root, hexes("aaaaaa")).register("first", None)

    with pytest.raises(RunStoreError):
        make(root, lambda size: "aaaaaa").register("second", None)

    assert files(root) == [FIRST]


def test_register_into_a_file_is_a_store_error(root: Path) -> None:
    root.write_text("", encoding="utf-8")

    with pytest.raises(RunStoreError):
        make(root).register("x", None)


@pytest.mark.parametrize("target", ["replace", "fsync"])
def test_a_failed_write_leaves_nothing_behind(
    root: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    def fail(*args: object) -> None:
        raise OSError(errno.ENOSPC, "no space")

    monkeypatch.setattr(module.os, target, fail)

    with pytest.raises(RunStoreError):
        make(root).register("x", None)

    assert files(root) == []


def test_an_interrupt_during_the_write_leaves_nothing_behind(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(*args: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(module.os, "replace", interrupt)

    with pytest.raises(KeyboardInterrupt):
        make(root).register("x", None)

    assert files(root) == []


def test_replace_is_retried_after_a_permission_error(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = os.replace
    calls: list[int] = []
    pauses: list[float] = []

    def locked_twice(source: str, target: str) -> None:
        calls.append(1)
        if len(calls) <= 2:
            raise PermissionError(errno.EACCES, "locked")
        real(source, target)

    monkeypatch.setattr(module.os, "replace", locked_twice)

    record = make(root, sleep=pauses.append).register("x", None)

    assert len(calls) == 3
    assert len(pauses) == 2
    assert all(0 < pause <= 1 for pause in pauses)
    assert files(root / record.run_id) == ["run.json"]


def test_a_lasting_permission_error_gives_up_with_nothing_behind(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []

    def locked(source: str, target: str) -> None:
        calls.append(1)
        raise PermissionError(errno.EACCES, "locked")

    monkeypatch.setattr(module.os, "replace", locked)

    with pytest.raises(RunStoreError):
        make(root).register("x", None)

    assert 2 <= len(calls) <= 10
    assert files(root) == []


# run references


@pytest.mark.parametrize(
    "reference",
    ["..", "../x", "..\\x", "/etc", "C:\\Windows", "C:", "latest", "CON", FIRST + "\n"],
)
def test_a_bad_run_id_is_refused_before_the_file_system(
    root: Path, monkeypatch: pytest.MonkeyPatch, reference: str
) -> None:
    store = make(root)

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("file system touched")

    for name in ("stat", "lstat", "open", "mkdir", "scandir"):
        monkeypatch.setattr(module.os, name, forbidden)

    with pytest.raises(InputError):
        store.load(reference)
    with pytest.raises(InputError):
        annotate(store, reference)
    with pytest.raises(InputError):
        store.read_annotations(reference)


def test_an_unknown_run_is_an_input_error_and_creates_nothing(root: Path) -> None:
    store = make(root)

    with pytest.raises(InputError):
        store.load(FIRST)
    with pytest.raises(InputError):
        annotate(store, FIRST)
    assert not root.exists()

    store.register("x", None)
    with pytest.raises(InputError):
        store.load(FIRST[:-6] + "ffffff")


def test_a_runs_directory_that_is_a_file_is_a_store_error(root: Path) -> None:
    root.write_text("", encoding="utf-8")

    with pytest.raises(RunStoreError):
        make(root).load(FIRST)
    with pytest.raises(RunStoreError):
        make(root).list_runs()


# links


def link_directory(target: Path, link: Path, kind: str) -> None:
    if kind == "junction":
        if sys.platform != "win32":
            pytest.skip("junctions exist only on Windows")
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError:
            pytest.skip("symbolic links are not permitted here")


@pytest.mark.parametrize("kind", ["symlink", "junction"])
@pytest.mark.parametrize("where", ["outside", "inside"])
def test_a_linked_run_directory_is_refused(
    root: Path, tmp_path: Path, kind: str, where: str
) -> None:
    store = make(root if where == "inside" else tmp_path / "elsewhere", hexes("aaaaaa"))
    target = store.register("real", None).run_id
    source = (root if where == "inside" else tmp_path / "elsewhere") / target
    root.mkdir(exist_ok=True)
    alias = FIRST[:-6] + "bbbbbb"
    # The record claims the alias, so only the link itself gives it away.
    record = read_json(source / "run.json")
    if where == "outside":
        record["run_id"] = alias
        (source / "run.json").write_text(json.dumps(record), encoding="utf-8")
    link_directory(source, root / alias, kind)

    with pytest.raises(RunStoreError):
        make(root).load(alias)
    with pytest.raises(RunStoreError):
        annotate(make(root), alias)

    assert files(source) == ["run.json"]
    records, skipped = make(root).list_runs()
    assert alias not in [item.run_id for item in records]
    assert alias in [item.name for item in skipped]


def test_a_linked_runs_directory_is_followed(root: Path, tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link_directory(real, root, "junction" if sys.platform == "win32" else "symlink")

    run_id = make(root).register("x", None).run_id

    assert make(root).load(run_id).name == "x"


@pytest.mark.parametrize("name", ["run.json", "external.jsonl"])
def test_a_linked_record_file_is_refused(root: Path, tmp_path: Path, name: str) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    annotate(store, run_id)
    path = root / run_id / name
    outside = tmp_path / "outside"
    outside.write_bytes(path.read_bytes())
    path.unlink()
    try:
        path.symlink_to(outside)
    except OSError:
        pytest.skip("symbolic links are not permitted here")
    before = outside.read_bytes()

    with pytest.raises(RunStoreError):
        annotate(store, run_id)
    with pytest.raises(RunStoreError):
        store.load(run_id)
        if name == "external.jsonl":
            store.read_annotations(run_id)

    assert outside.read_bytes() == before


@pytest.mark.parametrize("name", ["run.json", "external.jsonl"])
def test_a_directory_in_place_of_a_record_file_is_refused(root: Path, name: str) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    path = root / run_id / name
    path.unlink(missing_ok=True)
    path.mkdir()

    with pytest.raises(RunStoreError):
        store.load(run_id)
        store.read_annotations(run_id)
    with pytest.raises(RunStoreError):
        annotate(store, run_id)


# untrusted run.json


def corrupt_records() -> dict[str, Callable[[bytes], bytes]]:
    def change(**changes: object) -> Callable[[bytes], bytes]:
        return lambda data: json.dumps({**json.loads(data), **changes}).encode("utf-8")

    return {
        "empty": lambda data: b"",
        "not json": lambda data: b"{",
        "array": lambda data: b"[]",
        "trailing": lambda data: data + b"{}",
        "not utf-8": lambda data: data.replace(b"name-x", b"\xff"),
        "utf-16": lambda data: data.decode().encode("utf-16"),
        "bom": lambda data: b"\xef\xbb\xbf" + data,
        "duplicate key": lambda data: data.replace(b'"name"', b'"name": "y", "name"'),
        "deep": lambda data: b"[" * 50_000 + b"]" * 50_000,
        "huge": lambda data: data + b" " * (1024 * 1024),
        "long number": lambda data: data.replace(b'"name-x"', b"9" * 10_000),
        "unknown version": change(schema_version="2.0"),
        "wrong type": change(name=["x"]),
        "unknown field": change(extra=1),
        "other run id": change(run_id="20200101T000000Z-000000"),
        "surrogate": change(name="\ud800"),
        "nan": lambda data: data.replace(b'"name-x"', b"NaN"),
    }


@pytest.mark.parametrize("case", sorted(corrupt_records()))
def test_a_corrupt_record_is_a_store_error_and_skipped_by_list(root: Path, case: str) -> None:
    store = make(root)
    bad = store.register("name-x", None).run_id
    good = store.register("fine", None).run_id
    path = root / bad / "run.json"
    data = corrupt_records()[case](path.read_bytes())
    path.write_bytes(data)

    with pytest.raises(RunStoreError):
        store.load(bad)
    with pytest.raises(RunStoreError):
        annotate(store, bad)

    records, skipped = store.list_runs()
    assert [item.run_id for item in records] == [good]
    assert [item.name for item in skipped] == [bad]
    assert path.read_bytes() == data
    assert files(root / bad) == ["run.json"]


# list


def test_a_missing_runs_directory_lists_nothing_and_is_not_created(root: Path) -> None:
    assert make(root).list_runs() == ([], [])
    assert not root.exists()


def test_list_is_newest_first_by_time_then_id(root: Path) -> None:
    clock = Clock()
    store = make(root, hexes("ffffff", "000000", "111111"), clock=clock)
    old = store.register("old", None).run_id
    clock.next = START + timedelta(days=1)
    low = store.register("same time, low id", None).run_id
    clock.next = START + timedelta(days=1)
    high = store.register("same time, high id", None).run_id

    records, skipped = store.list_runs()

    assert [item.run_id for item in records] == [high, low, old]
    assert skipped == []


def test_list_sorts_by_registered_at_not_by_directory_name(root: Path) -> None:
    clock = Clock(START.replace(microsecond=2))
    store = make(root, hexes("ffffff", "000000"), clock=clock)
    later = store.register("later", None).run_id
    clock.next = START.replace(microsecond=1)
    store.register("earlier", None)

    assert store.list_runs()[0][0].run_id == later


def test_list_skips_other_directories_and_ignores_files(root: Path) -> None:
    store = make(root)
    good = store.register("fine", None).run_id
    (root / "notes").mkdir()
    (root / "20261127T120000Z-eeeeee").mkdir()
    (root / "20261127T120000Z-dddddd").write_text("", encoding="utf-8")
    (root / "readme.txt").write_text("", encoding="utf-8")

    records, skipped = store.list_runs()

    assert [item.run_id for item in records] == [good]
    assert [item.name for item in skipped] == ["20261127T120000Z-eeeeee", "notes"]
    assert all(item.reason for item in skipped)


# annotations


def lines_of(root: Path, run_id: str) -> list[bytes]:
    return (root / run_id / "external.jsonl").read_bytes().split(b"\n")


def test_annotate_appends_one_line_of_the_spec(root: Path) -> None:
    store = make(root, hexes("aaaaaa", "00000001", "00000002"))
    run_id = store.register("x", None).run_id
    assert files(root / run_id) == ["run.json"]

    store.annotate(
        run_id,
        source="kaggle",
        metrics={"public_score": 0.81},
        observed_at=datetime(2026, 11, 1, tzinfo=UTC),
        note="first\nlook",
    )
    first = (root / run_id / "external.jsonl").read_bytes()
    annotate(store, run_id, 0.9)

    data = (root / run_id / "external.jsonl").read_bytes()
    assert data.startswith(first)
    assert data.endswith(b"\n")
    assert b"\r" not in data
    assert len(data.splitlines()) == 2
    assert json.loads(first) == {
        "schema_version": "1.0",
        "annotation_id": "00000001",
        "recorded_at": "2026-11-27T12:00:01.000000Z",
        "source": "kaggle",
        "metrics": {"public_score": 0.81},
        "observed_at": "2026-11-01T00:00:00.000000Z",
        "note": "first\nlook",
    }
    found, problems = store.read_annotations(run_id)
    assert [item.annotation_id for item in found] == ["00000001", "00000002"]
    assert problems == []


def test_a_run_without_annotations_reads_as_empty(root: Path) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id

    assert store.read_annotations(run_id) == ([], [])
    assert files(root / run_id) == ["run.json"]


def test_a_truncated_last_line_stays_apart_from_the_next_append(root: Path) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    annotate(store, run_id, 1.0)
    path = root / run_id / "external.jsonl"
    with path.open("ab") as handle:
        handle.write(b'{"schema_version": "1.0", "annot')
    before = path.read_bytes()

    annotate(store, run_id, 2.0)

    data = path.read_bytes()
    assert data.startswith(before + b"\n")
    assert len(lines_of(root, run_id)) == 4
    found, problems = store.read_annotations(run_id)
    assert [item.metrics["score"] for item in found] == [1.0, 2.0]
    assert [problem.line for problem in problems] == [2]
    assert path.read_bytes() == data


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"   ",
        b"not json",
        b"[]",
        b"null",
        b"\xff\xfe",
        b"[" * 50_000,
        b'{"schema_version": "2.0"}',
        b"9" * 10_000,
        b'{"a":"' + b"x" * (1024 * 1024) + b'"}',
    ],
    ids=lambda value: repr(value[:20]),
)
def test_a_bad_line_is_reported_and_the_others_are_read(root: Path, bad: bytes) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    annotate(store, run_id, 1.0)
    path = root / run_id / "external.jsonl"
    with path.open("ab") as handle:
        handle.write(bad + b"\n")
    annotate(store, run_id, 2.0)
    data = path.read_bytes()

    found, problems = store.read_annotations(run_id)

    assert [item.metrics["score"] for item in found] == [1.0, 2.0]
    assert [problem.line for problem in problems] == [2]
    assert path.read_bytes() == data


@pytest.mark.parametrize(
    "change",
    [
        (b'"score": 1.0', b'"score": NaN'),
        (b'"score": 1.0', b'"score": 1e999'),
        (b'"score": 1.0', b'"score": 1.0, "score": 2.0'),
        (b'"1.0"', b'"1.1"'),
    ],
)
def test_a_line_with_a_forbidden_value_is_reported(root: Path, change: tuple[bytes, bytes]) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    annotate(store, run_id, 1.0)
    path = root / run_id / "external.jsonl"
    data = path.read_bytes()
    assert change[0] in data
    path.write_bytes(data.replace(*change))

    found, problems = store.read_annotations(run_id)

    assert found == []
    assert [problem.line for problem in problems] == [1]


def test_lines_ending_in_crlf_are_read(root: Path) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    annotate(store, run_id, 1.0)
    path = root / run_id / "external.jsonl"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))

    found, problems = store.read_annotations(run_id)

    assert len(found) == 1
    assert problems == []


def test_a_file_over_the_size_limit_is_neither_read_nor_extended(root: Path) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    path = root / run_id / "external.jsonl"
    path.write_bytes(b"\n" * (module.MAX_EXTERNAL_BYTES + 1))

    with pytest.raises(RunStoreError):
        store.read_annotations(run_id)
    with pytest.raises(RunStoreError):
        annotate(store, run_id)

    assert path.stat().st_size == module.MAX_EXTERNAL_BYTES + 1


def test_an_annotation_too_large_to_read_back_is_not_written(root: Path) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    metrics = {f"m{number}" + "x" * 50: 1.0 for number in range(20_000)}

    with pytest.raises(InputError):
        store.annotate(run_id, source="s", metrics=metrics, observed_at=None, note=None)

    assert files(root / run_id) == ["run.json"]


def test_opening_for_append_is_retried_after_a_permission_error(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    real = os.open
    calls: list[int] = []

    def locked_once(path: Any, flags: int, mode: int = 0o777) -> int:  # Any: path-like
        if str(path).endswith("external.jsonl"):
            calls.append(1)
            if len(calls) == 1:
                raise PermissionError(errno.EACCES, "locked")
        return real(path, flags, mode)

    monkeypatch.setattr(module.os, "open", locked_once)

    annotate(store, run_id)

    assert len(calls) == 2
    assert len((root / run_id / "external.jsonl").read_bytes().splitlines()) == 1


def test_a_failed_append_is_a_store_error(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id

    def fail(descriptor: int) -> None:
        raise OSError(errno.EIO, "io")

    monkeypatch.setattr(module.os, "fsync", fail)

    with pytest.raises(RunStoreError):
        annotate(store, run_id)


def test_only_the_first_bad_lines_are_kept(root: Path) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    (root / run_id / "external.jsonl").write_bytes(b"\n" * 100_000)

    found, problems = store.read_annotations(run_id)

    assert found == []
    assert [problem.line for problem in problems] == list(range(1, module.MAX_BAD_LINES + 1))


def test_lines_too_short_for_an_annotation_are_not_parsed(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    annotate(store, run_id, 1.0)
    with (root / run_id / "external.jsonl").open("ab") as handle:
        handle.write(b"\n{}\n" * 1000)
    parsed: list[bytes] = []
    real = module._parse

    def spy(data: bytes, model: Any) -> Any:  # Any: either stored model
        parsed.append(data)
        return real(data, model)

    monkeypatch.setattr(module, "_parse", spy)

    found, problems = store.read_annotations(run_id)

    assert len(found) == 1
    assert [problem.line for problem in problems] == list(range(2, 2 + module.MAX_BAD_LINES))
    # run.json is not read here, so the one annotation is all there is to parse.
    assert len(parsed) == 1


def test_the_shortest_annotation_is_still_read(root: Path) -> None:
    store = make(root)
    run_id = store.register("x", None).run_id
    shortest = (
        b'{"schema_version":"1.0","annotation_id":"00000000",'
        b'"recorded_at":"2026-01-01T00:00:00.000000Z","source":"s","metrics":{},'
        b'"observed_at":null,"note":"n"}\n'
    )
    (root / run_id / "external.jsonl").write_bytes(shortest)

    found, problems = store.read_annotations(run_id)

    assert [item.note for item in found] == ["n"]
    assert problems == []
