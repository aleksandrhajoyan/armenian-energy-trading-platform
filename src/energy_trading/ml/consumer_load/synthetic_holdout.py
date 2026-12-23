"""Offline qualification of instantaneous synthetic Consumer Load observations."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Literal

from energy_trading.application.errors import InvalidRequestError
from energy_trading.domain.models.observations import ConsumptionRecord
from energy_trading.domain.value_objects.quantities import EntityId
from energy_trading.domain.value_objects.time import UtcDateTime, to_utc

_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class SyntheticConsumerLoadObservation:
    """One synthetic observation, final when it becomes available."""

    record: ConsumptionRecord
    available_at: UtcDateTime


@dataclass(frozen=True, slots=True)
class SyntheticConsumerLoadTargetEvidence:
    """Eligible inputs and a separately qualified label for one intended target."""

    consumer_id: EntityId
    target_timestamp: UtcDateTime
    issue_at: UtcDateTime
    partition: Literal["training", "evaluation"]
    lag_24h: SyntheticConsumerLoadObservation | None
    lag_168h: SyntheticConsumerLoadObservation | None
    actual: SyntheticConsumerLoadObservation | None
    exclusion_reasons: tuple[str, ...]


def _issue_at(target: datetime) -> datetime:
    return target.replace(hour=0) - timedelta(minutes=30)


def _utc(value: object) -> datetime:
    if isinstance(value, datetime) and value.tzinfo is not None:
        try:
            if value.utcoffset() is not None:
                return to_utc(value)
        except (OverflowError, ValueError, TypeError, NotImplementedError):
            pass
    raise InvalidRequestError("Synthetic holdout timestamps must be representable aware instants.")


def _consumer(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidRequestError("Synthetic holdout requires a nonempty consumer identifier.")
    return value.strip()


def _on_hour(value: datetime) -> bool:
    return value.minute == value.second == value.microsecond == 0


def _validated_window_end(
    start: datetime, day: datetime, fit: datetime, truth: datetime
) -> datetime:
    if not _on_hour(start) or not _on_hour(day) or day.hour != 0 or start >= day:
        raise InvalidRequestError("Expected hourly training before a UTC midnight evaluation.")
    # The evaluation boundary is midnight. Compare dates without constructing a
    # possibly unrepresentable anniversary. Feb 28 is the last allowed date for
    # a Feb 29 start when the tenth year has no leap day.
    if (day.year - start.year, day.month, day.day) > (10, start.month, start.day):
        raise InvalidRequestError("Synthetic training cannot exceed ten calendar years.")
    if start < datetime.min.replace(tzinfo=UTC) + 7 * _DAY:
        raise InvalidRequestError("Synthetic training requires representable weekly lag keys.")
    if fit >= _issue_at(day):
        raise InvalidRequestError("Synthetic fitting must precede the evaluation issue.")
    try:
        end = day + _DAY
    except OverflowError:
        raise InvalidRequestError(
            "Synthetic evaluation requires a representable end of day."
        ) from None
    if truth < end:
        raise InvalidRequestError("Synthetic truth cutoff must cover the complete evaluation day.")
    return end


def _index_observations(
    observations: object, consumer_id: str
) -> dict[datetime, SyntheticConsumerLoadObservation]:
    if not isinstance(observations, tuple):
        raise InvalidRequestError("Synthetic holdout requires an immutable observation tuple.")
    history: dict[datetime, SyntheticConsumerLoadObservation] = {}
    for item in observations:
        if not isinstance(item, SyntheticConsumerLoadObservation):
            raise InvalidRequestError("Synthetic holdout requires observation wrappers.")
        record = item.record
        if not isinstance(record, ConsumptionRecord):
            raise InvalidRequestError("Synthetic holdout requires canonical consumption records.")
        # Model construction without validation and unchecked copies can bypass
        # the canonical field validators. Check the entire history, even unused keys.
        if getattr(record, "consumer_id", None) != consumer_id:
            raise InvalidRequestError("Synthetic holdout requires one matching consumer.")
        mw = getattr(record, "value_mw", None)
        if not isinstance(mw, float) or not isfinite(mw) or mw < 0:
            raise InvalidRequestError("Synthetic observations require finite nonnegative MW.")
        key = _utc(getattr(record, "timestamp", None))
        available = _utc(item.available_at)
        if not _on_hour(key) or available < key:
            raise InvalidRequestError("Expected hourly observations available at or after the key.")
        if key in history:
            raise InvalidRequestError("Synthetic holdout requires unique observation timestamps.")
        if record.timestamp.tzinfo is not UTC:
            record = record.model_copy(update={"timestamp": key})
        if record is not item.record or item.available_at.tzinfo is not UTC:
            item = SyntheticConsumerLoadObservation(record, available)
        history[key] = item
    return history


def _qualified_lag(
    observation: SyntheticConsumerLoadObservation | None,
    hours: Literal[24, 168],
    issue_at: datetime,
    fit_at: datetime | None,
    reasons: list[str],
) -> SyntheticConsumerLoadObservation | None:
    if observation is None:
        reasons.append(f"missing_{hours}h_lag")
    elif observation.available_at >= issue_at:
        reasons.append(f"late_{hours}h_lag")
    elif fit_at is not None and observation.available_at >= fit_at:
        reasons.append(f"lag_{hours}h_unavailable_at_fit")
    else:
        return observation
    return None


def _target_evidence(
    consumer_id: str,
    target: datetime,
    history: dict[datetime, SyntheticConsumerLoadObservation],
    evaluation_start: datetime,
    fit_at: datetime,
    truth_as_of: datetime,
) -> SyntheticConsumerLoadTargetEvidence:
    training = target < evaluation_start
    issue_at = _issue_at(target)
    training_cutoff = fit_at if training else None
    reasons: list[str] = []
    daily = _qualified_lag(history.get(target - _DAY), 24, issue_at, training_cutoff, reasons)
    weekly = _qualified_lag(history.get(target - 7 * _DAY), 168, issue_at, training_cutoff, reasons)
    actual = history.get(target)
    if actual is None:
        reasons.append("missing_actual")
    elif training and actual.available_at >= fit_at:
        reasons.append("training_actual_unavailable")
        actual = None
    elif not training and actual.available_at > truth_as_of:
        reasons.append("evaluation_actual_unavailable")
        actual = None

    return SyntheticConsumerLoadTargetEvidence(
        consumer_id=consumer_id,
        target_timestamp=target,
        issue_at=issue_at,
        partition="training" if training else "evaluation",
        lag_24h=daily,
        lag_168h=weekly,
        actual=actual,
        exclusion_reasons=tuple(reasons),
    )


def qualify_synthetic_consumer_load_holdout(
    *,
    consumer_id: EntityId,
    observations: tuple[SyntheticConsumerLoadObservation, ...],
    training_start: UtcDateTime,
    evaluation_start: UtcDateTime,
    fit_at: UtcDateTime,
    truth_as_of: UtcDateTime,
) -> tuple[SyntheticConsumerLoadTargetEvidence, ...]:
    """Preserve all training hours and the following independent evaluation day."""

    consumer_id = _consumer(consumer_id)
    training_start = _utc(training_start)
    evaluation_start = _utc(evaluation_start)
    fit_at = _utc(fit_at)
    truth_as_of = _utc(truth_as_of)
    end = _validated_window_end(training_start, evaluation_start, fit_at, truth_as_of)
    history = _index_observations(observations, consumer_id)
    hours = (end - training_start) // _HOUR
    return tuple(
        _target_evidence(
            consumer_id, training_start + i * _HOUR, history, evaluation_start, fit_at, truth_as_of
        )
        for i in range(hours)
    )
