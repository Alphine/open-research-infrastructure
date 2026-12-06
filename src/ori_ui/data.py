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


@dataclass(frozen=True)
class Advice:
    """One recommendation. ``level`` is ``error``, ``warning``, ``info`` or ``success``."""

    level: str
    text: str


_FIXES = {
    "ID_SET_MISMATCH": "Make the id column hold exactly the IDs of the sample submission.",
    "OUT_OF_RANGE": "Clip or rescale the values into the range the contract allows.",
    "ROW_COUNT": "Check that the file has the number of rows the contract expects.",
}


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def recommend(result: dict[str, object]) -> list[Advice]:
    """Plain-language next steps from a ``kaggle simulate`` document. Pacing advice only."""
    advice: list[Advice] = []
    validation = result.get("validation")
    issues = validation.get("issues") if isinstance(validation, dict) else None
    if not result.get("valid"):
        seen: set[str] = set()
        for issue in issues if isinstance(issues, list) else []:
            code = issue.get("code") if isinstance(issue, dict) else None
            if isinstance(code, str) and code not in seen:
                seen.add(code)
                fix = _FIXES.get(code, "Read the message in the table and fix that column.")
                advice.append(Advice("error", f"{code}: {fix}"))
        advice.append(Advice("error", "Fix these before you submit."))
        return advice

    if result.get("duplicate_of"):
        advice.append(Advice("warning", "This file is identical to one you already recorded."))
    quota = result.get("quota")
    if isinstance(quota, dict):
        today = _number(quota.get("remaining_today"))
        total = _number(quota.get("remaining_total"))
        if today == 0:
            advice.append(
                Advice("warning", f"No submissions left today. Wait for {quota.get('resets_at')}.")
            )
        elif total is not None and total <= 3:
            advice.append(
                Advice(
                    "warning",
                    f"Only {int(total)} submissions left in total: keep them for tested ideas.",
                )
            )
        elif result.get("ready"):
            advice.append(
                Advice(
                    "info",
                    f"Pace yourself: about {quota.get('suggested_today')} submissions today.",
                )
            )
    else:
        advice.append(
            Advice("info", "Add the competition name to see how many submissions you have left.")
        )

    rank = result.get("rank")
    if isinstance(rank, dict):
        if rank.get("beats_best"):
            advice.append(
                Advice(
                    "success",
                    "Beats the snapshot's best. Check the metric before you trust it.",
                )
            )
        else:
            percentile = _number(rank.get("percentile"))
            if percentile is not None and percentile <= 10:
                advice.append(
                    Advice(
                        "success", "Top 10% of the snapshot: spend time on a safe final selection."
                    )
                )
            elif percentile is not None and percentile > 50:
                advice.append(
                    Advice(
                        "info",
                        "Below the median: try a bigger change (features, model) before tuning.",
                    )
                )
            else:
                advice.append(
                    Advice(
                        "info",
                        "Mid table: small, one-at-a-time experiments are the best next step.",
                    )
                )
    else:
        advice.append(
            Advice("info", "Add a leaderboard CSV and your score to see where this would land.")
        )
    if result.get("ready"):
        advice.append(Advice("success", "The file is ready to submit."))
    return advice
