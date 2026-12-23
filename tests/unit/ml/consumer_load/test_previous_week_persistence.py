"""Independent exact weekly copying and MW arithmetic."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone
from typing import cast

import pytest

from energy_trading.application.errors import InvalidRequestError
from energy_trading.domain.models.observations import ConsumptionRecord
from energy_trading.ml.consumer_load.previous_week_persistence_backtest import (
    PreviousWeekPersistenceBacktestCase,
    build_previous_week_persistence_case,
)
from energy_trading.ml.consumer_load.previous_week_persistence_evaluation import (
    PreviousWeekPersistenceMAEResult,
    evaluate_previous_week_persistence_mae,
)

START = datetime.min.replace(tzinfo=UTC)
WEEK = timedelta(hours=168)
HOUR = timedelta(hours=1)


def _record(at: datetime, mw: float) -> ConsumptionRecord:
    return ConsumptionRecord(consumer_id="private", timestamp=at, value_mw=mw)


def _case(
    index: int = 0, lag: float = 0.0, actual: float = 4.5
) -> PreviousWeekPersistenceBacktestCase:
    at = START + index * HOUR
    return build_previous_week_persistence_case(
        lag_168h=_record(at, lag), actual=_record(at + WEEK, actual)
    )


def test_exact_week_with_earliest_source_and_no_daily_observation() -> None:
    result = _case()
    assert result == PreviousWeekPersistenceBacktestCase("private", START + WEEK, 0.0, 4.5)
    assert _case(lag=3.125, actual=0.0).predicted_value_mw == 3.125
    for field in ("predicted_value_mw", "actual_value_mw"):
        with pytest.raises(FrozenInstanceError):
            setattr(result, field, 5.0)


@pytest.mark.parametrize("delta", [-168, 0, 24, 167, 169])
def test_wrong_elapsed_time(delta: int) -> None:
    source = START + WEEK
    with pytest.raises(InvalidRequestError):
        build_previous_week_persistence_case(
            lag_168h=_record(source, 3.0), actual=_record(source + delta * HOUR, 3.0)
        )


def test_normalize_offsets_before_comparing_elapsed_time() -> None:
    local = (START + WEEK).astimezone(timezone(4 * HOUR))
    target = _record(START + WEEK, 4.5).model_copy(update={"timestamp": local})
    result = build_previous_week_persistence_case(lag_168h=_record(START, 0.0), actual=target)
    assert result == _case()
    assert result.target_timestamp.tzinfo is UTC


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("consumer_id", "other"),
        ("consumer_id", " "),
        ("consumer_id", None),
        ("value_mw", float("nan")),
        ("value_mw", float("inf")),
        ("value_mw", -1.0),
        ("value_mw", True),
        ("timestamp", "invalid"),
        ("timestamp", datetime.min),
        ("timestamp", datetime.min.replace(tzinfo=timezone(HOUR))),
        ("timestamp", START + timedelta(microseconds=1)),
    ],
)
@pytest.mark.parametrize("source", [True, False])
def test_invalid_pair_is_sanitized(field: str, value: object, source: bool) -> None:
    lag, target = _record(START, 0.0), _record(START + WEEK, 4.5)
    bad = (lag if source else target).model_copy(update={field: value})
    with pytest.raises(InvalidRequestError) as caught:
        build_previous_week_persistence_case(
            lag_168h=bad if source else lag, actual=target if source else bad
        )
    assert "private" not in str(caught.value)


def test_reject_wrong_or_incomplete_record() -> None:
    incomplete = _record(START, 1.0)
    incomplete.__dict__.pop("value_mw")
    for bad in (cast(ConsumptionRecord, object()), incomplete):
        with pytest.raises(InvalidRequestError):
            build_previous_week_persistence_case(lag_168h=bad, actual=_record(START + WEEK, 1.0))


def test_weekly_mean_includes_zeros_and_opposite_residuals() -> None:
    cases = (_case(0, 2.0, 2.0), _case(1, 1.0, 3.0), _case(2, 8.0, 4.0))
    assert evaluate_previous_week_persistence_mae(cases=cases) == PreviousWeekPersistenceMAEResult(
        3, 2.0
    )
    assert evaluate_previous_week_persistence_mae(cases=cases[:1]).mae_mw == 0.0


def test_extreme_finite_weekly_accumulation() -> None:
    huge = 2.0**1023
    first = _case(0, huge, 0.0)
    with pytest.raises(InvalidRequestError):
        evaluate_previous_week_persistence_mae(cases=(first, _case(1, 0.0, huge)))
    result = evaluate_previous_week_persistence_mae(cases=(first, _case(1, 0.0, 0.0)))
    assert result == PreviousWeekPersistenceMAEResult(2, huge / 2)


@pytest.mark.parametrize(
    "invalid",
    [
        (),
        [_case()],
        (object(),),
        (_case(), _case()),
        (_case(1), _case()),
        (replace(_case(), consumer_id=" "),),
        (_case(), replace(_case(1), consumer_id="other")),
        (replace(_case(), target_timestamp=datetime.min),),
        (replace(_case(), target_timestamp=datetime.min.replace(tzinfo=timezone(HOUR))),),
        (replace(_case(), predicted_value_mw=-1.0),),
        (replace(_case(), actual_value_mw=float("inf")),),
        (replace(_case(), predicted_value_mw=float("nan")),),
        (replace(_case(), actual_value_mw=cast(float, object())),),
    ],
)
def test_bad_cases_fail_closed(invalid: object) -> None:
    with pytest.raises(InvalidRequestError) as caught:
        evaluate_previous_week_persistence_mae(
            cases=cast(tuple[PreviousWeekPersistenceBacktestCase, ...], invalid)
        )
    assert "private" not in str(caught.value)
