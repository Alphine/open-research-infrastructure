"""The ``ori runs`` commands (spec sections 1 and 6)."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer

from ori.cli.commands import JsonOption, OriCommand
from ori.cli.output import clean, emit, emit_json
from ori.domain.errors import InputError, RunStoreError
from ori.domain.runs import (
    LATEST,
    Annotation,
    CurrentValue,
    RunRecord,
    check_label,
    check_note,
    check_run_reference,
    current_values,
    is_run_id,
    looks_like_credential,
    parse_metrics,
    parse_observed_at,
)
from ori.infrastructure.run_store import EXTERNAL_FILE, RunStore, SkippedRun

# What every value reported by the user is called wherever it is shown.
_SELF_REPORTED = "self-reported"
_DEFAULT_RUNS_DIR = "ori-runs"

runs_app = typer.Typer(no_args_is_help=True)

RunArgument = Annotated[str, typer.Argument(metavar="RUN", help="A run ID, or 'latest'.")]
RunsDirOption = Annotated[
    str, typer.Option("--runs-dir", metavar="PATH", help="Where run records are kept.")
]
NoteOption = Annotated[str | None, typer.Option("--note", metavar="TEXT", help="Free text.")]


def _open(runs_dir: str) -> RunStore:
    # Path("") is the working directory, which is never what was meant.
    if not runs_dir:
        raise InputError("--runs-dir is empty")
    return RunStore(Path(runs_dir))


def _warn_credentials(**texts: str | None) -> None:
    for option, text in texts.items():
        if text is not None and looks_like_credential(text):
            # The text itself is not repeated: it may be the secret.
            message = (
                f"Warning: --{option} looks like it holds a credential. It was saved as given."
            )
            emit([message], err=True)


def _warn_skipped(skipped: Sequence[SkippedRun]) -> None:
    if skipped:
        emit((f"Warning: skipped {item.name}: {item.reason}" for item in skipped), err=True)


def _resolve(store: RunStore, reference: str) -> str:
    if reference != LATEST:
        return reference
    records, skipped = store.list_runs()
    _warn_skipped(skipped)
    if not records:
        # A folder named like a run that cannot be read is a corrupt record, not an absence.
        if any(is_run_id(item.name) for item in skipped):
            raise RunStoreError("no run can be read")
        raise InputError("there are no runs yet")
    return records[0].run_id


@runs_app.command("register", cls=OriCommand)
def register(
    name: Annotated[str, typer.Option("--name", metavar="TEXT", help="What was run.")],
    note: NoteOption = None,
    runs_dir: RunsDirOption = _DEFAULT_RUNS_DIR,
    as_json: JsonOption = False,
) -> None:
    """Record a run that ORI did not execute, and print its ID."""
    name = check_label(name, "--name")
    if note is not None:
        note = check_note(note)
    record = _open(runs_dir).register(name, note)
    _warn_credentials(name=record.name, note=record.note)
    if as_json:
        emit_json(record.model_dump(mode="json"))
    else:
        emit([record.run_id])


@runs_app.command("annotate", cls=OriCommand)
def annotate(
    run: RunArgument,
    source: Annotated[
        str, typer.Option("--source", metavar="TEXT", help="Where the values were seen.")
    ],
    metric: Annotated[
        list[str] | None,
        typer.Option("--metric", metavar="NAME=VALUE", help="May be repeated."),
    ] = None,
    observed_at: Annotated[
        str | None,
        typer.Option(
            "--observed-at", metavar="ISO8601", help="When they were seen, with a UTC offset."
        ),
    ] = None,
    note: NoteOption = None,
    runs_dir: RunsDirOption = _DEFAULT_RUNS_DIR,
    as_json: JsonOption = False,
) -> None:
    """Add externally observed values to a run. Nothing already recorded changes."""
    # Every argument is checked before the file system is touched.
    check_run_reference(run)
    source = check_label(source, "--source")
    metrics = parse_metrics(metric or [])
    moment = None if observed_at is None else parse_observed_at(observed_at)
    if note is not None:
        note = check_note(note)
    if not metrics and note is None:
        raise InputError("give at least one --metric or a --note")
    store = _open(runs_dir)
    run_id = _resolve(store, run)
    annotation = store.annotate(
        run_id, source=source, metrics=metrics, observed_at=moment, note=note
    )
    _warn_credentials(note=annotation.note)
    if as_json:
        document = annotation.model_dump(mode="json")
        emit_json({"schema_version": "1.0", "run_id": run_id, "annotation": document})
    else:
        emit([f"Annotated {run_id} (annotation {annotation.annotation_id})"])


@runs_app.command("list", cls=OriCommand)
def list_command(runs_dir: RunsDirOption = _DEFAULT_RUNS_DIR, as_json: JsonOption = False) -> None:
    """List runs, newest first."""
    records, skipped = _open(runs_dir).list_runs()
    _warn_skipped(skipped)
    if as_json:
        runs = [record.model_dump(mode="json") for record in records]
        emit_json({"schema_version": "1.0", "runs": runs})
    elif records:
        emit(f"{record.run_id}  {record.registered_at}  {record.name}" for record in records)


@runs_app.command("show", cls=OriCommand)
def show(
    run: RunArgument,
    history: Annotated[bool, typer.Option("--history", help="Show every annotation.")] = False,
    runs_dir: RunsDirOption = _DEFAULT_RUNS_DIR,
    as_json: JsonOption = False,
) -> None:
    """Show one run and the values reported for it."""
    check_run_reference(run)
    store = _open(runs_dir)
    run_id = _resolve(store, run)
    record = store.load(run_id)
    annotations, bad_lines = store.read_annotations(run_id)
    current = current_values(annotations)
    if as_json:
        external: dict[str, object] = {
            "provenance": _SELF_REPORTED,
            "current": [_value_document(value) for value in current],
            "notes": [_note_document(item) for item in annotations if item.note is not None],
            "unreadable_lines": [bad.line for bad in bad_lines],
        }
        if history:
            external["history"] = [item.model_dump(mode="json") for item in annotations]
        emit_json(
            {"schema_version": "1.0", "run": record.model_dump(mode="json"), "external": external}
        )
    else:
        details = _history_lines(annotations) if history else _note_lines(annotations)
        emit([*_record_lines(record), *_value_lines(current), *details])
    # What could be read has been shown; the damage still has to be reported.
    if bad_lines:
        path = Path(runs_dir) / run_id / EXTERNAL_FILE
        named = ", ".join(f"line {bad.line} ({bad.reason})" for bad in bad_lines)
        raise RunStoreError(f"{path}: cannot read {named}")


def _value_document(value: CurrentValue) -> dict[str, object]:
    return {
        "source": value.annotation.source,
        "name": value.name,
        "value": value.value,
        "annotation_id": value.annotation.annotation_id,
        "recorded_at": value.annotation.recorded_at,
        "observed_at": value.annotation.observed_at,
    }


def _note_document(annotation: Annotation) -> dict[str, object]:
    return {
        "annotation_id": annotation.annotation_id,
        "source": annotation.source,
        "recorded_at": annotation.recorded_at,
        "note": annotation.note,
    }


def _quoted(text: str) -> str:
    return json.dumps(clean(text), ensure_ascii=False)


def _indented(text: str, indent: str) -> list[str]:
    # Every line is indented, so that a note cannot pose as a line of the report.
    return [indent + line for line in text.replace("\r\n", "\n").split("\n")]


def _when(annotation: Annotation) -> str:
    observed = "" if annotation.observed_at is None else f"; observed {annotation.observed_at}"
    return f"recorded {annotation.recorded_at}{observed}"


def _record_lines(record: RunRecord) -> list[str]:
    lines = [
        f"Run: {record.run_id}",
        f"Name: {record.name}",
        f"Origin: {record.origin}",
        f"Status: {record.status}",
        f"Registered at: {record.registered_at}",
    ]
    if record.note is not None:
        lines += ["Note:", *_indented(record.note, "  ")]
    lines.append(f"Not captured: {', '.join(record.not_captured)}")
    return lines


def _value_lines(current: Sequence[CurrentValue]) -> list[str]:
    values = [
        f"  {value.name} = {value.value!r} ({_SELF_REPORTED}; "
        f"source {_quoted(value.annotation.source)}; {_when(value.annotation)})"
        for value in current
    ]
    return [f"External values ({_SELF_REPORTED}):", *(values or ["  none"])]


def _note_lines(annotations: Sequence[Annotation]) -> list[str]:
    lines: list[str] = []
    for item in annotations:
        if item.note is not None:
            lines.append(f"  source {_quoted(item.source)}; {_when(item)}")
            lines += _indented(item.note, "    ")
    return [f"Annotation notes ({_SELF_REPORTED}):", *lines] if lines else []


def _history_lines(annotations: Sequence[Annotation]) -> list[str]:
    lines: list[str] = []
    for item in annotations:
        lines.append(
            f"  annotation {item.annotation_id}; source {_quoted(item.source)}; {_when(item)}"
        )
        lines += [
            f"    {name} = {value!r} ({_SELF_REPORTED})" for name, value in item.metrics.items()
        ]
        if item.note is not None:
            lines += ["    note:", *_indented(item.note, "      ")]
    return [f"History ({_SELF_REPORTED}, oldest first):", *(lines or ["  none"])]
