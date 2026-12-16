"""Run the ADR-251 synthetic full-day forecasts offline."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from energy_trading.api.composition.forecasting_execution import (
    build_parallel_forecasting_execution_service,
)
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.orchestration.forecasting_plan import ForecastingPlan
from energy_trading.application.orchestration.forecasting_success import ForecastingSuccess
from energy_trading.application.ports.consumer_load_forecast_model import (
    ConsumerLoadForecastModelRequest,
)
from energy_trading.application.ports.dam_price_forecast_model import DAMPriceForecastModelRequest
from energy_trading.domain.models import ConsumptionRecord, MarketPriceRecord
from energy_trading.domain.value_objects import EnergyPrice
from energy_trading.ml.consumer_load.previous_day_persistence import (
    PreviousDayPersistenceConsumerLoadForecastModel,
)
from energy_trading.ml.dam_price.previous_day_persistence import (
    PreviousDayPersistenceDAMPriceForecastModel,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class FullDayForecastFixture:
    """Forecast inputs with separate availability times for the complete snapshots."""

    plan: ForecastingPlan
    load_snapshot_available_at: datetime
    dam_price_snapshot_available_at: datetime


def build_full_day_forecast_fixture() -> FullDayForecastFixture:
    """Build both synthetic histories and the common hourly delivery roster."""
    delivery_start = datetime(2026, 10, 1, tzinfo=UTC)
    history_start = datetime(2026, 9, 30, tzinfo=UTC)
    generated_at = datetime(2026, 9, 30, 23, 30, tzinfo=UTC)
    targets = tuple(delivery_start + timedelta(hours=hour) for hour in range(24))
    consumer_id = "fixture-consumer"
    market_id = "fixture-market"
    load = ConsumerLoadForecastModelRequest(
        forecast_run_id="fixture-full-day-load-forecast",
        generated_at=generated_at,
        consumer_id=consumer_id,
        target_timestamps=targets,
        history=tuple(
            ConsumptionRecord(
                consumer_id=consumer_id,
                timestamp=history_start + timedelta(hours=hour),
                value_mw=3.0 + (hour - 16) / 8,
            )
            for hour in range(24)
        ),
    )
    price = DAMPriceForecastModelRequest(
        forecast_run_id="fixture-full-day-price-forecast",
        generated_at=generated_at,
        market_id=market_id,
        currency="AMD",
        target_timestamps=targets,
        history=tuple(
            MarketPriceRecord(
                market_id=market_id,
                timestamp=history_start + timedelta(hours=hour),
                price=EnergyPrice(
                    amount_per_mwh=Decimal("42.00") + Decimal("2.00") * (hour - 16),
                    currency="AMD",
                ),
            )
            for hour in range(24)
        ),
    )
    return FullDayForecastFixture(
        plan=ForecastingPlan(consumer_load_request=load, dam_price_request=price),
        load_snapshot_available_at=datetime(2026, 9, 30, 23, 10, tzinfo=UTC),
        dam_price_snapshot_available_at=datetime(2026, 9, 30, 23, 20, tzinfo=UTC),
    )


async def run_full_day_forecast(
    *, fixture: FullDayForecastFixture | None = None
) -> ForecastingSuccess:
    """Check snapshot availability, then return both persistence forecasts."""
    if fixture is None:
        fixture = build_full_day_forecast_fixture()

    plan = fixture.plan
    if fixture.load_snapshot_available_at >= plan.consumer_load_request.generated_at:
        raise InvalidRequestError("The complete load snapshot must be available before issue.")
    if fixture.dam_price_snapshot_available_at >= plan.dam_price_request.generated_at:
        raise InvalidRequestError("The complete DAM price snapshot must be available before issue.")

    executor = build_parallel_forecasting_execution_service(
        consumer_load_model=PreviousDayPersistenceConsumerLoadForecastModel(),
        dam_price_model=PreviousDayPersistenceDAMPriceForecastModel(),
    )
    return await executor.execute(plan=plan)
