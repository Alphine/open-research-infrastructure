"""Rules of run records and annotations (spec section 6, task T7)."""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from ori.domain.errors import InputError
from ori.domain.runs import (
    NOT_CAPTURED,
    Annotation,
    RunRecord,
    check_label,
    check_note,
    check_run_reference,
    current_values,
    format_timestamp,
    is_run_id,
    looks_like_credential,
    parse_metrics,
    parse_observed_at,
)

RUN_ID = "20261127T120000Z-a1b2c3"
STAMP = "2026-11-27T12:00:00.000000Z"


def test_a_run_id_of_the_spec_form_is_accepted() -> None:
    assert is_run_id(RUN_ID)
    assert check_run_reference(RUN_ID) == RUN_ID
    assert check_run_reference("latest") == "latest"


@pytest.mark.parametrize(
    "text",
    [
        "",
        ".",
        "..",
        "../" + RUN_ID,
        "..\\" + RUN_ID,
        RUN_ID + "/..",
        "/etc/passwd",
        "\\\\server\\share",
        "C:",
        "C:\\Windows",
        "C:" + RUN_ID,
        RUN_ID + "\n",
        RUN_ID + " ",
        RUN_ID + ".",
        RUN_ID + ":stream",
        RUN_ID.upper(),
        "20261127T120000Z-a1b2c",
        "20261127T120000Z-a1b2c3d",
        "20261127T120000Z-a1b2cg",
        "\u0662" + RUN_ID[1:],
        "CON",
        "LATEST",
        "latest ",
    ],
)
def test_any_other_run_reference_is_refused(text: str) -> None:
    assert not is_run_id(text)
    with pytest.raises(InputError):
        check_run_reference(text)


def test_a_label_is_trimmed_and_may_hold_non_ascii() -> None:
    assert check_label("  notebook v3 \u00e9 ", "--name") == "notebook v3 \u00e9"


@pytest.mark.parametrize("text", ["a", "a" * 200, "  " + "a" * 200 + "  "])
def test_a_label_of_one_to_200_characters_after_trimming_is_accepted(text: str) -> None:
    assert check_label(text, "--name") == text.strip()


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "a" * 201,
        "a\nb",
        "a\tb",
        "a\n",
        "a\x00",
        "a\x1b[31m",
        "a\x7f",
        "a\x85",
        "a\u2028b",
        "a\ud800",
    ],
)
def test_a_label_that_is_empty_long_or_has_control_characters_is_refused(text: str) -> None:
    with pytest.raises(InputError):
        check_label(text, "--name")


@pytest.mark.parametrize("text", ["x", "a" * 2000, "one\ntwo\r\nthree\tfour"])
def test_a_note_with_newlines_and_tabs_up_to_2000_characters_is_kept(text: str) -> None:
    assert check_note(text) == text


@pytest.mark.parametrize(
    "text", ["", " \n\t", "a" * 2001, "a\x00", "a\x1b", "a\rb", "a\r", "a\u2029", "a\udcff"]
)
def test_a_note_that_is_blank_long_or_has_other_controls_is_refused(text: str) -> None:
    with pytest.raises(InputError):
        check_note(text)


def test_metrics_keep_their_order_and_values() -> None:
    parsed = parse_metrics(["z=1", "public_score=0.81", "A.b-c_d=-2e3", "n" * 64 + "=.5"])

    assert list(parsed.items()) == [
        ("z", 1.0),
        ("public_score", 0.81),
        ("A.b-c_d", -2000.0),
        ("n" * 64, 0.5),
    ]


@pytest.mark.parametrize(
    "items",
    [
        ["a="],
        ["=1"],
        ["a"],
        [""],
        ["a=nan"],
        ["a=inf"],
        ["a=-Infinity"],
        ["a=1e999"],
        ["a= 1"],
        ["a=1 "],
        [" a=1"],
        ["a=1_000"],
        ["a=\u0661"],
        ["a==1"],
        ["a=1=2"],
        ["1a=1"],
        ["_a=1"],
        ["a b=1"],
        ["a\n=1"],
        ["\u00e9=1"],
        ["n" * 65 + "=1"],
        ["a=1", "a=1"],
        ["a=1", "b=2", "a=3"],
    ],
)
def test_an_invalid_or_repeated_metric_is_refused(items: list[str]) -> None:
    with pytest.raises(InputError):
        parse_metrics(items)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-11-27T12:00:00Z", datetime(2026, 11, 27, 12, tzinfo=UTC)),
        ("2026-11-27T12:00Z", datetime(2026, 11, 27, 12, tzinfo=UTC)),
        ("2026-11-27T19:00:00+07:00", datetime(2026, 11, 27, 12, tzinfo=UTC)),
        ("2026-11-27T06:30:00.5-05:30", datetime(2026, 11, 27, 12, 0, 0, 500000, tzinfo=UTC)),
    ],
)
def test_observed_at_with_an_offset_is_converted_to_utc(text: str, expected: datetime) -> None:
    parsed = parse_observed_at(text)

    assert parsed == expected
    assert parsed.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "2026-11-27",
        "2026-11-27T12:00:00",
        "2026-11-27 12:00:00Z",
        "20261127T120000Z",
        "2026-11-27T12Z",
        "2026-11-27T12:00:00z",
        "2026-11-27T12:00:00+07",
        "2026-11-27T12:00:00+0700",
        "2026-11-27T12:00:00+24:00",
        "2026-11-27T12:00:00+07:60",
        "2026-13-01T00:00:00Z",
        "2026-02-30T00:00:00Z",
        "2026-11-27T24:00:00Z",
        "0000-01-01T00:00:00Z",
        "0001-01-01T00:00:00+01:00",
        "9999-12-31T23:59:59-01:00",
        " 2026-11-27T12:00:00Z",
        "2026-11-27T12:00:00Z\n",
        "2026-11-27T12:00:00.1234567Z",
    ],
)
def test_observed_at_without_an_offset_or_malformed_is_refused(text: str) -> None:
    with pytest.raises(InputError):
        parse_observed_at(text)


