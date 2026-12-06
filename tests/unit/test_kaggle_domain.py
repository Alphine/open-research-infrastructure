"""Rank estimate and quota rules (Kaggle spec sections 2 and 4)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ori.domain.errors import InputError
from ori.domain.kaggle import (
    KaggleCode,
    Quota,
    SubmissionRecord,
    check_slug,
    check_submission,
    estimate_rank,
    find_duplicate,
    quota_json_schema,
    quota_status,
    submission_record_json_schema,
)

SCHEMAS = Path(__file__).resolve().parents[2] / "schemas"
BOARD = [0.9, 0.8, 0.8, 0.7]


def test_rank_is_one_plus_rows_strictly_better() -> None:
    estimate = estimate_rank(BOARD, 0.75, "higher")

    assert (estimate.rank, estimate.of) == (4, 4)
    assert (estimate.above, estimate.below) == (0.8, 0.7)
    assert estimate.percentile == 75.0
    assert not estimate.beats_best


def test_rank_ties_share_a_rank() -> None:
    assert estimate_rank(BOARD, 0.8, "higher").rank == 2


def test_rank_lower_is_better_flips_the_order() -> None:
    estimate = estimate_rank(BOARD, 0.75, "lower")

    assert estimate.rank == 2
    assert (estimate.above, estimate.below) == (0.7, 0.8)


def test_rank_beating_every_row_is_first_with_no_score_above() -> None:
    estimate = estimate_rank(BOARD, 0.95, "higher")

    assert (estimate.rank, estimate.above, estimate.beats_best) == (1, None, True)
    assert estimate.percentile == 0.0


def test_rank_equal_to_the_best_does_not_beat_it() -> None:
    estimate = estimate_rank(BOARD, 0.9, "higher")

    assert (estimate.rank, estimate.beats_best) == (1, False)


def test_rank_below_every_row_is_last_with_no_score_below() -> None:
    estimate = estimate_rank(BOARD, 0.1, "higher")

    assert (estimate.rank, estimate.below) == (5, None)


def test_rank_refuses_an_empty_board() -> None:
    with pytest.raises(ValueError, match="no rows"):
        estimate_rank([], 0.5, "higher")


@pytest.mark.parametrize("slug", ["titanic", "a", "a-b-1", "0day"])
def test_slug_accepts_lowercase_names(slug: str) -> None:
    assert check_slug(slug) == slug


@pytest.mark.parametrize("slug", ["", "-a", "A", "a/b", "..", "a\b", "a" * 101, "a b", "a\n"])
def test_slug_refuses_what_could_build_another_path(slug: str) -> None:
    with pytest.raises(InputError):
        check_slug(slug)


def record(at: str, *, counted: bool = True, sha: str = "a" * 64) -> SubmissionRecord:
    return SubmissionRecord(
        schema_version="1.0",
        record_id="0000000a",
        submitted_at=at,
        file_name="s.csv",
        size=1,
        sha256=sha,
        score=None,
        counted=counted,
        note=None,
    )


def quota(daily: int = 5, total: int | None = None, ends_at: str | None = None) -> Quota:
    return Quota(schema_version="1.0", daily=daily, total=total, ends_at=ends_at)


NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def test_status_counts_only_the_current_utc_day_for_today() -> None:
    records = [
        record("2026-12-05T23:59:59.999999Z"),
        record("2026-12-06T00:00:00.000000Z"),
        record("2026-12-06T11:00:00.000000Z"),
    ]

    status = quota_status(quota(daily=3), records, NOW)

    assert (status.used_today, status.remaining_today, status.used_total) == (2, 1, 3)


def test_status_resets_at_the_next_utc_midnight() -> None:
    status = quota_status(quota(), [], datetime(2026, 12, 6, 23, 59, 59, tzinfo=UTC))

    assert status.resets_at == datetime(2026, 12, 7, tzinfo=UTC)
    assert status.seconds_to_reset == 1


def test_status_converts_the_clock_to_utc_before_choosing_the_day() -> None:
    # 2026-12-07 01:00 at +07:00 is still 2026-12-06 in UTC.
    zone = datetime.fromisoformat("2026-12-07T01:00:00+07:00")

    status = quota_status(quota(), [record("2026-12-06T10:00:00.000000Z")], zone)

    assert status.used_today == 1


def test_status_failed_submissions_do_not_use_quota() -> None:
    status = quota_status(
        quota(daily=1), [record("2026-12-06T10:00:00.000000Z", counted=False)], NOW
    )

    assert (status.used_today, status.remaining_today) == (0, 1)


def test_status_remaining_never_goes_negative() -> None:
    records = [record("2026-12-06T10:00:00.000000Z")] * 3

    status = quota_status(quota(daily=2, total=2), records, NOW)

    assert (status.remaining_today, status.remaining_total) == (0, 0)
    assert status.suggested_today == 0


def test_suggestion_spreads_the_total_over_the_days_left() -> None:
    # Dec 6 and Dec 7 and Dec 8 remain, inclusive: 10 left over 3 days is 4 today.
    status = quota_status(quota(daily=5, total=10, ends_at="2026-12-08T23:00:00.000000Z"), [], NOW)

    assert status.days_left == 3
    assert status.suggested_today == 4


def test_suggestion_is_the_daily_remainder_without_total() -> None:
    status = quota_status(quota(daily=5), [], NOW)

    assert (status.days_left, status.suggested_today) == (None, 5)


def test_suggestion_is_capped_by_the_total_left() -> None:
    assert quota_status(quota(daily=5, total=2), [], NOW).suggested_today == 2


def test_suggestion_is_zero_after_the_end() -> None:
    status = quota_status(quota(ends_at="2026-12-06T11:59:59.000000Z"), [], NOW)

    assert (status.days_left, status.suggested_today) == (0, 0)


def test_duplicate_is_found_by_hash_among_counted_records_only() -> None:
    failed = record("2026-12-06T10:00:00.000000Z", counted=False, sha="b" * 64)
    done = record("2026-12-06T10:00:00.000000Z", sha="c" * 64)

    assert find_duplicate([failed, done], "b" * 64) is None
    assert find_duplicate([failed, done], "c" * 64) is done


def test_check_lists_reasons_in_a_fixed_order() -> None:
    spent = quota_status(quota(daily=1), [record("2026-12-06T10:00:00.000000Z")], NOW)
    open_ = quota_status(quota(daily=2), [], NOW)

    both = check_submission(spent, record("2026-12-06T10:00:00.000000Z"))
    assert both == (KaggleCode.DUPLICATE_SUBMISSION, KaggleCode.QUOTA_EXHAUSTED)
    assert check_submission(open_, None) == ()


def test_record_refuses_a_file_name_with_control_characters() -> None:
    with pytest.raises(ValueError, match="control"):
        SubmissionRecord(
            schema_version="1.0",
            record_id="0000000a",
            submitted_at="2026-12-06T10:00:00.000000Z",
            file_name="a\x1bb.csv",
            size=1,
            sha256="a" * 64,
            score=None,
            counted=True,
            note=None,
        )


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("kaggle-quota-v1", quota_json_schema),
        ("kaggle-submission-record-v1", submission_record_json_schema),
    ],
)
def test_committed_schema_has_not_drifted(name: str, text: object) -> None:
    # Regenerate with: python scripts/generate_schemas.py
    committed = (SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8")

    assert callable(text)
    assert committed == text()
    assert json.loads(committed)["additionalProperties"] is False
