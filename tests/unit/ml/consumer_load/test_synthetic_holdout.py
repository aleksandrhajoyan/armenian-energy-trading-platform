"""Synthetic Consumer Load holdout qualification, independent of model execution."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, cast

import pytest

from energy_trading.application.errors import InvalidRequestError
from energy_trading.domain.models.observations import ConsumptionRecord
from energy_trading.ml.consumer_load.chronological_feature_split import (
    split_consumer_load_feature_rows_chronologically,
)
from energy_trading.ml.consumer_load.lag_24h_168h_chronological_split import (
    split_consumer_load_lag_24h_168h_feature_rows_chronologically,
)
from energy_trading.ml.consumer_load.lag_24h_168h_features import (
    build_consumer_load_lag_24h_168h_feature_rows,
)
from energy_trading.ml.consumer_load.lag_24h_features import (
    build_consumer_load_lag_24h_feature_rows,
)
from energy_trading.ml.consumer_load.previous_day_persistence_backtest import (
    build_previous_day_persistence_backtest_cases,
)
from energy_trading.ml.consumer_load.synthetic_holdout import (
    SyntheticConsumerLoadObservation,
    SyntheticConsumerLoadTargetEvidence,
    qualify_synthetic_consumer_load_holdout,
)
from tests.unit.domain._factories import consumption

_CONSUMER = "synthetic-load"
_START = datetime(2026, 1, 8, tzinfo=UTC)
_DAY = datetime(2026, 1, 15, tzinfo=UTC)
_FIT = datetime(2026, 1, 14, 23, 20, tzinfo=UTC)
_ISSUE = datetime(2026, 1, 14, 23, 30, tzinfo=UTC)
_TRUTH = datetime(2026, 1, 16, tzinfo=UTC)
_HOUR = timedelta(hours=1)


def test_empty_history_preserves_every_declared_target() -> None:
    rows = qualify_synthetic_consumer_load_holdout(
        consumer_id=_CONSUMER,
        observations=(),
        training_start=_START,
        evaluation_start=_DAY,
        fit_at=_FIT,
        truth_as_of=_TRUTH,
    )
    assert len(rows) == 192
    for index, row in enumerate(rows):
        assert row.consumer_id == _CONSUMER
        assert row.target_timestamp == _START + index * _HOUR
        assert row.partition == ("training" if index < 168 else "evaluation")
        assert row.issue_at == _ISSUE - timedelta(days=7 - index // 24)
        assert row.lag_24h is row.lag_168h is row.actual is None
        assert row.exclusion_reasons == ("missing_24h_lag", "missing_168h_lag", "missing_actual")


def _qualify(
    observations: tuple[SyntheticConsumerLoadObservation, ...],
    *,
    consumer_id: str = _CONSUMER,
    training_start: datetime = _START,
    evaluation_start: datetime = _DAY,
    fit_at: datetime = _FIT,
    truth_as_of: datetime = _TRUTH,
) -> tuple[SyntheticConsumerLoadTargetEvidence, ...]:
    return qualify_synthetic_consumer_load_holdout(
        consumer_id=consumer_id,
        observations=observations,
        training_start=training_start,
        evaluation_start=evaluation_start,
        fit_at=fit_at,
        truth_as_of=truth_as_of,
    )


def _observation(
    timestamp: datetime,
    *,
    available_at: datetime | None = None,
    mw: float = 3.5,
    consumer_id: str = _CONSUMER,
) -> SyntheticConsumerLoadObservation:
    return SyntheticConsumerLoadObservation(
        record=consumption(consumer_id=consumer_id, timestamp=timestamp, value_mw=mw),
        available_at=timestamp + timedelta(minutes=5) if available_at is None else available_at,
    )


def _history() -> tuple[SyntheticConsumerLoadObservation, ...]:
    """Seven days of context, seven of training and one evaluation day."""
    return tuple(
        _observation(
            datetime(2026, 1, 1, tzinfo=UTC) + (day * 24 + hour) * _HOUR,
            mw=2.0 + (12 - abs(12 - hour)) / 8 + (day % 7) / 8 + (day // 7) * (hour % 5) / 16,
        )
        for day in range(15)
        for hour in range(24)
    )


def test_complete_history_preserves_provenance_and_independent_day() -> None:
    history = _history()
    assert len(history) == 360
    rows = _qualify(history)
    assert len(rows) == 192
    assert tuple(r.partition for r in rows) == ("training",) * 168 + ("evaluation",) * 24
    assert rows[167].target_timestamp == _DAY - _HOUR
    assert rows[168].target_timestamp == _DAY
    assert rows[167].issue_at == datetime(2026, 1, 13, 23, 30, tzinfo=UTC)
    assert rows[168].issue_at == rows[-1].issue_at == _ISSUE
    for i, row in enumerate(rows):
        assert row.consumer_id == _CONSUMER
        assert row.target_timestamp == _START + i * _HOUR
        assert row.lag_24h is history[i + 144]
        assert row.lag_168h is history[i]
        assert row.actual is history[i + 168]
        assert row.lag_24h.available_at < row.issue_at
        assert row.lag_168h.available_at < row.issue_at
        if row.partition == "training":
            assert row.actual.available_at < _FIT
        else:
            assert row.issue_at < row.actual.available_at <= _TRUTH
        assert row.exclusion_reasons == ()


@pytest.mark.parametrize(
    ("missing", "reason"),
    [(24, "missing_24h_lag"), (168, "missing_168h_lag"), (0, "missing_actual")],
)
def test_one_missing_role_preserves_other_roles(missing: int, reason: str) -> None:
    history = _history()
    rows = _qualify(tuple(o for o in history if o.record.timestamp != _DAY - missing * _HOUR))
    first = rows[168]
    assert len(rows) == 192
    assert first.lag_24h is (None if missing == 24 else history[312])
    assert first.lag_168h is (None if missing == 168 else history[168])
    assert first.actual is (None if missing == 0 else history[336])
    assert first.exclusion_reasons == (reason,)


@pytest.mark.parametrize("lag", [24, 168])
@pytest.mark.parametrize("delay_us", [-1, 0, 1])
def test_lag_must_be_available_strictly_before_issue(lag: int, delay_us: int) -> None:
    value = _observation(_DAY - lag * _HOUR, available_at=_ISSUE + timedelta(microseconds=delay_us))
    row = _qualify((value,))[168]
    assert (row.lag_24h if lag == 24 else row.lag_168h) is (value if delay_us < 0 else None)
    assert (f"late_{lag}h_lag" in row.exclusion_reasons) == (delay_us >= 0)


@pytest.mark.parametrize("lag", [24, 168])
def test_training_lag_available_before_issue_but_too_late_for_fit(lag: int) -> None:
    target = _DAY - 24 * _HOUR
    fit = target - _HOUR
    value = _observation(target - lag * _HOUR, available_at=fit)
    row = _qualify((value,), fit_at=fit)[144]
    assert value.available_at < row.issue_at
    assert (row.lag_24h if lag == 24 else row.lag_168h) is None
    assert f"lag_{lag}h_unavailable_at_fit" in row.exclusion_reasons


@pytest.mark.parametrize("delay_us", [-1, 0, 1])
def test_training_label_requires_availability_before_fit(delay_us: int) -> None:
    value = _observation(_DAY - _HOUR, available_at=_FIT + timedelta(microseconds=delay_us))
    row = _qualify((value,))[167]
    assert row.actual is (value if delay_us < 0 else None)
    assert ("training_actual_unavailable" in row.exclusion_reasons) == (delay_us >= 0)


@pytest.mark.parametrize("delay_us", [-1, 0, 1])
def test_truth_can_arrive_after_issue_through_inclusive_cutoff(delay_us: int) -> None:
    value = _observation(_DAY, available_at=_TRUTH + timedelta(microseconds=delay_us))
    row = _qualify((value,))[168]
    assert row.issue_at < value.available_at
    assert row.actual is (value if delay_us <= 0 else None)
    assert ("evaluation_actual_unavailable" in row.exclusion_reasons) == (delay_us > 0)


def test_same_record_can_be_late_for_one_issue_and_timely_for_a_later_issue() -> None:
    value = _observation(_START, available_at=_START + 25 * _HOUR)
    rows = _qualify((value,))
    assert rows[24].lag_24h is None
    assert rows[24].exclusion_reasons == ("late_24h_lag", "missing_168h_lag", "missing_actual")
    assert rows[168].lag_168h is value
    assert rows[168].exclusion_reasons == ("missing_24h_lag", "missing_actual")


def test_multiple_shortages_have_stable_daily_weekly_actual_order() -> None:
    weekly = _observation(_START, available_at=_ISSUE)
    actual = _observation(_DAY, available_at=_TRUTH + _HOUR)
    row = _qualify((actual, weekly))[168]
    assert row.lag_24h is row.lag_168h is row.actual is None
    assert row.exclusion_reasons == (
        "missing_24h_lag",
        "late_168h_lag",
        "evaluation_actual_unavailable",
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"consumer_id": ""},
        {"consumer_id": "   "},
        {"consumer_id": 123},
        {"training_start": _START.replace(tzinfo=None)},
        {"evaluation_start": _DAY.replace(tzinfo=None)},
        {"fit_at": _FIT.replace(tzinfo=None)},
        {"truth_as_of": _TRUTH.replace(tzinfo=None)},
        {"training_start": "2026-01-08T00:00Z"},
        {"evaluation_start": None},
        {"fit_at": "private"},
        {"truth_as_of": 1.0},
        {"training_start": _START.replace(minute=1)},
        {"training_start": _START.replace(second=1)},
        {"training_start": _START.replace(microsecond=1)},
        {"evaluation_start": _DAY + _HOUR},
        {"evaluation_start": _DAY.replace(microsecond=1)},
        {"training_start": _DAY},
        {"training_start": _DAY + _HOUR},
        {"fit_at": _ISSUE},
        {"fit_at": _ISSUE + _HOUR},
        {"truth_as_of": _TRUTH - timedelta(microseconds=1)},
    ],
)
def test_invalid_request_boundaries(overrides: dict[str, object]) -> None:
    with pytest.raises(InvalidRequestError) as caught:
        _qualify((), **cast(dict[str, Any], overrides))
    assert "private" not in str(caught.value)
    assert _CONSUMER not in str(caught.value)


@pytest.mark.parametrize("year", [1, 9999])
def test_unrepresentable_lag_or_evaluation_end_is_rejected(year: int) -> None:
    day = datetime(year, 1, 8, tzinfo=UTC) if year == 1 else datetime(year, 12, 31, tzinfo=UTC)
    with pytest.raises(InvalidRequestError, match="representable") as caught:
        _qualify(
            (),
            training_start=day - _HOUR,
            evaluation_start=day,
            fit_at=day - _HOUR,
            truth_as_of=datetime.max.replace(tzinfo=UTC) if year == 9999 else day + 24 * _HOUR,
        )
    assert day.date().isoformat() not in str(caught.value)
    assert _CONSUMER not in str(caught.value)


@pytest.mark.parametrize(
    ("start", "day", "training_days"),
    [
        (datetime(2016, 1, 15, tzinfo=UTC), _DAY, 3653),
        # 2100 is not a leap year. Only February 29, 2104 is in this window.
        (datetime(2096, 3, 1, tzinfo=UTC), datetime(2106, 3, 1, tzinfo=UTC), 3651),
    ],
)
def test_exact_ten_calendar_years_allow_an_additional_evaluation_day(
    start: datetime, day: datetime, training_days: int
) -> None:
    rows = _qualify(
        (),
        training_start=start,
        evaluation_start=day,
        fit_at=day - _HOUR,
        truth_as_of=day + 24 * _HOUR,
    )
    assert len(rows) == training_days * 24 + 24
    assert rows[0].target_timestamp == start
    assert rows[-25].partition == "training"
    assert rows[-25].target_timestamp == day - _HOUR
    assert all(row.partition == "evaluation" for row in rows[-24:])
    assert rows[-24].target_timestamp == day
    assert rows[-1].target_timestamp == day + 23 * _HOUR


def test_one_hour_beyond_ten_calendar_years_is_rejected() -> None:
    start = datetime(2016, 1, 14, 23, tzinfo=UTC)
    with pytest.raises(InvalidRequestError, match="ten calendar years") as caught:
        _qualify((), training_start=start, evaluation_start=_DAY)
    assert start.date().isoformat() not in str(caught.value)
    assert _CONSUMER not in str(caught.value)


def test_last_representable_evaluation_day_needs_no_future_anniversary() -> None:
    day = datetime(9999, 12, 30, tzinfo=UTC)
    rows = _qualify(
        (),
        training_start=day - _HOUR,
        evaluation_start=day,
        fit_at=day - _HOUR,
        truth_as_of=datetime(9999, 12, 31, tzinfo=UTC),
    )
    assert len(rows) == 25
    assert rows[-1].target_timestamp == datetime(9999, 12, 30, 23, tzinfo=UTC)


def test_leap_day_anniversary_ends_on_february_28_in_non_leap_year() -> None:
    start = datetime(2016, 2, 29, tzinfo=UTC)
    day = datetime(2026, 2, 28, tzinfo=UTC)
    rows = _qualify(
        (),
        training_start=start,
        evaluation_start=day,
        fit_at=day - _HOUR,
        truth_as_of=day + 24 * _HOUR,
    )
    assert rows[0].target_timestamp == start
    with pytest.raises(InvalidRequestError):
        _qualify(
            (),
            training_start=start,
            evaluation_start=day + 24 * _HOUR,
            fit_at=day,
            truth_as_of=day + 48 * _HOUR,
        )


@pytest.mark.parametrize("bad", [None, [], "private", (1,), (consumption(),)])
def test_invalid_collection_or_wrapper(bad: object) -> None:
    with pytest.raises(InvalidRequestError):
        _qualify(cast(tuple[SyntheticConsumerLoadObservation, ...], bad))


@pytest.mark.parametrize(
    "bad",
    [
        _observation(_START, consumer_id="private"),
        _observation(_START.replace(minute=1)),
        _observation(_START.replace(second=1)),
        _observation(_START.replace(microsecond=1)),
        _observation(_START, available_at=_START - _HOUR),
        _observation(_START, available_at=_FIT.replace(tzinfo=None)),
        _observation(_START, available_at=cast(datetime, "private")),
        SyntheticConsumerLoadObservation(cast(ConsumptionRecord, "private"), _START),
        _observation(_TRUTH + _HOUR, consumer_id="private"),
    ],
)
def test_validation_includes_every_supplied_observation(
    bad: SyntheticConsumerLoadObservation,
) -> None:
    with pytest.raises(InvalidRequestError) as caught:
        _qualify((_observation(_DAY), bad))
    assert "private" not in str(caught.value)
    assert _CONSUMER not in str(caught.value)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("value_mw", -123.456),
        ("value_mw", float("nan")),
        ("value_mw", float("inf")),
        ("value_mw", float("-inf")),
        ("value_mw", True),
        ("value_mw", "private"),
        ("consumer_id", None),
        ("consumer_id", "  "),
        ("timestamp", _DAY.replace(tzinfo=None)),
        ("timestamp", "private"),
    ],
)
def test_invalid_nested_canonical_fields_fail_closed(field: str, value: object) -> None:
    record = _observation(_DAY).record.model_copy(update={field: value})
    with pytest.raises(InvalidRequestError) as caught:
        _qualify((SyntheticConsumerLoadObservation(record, _TRUTH),))
    assert "private" not in str(caught.value)
    assert "123.456" not in str(caught.value)


def test_incomplete_canonical_record_is_invalid() -> None:
    # Exercise the unchecked construction path with a genuinely absent field.
    incomplete: dict[str, Any] = {"consumer_id": _CONSUMER, "timestamp": _START}
    record = ConsumptionRecord.model_construct(**incomplete)
    with pytest.raises(InvalidRequestError):
        _qualify((SyntheticConsumerLoadObservation(record, _START),))


@pytest.mark.parametrize("different_mw", [False, True])
def test_identical_or_conflicting_duplicates_have_no_winner(different_mw: bool) -> None:
    first = _observation(_START)
    second = _observation(_START, mw=8.0) if different_mw else first
    with pytest.raises(InvalidRequestError):
        _qualify((first, _observation(_DAY), second))


def test_normalized_instant_controls_duplicate_detection() -> None:
    first = _observation(_START)
    offset = _START.astimezone(timezone(4 * _HOUR))
    record = first.record.model_copy(update={"timestamp": offset})
    with pytest.raises(InvalidRequestError):
        _qualify((first, SyntheticConsumerLoadObservation(record, offset)))


def test_normalization_precedes_utc_grid_checks_and_issue_calculation() -> None:
    zone = timezone(timedelta(hours=-3, minutes=-30))
    history = (_observation(_START, available_at=_START.astimezone(zone)),)
    rows = _qualify(
        history,
        consumer_id=f" {_CONSUMER} ",
        training_start=_START.astimezone(zone),
        evaluation_start=_DAY.astimezone(zone),
        fit_at=_FIT.astimezone(zone),
        truth_as_of=_TRUTH.astimezone(zone),
    )
    first = rows[168]
    assert first.consumer_id == _CONSUMER
    assert first.target_timestamp == _DAY and first.target_timestamp.tzinfo is UTC
    assert first.issue_at == _ISSUE and first.issue_at.tzinfo is UTC
    assert first.lag_168h is not None
    assert first.lag_168h.available_at == _START
    assert first.lag_168h.available_at.tzinfo is UTC
    assert first.lag_168h.record is history[0].record


@pytest.mark.parametrize(
    "invalid",
    [datetime.min.replace(tzinfo=timezone(_HOUR)), datetime.max.replace(tzinfo=timezone(-_HOUR))],
)
def test_unrepresentable_offset_conversion_is_sanitized(invalid: datetime) -> None:
    with pytest.raises(InvalidRequestError):
        _qualify((), fit_at=invalid)


def test_missing_leading_and_trailing_actuals_stay_on_roster() -> None:
    observations = _history()
    rows = _qualify(observations[:168] + observations[169:-1])
    assert len(rows) == 192
    assert rows[0].target_timestamp == _START
    assert rows[-1].target_timestamp == _TRUTH - _HOUR
    assert rows[0].exclusion_reasons == rows[-1].exclusion_reasons == ("missing_actual",)


def test_issue_failure_precedes_fit_failure_for_each_training_lag() -> None:
    rows = _qualify(
        (
            _observation(_START - 24 * _HOUR, available_at=_TRUTH),
            _observation(_START - 168 * _HOUR, available_at=_TRUTH),
            _observation(_START, available_at=_FIT),
        )
    )
    assert rows[0].exclusion_reasons == (
        "late_24h_lag",
        "late_168h_lag",
        "training_actual_unavailable",
    )


def test_evaluation_input_can_arrive_after_fit_before_issue() -> None:
    daily = _observation(_DAY - _HOUR, available_at=_FIT)
    rows = _qualify((daily,))
    assert rows[167].actual is None
    assert rows[-1].lag_24h is daily


def test_no_timed_evidence_preserves_all_targets_and_all_reasons() -> None:
    late = tuple(replace(o, available_at=_TRUTH + _HOUR) for o in _history())
    rows = _qualify(late)
    assert len(rows) == 192
    for row in rows:
        assert row.lag_24h is row.lag_168h is row.actual is None
        assert row.exclusion_reasons == (
            "late_24h_lag",
            "late_168h_lag",
            f"{row.partition}_actual_unavailable",
        )


@pytest.mark.parametrize("mw", [0.0, 4.0])
def test_flat_history_is_evidence_regardless_of_fit_sufficiency(mw: float) -> None:
    history = tuple(_observation(o.record.timestamp, mw=mw) for o in _history())
    for row in _qualify(history):
        assert row.exclusion_reasons == ()
        for role in (row.lag_24h, row.lag_168h, row.actual):
            assert role is not None and role.record.value_mw == mw


def test_repeatability_immutability_and_input_order_independence() -> None:
    history = _history()
    shuffled = history[::2] + history[1::2]
    rows = _qualify(shuffled)
    assert isinstance(rows, tuple)
    assert rows == _qualify(history) == _qualify(shuffled)
    assert history == _history()
    assert shuffled == history[::2] + history[1::2]
    assert not hasattr(rows[0], "__dict__")
    assert not hasattr(history[0], "__dict__")
    for value, field in ((rows[0], "actual"), (history[0], "available_at")):
        with pytest.raises(FrozenInstanceError):
            setattr(value, field, None)


def test_evaluation_values_never_enter_training_or_evaluation_inputs() -> None:
    history = _history()
    changed = history[:-24] + tuple(
        _observation(o.record.timestamp, mw=90.0) for o in history[-24:]
    )
    prior, current = _qualify(history), _qualify(changed)
    assert prior[:168] == current[:168]
    for old, new in zip(prior[168:], current[168:], strict=True):
        assert old.actual != new.actual
        assert old.lag_24h == new.lag_24h
        assert old.lag_168h == new.lag_168h


def test_late_and_future_values_cannot_change_earlier_features() -> None:
    history = _history()
    first = _observation(_START, available_at=_TRUTH)
    changed = _observation(_START, available_at=_TRUTH, mw=91.0)
    rest = history[:168] + history[169:]
    assert _qualify((*rest, first)) == _qualify((*rest, changed, _observation(_TRUTH, mw=92.0)))


def test_one_hour_training_window_and_latest_permitted_fit() -> None:
    rows = _qualify((), training_start=_DAY - _HOUR, fit_at=_ISSUE - timedelta(microseconds=1))
    assert len(rows) == 25
    assert rows[0].partition == "training"
    assert rows[1].partition == "evaluation"


def test_complete_qualified_cohorts_feed_published_builders_and_splitters() -> None:
    evidence = _qualify(_history())
    daily_rows = []
    weekly_rows = []
    persistence = []
    for row in evidence:
        assert row.lag_24h and row.lag_168h and row.actual
        daily = row.lag_24h.record
        weekly = row.lag_168h.record
        actual = row.actual.record
        pair = (daily, actual)
        (case,) = build_previous_day_persistence_backtest_cases(history=pair)
        (one,) = build_consumer_load_lag_24h_feature_rows(history=pair)
        (two,) = build_consumer_load_lag_24h_168h_feature_rows(history=(weekly, daily, actual))
        assert case.consumer_id == one.consumer_id == two.consumer_id == row.consumer_id
        assert (
            case.target_timestamp
            == one.target_timestamp
            == two.target_timestamp
            == row.target_timestamp
        )
        assert case.actual_value_mw == one.target_value_mw == two.target_value_mw == actual.value_mw
        assert case.predicted_value_mw == one.lag_24h_mw == two.lag_24h_mw == daily.value_mw
        assert two.lag_168h_mw == weekly.value_mw
        daily_rows.append(one)
        weekly_rows.append(two)
        persistence.append(case)

    daily_split = split_consumer_load_feature_rows_chronologically(
        rows=tuple(daily_rows), cutoff=_DAY
    )
    weekly_split = split_consumer_load_lag_24h_168h_feature_rows_chronologically(
        rows=tuple(weekly_rows), cutoff=_DAY
    )
    for daily_part, weekly_part, cases, expected in (
        (daily_split.training_rows, weekly_split.training_rows, persistence[:168], evidence[:168]),
        (
            daily_split.evaluation_rows,
            weekly_split.evaluation_rows,
            persistence[168:],
            evidence[168:],
        ),
    ):
        roster = tuple(e.target_timestamp for e in expected)
        assert tuple(c.target_timestamp for c in cases) == roster
        assert tuple(d.target_timestamp for d in daily_part) == roster
        assert tuple(w.target_timestamp for w in weekly_part) == roster


def test_partial_history_preserves_daily_coverage_without_inventing_a_weekly_case() -> None:
    history = _history()
    # The first training actual also supplies the first evaluation target's weekly lag.
    rows = _qualify(history[:168] + history[169:])
    evaluation = rows[168:]
    assert len(evaluation) == 24
    assert all(r.lag_24h and r.actual for r in evaluation)
    assert sum(r.lag_168h is not None for r in evaluation) == 23
    row = evaluation[0]
    assert row.lag_24h and row.actual and row.lag_168h is None
    assert row.exclusion_reasons == ("missing_168h_lag",)
    pair = (row.lag_24h.record, row.actual.record)
    (case,) = build_previous_day_persistence_backtest_cases(history=pair)
    (one,) = build_consumer_load_lag_24h_feature_rows(history=pair)
    assert case.target_timestamp == one.target_timestamp == _DAY
    assert case.actual_value_mw == one.target_value_mw == row.actual.record.value_mw
    assert build_consumer_load_lag_24h_168h_feature_rows(history=pair) == ()
