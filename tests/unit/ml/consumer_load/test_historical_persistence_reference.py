"""Independent rational references by source position through the real inference stack."""

from datetime import UTC, date, datetime, timedelta, timezone
from fractions import Fraction

import pytest

from energy_trading.application.agents.consumer_load_forecast import ConsumerLoadForecastAgent
from energy_trading.application.orchestration.consumer_load_history import (
    forecast_consumer_load_history_day,
)
from energy_trading.application.ports.consumer_load_forecast_model import (
    ConsumerLoadForecastModelRequest,
)
from energy_trading.domain.models import ConsumptionRecord, LoadForecastPoint
from energy_trading.ml.consumer_load.historical_persistence import (
    HistoricalPersistenceResult,
    HistoricalSummary,
    evaluate_historical_persistence,
    qualify_historical_persistence,
)
from energy_trading.ml.consumer_load.previous_day_persistence import (
    PreviousDayPersistenceConsumerLoadForecastModel,
)

HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


class Trace:
    def __init__(self) -> None:
        self.requests: list[ConsumerLoadForecastModelRequest] = []
        self.returned: list[tuple[LoadForecastPoint, ...]] = []
        self.model = PreviousDayPersistenceConsumerLoadForecastModel()

    async def forecast(
        self, *, request: ConsumerLoadForecastModelRequest
    ) -> tuple[LoadForecastPoint, ...]:
        self.requests.append(request)
        result = await self.model.forecast(request=request)
        self.returned.append(result)
        return result


def check(summary: HistoricalSummary, errors: list[Fraction]) -> None:
    n = len(errors)
    assert summary.scoreable == n
    assert summary.mae is not None and summary.mae.case_count == n
    assert summary.mae.mae_mw == float(sum(map(abs, errors), Fraction()) / n)
    assert summary.mean_signed_error_mw == float(sum(errors, Fraction()) / n)
    assert summary.max_absolute_error_mw == float(max(map(abs, errors)))


async def verify(start: datetime, values: list[int], n: int) -> HistoricalPersistenceResult:
    trace = Trace()
    agent = ConsumerLoadForecastAgent(trace)
    rows = tuple(
        ConsumptionRecord(consumer_id="C", timestamp=start + h * HOUR, value_mw=m)
        for h, m in enumerate(values)
    )
    ids = tuple(f"r-{i}" for i in range(n))
    issue = start + timedelta(hours=23, minutes=30)
    days = qualify_historical_persistence(
        records=rows[::-1],
        consumer_id="C",
        from_day=(start + DAY).date(),
        through_day=(start + n * DAY).date(),
        first_issue_at=issue.astimezone(timezone(4 * HOUR)),
        delay_minutes=10,
        run_ids=ids,
    )
    assert len(days) == n
    returned = []
    for i, day in enumerate(days):
        points = await forecast_consumer_load_history_day(
            agent=agent,
            day=day.day,
            consumer_id=day.consumer_id,
            forecast_run_id=day.run_id,
            issue_at=day.issue_at,
            delay_minutes=day.delay_minutes,
            targets=day.eligible_targets,
            history=day.history,
        )
        assert points is trace.returned[i]
        req = trace.requests[i]
        assert req.forecast_run_id == ids[i] and req.generated_at == issue + i * DAY
        assert req.target_timestamps == tuple(
            start + h * HOUR for h in range((i + 1) * 24, (i + 2) * 24)
        )
        assert len(req.history) == 24 and all(
            r is rows[24 * i + h] for h, r in enumerate(req.history)
        )
        assert all(r.timestamp < req.generated_at for r in req.history)
        returned.append(points)
    assert len(trace.requests) == n
    result = evaluate_historical_persistence(days=days, forecasts=tuple(returned))
    assert result.pooled.intended == result.pooled.produced == 24 * n
    assert result.pooled.eligible_truth == len(values) - 24
    all_errors = []
    for i, fold in enumerate(result.days):
        errors = []
        assert len(fold.hours) == 24
        for h, row in enumerate(fold.hours):
            k = 24 * i + h
            assert row.target.timestamp == start + (k + 24) * HOUR and row.target.lag is rows[k]
            assert row.forecast is trace.returned[i][h] and row.forecast.value_mw == values[k]
            if k + 24 >= len(values):
                assert row.case is None and row.target.actual is None
                assert row.signed_error_mw is None and row.absolute_error_mw is None
                assert row.target.reasons == ("missing_actual",)
                continue
            assert row.target.actual is rows[k + 24] and row.target.reasons == ()
            assert row.case is not None and row.case.actual_value_mw == values[k + 24]
            assert row.case.predicted_value_mw == values[k]
            error = Fraction(values[k]) - Fraction(values[k + 24])
            assert row.signed_error_mw == error and row.absolute_error_mw == abs(error)
            errors.append(error)
        check(fold.summary, errors)
        all_errors.extend(errors)
    check(result.pooled, all_errors)
    return result


@pytest.mark.parametrize(
    "n,start",
    [
        (1, date.min),
        (2, date(2026, 12, 30)),
        (7, date(2024, 2, 26)),
        (31, date(2026, 1, 31)),
        (1, date.max - 2 * DAY),
    ],
)
async def test_all_hours(n: int, start: date) -> None:
    values = [(h * 71) % 41 for h in range((n + 1) * 24)]
    await verify(datetime.combine(start, datetime.min.time(), UTC), values, n)


@pytest.mark.parametrize("partial", [False, True])
async def test_constant_days(partial: bool) -> None:
    result = await verify(
        datetime(2026, 9, 30, tzinfo=UTC), [10] * 24 + [12] * 24 + [11] * (24 - int(partial)), 2
    )
    s = result.pooled
    assert s.scoreable == 48 - int(partial) and s.excluded == int(partial)
    assert s.mae is not None and s.mae.mae_mw == (71 / 47 if partial else 1.5)
    assert s.mean_signed_error_mw == (-25 / 47 if partial else -0.5)
    assert s.max_absolute_error_mw == 2.0


@pytest.mark.parametrize("h", [0, 16, 23])
async def test_one_change_moves_only_its_label_and_the_next_lag(h: int) -> None:
    start = datetime(2026, 9, 30, tzinfo=UTC)
    values = [10] * 24 + [12] * 24 + [11] * 24 + [15] * 24 + [10] * 24
    original = await verify(start, values, 4)
    values[48 + h] += 4
    changed = await verify(start, values, 4)
    assert original.days[0] == changed.days[0]
    for i, (before, after) in enumerate(zip(original.days, changed.days, strict=True)):
        for j, (a, b) in enumerate(zip(before.hours, after.hours, strict=True)):
            if j != h or i not in (1, 2):
                assert a == b
                continue
            assert a.forecast and b.forecast and a.target.actual and b.target.actual
            assert a.signed_error_mw is not None
            if i == 1:
                assert a.forecast == b.forecast
                assert b.target.actual.value_mw == a.target.actual.value_mw + 4
                assert b.signed_error_mw == a.signed_error_mw - 4
            else:
                assert b.forecast.value_mw == a.forecast.value_mw + 4
                assert b.target.actual == a.target.actual
                assert b.signed_error_mw == a.signed_error_mw + 4
