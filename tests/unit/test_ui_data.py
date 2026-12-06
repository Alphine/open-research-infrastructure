"""The data layer of the Streamlit front end (Kaggle spec section 6). Streamlit is not needed."""

import json
import sys
from pathlib import Path

import pytest

from ori_ui import __main__ as launcher
from ori_ui.data import (
    as_table,
    compare_args,
    recommend,
    record_args,
    run_ori,
    simulate_args,
)

SRC = Path(__file__).resolve().parents[2] / "src"


@pytest.fixture(autouse=True)
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(SRC))
    return tmp_path


def test_run_ori_reads_the_json_of_a_successful_command(folder: Path) -> None:
    outcome = run_ori(compare_args("ori-runs"), cwd=folder)

    assert outcome.ok
    assert outcome.document is not None
    assert outcome.document["runs"] == []


def test_run_ori_keeps_the_exit_code_and_error_of_a_refused_command(folder: Path) -> None:
    outcome = run_ori(["kaggle", "quota", "status", "--competition", "Bad/Slug"], cwd=folder)

    assert (outcome.code, outcome.document) == (2, None)
    assert "Error" in outcome.stderr


def test_run_ori_passes_arguments_without_a_shell(folder: Path) -> None:
    # A shell would run the second command; here it is one odd argument and is refused.
    outcome = run_ori(["kaggle", "quota", "status", "--competition", "a; echo hi"], cwd=folder)

    assert outcome.code == 2


def test_simulate_args_leave_out_what_is_empty() -> None:
    args = simulate_args(
        file="f.csv", sample="s.csv", contract="c.yaml", competition=None, board=None,
        score="0.5", direction="higher", kaggle_dir="k",
    )  # fmt: skip

    assert args == [
        "kaggle", "simulate", "--file", "f.csv", "--sample", "s.csv", "--contract", "c.yaml"
    ]  # fmt: skip


def test_simulate_args_add_quota_and_rank_when_given() -> None:
    args = simulate_args(
        file="f", sample="s", contract="c", competition="demo", board="b.csv",
        score="0.5", direction="lower", kaggle_dir="k",
    )  # fmt: skip

    assert args[args.index("--competition") + 1] == "demo"
    assert args[args.index("--board") + 1] == "b.csv"
    assert args[args.index("--direction") + 1] == "lower"


def test_record_args_add_a_score_only_when_given() -> None:
    assert "--score" not in record_args(competition="d", file="f", score=None, kaggle_dir="k")
    assert "--score" in record_args(competition="d", file="f", score="0.1", kaggle_dir="k")


def test_as_table_names_columns_source_and_name() -> None:
    document = {
        "columns": [{"source": "kaggle", "name": "public_score"}],
        "runs": [
            {"run_id": "r1", "name": "base", "values": [0.8]},
            {"run_id": "r2", "name": "x", "values": [None]},
        ],
    }

    assert as_table(document) == [
        {"run": "r1", "name": "base", "kaggle:public_score": 0.8},
        {"run": "r2", "name": "x", "kaggle:public_score": None},
    ]


def test_as_table_of_a_foreign_document_is_empty() -> None:
    assert as_table({"columns": 1, "runs": "x"}) == []
    assert as_table(json.loads("{}")) == []


def test_launcher_without_streamlit_says_how_to_install_and_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(launcher.importlib.util, "find_spec", lambda name: None)

    assert launcher.main() == 2
    assert "[ui]" in capsys.readouterr().err


def test_launcher_binds_to_this_computer_and_turns_statistics_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []

    class Done:
        returncode = 0

    monkeypatch.setattr(launcher.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(
        launcher.subprocess, "run", lambda command, **_: seen.append(command) or Done()
    )

    assert launcher.main() == 0
    command = seen[0]
    assert command[:3] == [sys.executable, "-m", "streamlit"]
    assert command[command.index("--server.address") + 1] == "127.0.0.1"
    assert command[command.index("--browser.gatherUsageStats") + 1] == "false"


def _simulation(**changes: object) -> dict[str, object]:
    base: dict[str, object] = {
        "valid": True,
        "ready": True,
        "validation": {"issues": []},
        "duplicate_of": None,
        "quota": None,
        "rank": None,
    }
    return {**base, **changes}


def test_recommend_explains_each_distinct_problem_once() -> None:
    issues = [{"code": "OUT_OF_RANGE"}, {"code": "OUT_OF_RANGE"}, {"code": "ROW_COUNT"}]

    advice = recommend(_simulation(valid=False, ready=False, validation={"issues": issues}))

    assert [a.level for a in advice] == ["error", "error", "error"]
    assert sum("OUT_OF_RANGE" in a.text for a in advice) == 1


def test_recommend_warns_when_no_submission_is_left_today() -> None:
    quota = {"remaining_today": 0, "remaining_total": 9, "resets_at": "T", "suggested_today": 0}

    advice = recommend(_simulation(quota=quota))

    assert any(a.level == "warning" and "No submissions left today" in a.text for a in advice)


def test_recommend_reads_the_rank_percentile() -> None:
    top = recommend(_simulation(rank={"percentile": 5, "beats_best": False}))
    low = recommend(_simulation(rank={"percentile": 80, "beats_best": False}))

    assert any("Top 10%" in a.text for a in top)
    assert any("Below the median" in a.text for a in low)


def test_recommend_asks_for_missing_inputs_when_ready() -> None:
    texts = [a.text for a in recommend(_simulation())]

    assert any("competition name" in t for t in texts)
    assert any("leaderboard CSV" in t for t in texts)
    assert texts[-1] == "The file is ready to submit."
