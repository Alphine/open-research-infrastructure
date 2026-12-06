"""The ``ori kaggle`` commands (Kaggle spec sections 1 to 4). Nothing here contacts Kaggle."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from ori.application.kaggle import (
    QuotaView,
    parse_score,
    quota_view,
    rank_of,
    run_score,
    simulate,
)
from ori.cli.commands import JsonOption, OriCommand
from ori.cli.exit_codes import ExitCode
from ori.cli.output import clean, emit, emit_json, report_lines
from ori.cli.runs import _resolve as resolve_run
from ori.domain.compare import parse_column
from ori.domain.errors import InputError, RunStoreError
from ori.domain.kaggle import (
    CAVEAT,
    Direction,
    Quota,
    QuotaStatus,
    RankEstimate,
    SubmissionRecord,
    check_slug,
    parse_moment,
    stamp,
)
from ori.domain.runs import check_note, check_run_reference
from ori.infrastructure.kaggle_store import KaggleStore, file_digest, new_record_id
from ori.infrastructure.run_store import RunStore
from ori.infrastructure.yaml_loader import load_contract, load_manifest

kaggle_app = typer.Typer(no_args_is_help=True)
quota_app = typer.Typer(no_args_is_help=True)
kaggle_app.add_typer(quota_app, name="quota", help="Track the submission quota of a competition.")

_DEFAULT_KAGGLE_DIR = "ori-kaggle"
_DEFAULT_RUNS_DIR = "ori-runs"

BoardOption = Annotated[
    str, typer.Option("--board", metavar="PATH", help="Leaderboard CSV you downloaded.")
]
ScoreOption = Annotated[str | None, typer.Option("--score", metavar="VALUE", help="Your score.")]
RunOption = Annotated[
    str | None, typer.Option("--run", metavar="RUN", help="Take the score from this run.")
]
MetricOption = Annotated[
    str | None,
    typer.Option("--metric", metavar="[SOURCE:]NAME", help="Recorded value to use with --run."),
]
DirectionOption = Annotated[
    str, typer.Option("--direction", metavar="higher|lower", help="Which score is better.")
]
ScoreColumnOption = Annotated[
    str, typer.Option("--score-column", metavar="NAME", help="Score column of the board.")
]
RunsDirOption = Annotated[
    str, typer.Option("--runs-dir", metavar="PATH", help="Where run records are kept.")
]
KaggleDirOption = Annotated[
    str, typer.Option("--kaggle-dir", metavar="PATH", help="Where quota ledgers are kept.")
]
CompetitionOption = Annotated[
    str, typer.Option("--competition", metavar="SLUG", help="Competition name, as in its URL.")
]
NowOption = Annotated[
    str | None, typer.Option("--now", metavar="ISO8601", help="Pretend it is this moment.")
]


def _now() -> datetime:
    return datetime.now(UTC)


def _moment(text: str | None, option: str) -> datetime:
    return _now() if text is None else parse_moment(text, option)


def _number(value: float | None) -> str:
    return "-" if value is None else format(value, ".10g")


def _direction(text: str) -> Direction:
    if text == "higher":
        return "higher"
    if text == "lower":
        return "lower"
    raise InputError(f"--direction is 'higher' or 'lower': {text[:80]!r}")


def _store(directory: str) -> KaggleStore:
    # Path("") is the working directory, which is never what was meant.
    if not directory:
        raise InputError("--kaggle-dir is empty")
    return KaggleStore(Path(directory))


def _path(text: str, option: str) -> Path:
    if not text:
        raise InputError(f"{option} is empty")
    return Path(text)


def _score(
    score: str | None, run: str | None, metric: str | None, runs_dir: str
) -> tuple[float, str]:
    """Return the score and where it came from. Checks arguments before reading anything."""
    if (score is None) == (run is None):
        raise InputError("give exactly one of --score and --run")
    if score is not None:
        if metric is not None:
            raise InputError("--metric goes with --run")
        return parse_score(score, "--score"), "cli"
    assert run is not None  # noqa: S101 - narrowed by the check above
    if metric is None:
        raise InputError("--run needs --metric")
    reference = check_run_reference(run)
    column = parse_column(metric, "--metric")
    if not runs_dir:
        raise InputError("--runs-dir is empty")
    store = RunStore(Path(runs_dir))
    return run_score(store, resolve_run(store, reference), column), "run"


def _rank_document(rank: RankEstimate, source: str) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "kind": "kaggle_rank",
        "direction": rank.direction,
        "score": rank.score,
        "score_source": source,
        "rank": rank.rank,
        "of": rank.of,
        "percentile": rank.percentile,
        "above": rank.above,
        "below": rank.below,
        "beats_best": rank.beats_best,
        "caveat": CAVEAT,
    }


def _rank_lines(rank: RankEstimate, source: str) -> list[str]:
    origin = "given on the command line" if source == "cli" else "recorded in a run"
    return [
        f"Estimated rank: {rank.rank} of {rank.of} (top {_number(rank.percentile)}%)",
        f"Score: {_number(rank.score)} ({rank.direction} is better; {origin})",
        f"Next score above: {_number(rank.above)}",
        f"Next score below: {_number(rank.below)}",
        "Beats the best score on the board." if rank.beats_best else "Does not beat the best.",
        *CAVEAT.splitlines(),
    ]


@kaggle_app.command("rank", cls=OriCommand)
def rank_command(
    board: BoardOption,
    score: ScoreOption = None,
    run: RunOption = None,
    metric: MetricOption = None,
    direction: DirectionOption = "higher",
    score_column: ScoreColumnOption = "Score",
    runs_dir: RunsDirOption = _DEFAULT_RUNS_DIR,
    as_json: JsonOption = False,
) -> None:
    """Estimate your rank against a leaderboard snapshot."""
    way = _direction(direction)
    board_path = _path(board, "--board")
    value, source = _score(score, run, metric, runs_dir)
    estimate = rank_of(board_path, value, way, score_column)
    if as_json:
        emit_json(_rank_document(estimate, source))
    else:
        emit(_rank_lines(estimate, source))


def _status_document(status: QuotaStatus) -> dict[str, object]:
    return {
        "used_today": status.used_today,
        "daily": status.daily,
        "remaining_today": status.remaining_today,
        "used_total": status.used_total,
        "total": status.total,
        "remaining_total": status.remaining_total,
        "resets_at": stamp(status.resets_at),
        "seconds_to_reset": status.seconds_to_reset,
        "days_left": status.days_left,
        "suggested_today": status.suggested_today,
    }


def _status_lines(status: QuotaStatus) -> list[str]:
    hours, rest = divmod(status.seconds_to_reset, 3600)
    left = "unlimited" if status.remaining_total is None else str(status.remaining_total)
    lines = [
        f"Today (UTC): {status.used_today} of {status.daily} used, {status.remaining_today} left",
        f"Total: {status.used_total} used, {left} left",
        f"Resets at {stamp(status.resets_at)} (in {hours}h {rest // 60}m)",
    ]
    if status.days_left is not None:
        lines.append(f"Days left: {status.days_left}")
    lines.append(f"Suggestion (pacing, not a limit): up to {status.suggested_today} today")
    return lines


def _report_damage(view: QuotaView | None) -> None:
    """After the output: what was shown counted the readable lines only (exit 5)."""
    if view is not None and view.problems:
        raise RunStoreError("cannot read the ledger: " + "; ".join(view.problems))


def _read_quota_view(
    directory: str, slug: str, now: datetime, file: Path | None
) -> tuple[QuotaView, KaggleStore]:
    store = _store(directory)
    return quota_view(store, check_slug(slug), now, file), store


@quota_app.command("set", cls=OriCommand)
def quota_set(
    competition: CompetitionOption,
    daily: Annotated[int, typer.Option("--daily", metavar="N", help="Submissions per UTC day.")],
    total: Annotated[
        int | None, typer.Option("--total", metavar="N", help="Submissions in all.")
    ] = None,
    ends_at: Annotated[
        str | None, typer.Option("--ends-at", metavar="ISO8601", help="Deadline.")
    ] = None,
    kaggle_dir: KaggleDirOption = _DEFAULT_KAGGLE_DIR,
    as_json: JsonOption = False,
) -> None:
    """Set the limits of a competition. Replaces earlier limits; the ledger is kept."""
    slug = check_slug(competition)
    end = None if ends_at is None else stamp(parse_moment(ends_at, "--ends-at"))
    try:
        quota = Quota(schema_version="1.0", daily=daily, total=total, ends_at=end)
    except ValueError as error:
        raise InputError("--daily and --total must be whole numbers from 1 to 1000000") from error
    _store(kaggle_dir).set_quota(slug, quota)
    if as_json:
        emit_json(
            {"schema_version": "1.0", "kind": "kaggle_quota", **quota.model_dump(mode="json")}
        )
    else:
        emit([f"Quota set for {slug}: {daily} per day"])


@quota_app.command("record", cls=OriCommand)
def quota_record(
    competition: CompetitionOption,
    file: Annotated[str, typer.Option("--file", metavar="PATH", help="The file you submitted.")],
    at: Annotated[str | None, typer.Option("--at", metavar="ISO8601", help="When.")] = None,
    score: ScoreOption = None,
    failed: Annotated[bool, typer.Option("--failed", help="It did not use quota.")] = False,
    note: Annotated[str | None, typer.Option("--note", metavar="TEXT", help="Free text.")] = None,
    kaggle_dir: KaggleDirOption = _DEFAULT_KAGGLE_DIR,
    as_json: JsonOption = False,
) -> None:
    """Record a submission you made, so that quota and duplicates can be tracked."""
    slug = check_slug(competition)
    moment = _moment(at, "--at")
    value = None if score is None else parse_score(score, "--score")
    text = None if note is None else check_note(note)
    path = _path(file, "--file")
    store = _store(kaggle_dir)
    store.load_quota(slug)
    digest, size = file_digest(path)
    try:
        record = SubmissionRecord(
            schema_version="1.0",
            record_id=new_record_id(),
            submitted_at=stamp(moment),
            file_name=path.name,
            size=size,
            sha256=digest,
            score=value,
            counted=not failed,
            note=text,
        )
    except ValueError as error:
        raise InputError("the file name is not usable in a record") from error
    store.append(slug, record)
    if as_json:
        emit_json(record.model_dump(mode="json"))
    else:
        emit([f"Recorded {record.record_id}: {clean(record.file_name)} ({digest[:12]})"])


@quota_app.command("status", cls=OriCommand)
def quota_status_command(
    competition: CompetitionOption,
    now: NowOption = None,
    kaggle_dir: KaggleDirOption = _DEFAULT_KAGGLE_DIR,
    as_json: JsonOption = False,
) -> None:
    """Show what is left of the quota."""
    moment = _moment(now, "--now")
    view, _ = _read_quota_view(kaggle_dir, competition, moment, None)
    if as_json:
        emit_json(
            {
                "schema_version": "1.0",
                "kind": "kaggle_quota_status",
                **_status_document(view.status),
            }
        )
    else:
        emit(_status_lines(view.status))
    _report_damage(view)


@quota_app.command("check", cls=OriCommand)
def quota_check(
    competition: CompetitionOption,
    file: Annotated[str, typer.Option("--file", metavar="PATH", help="File to submit.")],
    now: NowOption = None,
    kaggle_dir: KaggleDirOption = _DEFAULT_KAGGLE_DIR,
    as_json: JsonOption = False,
) -> None:
    """Say whether submitting this file now would waste quota."""
    moment = _moment(now, "--now")
    path = _path(file, "--file")
    view, _ = _read_quota_view(kaggle_dir, competition, moment, path)
    ok = not view.reasons
    if as_json:
        emit_json(
            {
                "schema_version": "1.0",
                "kind": "kaggle_quota_check",
                "ok": ok,
                "reasons": [reason.value for reason in view.reasons],
                "duplicate_of": None if view.duplicate_of is None else view.duplicate_of.record_id,
                "quota": _status_document(view.status),
            }
        )
    else:
        emit(["OK to submit" if ok else "Do not submit", *[f"  {r.value}" for r in view.reasons]])
    _report_damage(view)
    raise typer.Exit(ExitCode.OK if ok else ExitCode.INVALID_DATA)


@kaggle_app.command("simulate", cls=OriCommand)
def simulate_command(
    file: Annotated[str, typer.Option("--file", metavar="PATH", help="Submission CSV.")],
    sample: Annotated[
        str, typer.Option("--sample", metavar="PATH", help="The competition's sample submission.")
    ],
    contract: Annotated[
        str | None, typer.Option("--contract", metavar="PATH", help="Standalone contract.")
    ] = None,
    config: Annotated[
        str | None, typer.Option("--config", metavar="PATH", help="Project manifest.")
    ] = None,
    board: Annotated[
        str | None, typer.Option("--board", metavar="PATH", help="Leaderboard CSV.")
    ] = None,
    score: ScoreOption = None,
    run: RunOption = None,
    metric: MetricOption = None,
    direction: DirectionOption = "higher",
    score_column: ScoreColumnOption = "Score",
    competition: Annotated[
        str | None, typer.Option("--competition", metavar="SLUG", help="Check its quota.")
    ] = None,
    now: NowOption = None,
    runs_dir: RunsDirOption = _DEFAULT_RUNS_DIR,
    kaggle_dir: KaggleDirOption = _DEFAULT_KAGGLE_DIR,
    as_json: JsonOption = False,
) -> None:
    """Dry run: validate against the sample, check quota and duplicates, estimate rank."""
    way = _direction(direction)
    file_path = _path(file, "--file")
    sample_path = _path(sample, "--sample")
    if board is None and (score is not None or run is not None or metric is not None):
        raise InputError("--score, --run and --metric go with --board")
    slug = None if competition is None else check_slug(competition)
    moment = _moment(now, "--now")
    if contract is not None and config is None:
        spec = load_contract(Path(contract))
    elif config is not None and contract is None:
        spec = load_manifest(Path(config)).require_submission()
    else:
        raise InputError("give exactly one of --contract and --config")
    ranking = None
    source = "cli"
    if board is not None:
        value, source = _score(score, run, metric, runs_dir)
        ranking = (_path(board, "--board"), value, way, score_column)
    ledger = None if slug is None else (_store(kaggle_dir), slug, moment)
    result = simulate(file_path, sample_path, spec, competition=ledger, ranking=ranking)
    view, rank = result.view, result.rank
    if as_json:
        emit_json(
            {
                "schema_version": "1.0",
                "kind": "kaggle_simulation",
                "valid": result.valid,
                "ready": result.ready,
                "validation": result.report.model_dump(mode="json"),
                "duplicate_of": None
                if view is None or view.duplicate_of is None
                else view.duplicate_of.record_id,
                "reasons": [] if view is None else [r.value for r in view.reasons],
                "quota": None if view is None else _status_document(view.status),
                "rank": None if rank is None else _rank_document(rank, source),
            }
        )
    else:
        lines = report_lines(result.report)
        if view is not None:
            lines += ["", *_status_lines(view.status)]
            lines += [f"  warning {reason.value}" for reason in view.reasons]
        if rank is not None:
            lines += ["", *_rank_lines(rank, source)]
        lines += ["", f"Ready to submit: {'yes' if result.ready else 'no'}"]
        emit(lines)
    if result.valid:
        _report_damage(view)
    raise typer.Exit(ExitCode.OK if result.valid else ExitCode.INVALID_DATA)
