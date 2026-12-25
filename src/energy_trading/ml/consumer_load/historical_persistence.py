"""Retrospective hourly Consumer Load evidence under a hypothetical finalization delay."""

from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from math import fsum, isfinite

from energy_trading.application.errors import InvalidRequestError
from energy_trading.domain.models import ConsumptionRecord, LoadForecastPoint
from energy_trading.ml.consumer_load.previous_day_persistence_backtest import (
    PreviousDayPersistenceBacktestCase,
)
from energy_trading.ml.consumer_load.previous_day_persistence_evaluation import (
    PreviousDayPersistenceMAEResult,
    evaluate_previous_day_persistence_mae,
)

_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)
_REASONS = (
    "missing_24h_lag",
    "late_24h_lag",
    "missing_actual",
    "actual_unavailable_at_cutoff",
)


@dataclass(frozen=True, slots=True)
class HistoricalTarget:
    """Keep availability for late roles, but expose only eligible measurements."""

    timestamp: datetime
    lag_at: datetime
    lag_available_at: datetime | None
    actual_available_at: datetime | None
    lag: ConsumptionRecord | None
    actual: ConsumptionRecord | None
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class HistoricalDay:
    consumer_id: str
    day: date
    run_id: str
    issue_at: datetime
    truth_cutoff: datetime
    delay_minutes: int
    targets: tuple[HistoricalTarget, ...]

    @property
    def eligible_targets(self) -> tuple[datetime, ...]:
        return tuple(t.timestamp for t in self.targets if t.lag is not None)

    @property
    def history(self) -> tuple[ConsumptionRecord, ...]:
        return tuple(t.lag for t in self.targets if t.lag is not None)


@dataclass(frozen=True, slots=True)
class HistoricalHour:
    target: HistoricalTarget
    forecast: LoadForecastPoint | None
    case: PreviousDayPersistenceBacktestCase | None
    signed_error_mw: float | None
    absolute_error_mw: float | None


@dataclass(frozen=True, slots=True)
class HistoricalSummary:
    intended: int
    eligible_inputs: int
    eligible_truth: int
    produced: int
    scoreable: int
    excluded: int
    exclusions: tuple[tuple[str, int], ...]
    mae: PreviousDayPersistenceMAEResult | None
    mean_signed_error_mw: float | None
    max_absolute_error_mw: float | None

    @property
    def coverage(self) -> tuple[float, float, float, float]:
        """Fractions of the intended roster for inputs, forecasts, truth and scores."""
        return (
            self.eligible_inputs / self.intended,
            self.produced / self.intended,
            self.eligible_truth / self.intended,
            self.scoreable / self.intended,
        )


@dataclass(frozen=True, slots=True)
class HistoricalDayResult:
    plan: HistoricalDay
    hours: tuple[HistoricalHour, ...]
    summary: HistoricalSummary


@dataclass(frozen=True, slots=True)
class HistoricalPersistenceResult:
    days: tuple[HistoricalDayResult, ...]
    pooled: HistoricalSummary


def _require(condition: bool) -> None:
    if not condition:
        raise InvalidRequestError(
            "Inconsistent historical evidence. Check the schedule and forecasts."
        )


def _mw(value: object) -> bool:
    return isinstance(value, float) and isfinite(value) and value >= 0


