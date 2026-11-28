"""Behaviour that only a real process shows: pipes, console encoding, environment, entry point."""

import json
import os
import subprocess
import sys
import sysconfig
from importlib.metadata import entry_points
from pathlib import Path

import pytest

from ori.cli.app import app

MODULE = [sys.executable, "-m", "ori"]
SCRIPT = Path(sysconfig.get_path("scripts")) / ("ori.exe" if os.name == "nt" else "ori")
TIMEOUT = 60

CONTRACT = """\
schema_version: "1.0"
submission:
  id_column: id
  columns:
    id: {type: int}
"""


def run(command: list[str], folder: Path, **env: str) -> "subprocess.CompletedProcess[bytes]":
    return subprocess.run(
        command,
        cwd=folder,
        env={**os.environ, **env},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=TIMEOUT,
    )


def validate(file: str, *extra: str) -> list[str]:
    return [*MODULE, "submission", "validate", "--file", file, "--contract", "c.yaml", *extra]


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "c.yaml").write_text(CONTRACT, encoding="utf-8")
    (tmp_path / "good.csv").write_text("id\n1\n", encoding="utf-8")
    (tmp_path / "bad.csv").write_text("id\nx\n", encoding="utf-8")
    return tmp_path


# The installed launcher is an unsigned .exe that antivirus sandboxes can hold open, beyond the
# reach of the timeout. It is only launched on CI; locally the entry point is checked below.
LAUNCHER = pytest.param(
    [str(SCRIPT)],
    id="script",
    marks=pytest.mark.skipif(not os.environ.get("CI"), reason="launches ori.exe; CI only"),
)


def test_installed_entry_point_resolves_to_the_cli_app() -> None:
    (entry,) = entry_points(group="console_scripts", name="ori")

    assert entry.value == "ori.cli.app:app"
    assert entry.load() is app


@pytest.mark.parametrize("command", [LAUNCHER, pytest.param(MODULE, id="module")])
def test_unknown_command_returns_promptly_with_exit_2(folder: Path, command: list[str]) -> None:
    result = run([*command, "nope"], folder)

    assert result.returncode == 2
    assert result.stdout == b""
    assert b"nope" in result.stderr
    assert b"Traceback" not in result.stderr


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["human", "json"])
def test_output_survives_a_console_that_cannot_encode_a_character(
    folder: Path, flags: list[str]
) -> None:
    (folder / "中.csv").write_text("id,中\n1,2\n", encoding="utf-8")

    result = run(validate("中.csv", *flags), folder, PYTHONIOENCODING="cp1252:strict")

    assert result.returncode == 3
    assert result.stderr == b""
    output = result.stdout.decode("cp1252")
    if flags:
        assert json.loads(output)["file"] == "中.csv"
    else:
        assert "\\u4e2d.csv" in output
        assert 'column "\\u4e2d"' in output


def test_usage_error_survives_a_console_that_cannot_encode_it(folder: Path) -> None:
    result = run([*MODULE, "中"], folder, PYTHONIOENCODING="cp1252:strict")

    assert result.returncode == 2
    assert b"\\u4e2d" in result.stderr
    assert b"Traceback" not in result.stderr


def test_results_do_not_depend_on_the_int_digit_limit(folder: Path) -> None:
    (folder / "big.csv").write_text("id\n" + "9" * 4300 + "\n" + "9" * 641 + "\n", encoding="utf-8")
    contract = CONTRACT.replace("{type: int}", "{type: int, max: " + "9" * 900 + "}")
    (folder / "c.yaml").write_text(contract, encoding="utf-8")

    results = [
        run(validate("big.csv", "--json"), folder, PYTHONINTMAXSTRDIGITS=limit)
        for limit in ("640", "0")
    ]

    assert [result.returncode for result in results] == [3, 3]
    assert results[0].stdout == results[1].stdout
    issues = json.loads(results[0].stdout)["issues"]
    assert [(issue["code"], issue["rows"]) for issue in issues] == [("OUT_OF_RANGE", [1])]


def closed_stdout(command: list[str], folder: Path) -> tuple[int, bytes]:
    """Run ``command`` with a stdout pipe whose reading end is already closed."""
    reading, writing = os.pipe()
    os.close(reading)
    try:
        result = subprocess.run(
            command,
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=writing,
            stderr=subprocess.PIPE,
            check=False,
            timeout=TIMEOUT,
        )
    finally:
        os.close(writing)
    return result.returncode, result.stderr


@pytest.mark.parametrize(
    ("file", "flags", "code"),
    [("good.csv", [], 0), ("bad.csv", [], 3), ("bad.csv", ["--json"], 3)],
)
def test_closed_stdout_keeps_the_exit_code_and_stays_quiet(
    folder: Path, file: str, flags: list[str], code: int
) -> None:
    assert closed_stdout(validate(file, *flags), folder) == (code, b"")


