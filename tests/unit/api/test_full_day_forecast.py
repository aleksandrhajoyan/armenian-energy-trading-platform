"""Offline acceptance of the synthetic full-day forecasts in ADR-251."""

from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from unittest.mock import AsyncMock, patch

import pytest
from scripts.run_full_day_forecast import (
    build_full_day_forecast_fixture,
    build_reference_day_forecast_fixture,
    run_full_day_forecast,
)

from energy_trading.application.agents.base import AgentName
from energy_trading.application.agents.consumer_load_forecast import ConsumerLoadForecastAgent
from energy_trading.application.agents.dam_price_forecast import DAMPriceForecastAgent
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.orchestration.forecasting_agent_failure import (
    ForecastingAgentFailure,
)
from energy_trading.application.orchestration.forecasting_executor import (
    ParallelForecastingExecutionService,
)
from energy_trading.application.orchestration.forecasting_plan import ForecastingPlan
from energy_trading.application.orchestration.forecasting_success import ForecastingSuccess
from energy_trading.ml.consumer_load.previous_day_persistence import (
    PreviousDayPersistenceConsumerLoadForecastModel,
)
from energy_trading.ml.dam_price.previous_day_persistence import (
    PreviousDayPersistenceDAMPriceForecastModel,
)

_EXPECTED_ROSTER = tuple(datetime(2026, 10, 1, hour, tzinfo=UTC) for hour in range(24))
_ISSUE = datetime(2026, 9, 30, 23, 30, tzinfo=UTC)
_EXPECTED_LAG_COUNTS = Counter(target - timedelta(hours=24) for target in _EXPECTED_ROSTER)


def _assert_complete_histories(plan: ForecastingPlan) -> None:
    assert Counter(record.timestamp for record in plan.consumer_load_request.history) == (
        _EXPECTED_LAG_COUNTS
    )
    assert Counter(record.timestamp for record in plan.dam_price_request.history) == (
        _EXPECTED_LAG_COUNTS
    )


async def test_stock_callable_returns_both_complete_forecasts() -> None:
    result = await run_full_day_forecast()
    load = result.consumer_load_forecast
    price = result.dam_price_forecast

    assert tuple(point.target_timestamp for point in load) == _EXPECTED_ROSTER
    assert tuple(point.target_timestamp for point in price) == _EXPECTED_ROSTER
    assert all(point.generated_at == _ISSUE for point in load)
    assert all(point.generated_at == _ISSUE for point in price)
    assert _ISSUE < _EXPECTED_ROSTER[0]

    fixture = build_full_day_forecast_fixture()
    assert fixture.load_snapshot_available_at == datetime(2026, 9, 30, 23, 10, tzinfo=UTC)
    assert fixture.dam_price_snapshot_available_at == datetime(2026, 9, 30, 23, 20, tzinfo=UTC)
    _assert_complete_histories(fixture.plan)
    load_history = {
        record.timestamp: record for record in fixture.plan.consumer_load_request.history
    }
    price_history = {record.timestamp: record for record in fixture.plan.dam_price_request.history}
    for load_point, price_point in zip(load, price, strict=True):
        assert (
            load_point.value_mw
            == load_history[load_point.target_timestamp - timedelta(hours=24)].value_mw
        )
        assert (
            price_point.price
            == price_history[price_point.target_timestamp - timedelta(hours=24)].price
        )

    assert load[16].value_mw == 3.0
    assert price[16].price.currency == "AMD"
    assert price[16].price.amount_per_mwh == Decimal("42.00")
    assert load[-1].value_mw == 3.875
    assert price[-1].price.currency == "AMD"
    assert price[-1].price.amount_per_mwh == Decimal("56.00")


@pytest.mark.parametrize("series", ["load", "price"])
async def test_a_repeated_target_keeps_count_but_breaks_roster_equality(
    series: Literal["load", "price"],
) -> None:
    fixture = build_full_day_forecast_fixture()
    plan = fixture.plan
    if series == "load":
        load_request = plan.consumer_load_request
        targets = load_request.target_timestamps
        plan = replace(
            plan,
            consumer_load_request=replace(
                load_request, target_timestamps=targets[:-1] + targets[-2:-1]
            ),
        )
    else:
        price_request = plan.dam_price_request
        targets = price_request.target_timestamps
        plan = replace(
            plan,
            dam_price_request=replace(
                price_request, target_timestamps=targets[:-1] + targets[-2:-1]
            ),
        )

    result = await run_full_day_forecast(fixture=replace(fixture, plan=plan))
    load_targets = tuple(point.target_timestamp for point in result.consumer_load_forecast)
    price_targets = tuple(point.target_timestamp for point in result.dam_price_forecast)
    affected, other = (
        (load_targets, price_targets) if series == "load" else (price_targets, load_targets)
    )

    assert len(affected) == 24
    assert affected[-2:] == (datetime(2026, 10, 1, 22, tzinfo=UTC),) * 2
    assert affected != _EXPECTED_ROSTER
    assert other == _EXPECTED_ROSTER


