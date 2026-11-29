"""The ``runs`` commands: arguments, output, and exit codes (spec sections 1, 2, 6, task T8)."""

import json
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner, Result

from ori.cli import runs as runs_module
from ori.cli.app import app
from ori.infrastructure.run_store import RunStore

FIRST = "20261127T120000Z-000001"
SECOND = "20261127T120001Z-000002"
HOSTILE = "\x1b\x07\x85\u202e\u2028\x7f"


@pytest.fixture(autouse=True)
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Work in an empty directory with a clock and ID generator that count."""
    monkeypatch.chdir(tmp_path)
    ticks = 0
    drawn = {3: 0, 4: 0}

    def clock() -> datetime:
        nonlocal ticks
        ticks += 1
        return datetime(2026, 11, 27, 12, tzinfo=UTC) + timedelta(seconds=ticks - 1)

    def new_hex(size: int) -> str:
        drawn[size] += 1
        return f"{drawn[size]:0{2 * size}x}"

    monkeypatch.setattr(runs_module, "RunStore", partial(RunStore, clock=clock, new_hex=new_hex))
    return tmp_path


def runs(*args: str) -> Result:
    return CliRunner().invoke(app, ["runs", *args])


def ok(*args: str) -> Result:
    result = runs(*args)
    assert result.exit_code == 0, result.stderr
    return result


def document(result: Result) -> Any:  # Any: parsed JSON
    return json.loads(result.stdout)


def register(name: str = "notebook v3", *extra: str) -> str:
    return ok("register", "--name", name, *extra).stdout.strip()


def current(reference: str = "latest") -> list[tuple[str, str, float]]:
    shown = document(ok("show", reference, "--json"))
    return [(v["source"], v["name"], v["value"]) for v in shown["external"]["current"]]


def external(folder: Path, run_id: str = FIRST) -> Path:
    return folder / "ori-runs" / run_id / "external.jsonl"


def refused(result: Result, code: int = 2) -> None:
    assert result.exit_code == code
    assert result.stdout == ""
    assert "Error: " in result.stderr
    assert "Traceback" not in result.stderr


# register


def test_register_prints_only_the_run_id_and_writes_into_ori_runs(folder: Path) -> None:
    result = ok("register", "--name", "  notebook v3  ")

    assert result.stdout == FIRST + "\n"
    assert result.stderr == ""
    record = json.loads((folder / "ori-runs" / FIRST / "run.json").read_text(encoding="utf-8"))
    assert record["name"] == "notebook v3"
    assert record["note"] is None


def test_register_json_prints_the_record(folder: Path) -> None:
    result = ok("register", "--name", "n", "--note", "what\nchanged", "--json")

    stored = (folder / "ori-runs" / FIRST / "run.json").read_text(encoding="utf-8")
    assert document(result) == json.loads(stored)
    assert document(result)["note"] == "what\nchanged"


def test_runs_dir_with_spaces_and_non_ascii_is_used(folder: Path) -> None:
    where = str(folder / "my runs \u00e9")

    run_id = register("x", "--runs-dir", where)

    assert (Path(where) / run_id / "run.json").is_file()
    assert not (folder / "ori-runs").exists()
    ok("annotate", run_id, "--source", "s", "--note", "n", "--runs-dir", where)
    ok("show", run_id, "--runs-dir", where)
    assert run_id in ok("list", "--runs-dir", where).stdout


@pytest.mark.parametrize(
    "args",
    [
        ["--name", ""],
        ["--name", "   "],
        ["--name", "a" * 201],
        ["--name", "a\nb"],
        ["--name", "a\x1b"],
        ["--name", "n", "--note", ""],
        ["--name", "n", "--note", "a" * 2001],
        ["--name", "n", "--note", "a\x00"],
        ["--name", "n", "--runs-dir", ""],
        ["--note", "n"],
        ["--name", "a", "--name", "b"],
    ],
)
def test_register_with_a_bad_argument_creates_nothing(folder: Path, args: list[str]) -> None:
    refused(runs("register", *args))

    assert list(folder.iterdir()) == []


def test_register_into_a_file_exits_5(folder: Path) -> None:
    (folder / "file").write_text("", encoding="utf-8")

    refused(runs("register", "--name", "n", "--runs-dir", "file"), 5)


@pytest.mark.parametrize(
    "args",
    [
        ["--name", "key sk-SECRET123"],
        ["--name", "n", "--note", "ghp_SECRET123"],
        ["--name", "AKIASECRET123"],
        ["--name", "n", "--note", "-----BEGIN SECRET123"],
    ],
)
def test_a_credential_like_name_or_note_warns_and_is_still_saved(
    folder: Path, args: list[str]
) -> None:
    result = ok("register", *args)

    assert result.stdout == FIRST + "\n"
    assert "Warning:" in result.stderr
    assert "SECRET123" not in result.stderr
    assert "SECRET123" in (folder / "ori-runs" / FIRST / "run.json").read_text(encoding="utf-8")


def test_a_credential_like_annotation_note_warns_and_is_still_saved(folder: Path) -> None:
    register()

    result = ok("annotate", "latest", "--source", "s", "--note", "sk-SECRET123", "--json")

    assert "Warning:" in result.stderr
    assert "SECRET123" not in result.stderr
    assert document(result)["annotation"]["note"] == "sk-SECRET123"


# annotate


def test_annotate_stores_metrics_observed_time_and_note(folder: Path) -> None:
    register()

    result = ok(
        "annotate",
        FIRST,
        "--source",
        " kaggle ",
        "--metric",
        "public_score=0.81",
        "--metric",
        "rank=12",
        "--observed-at",
        "2026-11-20T19:00:00+07:00",
        "--note",
        "first",
        "--json",
    )

    stored = json.loads(external(folder).read_text(encoding="utf-8"))
    assert document(result) == {"schema_version": "1.0", "run_id": FIRST, "annotation": stored}
    assert stored["source"] == "kaggle"
    assert stored["metrics"] == {"public_score": 0.81, "rank": 12.0}
    assert stored["observed_at"] == "2026-11-20T12:00:00.000000Z"
    assert stored["note"] == "first"


def test_annotate_human_output_names_the_run_and_annotation() -> None:
    register()

    result = ok("annotate", "latest", "--source", "s", "--note", "n")

    assert FIRST in result.stdout
    assert "00000001" in result.stdout
    assert result.stderr == ""


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--metric", "a="],
        ["--metric", "=1"],
        ["--metric", "a=nan"],
        ["--metric", "a=inf"],
        ["--metric", "a"],
        ["--metric", "a=1", "--metric", "a=2"],
        ["--metric", "a=1", "--observed-at", "2026-11-20T12:00:00"],
        ["--metric", "a=1", "--observed-at", "yesterday"],
        ["--note", " "],
        ["--observed-at", "2026-11-20T12:00:00Z"],
        ["--metric", "a=1", "--source", "again"],
    ],
)
def test_an_invalid_annotation_exits_2_and_writes_nothing(folder: Path, args: list[str]) -> None:
    register()

    refused(runs("annotate", FIRST, "--source", "s", *args))

    assert not external(folder).exists()


@pytest.mark.parametrize("source", ["", " ", "a" * 201, "a\nb"])
def test_an_invalid_source_exits_2(folder: Path, source: str) -> None:
    register()

    refused(runs("annotate", FIRST, "--source", source, "--note", "n"))

    assert not external(folder).exists()


def test_a_correction_keeps_history(folder: Path) -> None:
    register()
    ok("annotate", FIRST, "--source", "kaggle", "--metric", "score=0.5", "--metric", "b=1")
    before = external(folder).read_bytes()

    ok("annotate", FIRST, "--source", "kaggle", "--metric", "score=0.7")
    ok("annotate", FIRST, "--source", "other", "--metric", "score=0.1")

    assert external(folder).read_bytes().startswith(before)
    assert current() == [("kaggle", "b", 1.0), ("kaggle", "score", 0.7), ("other", "score", 0.1)]
    plain = document(ok("show", FIRST, "--json"))
    assert "history" not in plain["external"]
    full = document(ok("show", FIRST, "--history", "--json"))
    assert [line["metrics"] for line in full["external"]["history"]] == [
        {"score": 0.5, "b": 1.0},
        {"score": 0.7},
        {"score": 0.1},
    ]
    assert "score = 0.5" not in ok("show", FIRST).stdout
    # The current values come first; only the part from "History" on is in file order.
    history = ok("show", FIRST, "--history").stdout.partition("\nHistory")[2]
    assert history.index("score = 0.5") < history.index("score = 0.1")


# show


def test_show_labels_external_values_and_prints_what_was_not_captured() -> None:
    register("notebook v3", "--note", "changed\nfeatures")
    ok("annotate", FIRST, "--source", "kaggle", "--metric", "public_score=0.81", "--note", "ok")

    result = ok("show", FIRST)

    lines = result.stdout.splitlines()
    value = next(line for line in lines if "public_score = 0.81" in line)
    assert "self-reported" in value
    assert "kaggle" in value
    assert "Not captured: parameters, seed, code, datasets, environment, artifacts" in lines
    assert "Name: notebook v3" in lines
    assert "Status: unknown" in lines
    assert {"  changed", "  features"} <= set(lines)
    assert any(line.strip() == "ok" for line in lines)
    assert result.stderr == ""


def test_show_json_holds_the_record_and_marks_values_self_reported(folder: Path) -> None:
    register()
    ok("annotate", FIRST, "--source", "kaggle", "--metric", "s=1")

    shown = document(ok("show", FIRST, "--json"))

    stored = (folder / "ori-runs" / FIRST / "run.json").read_text(encoding="utf-8")
    assert shown["schema_version"] == "1.0"
    assert shown["run"] == json.loads(stored)
    assert shown["external"]["provenance"] == "self-reported"
    assert shown["external"]["unreadable_lines"] == []
    assert shown["external"]["current"][0]["annotation_id"] == "00000001"


def test_show_of_a_run_without_annotations() -> None:
    register()

    assert current(FIRST) == []
    assert "self-reported" in ok("show", FIRST).stdout


def test_latest_is_the_newest_run() -> None:
    register("old")
    register("new")

    ok("annotate", "latest", "--source", "s", "--metric", "a=1")

    assert document(ok("show", "latest", "--json"))["run"]["run_id"] == SECOND
    assert current(SECOND) == [("s", "a", 1.0)]
    assert current(FIRST) == []


@pytest.mark.parametrize("json_flag", [[], ["--json"]], ids=["human", "json"])
def test_an_unreadable_line_shows_the_valid_ones_and_exits_5(
    folder: Path, json_flag: list[str]
) -> None:
    register()
    ok("annotate", FIRST, "--source", "s", "--metric", "first=1")
    with external(folder).open("ab") as handle:
        handle.write(b"{broken\n")
    ok("annotate", FIRST, "--source", "s", "--metric", "third=3")
    before = external(folder).read_bytes()

    result = runs("show", FIRST, *json_flag)

    assert result.exit_code == 5
    assert "first" in result.stdout
    assert "third" in result.stdout
    assert "line 2" in result.stderr
    assert "broken" not in result.stderr
    if json_flag:
        assert document(result)["external"]["unreadable_lines"] == [2]
    assert external(folder).read_bytes() == before


def test_many_unreadable_lines_give_a_bounded_message(folder: Path) -> None:
    register()
    external(folder).write_bytes(b"\n" * 100_000)

    result = runs("show", FIRST)

    assert result.exit_code == 5
    assert len(result.stderr) < 5_000


@pytest.mark.parametrize("command", ["show", "annotate"])
@pytest.mark.parametrize(
    "reference",
    ["..", "../x", "..\\x", "/etc", "C:\\x", "C:", "LATEST", "x", FIRST + ".", ""],
)
def test_a_bad_run_reference_exits_2_before_the_file_system(
    monkeypatch: pytest.MonkeyPatch, command: str, reference: str
) -> None:
    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("the store was opened")

    monkeypatch.setattr(runs_module, "RunStore", forbidden)
    extra = ["--source", "s", "--note", "n"] if command == "annotate" else []

    refused(runs(command, reference, *extra))


Missing = Callable[[], Result]
MISSING: dict[str, Missing] = {
    "show id": lambda: runs("show", FIRST),
    "show latest": lambda: runs("show", "latest"),
    "annotate id": lambda: runs("annotate", FIRST, "--source", "s", "--note", "n"),
    "annotate latest": lambda: runs("annotate", "latest", "--source", "s", "--note", "n"),
}


@pytest.mark.parametrize("case", sorted(MISSING))
def test_a_missing_runs_directory_is_an_unknown_run(folder: Path, case: str) -> None:
    refused(MISSING[case]())

    assert list(folder.iterdir()) == []


def test_an_unknown_run_exits_2() -> None:
    register()

    refused(runs("show", SECOND))


# list


def test_list_of_a_missing_runs_directory_prints_nothing(folder: Path) -> None:
    result = ok("list")

    assert result.stdout == ""
    assert result.stderr == ""
    assert document(ok("list", "--json")) == {"schema_version": "1.0", "runs": []}
    assert list(folder.iterdir()) == []


def test_list_is_newest_first() -> None:
    register("old")
    register("new")

    lines = ok("list").stdout.splitlines()

    assert [line.split()[0] for line in lines] == [SECOND, FIRST]
    assert lines[0].endswith("new")
    listed = document(ok("list", "--json"))
    assert [run["run_id"] for run in listed["runs"]] == [SECOND, FIRST]


def test_a_corrupt_run_is_skipped_with_a_warning_and_show_exits_5(folder: Path) -> None:
    register("good")
    register("bad")
    (folder / "ori-runs" / SECOND / "run.json").write_text("{", encoding="utf-8")

    result = ok("list", "--json")

    assert [run["run_id"] for run in document(result)["runs"]] == [FIRST]
    assert "Warning:" in result.stderr
    assert SECOND in result.stderr
    latest = ok("show", "latest", "--json")
    assert document(latest)["run"]["run_id"] == FIRST
    assert SECOND in latest.stderr
    refused(runs("show", SECOND), 5)
    refused(runs("annotate", SECOND, "--source", "s", "--note", "n"), 5)


def test_a_runs_directory_that_is_a_file_exits_5(folder: Path) -> None:
    (folder / "ori-runs").write_text("", encoding="utf-8")

    refused(runs("list"), 5)


# output safety


def test_control_characters_from_a_record_are_not_printed(folder: Path) -> None:
    register()
    ok("annotate", FIRST, "--source", "s", "--metric", "a=1", "--note", "n")
    # Zero-width and bidi characters are legal in a name, so they can be stored.
    for path in (folder / "ori-runs" / FIRST / "run.json", external(folder)):
        text = path.read_text(encoding="utf-8")
        text = text.replace('"notebook v3"', '"evil\u202e\u200bname"')
        text = text.replace('"source": "s"', '"source": "s\u202es"')
        path.write_text(text, encoding="utf-8")

    for args in (["list"], ["show", FIRST], ["show", FIRST, "--history"]):
        out = ok(*args).stdout
        assert not set(out) & set(HOSTILE + "\u200b")
    raw = ok("show", FIRST, "--json").stdout
    assert raw.isascii()
    assert "\u202e" in json.loads(raw)["run"]["name"]


def test_control_characters_from_arguments_and_folders_are_not_echoed(folder: Path) -> None:
    for args in (
        ["show", "a" + HOSTILE],
        ["register", "--name", "a" + HOSTILE],
        ["annotate", "latest", "--source", "s", "--metric", "a" + HOSTILE],
        ["annotate", "latest", "--source", "s", "--observed-at", HOSTILE, "--note", "n"],
    ):
        result = runs(*args)
        assert result.exit_code == 2
        assert not set(result.stderr) & set(HOSTILE)

    (folder / "ori-runs" / "odd\u202edir").mkdir(parents=True)
    result = ok("list")
    assert "\u202e" not in result.stderr
    assert "odd" in result.stderr


def test_a_note_cannot_forge_a_line_of_output() -> None:
    register("n", "--note", "x\nStatus: completed")
    ok("annotate", FIRST, "--source", "s", "--note", "y\n  score = 9 (self-reported)")

    for extra in ([], ["--history"]):
        lines = ok("show", FIRST, *extra).stdout.splitlines()
        assert "Status: completed" not in lines
        assert "  score = 9 (self-reported)" not in lines


@pytest.mark.parametrize("command", ["show", "annotate"])
def test_latest_exits_5_when_every_run_is_corrupt(folder: Path, command: str) -> None:
    register("bad")
    (folder / "ori-runs" / FIRST / "run.json").write_text("{", encoding="utf-8")
    extra = ["--source", "s", "--note", "n"] if command == "annotate" else []

    result = runs(command, "latest", *extra)

    refused(result, 5)
    assert FIRST in result.stderr


def test_latest_exits_2_when_the_runs_directory_holds_only_other_folders(folder: Path) -> None:
    (folder / "ori-runs" / "notes").mkdir(parents=True)

    refused(runs("show", "latest"))


FOOTER = "Self-reported values. ORI does not check that runs used the same data or metric."


def annotate(run: str, source: str, *metrics: str) -> None:
    pairs = [part for metric in metrics for part in ("--metric", metric)]
    ok("annotate", run, "--source", source, *pairs)


def compared(*args: str) -> Result:
    return runs("compare", *args)


def test_compare_sorts_and_adds_the_gap() -> None:
    first = register("baseline")
    annotate(first, "kaggle", "public=0.81", "private=0.79")
    second = register("more features")
    annotate(second, "kaggle", "public=0.84")
    shown = document(ok("compare", "--sort", "public", "--gap", "public", "private", "--json"))
    assert shown["schema_version"] == "1.0"
    assert shown["provenance"] == "self-reported"
    assert shown["columns"] == [
        {"source": "kaggle", "name": "private"},
        {"source": "kaggle", "name": "public"},
    ]
    assert shown["gap"] == {
        "minuend": {"source": "kaggle", "name": "public"},
        "subtrahend": {"source": "kaggle", "name": "private"},
    }
    assert [run["run_id"] for run in shown["runs"]] == [second, first]
    assert [run["name"] for run in shown["runs"]] == ["more features", "baseline"]
    assert [run["values"] for run in shown["runs"]] == [[None, 0.84], [0.79, 0.81]]
    assert shown["runs"][0]["gap"] is None
    assert shown["runs"][1]["gap"] == pytest.approx(0.02)
    assert shown["runs"][1]["registered_at"].startswith("2026-11-27T12:00:00")
    lines = ok("compare", "--gap", "public", "private").stdout.splitlines()
    assert lines[0].split() == ["run", "name", "kaggle:private", "kaggle:public", "gap"]
    assert lines[1].split()[-3:] == ["-", "0.84", "-"]
    assert lines[2].split()[-3:] == ["0.79", "0.81", "0.02"]
    assert lines[-1] == FOOTER
    assert len(lines) == 4


def test_compare_shows_the_corrected_value() -> None:
    run = register()
    annotate(run, "kaggle", "public=0.5")
    annotate(run, "kaggle", "public=0.6")
    assert document(ok("compare", "--json"))["runs"][0]["values"] == [0.6]


def test_compare_lowest_first_with_ascending() -> None:
    low = register()
    annotate(low, "kaggle", "loss=0.1")
    high = register()
    annotate(high, "kaggle", "loss=0.9")
    shown = document(ok("compare", "--sort", "loss", "--ascending", "--json"))
    assert [run["run_id"] for run in shown["runs"]] == [low, high]


def test_compare_shows_runs_that_have_no_values() -> None:
    run = register("rök ✓")
    lines = ok("compare").stdout.splitlines()
    assert lines[0].split() == ["run", "name"]
    assert lines[1].startswith(run)
    assert "rök" in lines[1]
    assert lines[-1] == FOOTER


def test_compare_of_no_runs_prints_nothing(folder: Path) -> None:
    assert ok("compare", "--metric", "anything").stdout == ""
    shown = document(ok("compare", "--gap", "a", "b", "--json"))
    assert (shown["columns"], shown["gap"], shown["runs"]) == ([], None, [])
    assert not (folder / "ori-runs").exists()


@pytest.mark.parametrize(
    "args",
    [
        ("--ascending",),
        ("--metric", "nope"),
        ("--metric", "public", "--metric", "kaggle:public"),
        ("--gap", "public", "public", "--gap", "public", "public"),
        ("--gap", "public"),
        ("--sort", "public", "--sort", "public"),
        ("--metric", "bad name"),
    ],
)
def test_compare_rejects_bad_arguments(args: tuple[str, ...]) -> None:
    annotate(register(), "kaggle", "public=1")
    refused(compared(*args))


def test_compare_checks_arguments_before_reading_the_store(folder: Path) -> None:
    (folder / "ori-runs").write_text("not a folder", encoding="utf-8")
    refused(compared("--metric", "bad name"))
    refused(compared("--ascending"))
    refused(compared(), 5)


def test_compare_reports_an_unreadable_line_after_the_table(folder: Path) -> None:
    run = register()
    annotate(run, "kaggle", "public=0.5")
    with external(folder, run).open("ab") as handle:
        handle.write(b"{broken\n")
    result = compared("--json")
    assert result.exit_code == 5
    assert document(result)["runs"][0]["values"] == [0.5]
    assert "line 2" in result.stderr


def test_compare_keeps_a_run_whose_annotations_cannot_be_read(folder: Path) -> None:
    broken = register()
    external(folder, broken).mkdir()
    sound = register()
    annotate(sound, "kaggle", "public=0.5")
    result = compared("--json")
    assert result.exit_code == 5
    assert [run["values"] for run in document(result)["runs"]] == [[0.5], [None]]
    assert broken in result.stderr


def test_compare_warns_about_a_skipped_folder(folder: Path) -> None:
    register()
    (folder / "ori-runs" / "stray").mkdir()
    result = compared()
    assert result.exit_code == 0
    assert "stray" in result.stderr


def test_compare_uses_the_given_runs_directory() -> None:
    run = register("elsewhere", "--runs-dir", "other")
    assert document(ok("compare", "--runs-dir", "other", "--json"))["runs"][0]["run_id"] == run


def test_compare_reports_damage_when_it_hides_a_column(folder: Path) -> None:
    damaged = register()
    annotate(damaged, "kaggle", "private=0.7")
    external(folder, damaged).write_bytes(b"{broken\n")
    annotate(register(), "kaggle", "public=0.9")
    result = compared("--metric", "private")
    # Spec 0.2 section 2: the column may be in the unread data, so this is exit 5, not 2.
    refused(result, 5)
    assert "'private'" in result.stderr
    assert damaged in result.stderr
    assert "line 1" in result.stderr


def test_compare_keeps_exit_2_for_a_duplicate_column_in_a_damaged_store(folder: Path) -> None:
    damaged = register()
    external(folder, damaged).write_bytes(b"{broken\n")
    annotate(register(), "kaggle", "public=0.9")
    result = compared("--metric", "public", "--metric", "public")
    refused(result)
    assert damaged in result.stderr


def columns_of(line: str) -> int:
    """Terminal cells taken: wide characters take two, combining marks none."""
    return sum(
        0
        if unicodedata.category(char) in ("Mn", "Me")
        else 2
        if unicodedata.east_asian_width(char) in ("W", "F")
        else 1
        for char in line
    )


@pytest.mark.parametrize("charset", ["utf-8", "cp1252"])
def test_compare_aligns_wide_combining_and_unencodable_names(charset: str) -> None:
    for name in ("plain", "日本語の実験", "café", "ok ✓"):
        annotate(register(name), "kaggle", "public=7")
    result = CliRunner(charset=charset).invoke(app, ["runs", "compare"])
    assert result.exit_code == 0, result.stderr
    rows = result.stdout.splitlines()[:-1]
    assert len(rows) == 5
    starts = {columns_of(row[: row.rindex("  ") + 2]) for row in rows}
    assert len(starts) == 1, rows
