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
    """Build the original increasing synthetic histories."""
    return _build_day(
        run_prefix="fixture-full-day",
        load_mw=tuple(3.0 + (hour - 16) / 8 for hour in range(24)),
        dam_amd_per_mwh=tuple(
            Decimal("42.00") + Decimal("2.00") * (hour - 16) for hour in range(24)
        ),
    )


def build_reference_day_forecast_fixture() -> FullDayForecastFixture:
    """Build the two invented ADR-272 histories in UTC hour order."""
    # fmt: off
    load_mw = (
        1.875, 1.625, 1.500, 1.375, 1.375, 1.625,
        2.125, 2.875, 3.500, 3.750, 3.500, 3.250,
        3.375, 3.125, 3.000, 3.250, 3.625, 4.125,
        4.750, 5.125, 4.875, 4.125, 3.250, 2.500,
    )
    dam_amd_per_mwh = (
        Decimal("31.00"), Decimal("29.00"), Decimal("27.50"), Decimal("26.00"),
        Decimal("25.00"), Decimal("28.00"), Decimal("35.00"), Decimal("44.00"),
        Decimal("51.00"), Decimal("47.00"), Decimal("41.00"), Decimal("37.00"),
        Decimal("33.00"), Decimal("30.00"), Decimal("34.00"), Decimal("39.00"),
        Decimal("48.00"), Decimal("63.00"), Decimal("58.00"), Decimal("54.00"),
        Decimal("56.00"), Decimal("49.00"), Decimal("40.00"), Decimal("34.00"),
    )
    # fmt: on
    return _build_day(
        run_prefix="fixture-reference-day", load_mw=load_mw, dam_amd_per_mwh=dam_amd_per_mwh
    )


def _build_day(
    *, run_prefix: str, load_mw: tuple[float, ...], dam_amd_per_mwh: tuple[Decimal, ...]
) -> FullDayForecastFixture:
    delivery_start = datetime(2026, 10, 1, tzinfo=UTC)
    history_start = datetime(2026, 9, 30, tzinfo=UTC)
    generated_at = datetime(2026, 9, 30, 23, 30, tzinfo=UTC)
    targets = tuple(delivery_start + timedelta(hours=hour) for hour in range(24))
    consumer_id = "fixture-consumer"
    market_id = "fixture-market"
    load = ConsumerLoadForecastModelRequest(
        forecast_run_id=f"{run_prefix}-load-forecast",
        generated_at=generated_at,
        consumer_id=consumer_id,
        target_timestamps=targets,
        history=tuple(
            ConsumptionRecord(
                consumer_id=consumer_id,
                timestamp=history_start + timedelta(hours=hour),
                value_mw=value,
            )
            for hour, value in zip(range(24), load_mw, strict=True)
        ),
    )
    price = DAMPriceForecastModelRequest(
        forecast_run_id=f"{run_prefix}-price-forecast",
        generated_at=generated_at,
        market_id=market_id,
        currency="AMD",
        target_timestamps=targets,
        history=tuple(
            MarketPriceRecord(
                market_id=market_id,
                timestamp=history_start + timedelta(hours=hour),
                price=EnergyPrice(amount_per_mwh=amount, currency="AMD"),
            )
            for hour, amount in zip(range(24), dam_amd_per_mwh, strict=True)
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