@pytest.mark.parametrize("agent", [AgentName.CONSUMER_LOAD_FORECAST, AgentName.DAM_PRICE_FORECAST])
@pytest.mark.parametrize("ambiguous", [False, True], ids=["missing", "ambiguous"])
@pytest.mark.parametrize("reference", [False, True])
async def test_invalid_final_lag_fails_with_the_affected_agent(
    reference: bool, agent: AgentName, ambiguous: bool
) -> None:
    fixture = (
        build_reference_day_forecast_fixture() if reference else build_full_day_forecast_fixture()
    )
    plan = fixture.plan
    final_lag = datetime(2026, 9, 30, 23, tzinfo=UTC)
    if agent is AgentName.CONSUMER_LOAD_FORECAST:
        load = plan.consumer_load_request
        if ambiguous:
            load_record = next(record for record in load.history if record.timestamp == final_lag)
            duplicate_load = load_record.model_copy(update={"value_mw": load_record.value_mw + 1})
            new_load_history = (*load.history, duplicate_load)
        else:
            new_load_history = tuple(
                record for record in load.history if record.timestamp != final_lag
            )
        plan = replace(plan, consumer_load_request=replace(load, history=new_load_history))
    else:
        price = plan.dam_price_request
        if ambiguous:
            price_record = next(record for record in price.history if record.timestamp == final_lag)
            duplicate_price = price_record.price.model_copy(
                update={"amount_per_mwh": price_record.price.amount_per_mwh + Decimal("1.00")}
            )
            new_price_history = (
                *price.history,
                price_record.model_copy(update={"price": duplicate_price}),
            )
        else:
            new_price_history = tuple(
                record for record in price.history if record.timestamp != final_lag
            )
        plan = replace(plan, dam_price_request=replace(price, history=new_price_history))

    with pytest.raises(ExceptionGroup) as caught:
        await run_full_day_forecast(fixture=replace(fixture, plan=plan))

    (failure,) = caught.value.exceptions
    assert isinstance(failure, ForecastingAgentFailure)
    assert failure.agent_name is agent
    assert isinstance(failure.__cause__, InvalidRequestError)


