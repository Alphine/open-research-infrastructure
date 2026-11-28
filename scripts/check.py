"""Run every quality gate with the current interpreter. Quiet unless a gate fails."""

import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

GATES: list[tuple[str, list[str]]] = [
    ("format", ["ruff", "format", "--check", "."]),
    ("lint", ["ruff", "check", "."]),
    ("types", ["mypy", "--strict", "src", "scripts"]),
    ("tests", ["pytest", "-q", "--cov=ori"]),
]

Runner = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


def run_module(args: Sequence[str]) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        [sys.executable, "-m", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def emit(text: str) -> None:
    """Print tool output, escaping what the console encoding cannot represent."""
    encoding = sys.stdout.encoding or "utf-8"
    print(text.encode(encoding, "backslashreplace").decode(encoding))


def run_gates(gates: Sequence[tuple[str, list[str]]], run: Runner = run_module) -> int:
    failed = False
    for name, args in gates:
        result = run(args)
        if result.returncode == 0:
            print(f"PASS {name}")
            continue
        failed = True
        print(f"FAIL {name}")
        emit((result.stdout + result.stderr).rstrip())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run_gates(GATES))
