"""The published report schema must match the model (task T6)."""

import json
from pathlib import Path
from typing import Any

from ori.domain.issues import IssueCode, validation_report_json_schema

SCHEMA_FILE = Path(__file__).resolve().parents[2] / "schemas" / "validation-report-v1.schema.json"


def test_committed_report_schema_has_not_drifted() -> None:
    # Regenerate with: python scripts/generate_schemas.py
    assert SCHEMA_FILE.read_text(encoding="utf-8") == validation_report_json_schema()


def test_report_schema_is_strict_and_requires_every_field() -> None:
    schema: dict[str, Any] = json.loads(validation_report_json_schema())  # Any: parsed JSON
    issue = schema["$defs"]["Issue"]

    assert schema["additionalProperties"] is False
    assert issue["additionalProperties"] is False
    assert schema["properties"]["schema_version"]["const"] == "1.0"
    assert set(schema["required"]) == {
        "schema_version",
        "kind",
        "file",
        "valid",
        "rows_checked",
        "issues",
    }
    assert set(issue["required"]) == {"code", "severity", "column", "rows", "count", "message"}
    assert schema["$defs"]["IssueCode"]["enum"] == [code.value for code in IssueCode]
