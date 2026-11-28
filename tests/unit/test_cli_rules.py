"""Rules every command shares: no silently dropped values, pipe errors, the Typer floor."""

import errno
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any

import pytest
import typer
from typer.main import get_command
from typer.testing import CliRunner

from ori.cli.app import app
from ori.cli.commands import OriCommand
from ori.cli.exit_codes import OriGroup
from ori.cli.output import is_closed_pipe

CONTRACT = """\
schema_version: "1.0"
submission:
  id_column: id
  columns:
    id: {type: int}
"""

MANIFEST = """\
schema_version: "1.0"
project: {name: demo}
datasets:
  good: {path: good.csv, columns: {id: {type: int}}}
  bad: {path: bad.csv, columns: {id: {type: int}}}
submission:
  id_column: id
  columns:
    id: {type: int}
"""

SUBMISSION = ["submission", "validate"]
BY_CONTRACT = [*SUBMISSION, "--file", "good.csv", "--contract", "c.yaml"]
DATASET = ["dataset", "validate"]


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name, text in (
        ("c.yaml", CONTRACT),
        ("ori.yaml", MANIFEST),
        ("good.csv", "id\n1\n"),
        ("bad.csv", "id\nx\n"),
    ):
        (tmp_path / name).write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


# Each of these succeeds if the first value of the repeated option is dropped.
REPEATS = {
    "--file": [*SUBMISSION, "--file", "bad.csv", "--file", "good.csv", "--contract", "c.yaml"],
    "--contract": [*BY_CONTRACT, "--contract", "c.yaml"],
    "--config": [
        *SUBMISSION,
        "--file",
        "good.csv",
        "--config",
        "ori.yaml",
        "--config",
        "ori.yaml",
    ],
    "--reference": [*BY_CONTRACT, "--reference", "bad.csv", "--reference", "good.csv"],
    "--dataset": [*DATASET, "--dataset", "bad", "--dataset", "good"],
    "--json": [*BY_CONTRACT, "--json", "--json"],
}


@pytest.mark.parametrize(
    ("option", "args"),
    [
        *REPEATS.items(),
        ("--config", [*DATASET, "--dataset", "good", "--config", "x", "--config", "ori.yaml"]),
        ("--config", ["validate", "--config", "none.yaml", "--config", "ori.yaml"]),
        ("--file", [*SUBMISSION, "--file=bad.csv", "--contract", "c.yaml", "--file=good.csv"]),
    ],
)
def test_an_option_given_twice_is_a_usage_error(folder: Path, option: str, args: list[str]) -> None:
    result = CliRunner().invoke(app, args)

    assert result.exit_code == 2
    assert result.stdout == ""
    error = result.stderr.splitlines()[-1]
    assert error.startswith("Error: ")
    assert option in error
    assert "more than once" in error


def probe_app() -> typer.Typer:
    """A command with a repeatable option, as ``runs annotate --metric`` will be."""
    probe = typer.Typer(cls=OriGroup, rich_markup_mode=None)

    @probe.callback()
    def root() -> None:
        """Root."""

    @probe.command(cls=OriCommand)
    def many(
        metric: Annotated[list[str], typer.Option("--metric")],
        name: Annotated[str, typer.Option("--name")] = "",
    ) -> None:
        typer.echo(",".join(metric))

    return probe


def test_a_list_option_may_repeat() -> None:
    result = CliRunner().invoke(probe_app(), ["many", "--metric", "a", "--metric", "b"])

    assert result.exit_code == 0
    assert result.stdout == "a,b\n"


def test_a_single_option_beside_a_list_option_may_not_repeat() -> None:
    args = ["many", "--metric", "a", "--name", "x", "--name", "y"]

    result = CliRunner().invoke(probe_app(), args)

    assert result.exit_code == 2
    assert result.stdout == ""


def leaves(command: Any, path: str) -> Iterator[tuple[str, Any]]:  # Any: parser command objects
    children = getattr(command, "commands", None)
    if children is None:
        yield path, command
        return
    # A group option would escape the check, which sits on the commands.
    assert [param.name for param in command.params] == []
    for name, child in sorted(children.items()):
        yield from leaves(child, f"{path} {name}")


def test_every_command_refuses_repeated_options() -> None:
    commands = list(leaves(get_command(app), "ori"))

    assert len(commands) >= 4
    assert [path for path, command in commands if not isinstance(command, OriCommand)] == []


@pytest.mark.parametrize(
    ("number", "platform", "expected"),
    [
        (errno.EPIPE, "linux", True),
        (errno.EPIPE, "darwin", True),
        (errno.EPIPE, "win32", True),
        (errno.EINVAL, "win32", True),
        (errno.EINVAL, "linux", False),
        (errno.EINVAL, "darwin", False),
        (errno.ENOSPC, "win32", False),
        (errno.ENOSPC, "linux", False),
    ],
)
def test_closed_pipe_errors_depend_on_the_platform(
    number: int, platform: str, expected: bool
) -> None:
    assert is_closed_pipe(OSError(number, "x"), platform=platform) is expected


def test_typer_has_a_floor_that_includes_its_own_parser() -> None:
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    dependencies = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["dependencies"]
    typer_requirement = next(item for item in dependencies if item.startswith("typer"))

    floor = re.fullmatch(r"typer>=(\d+)\.(\d+)(\.\d+)?", typer_requirement)

    # 0.26.0 is the first release that bundles click, whose errors the CLI reads.
    assert floor is not None
    assert (int(floor[1]), int(floor[2])) >= (0, 26)
