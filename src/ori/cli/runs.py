"""The ``ori runs`` commands (spec sections 1 and 6)."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer

from ori.cli.commands import JsonOption, OriCommand
from ori.cli.output import clean, emit, emit_json, printable, width
from ori.domain.compare import Column, Comparison, compare, parse_column
from ori.domain.errors import InputError, RunStoreError, UnknownColumnError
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


_FOOTER = "Self-reported values. ORI does not check that runs used the same data or metric."


def _read_values(
    store: RunStore, records: Sequence[RunRecord]
) -> tuple[list[tuple[RunRecord, dict[Column, float]]], list[str]]:
    """Return the current values of each run, and what could not be read."""
    runs: list[tuple[RunRecord, dict[Column, float]]] = []
    problems: list[str] = []
    for record in records:
        try:
            annotations, bad_lines = store.read_annotations(record.run_id)
        except RunStoreError as error:
            annotations, bad_lines = [], []
            problems.append(f"{record.run_id}: {error}")
        problems += [f"{record.run_id}: line {bad.line} ({bad.reason})" for bad in bad_lines]
        values = {
            Column(value.annotation.source, value.name): value.value
            for value in current_values(annotations)
        }
        runs.append((record, values))
    return runs, problems


def _number(value: float | None) -> str:
    return "-" if value is None else format(value, ".10g")


def _comparison_lines(comparison: Comparison) -> list[str]:
    header = ["run", "name"] + [f"{column.source}:{column.name}" for column in comparison.columns]
    table = [header]
    for row in comparison.rows:
        table.append(
            [row.record.run_id, row.record.name] + [_number(value) for value in row.values]
        )
    if comparison.gap is not None:
        header.append("gap")
        for cells, row in zip(table[1:], comparison.rows, strict=True):
            cells.append(_number(row.gap))
    # Measured as they will be written: cleaned, escaped, and in terminal cells.
    table = [[printable(cell) for cell in cells] for cells in table]
    widths = [max(width(cells[index]) for cells in table) for index in range(len(header))]
    lines = [
        "  ".join(
            cell + " " * (wanted - width(cell)) for cell, wanted in zip(cells, widths, strict=True)
        ).rstrip()
        for cells in table
    ]
    return [*lines, _FOOTER]


def _column_document(column: Column) -> dict[str, str]:
    return {"source": column.source, "name": column.name}


def _comparison_document(comparison: Comparison) -> dict[str, object]:
    gap = None
    if comparison.gap is not None:
        minuend, subtrahend = comparison.gap
        gap = {
            "minuend": _column_document(minuend),
            "subtrahend": _column_document(subtrahend),
        }
    return {
        "schema_version": "1.0",
        "provenance": _SELF_REPORTED,
        "columns": [_column_document(column) for column in comparison.columns],
        "gap": gap,
        "runs": [
            {
                "run_id": row.record.run_id,
                "name": row.record.name,
                "registered_at": row.record.registered_at,
                "values": list(row.values),
                "gap": row.gap,
            }
            for row in comparison.rows
        ],
    }


@runs_app.command("compare", cls=OriCommand)
def compare_command(
    metric: Annotated[
        list[str] | None,
        typer.Option("--metric", metavar="[SOURCE:]NAME", help="Column to show. May be repeated."),
    ] = None,
    sort: Annotated[
        str | None,
        typer.Option("--sort", metavar="[SOURCE:]NAME", help="Order by it, highest first."),
    ] = None,
    ascending: Annotated[bool, typer.Option("--ascending", help="Lowest first.")] = False,
    gap: Annotated[
        tuple[str, str] | None,
        typer.Option("--gap", metavar="A B", help="Add the column A minus B."),
    ] = None,
    runs_dir: RunsDirOption = _DEFAULT_RUNS_DIR,
    as_json: JsonOption = False,
) -> None:
    """Show the external values of all runs side by side."""
    # Every argument is checked before the file system is touched.
    metrics = [parse_column(text, "--metric") for text in metric or []]
    by = None if sort is None else parse_column(sort, "--sort")
    if ascending and by is None:
        raise InputError("--ascending needs --sort")
    pair = None if gap is None else (parse_column(gap[0], "--gap"), parse_column(gap[1], "--gap"))
    store = _open(runs_dir)
    records, skipped = store.list_runs()
    _warn_skipped(skipped)
    runs, problems = _read_values(store, records)
    try:
        comparison = compare(runs, metrics=metrics, sort=by, ascending=ascending, gap=pair)
    except UnknownColumnError as error:
        if not problems:
            raise
        # The column may be missing only because its data cannot be read.
        raise RunStoreError(f"{error}; cannot read " + "; ".join(problems)) from error
    except InputError:
        emit((f"Warning: cannot read {problem}" for problem in problems), err=True)
        raise
    if as_json:
        emit_json(_comparison_document(comparison))
    elif comparison.rows:
        emit(_comparison_lines(comparison))
    # What could be read has been shown; the damage still has to be reported.
    if problems:
        raise RunStoreError("cannot read " + "; ".join(problems))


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
