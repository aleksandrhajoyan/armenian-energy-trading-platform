"""Copy one authorized exact previous-week Consumer Load observation."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite

from energy_trading.application.errors import InvalidRequestError
from energy_trading.domain.models.observations import ConsumptionRecord
from energy_trading.domain.value_objects.quantities import EntityId, NonNegativeMW
from energy_trading.domain.value_objects.time import UtcDateTime, to_utc


@dataclass(frozen=True, slots=True)
class PreviousWeekPersistenceBacktestCase:
    """One labeled weekly observation pair, in MW."""

    consumer_id: EntityId
    target_timestamp: UtcDateTime
    predicted_value_mw: NonNegativeMW
    actual_value_mw: NonNegativeMW


def _instant(record: ConsumptionRecord) -> datetime:
    if isinstance(record, ConsumptionRecord):
        consumer = getattr(record, "consumer_id", None)
        mw = getattr(record, "value_mw", None)
        at = getattr(record, "timestamp", None)
        if (
            isinstance(consumer, str)
            and consumer
            and consumer == consumer.strip()
            and isinstance(mw, float)
            and isfinite(mw)
            and mw >= 0
            and isinstance(at, datetime)
            and at.tzinfo is not None
        ):
            try:
                if at.utcoffset() is not None:
                    return to_utc(at)
            except (OverflowError, ValueError, TypeError, NotImplementedError):
                pass
    raise InvalidRequestError("Weekly persistence requires valid consumption observations.")


def build_previous_week_persistence_case(
    *, lag_168h: ConsumptionRecord, actual: ConsumptionRecord
) -> PreviousWeekPersistenceBacktestCase:
    """The caller qualifies availability. Compare elapsed UTC time even at datetime.min."""
    source = _instant(lag_168h)
    target = _instant(actual)
    if lag_168h.consumer_id != actual.consumer_id or target - source != timedelta(hours=168):
        raise InvalidRequestError("Weekly persistence requires one consumer and an exact week.")
    return PreviousWeekPersistenceBacktestCase(
        consumer_id=actual.consumer_id,
        target_timestamp=target,
        predicted_value_mw=lag_168h.value_mw,
        actual_value_mw=actual.value_mw,
    )
