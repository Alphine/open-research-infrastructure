"""The published run record and annotation schemas must match the models (task T7)."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from ori.domain.runs import annotation_json_schema, run_record_json_schema

SCHEMAS = Path(__file__).resolve().parents[2] / "schemas"

CASES: dict[str, tuple[Callable[[], str], set[str]]] = {
    "run-record-v1": (
        run_record_json_schema,
        {
            "schema_version",
            "run_id",
            "origin",
            "status",
            "name",
            "note",
            "registered_at",
            "not_captured",
        },
    ),
    "annotation-v1": (
        annotation_json_schema,
        {
            "schema_version",
            "annotation_id",
            "recorded_at",
            "source",
            "metrics",
            "observed_at",
            "note",
        },
    ),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_committed_schema_has_not_drifted(name: str) -> None:
    # Regenerate with: python scripts/generate_schemas.py
    committed = (SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8")

    assert committed == CASES[name][0]()


@pytest.mark.parametrize("name", sorted(CASES))
def test_schema_is_strict_versioned_and_requires_every_field(name: str) -> None:
    generate, fields = CASES[name]
    schema: dict[str, Any] = json.loads(generate())  # Any: parsed JSON

    assert schema["additionalProperties"] is False
    assert schema["properties"]["schema_version"]["const"] == "1.0"
    assert set(schema["required"]) == fields
