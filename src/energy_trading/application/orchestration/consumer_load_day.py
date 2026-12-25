"""Qualify one complete instantaneous load snapshot for one UTC forecast day."""

from datetime import UTC, date, datetime, time, timedelta
from math import isfinite

from energy_trading.application.agents.base import AgentPort
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.ports.consumer_load_forecast_model import (
    ConsumerLoadForecastModelRequest,
)
from energy_trading.application.ports.structured_ingestion import StructuredIngestionResult
from energy_trading.domain.models import ConsumptionRecord, LoadForecastPoint

_HOUR = timedelta(hours=1)
_DAY = timedelta(hours=24)


def _instant(value: object) -> datetime:
    if isinstance(value, datetime) and value.tzinfo is not None:
        try:
            if value.utcoffset() is not None:
                return value.astimezone(UTC)
        except (OverflowError, ValueError, TypeError):
            pass
    raise InvalidRequestError("Supply a representable timestamp with a UTC offset.")


def _valid_mw(value: object) -> bool:
    return isinstance(value, float) and isfinite(value) and value >= 0


def _require_history(
    batch: StructuredIngestionResult[ConsumptionRecord],
    consumer_id: str,
    available: datetime,
    targets: tuple[datetime, ...],
) -> None:
    if batch.dlq_records:
        raise InvalidRequestError("Correct all rejected rows and diagnostics before forecasting.")
    if not batch.records:
        raise InvalidRequestError("Empty history. Supply all 24 preceding hourly observations.")

    required = tuple(target - _DAY for target in targets)
    seen: set[datetime] = set()
    for record in batch.records:
        if (
            not isinstance(record, ConsumptionRecord)
            or getattr(record, "consumer_id", None) != consumer_id
        ):
            raise InvalidRequestError("Every observation must match the requested consumer.")
        if not _valid_mw(getattr(record, "value_mw", None)):
            raise InvalidRequestError("Supply finite nonnegative MW for every hour.")
        key = _instant(getattr(record, "timestamp", None))
        if key > available:
            raise InvalidRequestError("Observation occurs after declared snapshot availability.")
        if key in seen:
            raise InvalidRequestError("Remove duplicate observations for the same UTC hour.")
        if key not in required:
            raise InvalidRequestError(
                "Supply only on-hour observations from the preceding UTC day."
            )
        seen.add(key)

    missing = [key.isoformat().replace("+00:00", "Z") for key in required if key not in seen]
    if missing:
        raise InvalidRequestError("Missing required observations at " + ", ".join(missing))
    if batch.diagnostics:
        raise InvalidRequestError("Correct all ingestion diagnostics before forecasting.")


async def forecast_consumer_load_day(
    *,
    batch: StructuredIngestionResult[ConsumptionRecord],
    expected_source: str,
    consumer_id: str,
    forecast_run_id: str,
    forecast_day: date,
    snapshot_available_at: datetime,
    generated_at: datetime,
    agent: AgentPort[ConsumerLoadForecastModelRequest, tuple[LoadForecastPoint, ...]],
) -> tuple[LoadForecastPoint, ...]:
    """Use the supplied declaration only for this invocation's exact canonical batch."""
    if batch.source_name != expected_source:
        raise InvalidRequestError("Unexpected consumption source. Check the input selection.")
    if any(not x or x != x.strip() for x in (consumer_id, forecast_run_id)):
        raise InvalidRequestError("Supply an explicit consumer and forecast run identifier.")
    if type(forecast_day) is not date or forecast_day in (date.min, date.max):
        raise InvalidRequestError("Choose a date with a representable prior day and day end.")
    start = datetime.combine(forecast_day, time.min, UTC)
    available = _instant(snapshot_available_at)
    issue = _instant(generated_at)
    if available < start - _HOUR:
        raise InvalidRequestError("Snapshot cannot precede the last required 23:00 UTC reading.")
    if not available < issue < start:
        raise InvalidRequestError(
            "Issue must be strictly after snapshot availability and before forecast day midnight."
        )

    targets = tuple(start + h * _HOUR for h in range(24))
    _require_history(batch, consumer_id, available, targets)
    request = ConsumerLoadForecastModelRequest(
        consumer_id=consumer_id,
        forecast_run_id=forecast_run_id,
        generated_at=issue,
        history=batch.records,
        target_timestamps=targets,
    )
    try:
        points = await agent.run(request)
    except InvalidRequestError:
        raise InvalidRequestError("Load inference rejected the supplied history.") from None
    if not isinstance(points, tuple) or len(points) != len(targets):
        raise InvalidRequestError("Expected exactly 24 forecast points.")
    for target, point in zip(targets, points, strict=True):
        if (
            not isinstance(point, LoadForecastPoint)
            or getattr(point, "consumer_id", None) != consumer_id
            or getattr(point, "forecast_run_id", None) != forecast_run_id
            or _instant(getattr(point, "generated_at", None)) != issue
            or _instant(getattr(point, "target_timestamp", None)) != target
            or not _valid_mw(getattr(point, "value_mw", None))
        ):
            raise InvalidRequestError("Invalid forecast identity, target order or MW value.")
    return points