def test_closed_stdout_on_version_is_quiet(folder: Path) -> None:
    assert closed_stdout([*MODULE, "version"], folder) == (0, b"")


def test_closed_stdout_on_help_exits_1_quietly(folder: Path) -> None:
    assert closed_stdout([*MODULE, "--help"], folder) == (1, b"")


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["human", "json"])
def test_unwritable_stdout_exits_1_with_one_short_message(folder: Path, flags: list[str]) -> None:
    # A real write failure that is not a closed pipe: the descriptor is open for reading only.
    descriptor = os.open(folder / "good.csv", os.O_RDONLY)
    try:
        result = subprocess.run(
            validate("good.csv", *flags),
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=descriptor,
            stderr=subprocess.PIPE,
            check=False,
            timeout=TIMEOUT,
        )
    finally:
        os.close(descriptor)

    assert result.returncode == 1
    assert len(result.stderr.splitlines()) == 1
    assert result.stderr.startswith(b"Error: unexpected ")


def test_closed_stdout_and_stderr_keep_the_exit_code(folder: Path) -> None:
    reading, writing = os.pipe()
    os.close(reading)
    try:
        result = subprocess.run(
            [*MODULE, "nope"],
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=writing,
            stderr=writing,
            check=False,
            timeout=TIMEOUT,
        )
    finally:
        os.close(writing)

    assert result.returncode == 2


def without(streams: str, args: list[str]) -> list[str]:
    """Run ORI as Python starts it when descriptors are closed: the streams are None."""
    code = "import sys\n"
    code += "".join(f"sys.{name} = None\n" for name in streams.split())
    code += "from ori.cli.app import app\napp(prog_name='ori')\n"
    return [sys.executable, "-c", code, *args]


def check_args(file: str) -> list[str]:
    return validate(file)[len(MODULE) :]


NO_STDOUT = [
    (check_args("good.csv"), 0),
    (check_args("bad.csv"), 3),
    ([*check_args("bad.csv"), "--json"], 3),
    (["version"], 0),
    (["--help"], 0),
    (["nope"], 2),
]
NO_STDERR = [
    (["nope"], 2),
    ([], 2),
    (["submission", "validate"], 2),
    (check_args("good.csv"), 0),
    (["validate", "--config", "absent.yaml"], 2),
]


@pytest.mark.parametrize(("args", "code"), NO_STDOUT)
def test_missing_stdout_keeps_the_exit_code(folder: Path, args: list[str], code: int) -> None:
    result = run(without("stdout", args), folder)

    assert result.returncode == code
    assert b"Traceback" not in result.stderr
    assert b"unexpected" not in result.stderr


@pytest.mark.parametrize(("args", "code"), NO_STDERR)
def test_missing_stderr_keeps_the_exit_code(folder: Path, args: list[str], code: int) -> None:
    assert run(without("stderr", args), folder).returncode == code


@pytest.mark.parametrize(("args", "code"), [*NO_STDOUT, *NO_STDERR])
def test_missing_both_streams_keeps_the_exit_code(folder: Path, args: list[str], code: int) -> None:
    assert run(without("stdout stderr", args), folder).returncode == code


@pytest.mark.skipif(os.name == "nt", reason="needs a POSIX shell")
@pytest.mark.parametrize(
    ("redirect", "args", "code"),
    [(">&-", check_args("good.csv"), 0), ("2>&-", ["nope"], 2)],
)
def test_closed_descriptor_keeps_the_exit_code(
    folder: Path, redirect: str, args: list[str], code: int
) -> None:
    command = ["/bin/sh", "-c", f'exec "$@" {redirect}', "sh", *MODULE, *args]

    assert run(command, folder).returncode == code


def test_arguments_are_not_expanded_as_patterns(folder: Path) -> None:
    # Expanding the argument as a pattern would validate a1.csv instead.
    (folder / "a1.csv").write_text("id\nx\n", encoding="utf-8")
    (folder / "a[1].csv").write_text("id\n1\n", encoding="utf-8")

    result = run(validate("a[1].csv", "--json"), folder)

    assert result.returncode == 0
    assert json.loads(result.stdout)["file"] == "a[1].csv"


@pytest.mark.parametrize("name", ["$ORI_TEST_NAME.csv", "%ORI_TEST_NAME%.csv", "~.csv"])
def test_environment_variables_in_arguments_are_not_expanded(folder: Path, name: str) -> None:
    result = run(validate(name, "--json"), folder, ORI_TEST_NAME="good")

    assert result.returncode == 3
    assert json.loads(result.stdout)["file"] == name
