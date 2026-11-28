"""Column, dataset, and submission contracts (spec section 4)."""

import math
import re
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from ori.domain.values import ColumnType

Name = Annotated[str, Field(min_length=1)]
RowCount = Annotated[int, Field(ge=0)]
# YAML sequences arrive as lists; strict mode would refuse them for a tuple. Items stay strict.
Names = Annotated[tuple[Name, ...], Field(strict=False)]
Tokens = Annotated[tuple[str, ...], Field(strict=False)]

# The csv module cannot use the quote, a line break, or NUL as a delimiter.
Delimiter = Annotated[str, Field(min_length=1, max_length=1, pattern=r'^[^"\r\n\x00]$')]


class StrictModel(BaseModel):
    """Base of every model read from YAML: no unknown fields, no coercion, no explicit nulls."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)

    # "min:" with nothing after it must not silently mean "no bound".
    @field_validator("*", mode="before")
    @classmethod
    def _reject_null(cls, value: Any) -> Any:  # Any: raw input before validation
        if value is None:
            raise ValueError("null is not allowed; remove the field or give it a value")
        return value


def check_bounds(
    column_type: ColumnType, minimum: int | float | None, maximum: int | float | None
) -> None:
    """Raise ValueError unless ``minimum`` and ``maximum`` are usable for ``column_type``."""
    bounds = [bound for bound in (minimum, maximum) if bound is not None]
    if bounds and column_type not in ("int", "float"):
        raise ValueError("min and max are only for int and float")
    for bound in bounds:
        # Only floats are tested: math.isfinite overflows on a huge int.
        if isinstance(bound, float):
            if column_type == "int":
                raise ValueError("min and max of an int must be integers")
            if not math.isfinite(bound):
                raise ValueError("min and max must be finite")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError("min must not be greater than max")


class ColumnSpec(StrictModel):
    """Rules for the values of one column."""

    type: ColumnType
    nullable: bool = False
    min: int | float | None = None
    max: int | float | None = None
    allow_non_finite: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        check_bounds(self.type, self.min, self.max)
        if "allow_non_finite" in self.model_fields_set and self.type != "float":
            raise ValueError("allow_non_finite is only for float")
        return self


class RowsSpec(StrictModel):
    """Required number of data rows: ``exact``, or ``min`` and/or ``max``."""

    exact: RowCount | None = None
    min: RowCount | None = None
    max: RowCount | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.exact is None and self.min is None and self.max is None:
            raise ValueError("rows needs exact, min, or max")
        if self.exact is not None and (self.min is not None or self.max is not None):
            raise ValueError("exact cannot be combined with min or max")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min must not be greater than max")
        return self


Columns = Annotated[dict[Name, ColumnSpec], Field(min_length=1)]


# Opening such a path can send Windows credentials to the host it names, so a manifest, which
# may come from someone else, cannot hold one. Refused everywhere so the result does not vary.
_REMOTE_PATH = re.compile(r"[\\/]{2}|\\\?\?\\")


def _local_path(value: str) -> str:
    if _REMOTE_PATH.match(value):
        raise ValueError("network and device paths are not allowed")
    return value


class DatasetSpec(StrictModel):
    """One dataset file and its contract."""

    # Relative to the directory of the YAML file.
    path: Annotated[str, Field(min_length=1, pattern=r"^[^\x00]+$"), AfterValidator(_local_path)]
    columns: Columns
    rows: RowsSpec | None = None
    unique_key: Annotated[Names, Field(min_length=1)] | None = None
    null_tokens: Tokens = ("",)
    delimiter: Delimiter = ","
    checksum: bool = True

    @model_validator(mode="after")
    def _check(self) -> Self:
        key = self.unique_key or ()
        if len(set(key)) != len(key):
            raise ValueError("unique_key repeats a column")
        for name in key:
            if name not in self.columns:
                raise ValueError(f"unique_key names an undeclared column: {name[:80]!r}")
        return self


class SubmissionSpec(StrictModel):
    """Contract of a prediction file."""

    id_column: Name
    columns: Columns
    rows: RowsSpec | None = None
    duplicate_ids: Literal["error", "warn", "allow"] = "error"
    require_order: bool = False
    null_tokens: Tokens = ("",)
    delimiter: Delimiter = ","

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.id_column not in self.columns:
            raise ValueError(f"id_column is not in columns: {self.id_column[:80]!r}")
        return self


class ContractFile(StrictModel):
    """A standalone submission contract file."""

    schema_version: Literal["1.0"]
    submission: SubmissionSpec
