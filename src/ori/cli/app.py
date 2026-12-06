"""The commands of ORI (spec section 1)."""

import platform
from pathlib import Path
from typing import Annotated

import typer

from ori import __version__
from ori.application.validate_table import validate_dataset, validate_submission
from ori.cli.commands import JsonOption, OriCommand
from ori.cli.exit_codes import ExitCode, OriGroup
from ori.cli.kaggle import kaggle_app
from ori.cli.output import emit, emit_json, report_lines
from ori.cli.runs import runs_app
from ori.domain.errors import InputError
from ori.domain.issues import ValidationReport, escape_surrogates
from ori.infrastructure.yaml_loader import load_contract, load_manifest, resolve_path

app = typer.Typer(
    cls=OriGroup,
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
    rich_markup_mode=None,
)
dataset_app = typer.Typer(no_args_is_help=True)
submission_app = typer.Typer(no_args_is_help=True)
app.add_typer(dataset_app, name="dataset", help="Check dataset files.")
app.add_typer(submission_app, name="submission", help="Check submission files.")
app.add_typer(runs_app, name="runs", help="Record runs and external results.")
app.add_typer(kaggle_app, name="kaggle", help="Leaderboard rank, quota and dry runs.")

ConfigOption = Annotated[
    str, typer.Option("--config", metavar="PATH", help="Project manifest (YAML).")
]


def _finish(report: ValidationReport, *, as_json: bool) -> None:
    if as_json:
        emit_json(report.model_dump(mode="json"))
    else:
        emit(report_lines(report))
    raise typer.Exit(ExitCode.OK if report.valid else ExitCode.INVALID_DATA)


@app.callback()
def main() -> None:
    """Validate files, record runs and external scores, compare safely."""


@app.command(cls=OriCommand)
def version() -> None:
    """Show the ORI version and environment."""
    emit(
        [
            f"ori {__version__}",
            f"Python {platform.python_version()}",
            f"Platform {platform.platform()}",
        ]
    )


@app.command(cls=OriCommand)
def validate(config: ConfigOption = "ori.yaml", as_json: JsonOption = False) -> None:
    """Check the manifest. No data is read."""
    path = Path(config)
    load_manifest(path)
    name = escape_surrogates(str(path))
    if as_json:
        emit_json({"schema_version": "1.0", "kind": "manifest", "file": name, "valid": True})
    else:
        emit([f"VALID manifest: {name}"])


@dataset_app.command("validate", cls=OriCommand)
def dataset_validate(
    dataset: Annotated[str, typer.Option("--dataset", metavar="NAME", help="Dataset name.")],
    config: ConfigOption = "ori.yaml",
    as_json: JsonOption = False,
) -> None:
    """Check one dataset of the manifest."""
    path = Path(config)
    spec = load_manifest(path).datasets.get(dataset)
    if spec is None:
        raise InputError(f"unknown dataset: {dataset[:80]!r}")
    _finish(validate_dataset(resolve_path(path, spec.path), spec), as_json=as_json)


@submission_app.command("validate", cls=OriCommand)
def submission_validate(
    file: Annotated[str, typer.Option("--file", metavar="PATH", help="Submission CSV.")],
    contract: Annotated[
        str | None, typer.Option("--contract", metavar="PATH", help="Standalone contract.")
    ] = None,
    config: Annotated[
        str | None, typer.Option("--config", metavar="PATH", help="Project manifest.")
    ] = None,
    reference: Annotated[
        str | None, typer.Option("--reference", metavar="PATH", help="CSV with the expected IDs.")
    ] = None,
    as_json: JsonOption = False,
) -> None:
    """Check a submission file against a contract."""
    # Path("") is the working directory, which is never what was meant.
    if not file:
        raise InputError("--file is empty")
    if contract is not None and config is None:
        spec = load_contract(Path(contract))
    elif config is not None and contract is None:
        spec = load_manifest(Path(config)).require_submission()
    else:
        raise InputError("give exactly one of --contract and --config")
    report = validate_submission(
        Path(file), spec, reference=None if reference is None else Path(reference)
    )
    _finish(report, as_json=as_json)