def _exclusions(
    lag_available: datetime | None,
    truth_available: datetime | None,
    issue: datetime,
    cutoff: datetime,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if lag_available is None:
        reasons.append("missing_24h_lag")
    elif lag_available >= issue:
        reasons.append("late_24h_lag")
    if truth_available is None:
        reasons.append("missing_actual")
    elif truth_available > cutoff:
        reasons.append("actual_unavailable_at_cutoff")
    return tuple(reasons)


def _target(
    at: datetime,
    issue: datetime,
    cutoff: datetime,
    delay: timedelta,
    history: dict[datetime, ConsumptionRecord],
) -> HistoricalTarget:
    key = at - _DAY
    lag, actual = history.get(key), history.get(at)
    lag_available = key + delay if lag is not None else None
    truth_available = at + delay if actual is not None else None
    reasons = _exclusions(lag_available, truth_available, issue, cutoff)
    return HistoricalTarget(
        at,
        key,
        lag_available,
        truth_available,
        None if "late_24h_lag" in reasons else lag,
        None if "actual_unavailable_at_cutoff" in reasons else actual,
        reasons,
    )


def qualify_historical_persistence(
    *,
    records: tuple[ConsumptionRecord, ...],
    consumer_id: str,
    from_day: date,
    through_day: date,
    first_issue_at: datetime,
    delay_minutes: int,
    run_ids: tuple[str, ...],
) -> tuple[HistoricalDay, ...]:
    """Freeze the full chronological population and both roles before any inference."""
    if (
        type(from_day) is not date
        or type(through_day) is not date
        or from_day == date.min
        or through_day == date.max
        or not 0 <= (through_day - from_day).days < 31
    ):
        raise InvalidRequestError("Choose 1 to 31 UTC days with a preceding day and a day end.")
    count = (through_day - from_day).days + 1
    if type(delay_minutes) is not int or not 0 <= delay_minutes <= 1440:
        raise InvalidRequestError("Supply an assumed finalization delay of 0 to 1440 minutes.")
    if not (
        isinstance(run_ids, tuple)
        and len(run_ids) == count
        and all(isinstance(s, str) and s and s.strip() == s for s in (consumer_id, *run_ids))
        and len(set(run_ids)) == count
    ):
        raise InvalidRequestError("Supply a consumer and one distinct run identifier per day.")
    start = datetime.combine(from_day, time.min, UTC)
    end = start + count * _DAY
    try:
        if not isinstance(first_issue_at, datetime) or first_issue_at.utcoffset() is None:
            raise ValueError
        first = first_issue_at.astimezone(UTC)
        if not start - _DAY <= first < start:
            raise ValueError
    except (ArithmeticError, TypeError, ValueError):
        raise InvalidRequestError(
            "Issue the first forecast during the preceding UTC day."
        ) from None
    delay = timedelta(minutes=delay_minutes)
    _require(isinstance(records, tuple) and len(records) <= 24 * (count + 1))
    history: dict[datetime, ConsumptionRecord] = {}
    for record in records:
        at = getattr(record, "timestamp", None)
        _require(
            isinstance(record, ConsumptionRecord)
            and getattr(record, "consumer_id", None) == consumer_id
            and _mw(getattr(record, "value_mw", None))
            and isinstance(at, datetime)
            and at.tzinfo is UTC
            and start - _DAY <= at < end
            and at not in history
            and at.minute == at.second == at.microsecond == 0
        )
        history[record.timestamp] = record

    days = []
    for i, run_id in enumerate(run_ids):
        midnight, issue = start + i * _DAY, first + i * _DAY
        cutoff = midnight + _DAY
        targets = tuple(
            _target(midnight + h * _HOUR, issue, cutoff, delay, history) for h in range(24)
        )
        days.append(
            HistoricalDay(
                consumer_id, midnight.date(), run_id, issue, cutoff, delay_minutes, targets
            )
        )
    return tuple(days)


def _align(day: HistoricalDay, points: tuple[LoadForecastPoint, ...]) -> tuple[HistoricalHour, ...]:
    _require(isinstance(points, tuple) and len(points) == len(day.eligible_targets))
    midnight = datetime.combine(day.day, time.min, UTC)
    _require(
        len(day.targets) == 24
        and day.truth_cutoff == midnight + _DAY
        and midnight - _DAY <= day.issue_at < midnight
        and type(day.delay_minutes) is int
        and 0 <= day.delay_minutes <= 1440
    )
    delay = timedelta(minutes=day.delay_minutes)
    positions = iter(points)
    hours = []
    for i, target in enumerate(day.targets):
        at = midnight + i * _HOUR
        lag_time, truth_time = target.lag_available_at, target.actual_available_at
        _require(
            target.timestamp == at
            and target.lag_at == at - _DAY
            and lag_time in (None, target.lag_at + delay)
            and truth_time in (None, at + delay)
            and (target.lag is not None) == (lag_time is not None and lag_time < day.issue_at)
            and (target.actual is not None)
            == (truth_time is not None and truth_time <= day.truth_cutoff)
            and target.reasons == _exclusions(lag_time, truth_time, day.issue_at, day.truth_cutoff)
        )
        point = None
        if target.lag is not None:
            point = next(positions)
            _require(
                isinstance(point, LoadForecastPoint)
                and point.consumer_id == day.consumer_id
                and point.forecast_run_id == day.run_id
                and point.generated_at == day.issue_at
                and point.target_timestamp == at
                and _mw(point.value_mw)
                and isinstance(target.lag, ConsumptionRecord)
                and _mw(target.lag.value_mw)
                and target.lag.timestamp == target.lag_at
                and target.lag.consumer_id == day.consumer_id
            )
        actual = target.actual
        case = None
        signed = absolute = None
        if actual is not None:
            _require(
                isinstance(actual, ConsumptionRecord)
                and actual.consumer_id == day.consumer_id
                and actual.timestamp == at
                and _mw(actual.value_mw)
            )
            if point is not None:
                case = PreviousDayPersistenceBacktestCase(
                    consumer_id=day.consumer_id,
                    target_timestamp=at,
                    predicted_value_mw=point.value_mw,
                    actual_value_mw=actual.value_mw,
                )
                signed = point.value_mw - actual.value_mw
                absolute = abs(signed)
                _require(isfinite(signed) and isfinite(absolute))
        _require(bool(target.reasons) == (case is None))
        hours.append(HistoricalHour(target, point, case, signed, absolute))
    return tuple(hours)


def _summary(hours: tuple[HistoricalHour, ...]) -> HistoricalSummary:
    cases = tuple(h.case for h in hours if h.case is not None)
    counts = Counter(reason for h in hours for reason in h.target.reasons)
    reasons = tuple((r, counts[r]) for r in _REASONS if counts[r])
    inputs = sum(h.target.lag is not None for h in hours)
    truth = sum(h.target.actual is not None for h in hours)
    produced = sum(h.forecast is not None for h in hours)
    n = len(cases)
    _require(inputs == produced and n <= min(produced, truth))
    mae = None
    bias = maximum = None
    if cases:
        maximum = max(h.absolute_error_mw for h in hours if h.absolute_error_mw is not None)
        total = fsum(h.signed_error_mw for h in hours if h.signed_error_mw is not None)
        bias = total / n
        try:
            mae = evaluate_previous_day_persistence_mae(cases=cases)
        except Exception:
            raise InvalidRequestError(
                "Cannot calculate a finite MAE. Check the scale of the MW readings."
            ) from None
        if (
            not isinstance(mae, PreviousDayPersistenceMAEResult)
            or type(mae.case_count) is not int
            or mae.case_count != n
            or not _mw(mae.mae_mw)
            or (mae.mae_mw == 0) != (maximum == 0)
            or not isfinite(total)
            or not isfinite(bias)
            or (total != 0 and bias == 0)
        ):
            raise InvalidRequestError(
                "Invalid or unrepresentable metrics. Check MW scale and precision."
            )
    return HistoricalSummary(
        len(hours), inputs, truth, produced, n, len(hours) - n, reasons, mae, bias, maximum
    )


def evaluate_historical_persistence(
    *,
    days: tuple[HistoricalDay, ...],
    forecasts: tuple[tuple[LoadForecastPoint, ...], ...],
) -> HistoricalPersistenceResult:
    """Score returned points and pool the same cases in increasing target order."""
    try:
        _require(
            isinstance(days, tuple)
            and 1 <= len(days) <= 31
            and isinstance(forecasts, tuple)
            and len(days) == len(forecasts)
            and len({day.run_id for day in days}) == len(days)
        )
        results = []
        for i, (day, points) in enumerate(zip(days, forecasts, strict=True)):
            _require(
                day.consumer_id == days[0].consumer_id
                and day.day == days[0].day + i * _DAY
                and day.issue_at == days[0].issue_at + i * _DAY
                and day.delay_minutes == days[0].delay_minutes
            )
            hours = _align(day, points)
            results.append(HistoricalDayResult(day, hours, _summary(hours)))
        pooled = _summary(tuple(h for result in results for h in result.hours))
        if not pooled.scoreable:
            raise InvalidRequestError(
                "No scoreable hours. Check missing lags, actuals, the issue time and assumed delay."
            )
        return HistoricalPersistenceResult(tuple(results), pooled)
    except (ArithmeticError, AttributeError, LookupError, TypeError, ValueError, StopIteration):
        raise InvalidRequestError(
            "Invalid historical evidence or arithmetic. Check dates and MW scale."
        ) from None
