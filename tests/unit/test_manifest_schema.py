"""The published JSON Schema must match the models (task T3, FR-013)."""

import json
from pathlib import Path
from typing import Any

from ori.domain.manifest import manifest_json_schema

SCHEMA_FILE = Path(__file__).resolve().parents[2] / "schemas" / "manifest-v1.schema.json"


def test_committed_manifest_schema_has_not_drifted() -> None:
    # Regenerate with: python scripts/generate_schemas.py
    assert SCHEMA_FILE.read_text(encoding="utf-8") == manifest_json_schema()


def test_manifest_schema_is_strict() -> None:
    schema: dict[str, Any] = json.loads(manifest_json_schema())
    column = schema["$defs"]["ColumnSpec"]

    assert schema["additionalProperties"] is False
    assert column["additionalProperties"] is False
    assert schema["properties"]["schema_version"]["const"] == "1.0"
    assert set(schema["required"]) == {"schema_version", "project"}
    # The loader rejects explicit nulls, so the schema must not advertise them.
    assert '"null"' not in manifest_json_schema()
    metrics = schema["properties"]["metrics"]
    # A name that does not match must be invalid, not merely unconstrained.
    assert "patternProperties" not in metrics
    assert metrics["propertyNames"]["pattern"].startswith("^[A-Za-z]")
