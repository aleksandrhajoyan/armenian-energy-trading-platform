"""Qualify a historical ingestion batch before exposing exact lags to inference."""

from datetime import UTC, date, datetime, time, timedelta
from math import isfinite

from energy_trading.application.agents.base import AgentPort
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.ports.consumer_load_forecast_model import (
    ConsumerLoadForecastModelRequest,
)
from energy_trading.application.ports.structured_ingestion import StructuredIngestionResult
from energy_trading.domain.models import ConsumptionRecord, DiagnosticSeverity, LoadForecastPoint

_DAY = timedelta(days=1)
_HOUR = timedelta(hours=1)


def _midnight(day: date) -> datetime:
    if type(day) is not date or day in (date.min, date.max):
        raise InvalidRequestError("Choose dates with a representable previous day and day end.")
    return datetime.combine(day, time.min, UTC)


def _power(value: object) -> bool:
    return isinstance(value, float) and isfinite(value) and value >= 0


def _key(record: ConsumptionRecord, consumer_id: str) -> datetime:
    if (
        not isinstance(record, ConsumptionRecord)
        or getattr(record, "consumer_id", None) != consumer_id
    ):
        raise InvalidRequestError("Use only observations for the requested consumer.")
    if not _power(getattr(record, "value_mw", None)):
        raise InvalidRequestError("Check each reading for finite nonnegative MW.")
    at = getattr(record, "timestamp", None)
    if (
        not isinstance(at, datetime)
        or at.tzinfo is not UTC
        or at.minute
        or at.second
        or at.microsecond
    ):
        raise InvalidRequestError("Supply readings on exact UTC hour boundaries.")
    return at


def qualify_consumer_load_history_batch(
    *,
    batch: StructuredIngestionResult[ConsumptionRecord],
    expected_source: str,
    consumer_id: str,
    from_day: date,
    through_day: date,
) -> tuple[ConsumptionRecord, ...]:
    """Return the original tuple only after reconciling the entire envelope."""
    start, last = _midnight(from_day), _midnight(through_day)
    if not timedelta() <= last - start <= 30 * _DAY:
        raise InvalidRequestError("Choose 1 to 31 consecutive evaluation days.")
    if (
        batch.source_name != expected_source
        or not consumer_id.strip()
        or consumer_id.strip() != consumer_id
    ):
        raise InvalidRequestError("Check the source and consumer identity.")
    if batch.dlq_records:
        raise InvalidRequestError("Correct all rejected rows before benchmarking.")
    if len(batch.records) > 768:
        raise InvalidRequestError("Limit history to the preceding day and evaluation period.")
    keys: set[datetime] = set()
    for record in batch.records:
        key = _key(record, consumer_id)
        if not start - _DAY <= key < last + _DAY:
            raise InvalidRequestError(
                "Remove rows outside the preceding day and evaluation period."
            )
        if key in keys:
            raise InvalidRequestError("Remove duplicate or conflicting UTC instants.")
        keys.add(key)

    ordered = sorted(keys)
    ranges = sum(right - left > _HOUR for left, right in zip(ordered, ordered[1:], strict=False))
    if len(batch.diagnostics) != ranges or any(
        d.code != "consumption_missing_interval_gap"
        or d.severity is not DiagnosticSeverity.ERROR
        or d.field_name != "timestamp"
        for d in batch.diagnostics
    ):
        raise InvalidRequestError("Check ingestion diagnostics and internal gaps against the CSV.")
    return batch.records


async def forecast_consumer_load_history_day(
    *,
    agent: AgentPort[ConsumerLoadForecastModelRequest, tuple[LoadForecastPoint, ...]],
    consumer_id: str,
    forecast_run_id: str,
    day: date,
    issue_at: datetime,
    delay_minutes: int,
    targets: tuple[datetime, ...],
    history: tuple[ConsumptionRecord, ...],
) -> tuple[LoadForecastPoint, ...]:
    """Submit just the paired eligible subset, never a whole historical export."""
    start = _midnight(day)
    if (
        not isinstance(issue_at, datetime)
        or issue_at.tzinfo is not UTC
        or not start - _DAY <= issue_at < start
        or type(delay_minutes) is not int
        or not 0 <= delay_minutes <= 1440
        or any(not s or s.strip() != s for s in (consumer_id, forecast_run_id))
    ):
        raise InvalidRequestError("Check the daily issue, delay and forecast identity.")
    if (
        not isinstance(targets, tuple)
        or not isinstance(history, tuple)
        or len(targets) != len(history)
        or len(targets) > 24
    ):
        raise InvalidRequestError("Supply one lag per eligible target for a single day.")
    delay = timedelta(minutes=delay_minutes)
    for i, (target, row) in enumerate(zip(targets, history, strict=True)):
        at = _key(row, consumer_id)
        if (
            not isinstance(target, datetime)
            or target.tzinfo is not UTC
            or not start <= target < start + _DAY
            or (i and target <= targets[i - 1])
            or at != target - _DAY
            or at + delay >= issue_at
        ):
            raise InvalidRequestError("Check target order, exact lag and pre-issue availability.")
    if not targets:
        return ()
    request = ConsumerLoadForecastModelRequest(
        consumer_id=consumer_id,
        forecast_run_id=forecast_run_id,
        generated_at=issue_at,
        history=history,
        target_timestamps=targets,
    )
    try:
        points = await agent.run(request)
    except Exception:
        raise InvalidRequestError("Load inference failed. Check the supplied history.") from None
    if not isinstance(points, tuple) or len(points) != len(targets):
        raise InvalidRequestError("Incomplete forecast response. Check the model installation.")
    for t, point in zip(targets, points, strict=True):
        if (
            not isinstance(point, LoadForecastPoint)
            or getattr(point, "consumer_id", None) != consumer_id
            or getattr(point, "forecast_run_id", None) != forecast_run_id
            or getattr(point, "generated_at", None) != issue_at
            or getattr(point, "target_timestamp", None) != t
            or not _power(getattr(point, "value_mw", None))
        ):
            raise InvalidRequestError("Invalid forecast identity, target order or MW value.")
    return points
