"""Rank estimate, quota and dry run of a submission (Kaggle spec sections 2 to 4)."""

import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ori.application.validate_table import validate_submission
from ori.domain.compare import ColumnRef
from ori.domain.contracts import SubmissionSpec
from ori.domain.errors import InputError
from ori.domain.issues import ValidationReport
from ori.domain.kaggle import (
    Direction,
    KaggleCode,
    QuotaStatus,
    RankEstimate,
    SubmissionRecord,
    check_submission,
    estimate_rank,
    find_duplicate,
    quota_status,
)
from ori.domain.runs import current_values
from ori.domain.values import parse_float
from ori.infrastructure.kaggle_store import KaggleStore, file_digest, read_scores
from ori.infrastructure.run_store import RunStore


def parse_score(text: str, option: str) -> float:
    """Read a finite score with the strict float rules."""
    value = parse_float(text)
    if value is None or not math.isfinite(value):
        raise InputError(f"{option} needs a finite number: {text[:80]!r}")
    return value


def run_score(store: RunStore, run_id: str, column: ColumnRef) -> float:
    """Return the current value of ``[SOURCE:]NAME`` for a run, as the user recorded it."""
    annotations, bad = store.read_annotations(run_id)
    if bad:
        # A damaged line may hold the value: refuse rather than answer from what is left.
        raise InputError(f"cannot read all annotations of {run_id}; see 'ori runs show'")
    found = [
        value
        for value in current_values(annotations)
        if value.name == column.name and column.source in (None, value.annotation.source)
    ]
    label = column.name if column.source is None else f"{column.source}:{column.name}"
    if not found:
        raise InputError(f"run {run_id} has no value {label[:80]!r}")
    if len(found) > 1:
        raise InputError(f"{column.name!r} has more than one source in {run_id}; give SOURCE:NAME")
    return found[0].value


def rank_of(board: Path, score: float, direction: Direction, score_column: str) -> RankEstimate:
    """Estimate the rank of ``score`` against the snapshot in ``board``."""
    return estimate_rank(read_scores(board, score_column), score, direction)


@dataclass(frozen=True)
class QuotaView:
    """Quota numbers, and the verdict for one file when there is one."""

    status: QuotaStatus
    duplicate_of: SubmissionRecord | None
    reasons: tuple[KaggleCode, ...]
    # Ledger lines that could not be read. The numbers count the lines that could.
    problems: tuple[str, ...] = ()


def quota_view(store: KaggleStore, slug: str, now: datetime, file: Path | None) -> QuotaView:
    """Read the ledger of ``slug`` and judge ``file`` against it."""
    quota = store.load_quota(slug)
    records, problems = store.read_records(slug)
    status = quota_status(quota, records, now)
    duplicate = None
    if file is not None:
        duplicate = find_duplicate(records, file_digest(file)[0])
    reasons = check_submission(status, duplicate) if file else ()
    return QuotaView(status, duplicate, reasons, tuple(problems))


@dataclass(frozen=True)
class Simulation:
    """The outcome of a dry run. ``view`` and ``rank`` are None when not asked for or not run."""

    report: ValidationReport
    view: QuotaView | None
    rank: RankEstimate | None

    @property
    def valid(self) -> bool:
        return self.report.valid

    @property
    def ready(self) -> bool:
        return self.valid and (self.view is None or not self.view.reasons)


def simulate(
    file: Path,
    sample: Path,
    spec: SubmissionSpec,
    *,
    competition: tuple[KaggleStore, str, datetime] | None,
    ranking: tuple[Path, float, Direction, str] | None,
) -> Simulation:
    """Validate ``file`` against ``sample``; only if valid, check quota and estimate the rank."""
    report = validate_submission(file, spec, reference=sample)
    if not report.valid:
        return Simulation(report, None, None)
    view = None if competition is None else quota_view(*competition, file)
    rank = None if ranking is None else rank_of(ranking[0], ranking[1], ranking[2], ranking[3])
    return Simulation(report, view, rank)