def test_timestamps_are_written_in_utc_with_microseconds() -> None:
    moment = datetime(2026, 11, 27, 19, 0, 5, tzinfo=timezone(timedelta(hours=7)))

    assert format_timestamp(moment) == "2026-11-27T12:00:05.000000Z"


def test_a_naive_clock_value_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="aware"):
        format_timestamp(datetime(2026, 11, 27))


@pytest.mark.parametrize(
    "text",
    [
        "sk-abc123",
        "key sk-abc",
        "token=ghp_abcdef",
        "(AKIAABCDEFGHIJKLMNOP)",
        "x\n-----BEGIN RSA PRIVATE KEY-----",
        "abc-----BEGIN",
    ],
)
def test_text_that_looks_like_a_credential_is_noticed(text: str) -> None:
    assert looks_like_credential(text)


@pytest.mark.parametrize("text", ["task-2 rerun", "risk-based split", "notebook v3", "ghp", "akia"])
def test_ordinary_text_is_not_taken_for_a_credential(text: str) -> None:
    assert not looks_like_credential(text)


def record(**changes: Any) -> dict[str, Any]:  # Any: parsed JSON
    document: dict[str, Any] = {  # Any: parsed JSON
        "schema_version": "1.0",
        "run_id": RUN_ID,
        "origin": "registered",
        "status": "unknown",
        "name": "notebook v3",
        "note": None,
        "registered_at": STAMP,
        "not_captured": list(NOT_CAPTURED),
    }
    document.update(changes)
    return document


def test_a_registered_record_has_the_fields_of_the_spec() -> None:
    assert NOT_CAPTURED == ("parameters", "seed", "code", "datasets", "environment", "artifacts")
    assert RunRecord.model_validate(record()).model_dump(mode="json") == record()


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": "2.0"},
        {"schema_version": 1.0},
        {"run_id": "../x"},
        {"origin": "executed"},
        {"status": "completed"},
        {"name": ""},
        {"name": " padded "},
        {"name": "a\nb"},
        {"name": 3},
        {"note": "a\x1b"},
        {"note": "a" * 2001},
        {"registered_at": "2026-11-27T12:00:00Z"},
        {"registered_at": "2026-13-27T12:00:00.000000Z"},
        {"registered_at": STAMP + "\n"},
        {"not_captured": []},
        {"not_captured": list(reversed(NOT_CAPTURED))},
        {"extra": 1},
    ],
)
def test_a_record_that_breaks_a_rule_is_invalid(changes: dict[str, Any]) -> None:  # Any: JSON
    with pytest.raises(ValidationError):
        RunRecord.model_validate(record(**changes))


@pytest.mark.parametrize("field", sorted(record()))
def test_every_record_field_is_required(field: str) -> None:
    document = record()
    del document[field]

    with pytest.raises(ValidationError):
        RunRecord.model_validate(document)


def annotation(**changes: Any) -> dict[str, Any]:  # Any: parsed JSON
    document: dict[str, Any] = {  # Any: parsed JSON
        "schema_version": "1.0",
        "annotation_id": "0a1b2c3d",
        "recorded_at": STAMP,
        "source": "kaggle",
        "metrics": {"public_score": 0.81},
        "observed_at": None,
        "note": None,
    }
    document.update(changes)
    return document


def test_an_annotation_has_the_fields_of_the_spec() -> None:
    assert Annotation.model_validate(annotation()).model_dump(mode="json") == annotation()
    assert Annotation.model_validate(annotation(metrics={}, note="seen")).metrics == {}


@pytest.mark.parametrize(
    "changes",
    [
        {"schema_version": "9"},
        {"annotation_id": "0A1B2C3D"},
        {"annotation_id": "0a1b2c3"},
        {"source": ""},
        {"source": "a\x00"},
        {"metrics": {}},
        {"metrics": []},
        {"metrics": {"a b": 1.0}},
        {"metrics": {"a": "1"}},
        {"metrics": {"a": True}},
        {"metrics": {"a": float("nan")}},
        {"metrics": {"a": float("inf")}},
        {"observed_at": "2026-11-27T12:00:00"},
        {"note": ""},
        {"extra": 1},
    ],
)
def test_an_annotation_that_breaks_a_rule_is_invalid(
    changes: dict[str, Any],  # Any: parsed JSON
) -> None:
    with pytest.raises(ValidationError):
        Annotation.model_validate(annotation(**changes))


def test_the_current_value_is_the_last_in_file_order_per_source_and_name() -> None:
    lines = [
        annotation(annotation_id="00000001", metrics={"score": 1.0, "other": 5.0}),
        annotation(annotation_id="00000002", source="local", metrics={"score": 2.0}),
        # Recorded earlier by the clock, but later in the file: the file order wins.
        annotation(
            annotation_id="00000003",
            recorded_at="2020-01-01T00:00:00.000000Z",
            metrics={"score": 3.0},
        ),
        annotation(annotation_id="00000004", metrics={}, note="only a note"),
    ]

    found = current_values([Annotation.model_validate(line) for line in lines])

    assert [(item.name, item.value, item.annotation.source) for item in found] == [
        ("other", 5.0, "kaggle"),
        ("score", 3.0, "kaggle"),
        ("score", 2.0, "local"),
    ]
    assert found[1].annotation.annotation_id == "00000003"
