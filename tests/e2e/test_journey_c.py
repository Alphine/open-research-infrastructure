"""Journey C (SDD section 4): record an outcome with no project or manifest."""

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

RUN_ID = r"[0-9]{8}T[0-9]{6}Z-[0-9a-f]{6}"


def ori(folder: Path, *args: str) -> "subprocess.CompletedProcess[str]":
    command = [sys.executable, "-m", "ori", "runs", *args]
    return subprocess.run(
        command,
        cwd=folder,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize("where", [[], ["--runs-dir", "my records"]], ids=["default", "option"])
def test_journey_c_register_annotate_twice_and_show(tmp_path: Path, where: list[str]) -> None:
    registered = ori(
        tmp_path, "register", "--name", "notebook v3", "--note", "new features", *where
    )

    assert registered.returncode == 0, registered.stderr
    run_id = registered.stdout.strip()
    assert re.fullmatch(RUN_ID, run_id)
    runs_dir = tmp_path / (where[1] if where else "ori-runs")
    assert (runs_dir / run_id / "run.json").is_file()

    for metric in ("public_score=0.81", "private_score=0.79"):
        added = ori(tmp_path, "annotate", run_id, "--source", "kaggle", "--metric", metric, *where)
        assert added.returncode == 0, added.stderr

    shown = ori(tmp_path, "show", run_id, *where)

    assert shown.returncode == 0
    assert shown.stderr == ""
    for expected in ("public_score = 0.81", "private_score = 0.79"):
        line = next(line for line in shown.stdout.splitlines() if expected in line)
        assert "self-reported" in line
    assert "notebook v3" in shown.stdout
    assert "Not captured: " in shown.stdout

    data: Any = json.loads(ori(tmp_path, "show", "latest", "--json", *where).stdout)  # Any: JSON
    assert data["run"]["run_id"] == run_id
    assert [value["name"] for value in data["external"]["current"]] == [
        "private_score",
        "public_score",
    ]
    assert run_id in ori(tmp_path, "list", *where).stdout
    assert sorted(path.name for path in tmp_path.iterdir()) == [runs_dir.name]
