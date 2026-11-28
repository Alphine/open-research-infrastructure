"""Manifest and standalone contract schema (spec section 4, SDD section 7.1)."""

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from ori.domain.errors import InputError
from ori.infrastructure.yaml_loader import load_contract, load_manifest

SDD_EXAMPLE = """\
schema_version: "1.0"
project:
  name: baseline-classification
experiment:
  name: baseline-v1
  entrypoint: "experiments.baseline:run"
  seed: 42
datasets:
  train:
    path: data/train.csv
    checksum: true
    rows: {min: 1}
    columns:
      id:        {type: int,   nullable: false}
      feature_a: {type: float, nullable: true}
      target:    {type: int,   nullable: false}
    unique_key: [id]
submission:
  id_column: id
  columns:
    id:         {type: int,   nullable: false}
    prediction: {type: float, nullable: false, min: 0, max: 1}
  rows: {exact: 1000}
  duplicate_ids: error
parameters:
  model:     {type: string, default: baseline}
  test_size: {type: float,  default: 0.2, min: 0.05, max: 0.5}
metrics:
  accuracy:
    direction: maximize
    unit: ratio
    definition_version: 1
    datasets: [train]
outputs:
  directory: ori-runs
"""

DELETE = object()


def write(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "ori.yaml"
    path.write_text(content, encoding="utf-8")
    return path


def changed(tmp_path: Path, where: str, value: object) -> Path:
    """The SDD example with one dotted location replaced, added, or removed."""
    data: Any = yaml.safe_load(SDD_EXAMPLE)
    *parents, last = where.split(".")
    node = data
    for part in parents:
        node = node[part]
    if value is DELETE:
        del node[last]
    else:
        node[last] = copy.deepcopy(value)
    return write(tmp_path, yaml.safe_dump(data))


def test_sdd_example_loads(tmp_path: Path) -> None:
    manifest = load_manifest(write(tmp_path, SDD_EXAMPLE))

    assert manifest.project.name == "baseline-classification"
    assert manifest.experiment is not None
    assert manifest.experiment.entrypoint == "experiments.baseline:run"
    assert manifest.experiment.seed == 42
    train = manifest.datasets["train"]
    assert train.path == "data/train.csv"
    assert train.unique_key == ("id",)
    assert train.rows is not None
    assert (train.rows.min, train.rows.max, train.rows.exact) == (1, None, None)
    assert train.columns["feature_a"].nullable is True
    submission = manifest.require_submission()
    assert submission.id_column == "id"
    assert (submission.columns["prediction"].min, submission.columns["prediction"].max) == (0, 1)
    assert manifest.parameters["test_size"].default == 0.2
    assert manifest.metrics["accuracy"].datasets == ("train",)
    assert manifest.outputs is not None
    assert manifest.outputs.directory == "ori-runs"


def test_defaults_match_spec(tmp_path: Path) -> None:
    manifest = load_manifest(
        write(
            tmp_path,
            'schema_version: "1.0"\n'
            "project: {name: p}\n"
            "datasets: {d: {path: d.csv, columns: {a: {type: string}}}}\n"
            "submission: {id_column: a, columns: {a: {type: string}}}\n",
        )
    )

    dataset = manifest.datasets["d"]
    column = dataset.columns["a"]
    assert (column.nullable, column.min, column.max, column.allow_non_finite) == (
        False,
        None,
        None,
        False,
    )
    assert (dataset.rows, dataset.unique_key, dataset.null_tokens) == (None, None, ("",))
    assert (dataset.delimiter, dataset.checksum) == (",", True)
    submission = manifest.require_submission()
    assert (submission.duplicate_ids, submission.require_order) == ("error", False)
    assert (submission.rows, submission.null_tokens, submission.delimiter) == (None, ("",), ",")


ACCEPTED: list[tuple[str, object]] = [
    ("experiment", DELETE),
    ("experiment.seed", DELETE),
    ("outputs", DELETE),
    ("submission", DELETE),
    ("parameters", DELETE),
    ("experiment.entrypoint", "m:f"),
    ("experiment.entrypoint", "_a.b2.c:_run"),
    ("datasets.train.rows", {"exact": 0}),
    ("datasets.train.rows", {"max": 0}),
    ("datasets.train.rows", {"min": 3, "max": 3}),
    ("datasets.train.unique_key", ["id", "target"]),
    ("datasets.train.null_tokens", []),
    ("datasets.train.null_tokens", ["", "NA", "null"]),
    ("datasets.train.delimiter", "\t"),
    ("datasets.train.delimiter", ";"),
    ("datasets.train.checksum", False),
    ("submission.columns.prediction.min", 1),
    ("submission.columns.prediction.max", 1.5),
    ("submission.columns.prediction.allow_non_finite", True),
    ("submission.columns.id.min", -5),
    ("submission.duplicate_ids", "warn"),
    ("submission.duplicate_ids", "allow"),
    ("submission.require_order", True),
    ("metrics.accuracy.direction", "neutral"),
    ("metrics.accuracy.datasets", DELETE),
]


@pytest.mark.parametrize(("where", "value"), ACCEPTED)
def test_manifest_accepts(tmp_path: Path, where: str, value: object) -> None:
    load_manifest(changed(tmp_path, where, value))


# (location to change, new value, text that the error must contain to locate the problem)
REJECTED: list[tuple[str, object, str]] = [
    ("schema_version", "2.0", "schema_version"),
    ("schema_version", "1", "schema_version"),
    ("schema_version", 1.0, "schema_version"),
    ("schema_version", DELETE, "schema_version"),
    ("extra", 1, "extra"),
    ("project.extra", 1, "project.extra"),
    ("experiment.extra", 1, "experiment.extra"),
    ("datasets.train.extra", 1, "datasets.train.extra"),
    ("datasets.train.rows.extra", 1, "datasets.train.rows.extra"),
    ("datasets.train.columns.id.extra", 1, "datasets.train.columns.id.extra"),
    ("submission.extra", 1, "submission.extra"),
    ("submission.path", "x.csv", "submission.path"),
    ("parameters.model.extra", 1, "parameters.model.extra"),
    ("metrics.accuracy.extra", 1, "metrics.accuracy.extra"),
    ("outputs.extra", 1, "outputs.extra"),
    ("project", DELETE, "project"),
    ("project.name", "", "project.name"),
    ("project.name", "   ", "project.name"),
    ("project.name", "a\nb", "project.name"),
    ("project.name", 3, "project.name"),
    ("experiment.name", DELETE, "experiment.name"),
    ("experiment.entrypoint", DELETE, "experiment.entrypoint"),
    ("experiment.entrypoint", "experiments.baseline", "experiment.entrypoint"),
    ("experiment.entrypoint", "a:b:c", "experiment.entrypoint"),
    ("experiment.entrypoint", "a..b:c", "experiment.entrypoint"),
    ("experiment.entrypoint", "a:b.c", "experiment.entrypoint"),
    ("experiment.entrypoint", "1a:b", "experiment.entrypoint"),
    ("experiment.entrypoint", "a/b.py:run", "experiment.entrypoint"),
    ("experiment.entrypoint", " a:b", "experiment.entrypoint"),
    ("experiment.entrypoint", "a:b\n", "experiment.entrypoint"),
    ("experiment.entrypoint", "é:run", "experiment.entrypoint"),
    ("experiment.seed", "42", "experiment.seed"),
    ("experiment.seed", True, "experiment.seed"),
    ("experiment.seed", None, "experiment.seed"),
    ("datasets.train.path", DELETE, "datasets.train.path"),
    ("datasets.train.path", "", "datasets.train.path"),
    ("datasets.train.path", "a\x00b", "datasets.train.path"),
    ("datasets.train.columns", DELETE, "datasets.train.columns"),
    ("datasets.train.columns", {}, "datasets.train.columns"),
    ("datasets.train.columns", ["id"], "datasets.train.columns"),
    ("datasets.train.columns.id.type", DELETE, "datasets.train.columns.id.type"),
    ("datasets.train.columns.id.type", "date", "datasets.train.columns.id.type"),
    ("datasets.train.columns.id.nullable", 0, "datasets.train.columns.id.nullable"),
    ("datasets.train.columns.id.nullable", "false", "datasets.train.columns.id.nullable"),
    ("datasets.train.rows", {}, "datasets.train.rows"),
    ("datasets.train.rows", None, "datasets.train.rows"),
    ("datasets.train.rows", 5, "datasets.train.rows"),
    ("datasets.train.rows", {"exact": 1, "min": 1}, "datasets.train.rows"),
    ("datasets.train.rows", {"exact": 1, "max": 1}, "datasets.train.rows"),
    ("datasets.train.rows", {"min": 2, "max": 1}, "datasets.train.rows"),
    ("datasets.train.rows", {"min": -1}, "datasets.train.rows.min"),
    ("datasets.train.rows", {"max": -1}, "datasets.train.rows.max"),
    ("datasets.train.rows", {"exact": -1}, "datasets.train.rows.exact"),
    ("datasets.train.rows", {"exact": 1.0}, "datasets.train.rows.exact"),
    ("datasets.train.rows", {"exact": "1"}, "datasets.train.rows.exact"),
    ("datasets.train.rows", {"min": True}, "datasets.train.rows.min"),
    ("datasets.train.unique_key", ["nope"], "unique_key"),
    ("datasets.train.unique_key", ["id", "id"], "unique_key"),
    ("datasets.train.unique_key", [], "datasets.train.unique_key"),
    ("datasets.train.unique_key", "id", "datasets.train.unique_key"),
    ("datasets.train.null_tokens", "NA", "datasets.train.null_tokens"),
    ("datasets.train.null_tokens", [1], "datasets.train.null_tokens"),
    ("datasets.train.null_tokens", [None], "datasets.train.null_tokens"),
    ("datasets.train.delimiter", "", "datasets.train.delimiter"),
    ("datasets.train.delimiter", ",,", "datasets.train.delimiter"),
    ("datasets.train.delimiter", '"', "datasets.train.delimiter"),
    ("datasets.train.delimiter", "\n", "datasets.train.delimiter"),
    ("datasets.train.delimiter", "\r", "datasets.train.delimiter"),
    ("datasets.train.delimiter", "\x00", "datasets.train.delimiter"),
    ("datasets.train.checksum", "no", "datasets.train.checksum"),
    ("submission.id_column", DELETE, "submission.id_column"),
    ("submission.id_column", "nope", "id_column"),
    ("submission.columns", {}, "submission.columns"),
    ("submission.duplicate_ids", "ignore", "submission.duplicate_ids"),
    ("submission.require_order", "yes", "submission.require_order"),
    ("submission.columns.prediction.min", 2, "submission.columns.prediction"),
    ("submission.columns.prediction.min", "0", "submission.columns.prediction.min"),
    ("submission.columns.prediction.min", None, "submission.columns.prediction.min"),
    ("submission.columns.prediction.min", True, "submission.columns.prediction.min"),
    ("submission.columns.prediction.min", float("nan"), "submission.columns.prediction"),
    ("submission.columns.prediction.max", float("inf"), "submission.columns.prediction"),
    ("submission.columns.id.min", 0.5, "submission.columns.id"),
    ("submission.columns.id", {"type": "string", "min": 0}, "submission.columns.id"),
    ("submission.columns.id", {"type": "bool", "max": 1}, "submission.columns.id"),
    ("submission.columns.id", {"type": "int", "allow_non_finite": False}, "columns.id"),
    ("submission.columns.id", {"type": "string", "allow_non_finite": True}, "columns.id"),
    ("parameters.model.type", DELETE, "parameters.model.type"),
    ("parameters.model.default", DELETE, "parameters.model.default"),
    ("parameters.model.default", 1, "parameters.model"),
    ("parameters.model.min", 1, "parameters.model"),
    ("parameters.test_size.default", 0.6, "parameters.test_size"),
    ("parameters.test_size.default", 0.01, "parameters.test_size"),
    ("parameters.test_size.default", "0.2", "parameters.test_size"),
    ("parameters.test_size.default", float("nan"), "parameters.test_size"),
    ("parameters.test_size.min", 0.9, "parameters.test_size"),
    ("metrics.accuracy.direction", "up", "metrics.accuracy.direction"),
    ("metrics.accuracy.direction", DELETE, "metrics.accuracy.direction"),
    ("metrics.accuracy.unit", DELETE, "metrics.accuracy.unit"),
    ("metrics.accuracy.definition_version", DELETE, "metrics.accuracy.definition_version"),
    ("metrics.accuracy.definition_version", 0, "metrics.accuracy.definition_version"),
    ("metrics.accuracy.datasets", ["test"], "accuracy"),
    ("metrics.accuracy.datasets", ["train", "train"], "accuracy"),
    ("outputs.directory", DELETE, "outputs.directory"),
    ("outputs.directory", "", "outputs.directory"),
]


@pytest.mark.parametrize(("where", "value", "location"), REJECTED)
def test_manifest_rejects_and_names_location(
    tmp_path: Path, where: str, value: object, location: str
) -> None:
    with pytest.raises(InputError) as caught:
        load_manifest(changed(tmp_path, where, value))

    assert location in str(caught.value)


@pytest.mark.parametrize(
    "value",
    [
        "//host/share/train.csv",
        "\\\\host\\share\\train.csv",
        "\\/host\\share\\train.csv",
        "/\\host/share/train.csv",
        "//?/UNC/host/share/train.csv",
        "\\??\\UNC\\host\\share\\train.csv",
        "//",
    ],
)
def test_manifest_rejects_a_network_dataset_path(tmp_path: Path, value: str) -> None:
    with pytest.raises(InputError) as caught:
        load_manifest(changed(tmp_path, "datasets.train.path", value))

    assert "datasets.train.path" in str(caught.value)


@pytest.mark.parametrize(
    "value",
    [
        "data//train.csv",
        "/data/train.csv",
        "\\data\\train.csv",
        "C:/data/train.csv",
        "../train.csv",
    ],
)
def test_manifest_accepts_a_local_dataset_path(tmp_path: Path, value: str) -> None:
    manifest = load_manifest(changed(tmp_path, "datasets.train.path", value))

    assert manifest.datasets["train"].path == value


@pytest.mark.parametrize(
    ("block", "name"),
    [
        ("datasets", ""),
        ("parameters", ""),
        ("metrics", ""),
        ("metrics", "1acc"),
        ("metrics", "a b"),
        ("metrics", "a" * 65),
    ],
)
def test_manifest_rejects_bad_entry_name(tmp_path: Path, block: str, name: str) -> None:
    data = yaml.safe_load(SDD_EXAMPLE)
    data[block][name] = copy.deepcopy(next(iter(data[block].values())))

    with pytest.raises(InputError, match=block):
        load_manifest(write(tmp_path, yaml.safe_dump(data)))


def test_manifest_rejects_empty_column_name(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="columns"):
        load_manifest(changed(tmp_path, "datasets.train.columns", {"": {"type": "int"}}))


@pytest.mark.parametrize("content", ["", "# only a comment\n", "[]\n", "text\n", "null\n"])
def test_manifest_rejects_non_mapping_document(tmp_path: Path, content: str) -> None:
    with pytest.raises(InputError):
        load_manifest(write(tmp_path, content))


def test_huge_integer_bound_on_float_column_is_handled(tmp_path: Path) -> None:
    # Too large for a float: must not escape as OverflowError.
    load_manifest(changed(tmp_path, "submission.columns.prediction.max", 10**400))


def test_many_errors_give_a_short_message(tmp_path: Path) -> None:
    columns = {f"c{index}": {"type": "x" * 100} for index in range(1000)}

    with pytest.raises(InputError) as caught:
        load_manifest(changed(tmp_path, "datasets.train.columns", columns))

    assert len(str(caught.value)) < 3000


def test_long_key_is_truncated_in_message(tmp_path: Path) -> None:
    with pytest.raises(InputError) as caught:
        load_manifest(changed(tmp_path, "x" * 100_000, 1))

    assert len(str(caught.value)) < 3000


def test_require_submission_without_block_is_input_error(tmp_path: Path) -> None:
    manifest = load_manifest(changed(tmp_path, "submission", DELETE))

    with pytest.raises(InputError, match="submission"):
        manifest.require_submission()


def test_entrypoint_is_not_imported(tmp_path: Path) -> None:
    # A module that does not exist loads fine: nothing resolves it.
    load_manifest(changed(tmp_path, "experiment.entrypoint", "no_such_module_for_ori:run"))


CONTRACT = """\
schema_version: "1.0"
submission:
  id_column: id
  columns:
    id: {type: int}
"""


def test_standalone_contract_loads(tmp_path: Path) -> None:
    submission = load_contract(write(tmp_path, CONTRACT))

    assert submission.id_column == "id"
    assert submission.columns["id"].type == "int"


@pytest.mark.parametrize(
    ("content", "location"),
    [
        ('schema_version: "1.0"\n', "submission"),
        (CONTRACT.replace('"1.0"', '"1.1"'), "schema_version"),
        (CONTRACT.replace('schema_version: "1.0"\n', ""), "schema_version"),
        (CONTRACT + "project: {name: p}\n", "project"),
        (CONTRACT.replace("id_column: id", "id_column: other"), "id_column"),
        (SDD_EXAMPLE, "project"),
    ],
)
def test_standalone_contract_rejects(tmp_path: Path, content: str, location: str) -> None:
    with pytest.raises(InputError) as caught:
        load_contract(write(tmp_path, content))

    assert location in str(caught.value)


# 1.7976931348623157e308 is the largest finite float, so 10**308 fits and 10**309 does not.
@pytest.mark.parametrize("default", [10**308, -(10**308), 0])
def test_float_parameter_accepts_integer_default_within_float_range(
    tmp_path: Path, default: int
) -> None:
    text = (
        'schema_version: "1.0"\nproject: {name: p}\n'
        f"parameters: {{x: {{type: float, default: {default}}}}}\n"
    )
    path = tmp_path / "ori.yaml"
    path.write_text(text, encoding="utf-8")

    assert load_manifest(path).parameters["x"].default == default


@pytest.mark.parametrize("default", [10**309, -(10**309), 10**400])
def test_float_parameter_rejects_integer_default_that_overflows_float(
    tmp_path: Path, default: int
) -> None:
    text = (
        'schema_version: "1.0"\nproject: {name: p}\n'
        f"parameters: {{x: {{type: float, default: {default}}}}}\n"
    )
    path = tmp_path / "ori.yaml"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(InputError) as caught:
        load_manifest(path)

    assert "parameters.x" in str(caught.value)


def test_int_parameter_accepts_integer_default_beyond_float_range(tmp_path: Path) -> None:
    text = (
        'schema_version: "1.0"\nproject: {name: p}\n'
        f"parameters: {{x: {{type: int, default: {10**400}}}}}\n"
    )
    path = tmp_path / "ori.yaml"
    path.write_text(text, encoding="utf-8")

    assert load_manifest(path).parameters["x"].default == 10**400
