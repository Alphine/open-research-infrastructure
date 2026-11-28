"""The validation commands: arguments, output, and exit codes (spec sections 1, 2, 4, 5)."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import pytest
from typer.testing import CliRunner, Result

from ori.cli import app as cli_module
from ori.cli.app import app
from ori.domain.errors import InputError, RunStoreError

CONTRACT = """\
schema_version: "1.0"
submission:
  id_column: id
  columns:
    id: {type: int}
    prediction: {type: float, min: 0, max: 1}
"""

MANIFEST = """\
schema_version: "1.0"
project: {name: demo}
datasets:
  train:
    path: data/train.csv
    columns:
      id: {type: int}
      x: {type: float, nullable: true}
    unique_key: [id]
submission:
  id_column: id
  columns:
    id: {type: int}
    prediction: {type: float, min: 0, max: 1}
"""

GOOD = "id,prediction\n1,0.5\n2,1\n"
BAD = "id,prediction\n1,2\n1,\n"

# ESC, bell, C1 next-line, right-to-left override, line separator, DEL.
HOSTILE = "\x1b\x07\x85\u202e\u2028\x7f"


def run(*args: str) -> Result:
    return CliRunner().invoke(app, list(args))


def write(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")
    return str(path)


def document(result: Result) -> dict[str, Any]:  # Any: parsed JSON
    """Parse stdout as exactly one JSON document."""
    parsed: dict[str, Any] = json.loads(result.stdout)  # Any: parsed JSON
    return parsed


def assert_no_controls(text: str) -> None:
    assert not [char for char in text if char in HOSTILE or char in "\r\t\x00"]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    write(tmp_path / "ori.yaml", MANIFEST)
    write(tmp_path / "contract.yaml", CONTRACT)
    write(tmp_path / "data" / "train.csv", "id,x\n1,2.5\n2,\n")
    write(tmp_path / "good.csv", GOOD)
    write(tmp_path / "bad.csv", BAD)
    return tmp_path


def submission(project: Path, file: str, *extra: str) -> Result:
    contract = str(project / "contract.yaml")
    path = str(project / file)
    return run("submission", "validate", "--file", path, "--contract", contract, *extra)


def dataset(project: Path, name: str, *extra: str) -> Result:
    config = str(project / "ori.yaml")
    return run("dataset", "validate", "--dataset", name, "--config", config, *extra)


# validate


def test_validate_valid_manifest_exits_0_and_reads_no_data(project: Path) -> None:
    (project / "data" / "train.csv").unlink()

    result = run("validate", "--config", str(project / "ori.yaml"))

    assert result.exit_code == 0
    assert result.stdout.startswith("VALID manifest: ")
    assert result.stderr == ""


def test_validate_json_prints_one_versioned_document(project: Path) -> None:
    config = str(project / "ori.yaml")

    result = run("validate", "--config", config, "--json")

    assert result.exit_code == 0
    assert document(result) == {
        "schema_version": "1.0",
        "kind": "manifest",
        "file": config,
        "valid": True,
    }


def test_validate_config_defaults_to_ori_yaml_in_working_directory(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(project)

    result = run("validate", "--json")

    assert result.exit_code == 0
    assert document(result)["file"] == "ori.yaml"


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["human", "json"])
@pytest.mark.parametrize(
    "content",
    [None, "schema_version: '1.0'\n", "a: [\n"],
    ids=["missing", "invalid", "bad-syntax"],
)
def test_validate_unusable_manifest_exits_2_with_empty_stdout(
    tmp_path: Path, content: str | None, flags: list[str]
) -> None:
    if content is not None:
        write(tmp_path / "ori.yaml", content)

    result = run("validate", "--config", str(tmp_path / "ori.yaml"), *flags)

    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("Error: ")
    assert "Traceback" not in result.stderr


# dataset validate


def test_dataset_validate_resolves_the_path_against_the_manifest(project: Path) -> None:
    # The working directory is not the project directory.
    result = dataset(project, "train", "--json")

    assert result.exit_code == 0
    report = document(result)
    assert report["kind"] == "dataset"
    assert report["valid"] is True
    assert report["rows_checked"] == 2
    assert report["issues"] == []
    assert Path(report["file"]) == project / "data" / "train.csv"


def test_dataset_validate_data_errors_exit_3(project: Path) -> None:
    write(project / "data" / "train.csv", "id,x\n1,a\n1,2\n")

    result = dataset(project, "train", "--json")

    assert result.exit_code == 3
    found = [(issue["code"], issue["column"]) for issue in document(result)["issues"]]
    assert found == [("KEY_DUPLICATE", "id"), ("TYPE_INVALID", "x")]


def test_dataset_validate_warning_only_exits_0(project: Path) -> None:
    write(project / "data" / "train.csv", "id,x,extra\n1,2,3\n")

    result = dataset(project, "train")

    assert result.exit_code == 0
    assert result.stdout.startswith("VALID dataset: ")
    assert 'warning COLUMN_UNEXPECTED column "extra"' in result.stdout


def test_dataset_validate_missing_data_file_exits_3(project: Path) -> None:
    (project / "data" / "train.csv").unlink()

    result = dataset(project, "train", "--json")

    assert result.exit_code == 3
    assert [issue["code"] for issue in document(result)["issues"]] == ["FILE_NOT_FOUND"]


@pytest.mark.parametrize("name", ["test", "", "TRAIN"])
def test_dataset_validate_unknown_dataset_exits_2(project: Path, name: str) -> None:
    result = dataset(project, name, "--json")

    assert result.exit_code == 2
    assert result.stdout == ""
    assert result.stderr.startswith("Error: ")


# submission validate


def test_submission_validate_valid_file_exits_0(project: Path) -> None:
    result = submission(project, "good.csv")

    assert result.exit_code == 0
    assert result.stdout.splitlines() == [
        f"VALID submission: {project / 'good.csv'}",
        "Rows checked: 2",
    ]
    assert result.stderr == ""


def test_submission_validate_human_output_lists_each_issue(project: Path) -> None:
    result = submission(project, "bad.csv")

    assert result.exit_code == 3
    lines = result.stdout.splitlines()
    assert lines[:2] == [f"INVALID submission: {project / 'bad.csv'}", "Rows checked: 2"]
    assert [line.split(":")[0] for line in lines[2:]] == [
        '  error KEY_DUPLICATE column "id"',
        '  error NULL_NOT_ALLOWED column "prediction"',
        '  error OUT_OF_RANGE column "prediction"',
    ]
    assert [line.rsplit("[", 1)[1] for line in lines[2:]] == [
        "count 1; rows 2]",
        "count 1; rows 2]",
        "count 1; rows 1]",
    ]


def test_human_output_marks_rows_cut_at_the_cap_and_omits_absent_ones(project: Path) -> None:
    write(project / "many.csv", "id\n" + "".join(f"{n}\n" for n in range(25)))
    contract = write(project / "wide.yaml", CONTRACT.replace("id: {type: int}", "id: {type: bool}"))

    result = run(
        "submission", "validate", "--file", str(project / "many.csv"), "--contract", contract
    )

    assert result.exit_code == 3
    shown = ", ".join(str(n) for n in range(3, 23))
    assert f"[count 23; rows {shown}, ...]" in result.stdout
    missing = next(line for line in result.stdout.splitlines() if "COLUMN_MISSING" in line)
    assert missing.endswith("[count 1]")


def test_submission_validate_json_is_the_spec_report(project: Path) -> None:
    result = submission(project, "bad.csv", "--json")

    assert result.exit_code == 3
    report = document(result)
    assert set(report) == {"schema_version", "kind", "file", "valid", "rows_checked", "issues"}
    assert report["kind"] == "submission"
    assert report["valid"] is False
    assert set(report["issues"][0]) == {"code", "severity", "column", "rows", "count", "message"}
    assert result.stderr == ""


def test_submission_validate_with_config_uses_the_manifest_block(project: Path) -> None:
    file = str(project / "good.csv")

    result = run("submission", "validate", "--file", file, "--config", str(project / "ori.yaml"))

    assert result.exit_code == 0


def test_submission_validate_manifest_without_submission_block_exits_2(project: Path) -> None:
    config = write(project / "ori.yaml", 'schema_version: "1.0"\nproject: {name: demo}\n')

    result = run("submission", "validate", "--file", str(project / "good.csv"), "--config", config)

    assert result.exit_code == 2
    assert result.stdout == ""


def test_file_and_reference_resolve_against_the_working_directory(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = project / "work"
    write(work / "sub.csv", GOOD)
    write(work / "ref.csv", "id\n1\n3\n")
    monkeypatch.chdir(work)
    contract = str(project / "contract.yaml")

    result = run(
        "submission",
        "validate",
        "--file",
        "sub.csv",
        "--contract",
        contract,
        "--reference",
        "ref.csv",
        "--json",
    )

    assert result.exit_code == 3
    assert document(result)["file"] == "sub.csv"
    assert [issue["code"] for issue in document(result)["issues"]] == ["ID_SET_MISMATCH"]


def test_submission_validate_missing_file_exits_3(project: Path) -> None:
    result = submission(project, "absent.csv", "--json")

    assert result.exit_code == 3
    assert [issue["code"] for issue in document(result)["issues"]] == ["FILE_NOT_FOUND"]


def test_submission_validate_unusable_reference_exits_2(project: Path) -> None:
    result = submission(project, "good.csv", "--reference", str(project / "none.csv"), "--json")

    assert result.exit_code == 2
    assert result.stdout == ""


def test_require_order_without_reference_exits_2(project: Path) -> None:
    write(project / "contract.yaml", CONTRACT + "  require_order: true\n")

    result = submission(project, "good.csv")

    assert result.exit_code == 2


@pytest.mark.parametrize(
    "args",
    [
        ["--file", "good.csv"],
        ["--file", "good.csv", "--contract", "contract.yaml", "--config", "ori.yaml"],
        ["--contract", "contract.yaml"],
        ["--file", "", "--contract", "contract.yaml"],
    ],
    ids=["neither", "both", "no-file", "empty-file"],
)
def test_submission_validate_bad_arguments_exit_2(
    project: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    monkeypatch.chdir(project)

    result = run("submission", "validate", *args)

    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Error: " in result.stderr


@pytest.mark.parametrize(
    "args",
    [
        ["nope"],
        ["dataset", "nope"],
        ["dataset", "validate"],
        ["validate", "--no-such-option"],
        ["validate", "extra"],
        ["validate", "--config"],
    ],
)
def test_usage_errors_exit_2_on_stderr(args: list[str]) -> None:
    result = run(*args)

    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Error: " in result.stderr
    assert "--help" in result.stderr


@pytest.mark.parametrize("args", [[], ["dataset"], ["submission"]])
def test_missing_command_shows_help_on_stderr_and_exits_2(args: list[str]) -> None:
    result = run(*args)

    assert result.exit_code == 2
    assert result.stdout == ""
    assert "Usage:" in result.stderr
    assert len(result.stderr.splitlines()) > 3


@pytest.mark.parametrize(
    "args",
    [
        ["--help"],
        ["validate", "--help"],
        ["dataset", "validate", "--help"],
        ["submission", "validate", "--help"],
    ],
)
def test_help_exits_0(args: list[str]) -> None:
    result = run(*args)

    assert result.exit_code == 0
    assert "Usage:" in result.stdout


# Paths and untrusted text


def test_paths_with_spaces_and_non_ascii_work(tmp_path: Path) -> None:
    folder = tmp_path / "my data é 中"
    file = write(folder / "my sub é.csv", GOOD)
    contract = write(folder / "my contract é.yaml", CONTRACT)

    result = run("submission", "validate", "--file", file, "--contract", contract, "--json")

    assert result.exit_code == 0
    assert document(result)["file"] == file


def test_column_names_from_the_header_are_cleaned_in_human_output(project: Path) -> None:
    write(project / "ctl.csv", f'id,prediction,"a{HOSTILE}\nb"\n1,0.5,x\n')

    result = submission(project, "ctl.csv")

    assert result.exit_code == 3
    assert_no_controls(result.stdout)
    assert 'column "a b": ' in result.stdout
    assert len(result.stdout.splitlines()) == 3  # a name cannot add a line


def test_empty_column_name_is_visible(project: Path) -> None:
    write(project / "empty.csv", "id,prediction,\n1,0.5,x\n")

    result = submission(project, "empty.csv")

    assert result.exit_code == 3
    assert 'column "": ' in result.stdout


def test_json_escapes_control_characters_and_keeps_the_value(project: Path) -> None:
    write(project / "ctl.csv", f"id,prediction,a{HOSTILE}é\n1,0.5,x\n")

    result = submission(project, "ctl.csv", "--json")

    assert result.exit_code == 3
    assert result.stdout.isascii()
    assert_no_controls(result.stdout)
    assert document(result)["issues"][0]["column"] == f"a{HOSTILE}é"


def test_file_name_is_cleaned_in_human_output(project: Path) -> None:
    result = submission(project, f"no{HOSTILE}\nsuch.csv")

    assert result.exit_code == 3
    assert_no_controls(result.stdout)
    assert len(result.stdout.splitlines()) == 3


@pytest.mark.parametrize(
    "args",
    [
        [f"no{HOSTILE}pe"],
        ["validate", f"--no{HOSTILE}pe"],
        ["validate", f"extra{HOSTILE}\nError: forged"],
        ["dataset", "validate", "--dataset", f"x{HOSTILE}"],
        ["validate", "--config", f"no{HOSTILE}.yaml"],
    ],
    ids=["command", "option", "argument", "dataset", "config"],
)
def test_error_messages_do_not_echo_control_characters(
    project: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    monkeypatch.chdir(project)

    result = run(*args)

    assert result.exit_code == 2
    assert_no_controls(result.stderr)
    assert not [line for line in result.stderr.splitlines() if line.startswith("Error: forged")]


def test_manifest_keys_cannot_add_lines_or_controls_to_errors(tmp_path: Path) -> None:
    content = 'schema_version: "1.0"\nproject: {name: demo}\n"a\\e\\nforged": 1\n'
    config = write(tmp_path / "ori.yaml", content)

    result = run("validate", "--config", config)

    assert result.exit_code == 2
    assert_no_controls(result.stderr)
    assert not [line for line in result.stderr.splitlines() if line.startswith("forged")]
    # The loader's own layout survives: the location is on its own indented line.
    assert any(line.startswith("  a forged: ") for line in result.stderr.splitlines())


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["human", "json"])
def test_file_name_that_is_not_utf8_is_reported(project: Path, flags: list[str]) -> None:
    result = submission(project, "bad\udcff.csv", *flags)

    assert result.exit_code == 3
    assert "bad\\udcff.csv" in (document(result)["file"] if flags else result.stdout)


def test_manifest_name_that_is_not_utf8_works_with_json(tmp_path: Path) -> None:
    config = tmp_path / "ori\udcff.yaml"
    try:
        config.write_text(MANIFEST, encoding="utf-8")
    except (OSError, UnicodeError):
        pytest.skip("this file system refuses names that are not UTF-8")

    result = run("validate", "--config", str(config), "--json")

    assert result.exit_code == 0
    assert document(result)["file"].endswith("ori\\udcff.yaml")


# Exit codes 1 and 5


def failing(error: Exception) -> Callable[..., NoReturn]:
    def fail(*args: object, **kwargs: object) -> NoReturn:
        raise error

    return fail


@pytest.mark.parametrize("debug", [None, "", "0", "true"])
def test_unexpected_error_exits_1_without_traceback_or_message_text(
    project: Path, monkeypatch: pytest.MonkeyPatch, debug: str | None
) -> None:
    if debug is None:
        monkeypatch.delenv("ORI_DEBUG", raising=False)
    else:
        monkeypatch.setenv("ORI_DEBUG", debug)
    monkeypatch.setattr(cli_module, "validate_submission", failing(RuntimeError("private\x1b")))

    result = submission(project, "good.csv", "--json")

    assert result.exit_code == 1
    assert result.stdout == ""
    assert len(result.stderr.splitlines()) == 1
    assert "RuntimeError" in result.stderr
    assert "ORI_DEBUG=1" in result.stderr
    assert "private" not in result.stderr
    assert "Traceback" not in result.stderr


def test_unexpected_error_shows_a_cleaned_traceback_with_ori_debug(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ORI_DEBUG", "1")
    monkeypatch.setattr(cli_module, "validate_submission", failing(RuntimeError("detail\x1b")))

    result = submission(project, "good.csv")

    assert result.exit_code == 1
    assert "Traceback" in result.stderr
    assert "RuntimeError: detail" in result.stderr
    assert "\x1b" not in result.stderr


@pytest.mark.parametrize(
    ("error", "code"),
    [(InputError("x"), 2), (RunStoreError("x"), 5), (OSError(28, "full"), 1)],
    ids=["input", "run-store", "other"],
)
def test_errors_map_to_their_exit_code(
    project: Path, monkeypatch: pytest.MonkeyPatch, error: Exception, code: int
) -> None:
    monkeypatch.delenv("ORI_DEBUG", raising=False)
    monkeypatch.setattr(cli_module, "validate_submission", failing(error))

    result = submission(project, "good.csv")

    assert result.exit_code == code
    assert result.stderr.startswith("Error: ")
    assert "Traceback" not in result.stderr
