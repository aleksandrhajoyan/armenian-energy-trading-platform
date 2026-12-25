"""Historical population, delegated scores and numerical failure behavior."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from energy_trading.application.errors import InvalidRequestError
from energy_trading.domain.models import ConsumptionRecord, LoadForecastPoint
from energy_trading.ml.consumer_load import historical_persistence as subject
from energy_trading.ml.consumer_load.historical_persistence import (
    HistoricalDay,
    evaluate_historical_persistence,
    qualify_historical_persistence,
)
from energy_trading.ml.consumer_load.previous_day_persistence_evaluation import (
    PreviousDayPersistenceMAEResult,
    evaluate_previous_day_persistence_mae,
)

START = datetime(2026, 9, 30, tzinfo=UTC)
ISSUE = START + timedelta(hours=23, minutes=30)
HOUR = timedelta(hours=1)


def observation(h: int, mw: float = 2.0) -> ConsumptionRecord:
    return ConsumptionRecord(consumer_id="C001", timestamp=START + h * HOUR, value_mw=mw)


def test_missing_truth_retains_forecast_and_distinct_returned_value_is_scored() -> None:
    rows = (observation(0), observation(1), observation(24, 5.0))
    days = qualify_historical_persistence(
        records=rows,
        consumer_id="C001",
        from_day=date(2026, 10, 1),
        through_day=date(2026, 10, 1),
        first_issue_at=ISSUE,
        delay_minutes=10,
        run_ids=("bench-01",),
    )
    points = tuple(
        LoadForecastPoint(
            forecast_run_id="bench-01",
            consumer_id="C001",
            generated_at=ISSUE,
            target_timestamp=START + h * HOUR,
            value_mw=8.0,
        )
        for h in (24, 25)
    )
    result = evaluate_historical_persistence(days=days, forecasts=(points,))
    first, second, *rest = result.days[0].hours
    assert first.forecast is points[0] and first.target.actual is rows[-1]
    assert first.signed_error_mw == 3 and first.target.lag is rows[0]
    assert second.forecast is points[1] and second.target.reasons == ("missing_actual",)
    assert len(rest) == 22 and rest[0].target.reasons == ("missing_24h_lag", "missing_actual")
    assert result.pooled.produced == 2 and result.pooled.scoreable == 1
    assert result.pooled.mae is not None and result.pooled.mae.mae_mw == 3.0


def plan(
    delay: int = 10, at: datetime = ISSUE, skip: tuple[int, ...] = (), count: int = 2
) -> tuple[HistoricalDay, ...]:
    return qualify_historical_persistence(
        records=tuple(observation(h) for h in range(24 * (count + 1)) if h not in skip),
        consumer_id="C001",
        from_day=date(2026, 10, 1),
        through_day=date(2026, 10, count),
        first_issue_at=at,
        delay_minutes=delay,
        run_ids=tuple(f"r{i}" for i in range(count)),
    )


def predictions(day: HistoricalDay, v: float = 2.0) -> tuple[LoadForecastPoint, ...]:
    return tuple(
        LoadForecastPoint(
            consumer_id="C001",
            forecast_run_id=day.run_id,
            generated_at=day.issue_at,
            target_timestamp=t,
            value_mw=v,
        )
        for t in day.eligible_targets
    )


@pytest.mark.parametrize(
    "at,delay,n,truth",
    [
        (ISSUE, 10, 24, 24),
        (ISSUE, 30, 23, 24),
        (ISSUE, 60, 23, 24),
        (START + 12 * HOUR, 10, 12, 24),
        (ISSUE, 1440, 0, 1),
        (ISSUE, 61, 23, 23),
        (START, 0, 0, 24),
        (ISSUE + timedelta(microseconds=1), 30, 24, 24),
        (ISSUE - timedelta(microseconds=1), 30, 23, 24),
    ],
)
def test_input_and_truth_edges(at: datetime, delay: int, n: int, truth: int) -> None:
    days = plan(delay, at)
    for i, day in enumerate(days):
        assert len(day.targets) == 24 and day.issue_at == at + 24 * i * HOUR
        assert len(day.history) == len(day.eligible_targets) == n
        assert sum(t.actual is not None for t in day.targets) == truth
        assert all(t.lag is None or t.actual is not None for t in day.targets)
        if delay == 60:
            assert day.targets[-1].actual_available_at == day.truth_cutoff
            assert day.targets[-1].reasons == ("late_24h_lag",)
        if delay == 61:
            assert day.targets[-1].reasons == ("late_24h_lag", "actual_unavailable_at_cutoff")
    if not n:
        with pytest.raises(InvalidRequestError, match="No scoreable"):
            evaluate_historical_persistence(days=days, forecasts=((), ()))


@pytest.mark.parametrize(
    "issue",
    [
        START - HOUR,
        START + 24 * HOUR,
        ISSUE.replace(tzinfo=None),
        datetime.min.replace(tzinfo=timezone(HOUR)),
    ],
)
def test_invalid_issue(issue: datetime) -> None:
    with pytest.raises(InvalidRequestError):
        plan(at=issue)


@pytest.mark.parametrize("delay", [-1, 1441, True])
def test_delay(delay: int) -> None:
    with pytest.raises(InvalidRequestError):
        plan(delay)


@pytest.mark.parametrize("skip", [(0,), (24,), (71,), (0, 24), (23, 24, 25, 45, 46, 47, 70, 71)])
def test_omissions_preserve_exact_denominators(skip: tuple[int, ...]) -> None:
    days = plan(skip=skip)
    result = evaluate_historical_persistence(
        days=days, forecasts=tuple(predictions(d) for d in days)
    )
    summary = result.pooled
    holes = {t for t in range(24, 72) if t - 24 in skip or t in skip}
    assert summary.intended == 48
    assert summary.excluded == len(holes) and summary.scoreable == 48 - len(holes)
    assert summary.produced == summary.eligible_inputs == 48 - sum(h < 48 for h in skip)
    assert summary.eligible_truth == 48 - sum(h >= 24 for h in skip)
    assert summary.coverage == (
        summary.eligible_inputs / 48,
        summary.produced / 48,
        summary.eligible_truth / 48,
        summary.scoreable / 48,
    )
    if skip == (0, 24):
        assert summary.exclusions == (("missing_24h_lag", 2), ("missing_actual", 1))
        assert summary.excluded == 2


def test_empty_day_kept_and_original_cases_pooled() -> None:
    days = plan(skip=tuple(range(24)))
    with patch.object(
        subject,
        "evaluate_previous_day_persistence_mae",
        wraps=evaluate_previous_day_persistence_mae,
    ) as spy:
        result = evaluate_historical_persistence(days=days, forecasts=((), predictions(days[1])))
    empty, full = result.days
    assert len(empty.hours) == 24 and empty.summary.scoreable == 0 and empty.summary.mae is None
    assert empty.summary.mean_signed_error_mw is empty.summary.max_absolute_error_mw is None
    assert spy.call_count == 2
    for call in spy.call_args_list:
        assert all(
            case is hour.case for case, hour in zip(call.kwargs["cases"], full.hours, strict=True)
        )


def test_true_cancellation_and_identical_pooled_case_objects() -> None:
    days = plan(skip=(71,))
    forecasts = (predictions(days[0], 3.0), predictions(days[1], 1.0))
    with patch.object(
        subject,
        "evaluate_previous_day_persistence_mae",
        wraps=evaluate_previous_day_persistence_mae,
    ) as spy:
        result = evaluate_historical_persistence(days=days, forecasts=forecasts)
    a, b, pooled = [c.kwargs["cases"] for c in spy.call_args_list]
    assert len(a) == 24 and len(b) == 23 and all(x is y for x, y in zip(a + b, pooled, strict=True))
    assert result.pooled.mean_signed_error_mw == 1 / 47
    full = plan()
    assert (
        evaluate_historical_persistence(days=full, forecasts=forecasts).pooled.mean_signed_error_mw
        == 0
    )


@pytest.mark.parametrize(
    "bad",
    [
        None,
        PreviousDayPersistenceMAEResult(23, 1.0),
        PreviousDayPersistenceMAEResult(True, 1.0),
        PreviousDayPersistenceMAEResult(24, -1.0),
        PreviousDayPersistenceMAEResult(24, float("nan")),
        PreviousDayPersistenceMAEResult(24, float("inf")),
        PreviousDayPersistenceMAEResult(24, 0.0),
        PreviousDayPersistenceMAEResult(24, False),
    ],
)
def test_invalid_mae_rejected(bad: object) -> None:
    days = plan(count=1)
    with (
        patch.object(subject, "evaluate_previous_day_persistence_mae", return_value=bad),
        pytest.raises(InvalidRequestError),
    ):
        evaluate_historical_persistence(days=days, forecasts=(predictions(days[0], 3.0),))


@pytest.mark.parametrize("pooled_only", [True, False])
def test_unsafe_finite_sum(pooled_only: bool) -> None:
    days = plan()
    forecasts = []
    for day in days:
        points = predictions(day)
        n = 1 if pooled_only else 2
        forecasts.append(predictions(day, 2.0**1023)[:n] + points[n:])
    with pytest.raises(InvalidRequestError):
        evaluate_historical_persistence(days=days, forecasts=tuple(forecasts))


@pytest.mark.parametrize("signed_only", [True, False])
def test_nonzero_mean_underflow_is_not_reported_as_zero(signed_only: bool) -> None:
    rows = tuple(observation(h, 1.0 if signed_only and h == 25 else 0.0) for h in range(48))
    days = qualify_historical_persistence(
        records=rows,
        consumer_id="C001",
        from_day=date(2026, 10, 1),
        through_day=date(2026, 10, 1),
        first_issue_at=ISSUE,
        delay_minutes=10,
        run_ids=("r",),
    )
    points = list(predictions(days[0], 0.0))
    points[0] = points[0].model_copy(update={"value_mw": 5e-324})
    if signed_only:
        points[2] = points[2].model_copy(update={"value_mw": 1.0})
    with pytest.raises(InvalidRequestError):
        evaluate_historical_persistence(days=days, forecasts=(tuple(points),))


def test_misalignment_rejected_before_scoring() -> None:
    days = plan()
    a, b = (predictions(day) for day in days)
    for first in (
        a[1:],
        a[::-1],
        a[:1] * 24,
        b,
        (a[0].model_copy(update={"forecast_run_id": "bad"}), *a[1:]),
    ):
        with pytest.raises(InvalidRequestError):
            evaluate_historical_persistence(days=days, forecasts=(first, b))
    with pytest.raises(InvalidRequestError):
        evaluate_historical_persistence(
            days=(replace(days[0], targets=days[0].targets[::-1]), days[1]), forecasts=(a, b)
        )


@pytest.mark.parametrize("field", ["lag", "lag_available_at", "actual_available_at", "reasons"])
def test_contradictory_evidence_rejected(field: str) -> None:
    day = plan(count=1)[0]
    first = day.targets[0]
    bad = {
        "lag": replace(first, lag=observation(0).model_copy(update={"value_mw": float("inf")})),
        "lag_available_at": replace(first, lag_available_at=day.issue_at),
        "actual_available_at": replace(first, actual_available_at=day.truth_cutoff),
        "reasons": replace(first, reasons=("missing_actual",), actual=None),
    }[field]
    wrong = replace(day, targets=(bad, *day.targets[1:]))
    with pytest.raises(InvalidRequestError):
        evaluate_historical_persistence(days=(wrong,), forecasts=(predictions(day),))
