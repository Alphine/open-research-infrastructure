import importlib.util
import io
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

import pytest


def load_check() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "scripts" / "check.py"
    spec = importlib.util.spec_from_file_location("check_script", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fake_runner(
    failing: str,
) -> tuple[list[str], object]:
    seen: list[str] = []

    def run(args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
        seen.append(args[0])
        code = 1 if args[0] == failing else 0
        return subprocess.CompletedProcess(list(args), code, f"out-{args[0]}\n", "")

    return seen, run


GATES = [("first", ["a"]), ("second", ["b"]), ("third", ["c"])]


def test_configured_gates_match_the_t1_definition() -> None:
    assert load_check().GATES == [
        ("format", ["ruff", "format", "--check", "."]),
        ("lint", ["ruff", "check", "."]),
        ("types", ["mypy", "--strict", "src", "scripts"]),
        ("tests", ["pytest", "-q", "--cov=ori"]),
    ]


def test_all_gates_pass_prints_one_line_each(capsys: pytest.CaptureFixture[str]) -> None:
    _, run = fake_runner(failing="none")

    assert load_check().run_gates(GATES, run) == 0
    assert capsys.readouterr().out.splitlines() == ["PASS first", "PASS second", "PASS third"]


def test_failed_gate_shows_output_and_later_gates_still_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen, run = fake_runner(failing="b")

    assert load_check().run_gates(GATES, run) == 1
    assert seen == ["a", "b", "c"]
    assert capsys.readouterr().out.splitlines() == [
        "PASS first",
        "FAIL second",
        "out-b",
        "PASS third",
    ]


def test_output_unencodable_by_console_is_escaped_and_later_gates_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", newline="\n")
    monkeypatch.setattr(sys, "stdout", console)

    def run(args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
        code = 1 if args[0] == "a" else 0
        return subprocess.CompletedProcess(list(args), code, "café →�\n", "")

    assert load_check().run_gates(GATES, run) == 1

    console.flush()
    assert raw.getvalue().decode("cp1252").splitlines() == [
        "FAIL first",
        "café \\u2192\\ufffd",
        "PASS second",
        "PASS third",
    ]
