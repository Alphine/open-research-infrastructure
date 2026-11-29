"""Columns, order, and gap of ``runs compare`` (spec 0.2 section 2)."""

import pytest

from ori.domain.compare import Column, ColumnRef, Comparison, compare, parse_column
from ori.domain.errors import InputError
from ori.domain.runs import NOT_CAPTURED, RunRecord

S = Column("kaggle", "s")
T = Column("local", "t")


def record(second: int) -> RunRecord:
    return RunRecord(
        schema_version="1.0",
        run_id=f"20260101T00000{second}Z-aaaaaa",
        origin="registered",
        status="unknown",
        name=f"run {second}",
        note=None,
        registered_at=f"2026-01-01T00:00:0{second}.000000Z",
        not_captured=NOT_CAPTURED,
    )


OLD, MID, NEW = record(1), record(2), record(3)


def run_compare(
    runs: list[tuple[RunRecord, dict[Column, float]]],
    *,
    metrics: tuple[str, ...] = (),
    sort: str | None = None,
    ascending: bool = False,
    gap: tuple[str, str] | None = None,
) -> Comparison:
    return compare(
        runs,
        metrics=[parse_column(text, "--metric") for text in metrics],
        sort=None if sort is None else parse_column(sort, "--sort"),
        ascending=ascending,
        gap=None if gap is None else (parse_column(gap[0], "--gap"), parse_column(gap[1], "--gap")),
    )


def order(comparison: Comparison) -> list[RunRecord]:
    return [row.record for row in comparison.rows]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("public_score", ColumnRef(None, "public_score")),
        ("kaggle:public_score", ColumnRef("kaggle", "public_score")),
        ("local: 5-fold:cv", ColumnRef("local: 5-fold", "cv")),
        (" kaggle :cv", ColumnRef("kaggle", "cv")),
    ],
)
def test_parse_column_splits_at_the_last_colon(text: str, expected: ColumnRef) -> None:
    assert parse_column(text, "--metric") == expected


@pytest.mark.parametrize("text", ["", ":cv", "kaggle:", "kaggle:1x", "a b", "\x1b:cv"])
def test_parse_column_rejects_a_bad_form(text: str) -> None:
    with pytest.raises(InputError):
        parse_column(text, "--metric")


def test_compare_without_metrics_shows_every_pair_sorted() -> None:
    a = Column("b", "a")
    b = Column("a", "z")
    shown = run_compare([(NEW, {a: 1.0}), (OLD, {b: 2.0})])
    assert shown.columns == (b, a)
    assert [row.values for row in shown.rows] == [(None, 1.0), (2.0, None)]
    assert shown.gap is None
    assert [row.gap for row in shown.rows] == [None, None]


def test_compare_with_metrics_keeps_their_order() -> None:
    shown = run_compare([(NEW, {S: 1.0, T: 2.0})], metrics=("t", "kaggle:s"))
    assert shown.columns == (T, S)
    assert shown.rows[0].values == (2.0, 1.0)


@pytest.mark.parametrize(("ascending", "expected"), [(False, [NEW, OLD]), (True, [OLD, NEW])])
def test_compare_sorts_by_value(ascending: bool, expected: list[RunRecord]) -> None:
    shown = run_compare(
        [(NEW, {S: 2.0}), (MID, {}), (OLD, {S: 1.0})], sort="s", ascending=ascending
    )
    # A run without the value is last in both directions.
    assert order(shown) == [*expected, MID]


@pytest.mark.parametrize("ascending", [False, True])
def test_compare_keeps_equal_and_missing_values_newest_first(ascending: bool) -> None:
    newest = record(4)
    shown = run_compare(
        [(newest, {}), (NEW, {S: 1.0}), (MID, {}), (OLD, {S: 1.0})],
        sort="s",
        ascending=ascending,
    )
    assert order(shown) == [NEW, OLD, newest, MID]


def test_compare_sorts_by_a_column_that_is_not_shown() -> None:
    shown = run_compare(
        [(NEW, {S: 1.0, T: 1.0}), (OLD, {S: 1.0, T: 2.0})], metrics=("s",), sort="t"
    )
    assert order(shown) == [OLD, NEW]
    assert shown.columns == (S,)


def test_compare_gap_is_the_first_minus_the_second() -> None:
    shown = run_compare(
        [(NEW, {S: 0.81, T: 0.79}), (OLD, {S: 0.81})], metrics=("s",), gap=("s", "t")
    )
    assert shown.gap == (S, T)
    assert shown.rows[0].gap == pytest.approx(0.02)
    assert shown.rows[1].gap is None


def test_compare_gap_that_is_not_finite_is_empty() -> None:
    shown = run_compare([(NEW, {S: 1e308, T: -1e308})], gap=("s", "t"))
    assert shown.rows[0].gap is None


@pytest.mark.parametrize(
    ("metrics", "sort", "gap"),
    [
        (("nope",), None, None),
        (("other:s",), None, None),
        ((), "nope", None),
        ((), None, ("s", "nope")),
        (("s", "kaggle:s"), None, None),
    ],
)
def test_compare_rejects_an_unknown_or_repeated_column(
    metrics: tuple[str, ...], sort: str | None, gap: tuple[str, str] | None
) -> None:
    with pytest.raises(InputError):
        run_compare([(NEW, {S: 1.0})], metrics=metrics, sort=sort, gap=gap)


def test_compare_rejects_a_bare_name_that_two_sources_have() -> None:
    values = {S: 1.0, Column("local", "s"): 2.0}
    with pytest.raises(InputError):
        run_compare([(NEW, values)], metrics=("s",))
    assert run_compare([(NEW, values)], metrics=("local:s",)).rows[0].values == (2.0,)


def test_compare_of_no_runs_resolves_nothing() -> None:
    assert run_compare([], metrics=("nope",), sort="nope", gap=("a", "b")) == Comparison(
        (), None, ()
    )
