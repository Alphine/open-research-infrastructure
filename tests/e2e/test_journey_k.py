"""Journey K (Kaggle spec section 7): quota, dry run, record, duplicate, rank."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

CONTRACT = """\nschema_version: "1.0"
submission:
  id_column: id
  columns:
    id: {type: int}
    prediction: {type: float}
"""


def ori(folder: Path, *args: str) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, "-m", "ori", "kaggle", *args],
        cwd=folder,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )


def body(result: "subprocess.CompletedProcess[str]") -> Any:  # Any: parsed JSON
    return json.loads(result.stdout)


def test_journey_k_dry_run_record_then_duplicate_and_rank(tmp_path: Path) -> None:
    (tmp_path / "contract.yaml").write_text(CONTRACT, encoding="utf-8")
    (tmp_path / "sample.csv").write_text("id,prediction\n1,0\n2,0\n", encoding="utf-8")
    (tmp_path / "sub.csv").write_text("id,prediction\n1,0.4\n2,0.6\n", encoding="utf-8")
    (tmp_path / "board.csv").write_text("Score\n0.9\n0.7\n0.5\n", encoding="utf-8")
    now = "2026-12-06T12:00:00+00:00"
    sim = [
        "simulate", "--file", "sub.csv", "--sample", "sample.csv", "--contract", "contract.yaml",
        "--competition", "demo", "--now", now, "--board", "board.csv", "--score", "0.6", "--json",
    ]  # fmt: skip

    assert ori(tmp_path, "quota", "set", "--competition", "demo", "--daily", "1").returncode == 0
    first = ori(tmp_path, *sim)
    assert first.returncode == 0, first.stderr
    assert (body(first)["ready"], body(first)["rank"]["rank"]) == (True, 3)

    recorded = ori(
        tmp_path, "quota", "record", "--competition", "demo", "--file", "sub.csv",
        "--at", "2026-12-06T09:00:00+00:00",
    )  # fmt: skip
    assert recorded.returncode == 0, recorded.stderr

    second = ori(tmp_path, *sim)
    assert second.returncode == 0
    assert body(second)["ready"] is False
    assert body(second)["reasons"] == ["DUPLICATE_SUBMISSION", "QUOTA_EXHAUSTED"]
    assert body(second)["quota"]["remaining_today"] == 0

    checked = ori(
        tmp_path, "quota", "check", "--competition", "demo", "--file", "sub.csv", "--now", now
    )
    assert checked.returncode == 3
