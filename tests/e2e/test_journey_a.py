"""Journey A (SDD section 4): check a submission with no project, fix it, rerun."""

import json
import subprocess
import sys
from pathlib import Path

CONTRACT = """\
schema_version: "1.0"
submission:
  id_column: id
  columns:
    id: {type: int, nullable: false}
    prediction: {type: float, nullable: false, min: 0, max: 1}
  rows: {exact: 3}
"""


def check(folder: Path, *extra: str) -> "subprocess.CompletedProcess[str]":
    command = [sys.executable, "-m", "ori", "submission", "validate"]
    command += ["--file", "submission.csv", "--contract", "contract.yaml", *extra]
    return subprocess.run(
        command, cwd=folder, capture_output=True, encoding="utf-8", check=False, timeout=60
    )


def test_journey_a_write_contract_validate_fix_rerun(tmp_path: Path) -> None:
    (tmp_path / "contract.yaml").write_text(CONTRACT, encoding="utf-8")
    submission = tmp_path / "submission.csv"
    submission.write_text("id,prediction\n1,0.2\n2,\n3,1.5\n", encoding="utf-8")

    first = check(tmp_path)

    assert first.returncode == 3
    assert first.stdout.startswith("INVALID submission: submission.csv")
    assert 'NULL_NOT_ALLOWED column "prediction"' in first.stdout
    assert 'OUT_OF_RANGE column "prediction"' in first.stdout
    assert first.stderr == ""

    report = json.loads(check(tmp_path, "--json").stdout)
    found = [(issue["code"], issue["rows"]) for issue in report["issues"]]
    assert found == [("NULL_NOT_ALLOWED", [2]), ("OUT_OF_RANGE", [3])]

    submission.write_text("id,prediction\n1,0.2\n2,0.4\n3,1\n", encoding="utf-8")
    second = check(tmp_path)

    assert second.returncode == 0
    assert second.stdout.splitlines() == ["VALID submission: submission.csv", "Rows checked: 3"]
    assert second.stderr == ""