@pytest.mark.parametrize("series", ["load", "DAM price"])
@pytest.mark.parametrize("minute", [30, 31], ids=["at-issue", "after-issue"])
@pytest.mark.parametrize("reference", [False, True])
async def test_snapshot_unavailable_at_issue_skips_executor_with_valid_lags(
    reference: bool,
    series: Literal["load", "DAM price"],
    minute: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = (
        build_reference_day_forecast_fixture() if reference else build_full_day_forecast_fixture()
    )
    available_at = datetime(2026, 9, 30, 23, minute, tzinfo=UTC)
    if series == "load":
        fixture = replace(fixture, load_snapshot_available_at=available_at)
    else:
        fixture = replace(fixture, dam_price_snapshot_available_at=available_at)
    _assert_complete_histories(fixture.plan)
    execute = AsyncMock()
    monkeypatch.setattr(ParallelForecastingExecutionService, "execute", execute)

    with pytest.raises(InvalidRequestError, match=f"complete {series} snapshot"):
        await run_full_day_forecast(fixture=fixture)

    execute.assert_not_called()


def test_reference_histories_and_stock_compatibility() -> None:
    stock = build_full_day_forecast_fixture()
    reference = build_reference_day_forecast_fixture()
    assert reference == build_reference_day_forecast_fixture()
    assert reference.load_snapshot_available_at == stock.load_snapshot_available_at
    assert reference.dam_price_snapshot_available_at == stock.dam_price_snapshot_available_at
    _assert_complete_histories(reference.plan)
    load, price = reference.plan.consumer_load_request, reference.plan.dam_price_request
    for request in (load, price):
        assert request.generated_at == _ISSUE
        assert request.target_timestamps == _EXPECTED_ROSTER
        assert tuple(item.timestamp for item in request.history) == tuple(_EXPECTED_LAG_COUNTS)
        assert all(item.timestamp.tzinfo is UTC for item in request.history)
    assert load.consumer_id == "fixture-consumer"
    assert price.market_id == "fixture-market"
    assert price.currency == "AMD"
    assert all(item.consumer_id == load.consumer_id for item in load.history)
    assert all(p.market_id == price.market_id and p.price.currency == "AMD" for p in price.history)
    assert load.forecast_run_id == "fixture-reference-day-load-forecast"
    assert price.forecast_run_id == "fixture-reference-day-price-forecast"
    assert tuple(item.value_mw for item in load.history) == (
        1.875,
        1.625,
        1.500,
        1.375,
        1.375,
        1.625,
        2.125,
        2.875,
        3.500,
        3.750,
        3.500,
        3.250,
        3.375,
        3.125,
        3.000,
        3.250,
        3.625,
        4.125,
        4.750,
        5.125,
        4.875,
        4.125,
        3.250,
        2.500,
    )
    assert [str(item.price.amount_per_mwh) for item in price.history] == (
        "31.00 29.00 27.50 26.00 25.00 28.00 35.00 44.00 51.00 47.00 41.00 37.00 "
        "33.00 30.00 34.00 39.00 48.00 63.00 58.00 54.00 56.00 49.00 40.00 34.00"
    ).split()
    assert stock.plan.consumer_load_request.forecast_run_id == "fixture-full-day-load-forecast"
    assert stock.plan.dam_price_request.forecast_run_id == "fixture-full-day-price-forecast"
    for hour, (power, dam) in enumerate(
        zip(
            stock.plan.consumer_load_request.history,
            stock.plan.dam_price_request.history,
            strict=True,
        )
    ):
        assert power.value_mw == 1 + hour / 8
        assert dam.price.amount_per_mwh == Decimal(10 + 2 * hour)


async def test_reference_execution_preserves_real_model_results() -> None:
    fixture = build_reference_day_forecast_fixture()
    plan = fixture.plan
    load_model = PreviousDayPersistenceConsumerLoadForecastModel
    price_model = PreviousDayPersistenceDAMPriceForecastModel
    executor = ParallelForecastingExecutionService
    returned: list[ForecastingSuccess] = []

    async def execute_once(
        self: ParallelForecastingExecutionService, *, plan: ForecastingPlan
    ) -> ForecastingSuccess:
        success = await execute(self, plan=plan)
        returned.append(success)
        return success

    execute = executor.execute
    with (
        patch.object(executor, "execute", autospec=True, side_effect=execute_once) as run,
        patch.object(
            ConsumerLoadForecastAgent,
            "run",
            autospec=True,
            side_effect=ConsumerLoadForecastAgent.run,
        ) as load_agent,
        patch.object(
            DAMPriceForecastAgent, "run", autospec=True, side_effect=DAMPriceForecastAgent.run
        ) as price_agent,
        patch.object(
            load_model, "forecast", autospec=True, side_effect=load_model.forecast
        ) as load,
        patch.object(
            price_model, "forecast", autospec=True, side_effect=price_model.forecast
        ) as dam,
    ):
        result = await run_full_day_forecast(fixture=fixture)
    run.assert_awaited_once()
    assert run.await_args is not None
    assert run.await_args.kwargs["plan"] is plan
    assert result is returned[0]
    load_agent.assert_awaited_once()
    price_agent.assert_awaited_once()
    for call, request in ((load, plan.consumer_load_request), (dam, plan.dam_price_request)):
        call.assert_awaited_once()
        assert call.await_args is not None
        assert call.await_args.kwargs["request"] is request
    for hour, (power, price, target) in enumerate(
        zip(result.consumer_load_forecast, result.dam_price_forecast, _EXPECTED_ROSTER, strict=True)
    ):
        assert power.generated_at == price.generated_at == _ISSUE
        assert power.target_timestamp == price.target_timestamp == target
        assert power.forecast_run_id == plan.consumer_load_request.forecast_run_id
        assert price.forecast_run_id == plan.dam_price_request.forecast_run_id
        assert power.value_mw == plan.consumer_load_request.history[hour].value_mw
        assert price.price == plan.dam_price_request.history[hour].price
