"""Run ORI and read its JSON. No Streamlit here, so that it can be tested without it."""

import json
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class Outcome:
    """What one ORI command did. ``document`` is None when stdout held no JSON object."""

    code: int
    document: dict[str, object] | None
    stderr: str

    @property
    def ok(self) -> bool:
        return self.code == 0


def run_ori(args: Sequence[str], *, cwd: Path | None = None) -> Outcome:
    """Run ``python -m ori ARGS --json`` without a shell and without launching ``ori.exe``."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            [sys.executable, "-m", "ori", *args, "--json"],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Outcome(1, None, f"ori did not finish in {TIMEOUT_SECONDS} seconds")
    document: dict[str, object] | None = None
    try:
        parsed = json.loads(done.stdout)
        if isinstance(parsed, dict):
            document = parsed
    except ValueError:
        pass  # empty or not JSON: stderr says why
    return Outcome(done.returncode, document, done.stderr.strip())


def simulate_args(
    *,
    file: str,
    sample: str,
    contract: str,
    competition: str | None,
    board: str | None,
    score: str | None,
    direction: str,
    kaggle_dir: str,
) -> list[str]:
    """Arguments of ``ori kaggle simulate`` for what the form holds; empty fields are left out."""
    args = ["kaggle", "simulate", "--file", file, "--sample", sample, "--contract", contract]
    if competition:
        args += ["--competition", competition, "--kaggle-dir", kaggle_dir]
    if board and score:
        args += ["--board", board, "--score", score, "--direction", direction]
    return args


def record_args(*, competition: str, file: str, score: str | None, kaggle_dir: str) -> list[str]:
    """Arguments of ``ori kaggle quota record``."""
    args = ["kaggle", "quota", "record", "--competition", competition, "--file", file]
    if score:
        args += ["--score", score]
    return [*args, "--kaggle-dir", kaggle_dir]


def compare_args(runs_dir: str) -> list[str]:
    """Arguments of ``ori runs compare``."""
    return ["runs", "compare", "--runs-dir", runs_dir]


def as_table(document: dict[str, object]) -> list[dict[str, object]]:
    """Turn a ``runs compare`` document into one dict per run, for a table."""
    columns = document.get("columns")
    runs = document.get("runs")
    if not isinstance(columns, list) or not isinstance(runs, list):
        return []
    names = [f"{c.get('source')}:{c.get('name')}" for c in columns if isinstance(c, dict)]
    rows: list[dict[str, object]] = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        row: dict[str, object] = {"run": run.get("run_id"), "name": run.get("name")}
        values = run.get("values")
        if isinstance(values, list):
            row.update(zip(names, values, strict=False))
        rows.append(row)
    return rows
