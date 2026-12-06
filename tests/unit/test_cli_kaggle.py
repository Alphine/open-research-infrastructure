"""``ori kaggle`` commands: arguments, output and exit codes (Kaggle spec sections 1 to 4)."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner, Result

from ori.cli.app import app

CONTRACT = """\
schema_version: "1.0"
submission:
  id_column: id
  columns:
    id: {type: int}
    prediction: {type: float, min: 0, max: 1}
"""
SAMPLE = "id,prediction\n1,0\n2,0\n"
GOOD = "id,prediction\n1,0.2\n2,0.9\n"
BOARD = "TeamId,TeamName,SubmissionDate,Score\n1,a,x,0.9\n2,b,x,0.8\n3,c,x,0.8\n4,d,x,0.7\n"
NOW = "2026-12-06T12:00:00+00:00"


@pytest.fixture(autouse=True)
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "contract.yaml").write_text(CONTRACT, encoding="utf-8")
    (tmp_path / "sample.csv").write_text(SAMPLE, encoding="utf-8")
    (tmp_path / "good.csv").write_text(GOOD, encoding="utf-8")
    (tmp_path / "board.csv").write_text(BOARD, encoding="utf-8")
    return tmp_path


def kaggle(*args: str) -> Result:
    return CliRunner().invoke(app, ["kaggle", *args])


def doc(result: Result) -> Any:  # Any: parsed JSON
    return json.loads(result.stdout)


def refused(result: Result, code: int = 2) -> None:
    assert result.exit_code == code, result.stderr
    assert result.stdout == ""
    assert "Error: " in result.stderr
    assert "Traceback" not in result.stderr


def set_quota(*extra: str) -> None:
    result = kaggle("quota", "set", "--competition", "demo", "--daily", "2", *extra)
    assert result.exit_code == 0, result.stderr


def record(file: str = "good.csv", *extra: str) -> Result:
    return kaggle("quota", "record", "--competition", "demo", "--file", file, *extra)


# ------------------------------------------------------------------------------- rank


def test_rank_reports_the_estimate_and_the_caveat() -> None:
    result = kaggle("rank", "--board", "board.csv", "--score", "0.75", "--json")

    assert result.exit_code == 0
    body = doc(result)
    assert (body["rank"], body["of"], body["percentile"]) == (4, 4, 75.0)
    assert (body["above"], body["below"], body["score_source"]) == (0.8, 0.7, "cli")
    assert "Not the private score" in body["caveat"]


def test_rank_text_ends_with_the_caveat() -> None:
    result = kaggle("rank", "--board", "board.csv", "--score", "0.95")

    assert result.exit_code == 0
    assert "Estimated rank: 1 of 4" in result.stdout
    assert "Not the private score" in result.stdout


def test_rank_lower_is_better_uses_the_direction() -> None:
    result = kaggle(
        "rank", "--board", "board.csv", "--score", "0.75", "--direction", "lower", "--json"
    )

    assert doc(result)["rank"] == 2


def test_rank_reads_the_score_from_a_run(folder: Path) -> None:
    runs = CliRunner()
    run_id = runs.invoke(app, ["runs", "register", "--name", "n"]).stdout.strip()
    runs.invoke(app, ["runs", "annotate", run_id, "--source", "local-cv", "--metric", "auc=0.85"])

    result = kaggle("rank", "--board", "board.csv", "--run", "latest", "--metric", "auc", "--json")

    assert result.exit_code == 0, result.stderr
    assert (doc(result)["rank"], doc(result)["score_source"]) == (2, "run")


def test_rank_run_without_that_value_is_exit_2(folder: Path) -> None:
    CliRunner().invoke(app, ["runs", "register", "--name", "n"])

    refused(kaggle("rank", "--board", "board.csv", "--run", "latest", "--metric", "auc"))


@pytest.mark.parametrize(
    "extra",
    [
        [],  # no score at all
        ["--score", "0.5", "--run", "latest", "--metric", "auc"],  # both
        ["--run", "latest"],  # no metric
        ["--score", "nan"],
        ["--score", "abc"],
        ["--score", "0.5", "--direction", "up"],
        ["--score", "0.5", "--metric", "auc"],
    ],
)
def test_rank_bad_arguments_are_exit_2(extra: list[str]) -> None:
    refused(kaggle("rank", "--board", "board.csv", *extra))


@pytest.mark.parametrize(
    ("content", "code"),
    [
        ("", "HEADER_MISSING"),
        ("Score\n", "ROW_COUNT"),
        ("Rank\n1\n", "COLUMN_MISSING"),
        ("Score\nabc\n", "TYPE_INVALID"),
        ("Score\ninf\n", "NOT_FINITE"),
        ("Score,Score\n1,2\n", "HEADER_DUPLICATE"),
        ("Score,x\n1\n", "ROW_FIELD_COUNT"),
    ],
)
def test_rank_bad_board_is_exit_3_with_the_issue_code(
    folder: Path, content: str, code: str
) -> None:
    (folder / "bad.csv").write_text(content, encoding="utf-8")

    result = kaggle("rank", "--board", "bad.csv", "--score", "0.5")

    refused(result, 3)
    assert code in result.stderr


def test_rank_missing_board_is_exit_3() -> None:
    refused(kaggle("rank", "--board", "nope.csv", "--score", "0.5"), 3)


def test_rank_bom_and_crlf_board_is_read(folder: Path) -> None:
    (folder / "b.csv").write_bytes(b"\xef\xbb\xbfScore\r\n0.9\r\n0.1\r\n")

    assert doc(kaggle("rank", "--board", "b.csv", "--score", "0.5", "--json"))["rank"] == 2


def test_rank_custom_score_column(folder: Path) -> None:
    (folder / "b.csv").write_text("PublicScore\n0.9\n", encoding="utf-8")

    result = kaggle("rank", "--board", "b.csv", "--score", "0.5", "--score-column", "PublicScore")

    assert result.exit_code == 0


# ------------------------------------------------------------------------------ quota


def test_quota_set_then_status_with_nothing_used() -> None:
    set_quota("--total", "10")

    body = doc(kaggle("quota", "status", "--competition", "demo", "--now", NOW, "--json"))

    assert (body["remaining_today"], body["remaining_total"], body["suggested_today"]) == (2, 10, 2)
    assert body["resets_at"] == "2026-12-07T00:00:00.000000Z"


@pytest.mark.parametrize("daily", ["0", "-1", "1000001"])
def test_quota_set_refuses_a_daily_limit_out_of_range(daily: str) -> None:
    refused(kaggle("quota", "set", "--competition", "demo", "--daily", daily))


@pytest.mark.parametrize("slug", ["../x", "A", "a/b", ""])
def test_quota_refuses_a_slug_that_could_leave_the_directory(folder: Path, slug: str) -> None:
    refused(kaggle("quota", "set", "--competition", slug, "--daily", "1"))
    assert not (folder / "ori-kaggle").exists()


def test_quota_commands_without_set_are_exit_2() -> None:
    refused(kaggle("quota", "status", "--competition", "demo"))
    refused(record())


def test_quota_end_must_have_a_utc_offset() -> None:
    refused(
        kaggle(
            "quota", "set", "--competition", "demo", "--daily", "1", "--ends-at", "2026-12-08T10:00"
        )
    )


def test_record_uses_quota_and_check_reports_exhaustion_at_the_boundary() -> None:
    set_quota()
    record("good.csv", "--at", "2026-12-06T10:00:00+00:00")
    record("sample.csv", "--at", "2026-12-06T11:00:00+00:00")

    status = doc(kaggle("quota", "status", "--competition", "demo", "--now", NOW, "--json"))
    assert (status["used_today"], status["remaining_today"]) == (2, 0)
    result = kaggle(
        "quota", "check", "--competition", "demo", "--file", "board.csv", "--now", NOW, "--json"
    )
    assert result.exit_code == 3
    assert doc(result)["reasons"] == ["QUOTA_EXHAUSTED"]


def test_check_one_second_after_utc_midnight_quota_is_back() -> None:
    set_quota()
    record("good.csv", "--at", "2026-12-06T10:00:00+00:00")
    record("sample.csv", "--at", "2026-12-06T11:00:00+00:00")

    result = kaggle(
        "quota", "check", "--competition", "demo", "--file", "board.csv",
        "--now", "2026-12-07T00:00:01+00:00",
    )  # fmt: skip

    assert result.exit_code == 0, result.stdout


def test_check_flags_the_same_file_content_even_under_another_name(folder: Path) -> None:
    set_quota()
    record("good.csv", "--at", "2026-12-06T10:00:00+00:00")
    (folder / "copy.csv").write_text(GOOD, encoding="utf-8")

    result = kaggle(
        "quota", "check", "--competition", "demo", "--file", "copy.csv", "--now", NOW, "--json"
    )

    assert result.exit_code == 3
    assert doc(result)["reasons"] == ["DUPLICATE_SUBMISSION"]
    assert doc(result)["duplicate_of"] is not None


def test_a_failed_submission_can_be_sent_again() -> None:
    set_quota()
    record("good.csv", "--at", "2026-12-06T10:00:00+00:00", "--failed")

    result = kaggle("quota", "check", "--competition", "demo", "--file", "good.csv", "--now", NOW)

    assert result.exit_code == 0, result.stdout


def test_record_missing_file_is_exit_3() -> None:
    set_quota()

    refused(record("nope.csv"), 3)


def test_record_stores_hash_size_and_never_the_directory(folder: Path) -> None:
    set_quota()
    record("good.csv", "--at", "2026-12-06T10:00:00+00:00", "--score", "0.81", "--note", "n")

    line = (folder / "ori-kaggle" / "demo" / "submissions.jsonl").read_text(encoding="utf-8")
    stored = json.loads(line)

    assert stored["file_name"] == "good.csv"
    content = (folder / "good.csv").read_bytes()
    assert stored["size"] == len(content)
    assert stored["sha256"] == hashlib.sha256(content).hexdigest()
    assert (stored["score"], stored["counted"]) == (0.81, True)


def test_damaged_ledger_line_is_exit_5_and_valid_lines_are_kept(folder: Path) -> None:
    set_quota()
    record("good.csv", "--at", "2026-12-06T10:00:00+00:00")
    ledger = folder / "ori-kaggle" / "demo" / "submissions.jsonl"
    ledger.write_text(ledger.read_text(encoding="utf-8") + "{broken\n", encoding="utf-8")

    result = kaggle("quota", "status", "--competition", "demo", "--now", NOW)

    assert result.exit_code == 5
    assert "line 2" in result.stderr
    assert ledger.read_text(encoding="utf-8").count("\n") == 2


def test_damaged_quota_file_is_exit_5(folder: Path) -> None:
    set_quota()
    (folder / "ori-kaggle" / "demo" / "quota.json").write_text("{", encoding="utf-8")

    refused(kaggle("quota", "status", "--competition", "demo"), 5)


# -------------------------------------------------------------------------- simulate


def sim(*extra: str, file: str = "good.csv") -> Result:
    return kaggle(
        "simulate", "--file", file, "--sample", "sample.csv", "--contract", "contract.yaml",
        *extra, "--json",
    )  # fmt: skip


def test_simulate_valid_file_without_extras_is_ready() -> None:
    result = sim()

    assert result.exit_code == 0, result.stderr
    body = doc(result)
    assert (body["valid"], body["ready"], body["quota"], body["rank"]) == (True, True, None, None)


def test_simulate_invalid_file_is_exit_3_and_runs_nothing_else() -> None:
    set_quota()

    result = sim("--competition", "demo", "--now", NOW, file="board.csv")

    assert result.exit_code == 3
    body = doc(result)
    assert (body["valid"], body["ready"], body["quota"], body["rank"]) == (False, False, None, None)
    assert body["validation"]["valid"] is False


def test_simulate_id_set_that_differs_from_the_sample_is_invalid(folder: Path) -> None:
    (folder / "other.csv").write_text("id,prediction\n1,0.1\n3,0.1\n", encoding="utf-8")

    result = sim(file="other.csv")

    assert result.exit_code == 3
    assert any(i["code"] == "ID_SET_MISMATCH" for i in doc(result)["validation"]["issues"])


def test_simulate_combines_validation_quota_and_rank() -> None:
    set_quota()

    result = sim("--competition", "demo", "--now", NOW, "--board", "board.csv", "--score", "0.85")

    assert result.exit_code == 0, result.stderr
    body = doc(result)
    assert body["ready"] is True
    assert body["quota"]["remaining_today"] == 2
    assert body["rank"]["rank"] == 2


def test_simulate_duplicate_is_not_ready_but_still_exit_0() -> None:
    set_quota()
    record("good.csv", "--at", "2026-12-06T10:00:00+00:00")

    result = sim("--competition", "demo", "--now", NOW)

    assert result.exit_code == 0
    body = doc(result)
    assert (body["valid"], body["ready"]) == (True, False)
    assert body["reasons"] == ["DUPLICATE_SUBMISSION"]


def test_simulate_text_says_whether_it_is_ready() -> None:
    result = kaggle(
        "simulate", "--file", "good.csv", "--sample", "sample.csv", "--contract", "contract.yaml"
    )

    assert result.exit_code == 0
    assert result.stdout.rstrip().endswith("Ready to submit: yes")


def test_simulate_writes_nothing(folder: Path) -> None:
    set_quota()
    before = sorted(p.name for p in (folder / "ori-kaggle" / "demo").iterdir())

    sim("--competition", "demo", "--now", NOW)

    assert sorted(p.name for p in (folder / "ori-kaggle" / "demo").iterdir()) == before


@pytest.mark.parametrize(
    "extra",
    [
        ["--score", "0.5"],  # a score without a board
        ["--board", "board.csv"],  # a board without a score
        ["--competition", "demo"],  # quota never set
        ["--competition", "../x"],
    ],
)
def test_simulate_bad_arguments_are_exit_2(extra: list[str]) -> None:
    refused(sim(*extra), 2)


def test_simulate_needs_exactly_one_contract_source() -> None:
    refused(kaggle("simulate", "--file", "good.csv", "--sample", "sample.csv"))


def _damage_ledger(folder: Path) -> None:
    set_quota("--total", "3")
    record("good.csv", "--at", "2026-12-06T10:00:00+00:00")
    ledger = folder / "ori-kaggle" / "demo" / "submissions.jsonl"
    ledger.write_text(ledger.read_text(encoding="utf-8") + "{broken\n", encoding="utf-8")


def test_damaged_ledger_still_shows_numbers_from_the_valid_lines(folder: Path) -> None:
    _damage_ledger(folder)

    result = kaggle("quota", "status", "--competition", "demo", "--now", NOW, "--json")

    assert result.exit_code == 5
    assert (doc(result)["used_total"], doc(result)["remaining_total"]) == (1, 2)
    assert "line 2" in result.stderr


def test_damaged_ledger_check_and_simulate_show_results_then_exit_5(folder: Path) -> None:
    _damage_ledger(folder)

    checked = kaggle(
        "quota", "check", "--competition", "demo", "--file", "good.csv", "--now", NOW, "--json"
    )
    simulated = sim("--competition", "demo", "--now", NOW)

    assert (checked.exit_code, doc(checked)["reasons"]) == (5, ["DUPLICATE_SUBMISSION"])
    assert (simulated.exit_code, doc(simulated)["valid"]) == (5, True)
    assert "line 2" in simulated.stderr
