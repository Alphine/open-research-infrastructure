"""The project manifest (SDD section 7.1) and its JSON Schema.

The manifest is data only. ``entrypoint`` is checked for its form and never imported.
"""

import json
import sys
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic.json_schema import GenerateJsonSchema, JsonSchemaValue
from pydantic_core import core_schema

from ori.domain.contracts import (
    DatasetSpec,
    Name,
    Names,
    StrictModel,
    SubmissionSpec,
    check_bounds,
)
from ori.domain.errors import InputError
from ori.domain.values import ColumnType

_IDENT = r"[A-Za-z_][A-Za-z0-9_]*"

# Non-blank and without control characters.
_PRINTABLE = r"[^\x00-\x1f\x7f-\x9f]"
_VISIBLE = r"[^\x00-\x20\x7f-\x9f]"
Label = Annotated[str, Field(pattern=f"^{_PRINTABLE}*{_VISIBLE}{_PRINTABLE}*$")]
Entrypoint = Annotated[str, Field(pattern=rf"^{_IDENT}(\.{_IDENT})*:{_IDENT}$")]
MetricName = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")]

# Python types a parameter default may have. bool is tested by exact type, not as an int.
_DEFAULT_TYPES: dict[ColumnType, tuple[type, ...]] = {
    "int": (int,),
    "float": (int, float),
    "bool": (bool,),
    "string": (str,),
}


class Project(StrictModel):
    """Project identity."""

    name: Label


class Experiment(StrictModel):
    """What ``ori run`` (not in 0.1) would execute."""

    name: Label
    entrypoint: Entrypoint
    seed: int | None = None


class ParameterSpec(StrictModel):
    """A declared run parameter."""

    type: ColumnType
    default: bool | int | float | str
    min: int | float | None = None
    max: int | float | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        check_bounds(self.type, self.min, self.max)
        if type(self.default) not in _DEFAULT_TYPES[self.type]:
            raise ValueError(f"default is not of type {self.type}")
        # Compared, not converted: float() overflows on a huge int. NaN fails both sides.
        if not isinstance(self.default, str):
            largest = sys.float_info.max
            if self.type == "float" and not -largest <= self.default <= largest:
                raise ValueError("default must be finite")
            below = self.min is not None and self.default < self.min
            above = self.max is not None and self.default > self.max
            if below or above:
                raise ValueError("default is outside min and max")
        return self


class MetricSpec(StrictModel):
    """A declared metric."""

    direction: Literal["maximize", "minimize", "neutral"]
    unit: Label
    definition_version: Annotated[int, Field(ge=1)]
    datasets: Names = ()


class Outputs(StrictModel):
    """Where ORI may write."""

    directory: Annotated[str, Field(min_length=1, pattern=r"^[^\x00]+$")]


class Manifest(StrictModel):
    """A whole ``ori.yaml``."""

    schema_version: Literal["1.0"]
    project: Project
    experiment: Experiment | None = None
    datasets: dict[Name, DatasetSpec] = Field(default_factory=dict)
    submission: SubmissionSpec | None = None
    parameters: dict[Name, ParameterSpec] = Field(default_factory=dict)
    metrics: dict[MetricName, MetricSpec] = Field(default_factory=dict)
    outputs: Outputs | None = None

    @model_validator(mode="after")
    def _check_metric_datasets(self) -> Self:
        for metric, spec in self.metrics.items():
            if len(set(spec.datasets)) != len(spec.datasets):
                raise ValueError(f"metrics.{metric}.datasets repeats a dataset")
            for name in spec.datasets:
                if name not in self.datasets:
                    raise ValueError(f"metrics.{metric}.datasets is undeclared: {name[:80]!r}")
        return self

    def require_submission(self) -> SubmissionSpec:
        """Return the submission block; its absence is an input error."""
        if self.submission is None:
            raise InputError("the manifest has no submission block")
        return self.submission


class _SchemaWithoutNulls(GenerateJsonSchema):
    """Describe what the loader accepts: optional fields may be absent, never null."""

    def nullable_schema(self, schema: core_schema.NullableSchema) -> JsonSchemaValue:
        return self.generate_inner(schema["schema"])

    def default_schema(self, schema: core_schema.WithDefaultSchema) -> JsonSchemaValue:
        if "default" in schema and schema["default"] is None:
            return self.generate_inner(schema["schema"])
        return super().default_schema(schema)

    def dict_schema(self, schema: core_schema.DictSchema) -> JsonSchemaValue:
        json_schema = super().dict_schema(schema)
        # patternProperties alone would let any non-matching name through.
        if "patternProperties" in json_schema:
            ((pattern, values),) = json_schema.pop("patternProperties").items()
            json_schema["propertyNames"] = {"pattern": pattern}
            json_schema["additionalProperties"] = values
        return json_schema


def manifest_json_schema() -> str:
    """Return the text of ``schemas/manifest-v1.schema.json``.

    Rules that relate two fields (such as ``min <= max``) are not expressed in the schema.
    """
    schema = {
        "$schema": GenerateJsonSchema.schema_dialect,
        **Manifest.model_json_schema(schema_generator=_SchemaWithoutNulls),
    }
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"
