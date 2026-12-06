"""The data layer of the Streamlit front end (Kaggle spec section 6). Streamlit is not needed."""

import json
import sys
from pathlib import Path

import pytest

from ori_ui import __main__ as launcher
from ori_ui.data import as_table, compare_args, record_args, run_ori, simulate_args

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
