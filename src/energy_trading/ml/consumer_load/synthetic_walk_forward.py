"""Seven independent rolling origins for the offline synthetic Consumer Load comparison."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import isfinite

from energy_trading.application.errors import InvalidRequestError
from energy_trading.domain.models.observations import ConsumptionRecord
from energy_trading.domain.value_objects.quantities import EntityId
from energy_trading.domain.value_objects.time import UtcDateTime, to_utc
from energy_trading.ml.consumer_load.lag_24h_168h_linear_regression import (
    ConsumerLoadLag24h168hLinearRegressionFit,
)
from energy_trading.ml.consumer_load.lag_24h_168h_linear_regression_evaluation import (
    ConsumerLoadLag24h168hLinearRegressionMAEResult,
    evaluate_consumer_load_lag_24h_168h_linear_regression_mae,
)
from energy_trading.ml.consumer_load.lag_24h_168h_linear_regression_prediction import (
    ConsumerLoadLag24h168hLinearRegressionPrediction,
)
from energy_trading.ml.consumer_load.previous_week_persistence_backtest import (
    PreviousWeekPersistenceBacktestCase,
)
from energy_trading.ml.consumer_load.previous_week_persistence_evaluation import (
    PreviousWeekPersistenceMAEResult,
    evaluate_previous_week_persistence_mae,
)
from energy_trading.ml.consumer_load.synthetic_holdout import (
    SyntheticConsumerLoadObservation,
    SyntheticConsumerLoadTargetEvidence,
)
from energy_trading.ml.consumer_load.synthetic_weekly_experiment import (
    SyntheticConsumerLoadWeeklyExperimentResult,
    run_synthetic_consumer_load_weekly_experiment,
)

_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)
_WEEK = timedelta(days=7)
_FIT_LEAD = timedelta(minutes=40)
_ISSUE_LEAD = timedelta(minutes=30)


@dataclass(frozen=True, slots=True)
class SyntheticConsumerLoadWalkForwardResult:
    """Daily evidence in issue order and two scores over the same common hours."""

    consumer_id: EntityId
    folds: tuple[SyntheticConsumerLoadWeeklyExperimentResult, ...]
    weekly_pooled_mae: PreviousWeekPersistenceMAEResult
    ols_pooled_mae: ConsumerLoadLag24h168hLinearRegressionMAEResult


def _require(condition: bool) -> None:
    if not condition:
        raise InvalidRequestError("Inconsistent synthetic walk-forward evidence.")


def _instant(value: object, expected: datetime) -> None:
    _require(isinstance(value, datetime) and value.tzinfo is UTC and value == expected)


def _finite(value: object) -> None:
    _require(isinstance(value, float) and isfinite(value))


def _scores(
    weekly: PreviousWeekPersistenceMAEResult,
    ols: ConsumerLoadLag24h168hLinearRegressionMAEResult,
    count: int,
) -> None:
    _require(isinstance(weekly, PreviousWeekPersistenceMAEResult))
    _require(isinstance(ols, ConsumerLoadLag24h168hLinearRegressionMAEResult))
    for score in (weekly, ols):
        _require(type(score.case_count) is int and score.case_count == count and count > 0)
        _finite(score.mae_mw)
        _require(score.mae_mw >= 0)


def _verify_roles(
    row: SyntheticConsumerLoadTargetEvidence,
    sources: dict[datetime, SyntheticConsumerLoadObservation],
    fold: SyntheticConsumerLoadWeeklyExperimentResult,
) -> None:
    """Check each reported role or shortage against its original source and cutoff."""
    training = row.partition == "training"
    reasons = iter(row.exclusion_reasons)
    _require(isinstance(row.exclusion_reasons, tuple))
    for lag, role in ((24, row.lag_24h), (168, row.lag_168h), (0, row.actual)):
        key = row.target_timestamp - lag * _HOUR
        original = sources.get(key)
        if original is None:
            _require(role is None)
            _require(next(reasons) == (f"missing_{lag}h_lag" if lag else "missing_actual"))
            continue
        available = to_utc(original.available_at)
        if role is None:
            if lag and available >= row.issue_at:
                _require(next(reasons) == f"late_{lag}h_lag")
            elif training:
                _require(available >= fold.fit_at)
                _require(
                    next(reasons)
                    == (f"lag_{lag}h_unavailable_at_fit" if lag else "training_actual_unavailable")
                )
            else:
                _require(lag == 0 and available > fold.truth_as_of)
                _require(next(reasons) == "evaluation_actual_unavailable")
            continue
        _require(isinstance(role, SyntheticConsumerLoadObservation))
        _require(isinstance(role.record, ConsumptionRecord))
        _instant(role.record.timestamp, key)
        _instant(role.available_at, available)
        _require(role.record.consumer_id == row.consumer_id)
        _finite(role.record.value_mw)
        _require(role.record.value_mw == original.record.value_mw)
        _require(not lag or available < row.issue_at)
        _require(available < fold.fit_at if training else available <= fold.truth_as_of)
    sentinel = object()
    _require(next(reasons, sentinel) is sentinel)


def _aligned_cases(
    fold: SyntheticConsumerLoadWeeklyExperimentResult,
    day: datetime,
    consumer: str,
    sources: dict[datetime, SyntheticConsumerLoadObservation],
) -> tuple[PreviousWeekPersistenceBacktestCase, ...]:
    """Verify the complete roster before selecting its predeclared common positions."""
    _require(isinstance(fold, SyntheticConsumerLoadWeeklyExperimentResult))
    start = day - _WEEK
    _instant(fold.training_start, start)
    _instant(fold.evaluation_start, day)
    _instant(fold.fit_at, day - _FIT_LEAD)
    _instant(fold.truth_as_of, day + _DAY)
    _require(isinstance(fold.evidence, tuple) and len(fold.evidence) == 192)
    _require(isinstance(fold.weekly_cases, tuple) and isinstance(fold.ols_predictions, tuple))
    _require(isinstance(fold.common_targets, tuple))
    fit = fold.ols_fit
    _require(isinstance(fit, ConsumerLoadLag24h168hLinearRegressionFit))
    for v in (fit.intercept_mw, fit.lag_24h_coefficient, fit.lag_168h_coefficient):
        _finite(v)
    trained = weekly = 0
    aligned: list[PreviousWeekPersistenceBacktestCase] = []
    for i, row in enumerate(fold.evidence):
        target = start + i * _HOUR
        _require(isinstance(row, SyntheticConsumerLoadTargetEvidence))
        _require(row.consumer_id == consumer)
        _instant(row.target_timestamp, target)
        _instant(row.issue_at, target.replace(hour=0) - _ISSUE_LEAD)
        _require(row.partition == ("training" if target < day else "evaluation"))
        _verify_roles(row, sources, fold)
        if row.actual is None or row.lag_168h is None:
            continue
        if target < day:
            trained += int(row.lag_24h is not None)
            continue

        case = fold.weekly_cases[weekly]
        weekly += 1
        _require(isinstance(case, PreviousWeekPersistenceBacktestCase))
        _require(case.consumer_id == consumer)
        _instant(case.target_timestamp, target)
        _finite(case.actual_value_mw)
        _finite(case.predicted_value_mw)
        _require(case.actual_value_mw == row.actual.record.value_mw)
        _require(case.predicted_value_mw == row.lag_168h.record.value_mw)
        if row.lag_24h is None:
            continue

        position = len(aligned)
        _instant(fold.common_targets[position], target)
        prediction = fold.ols_predictions[position]
        _require(isinstance(prediction, ConsumerLoadLag24h168hLinearRegressionPrediction))
        _require(prediction.consumer_id == consumer)
        _instant(prediction.target_timestamp, target)
        _finite(prediction.actual_value_mw)
        _finite(prediction.predicted_value_mw)
        _require(prediction.actual_value_mw == case.actual_value_mw)
        # Integrity check only. Preserve the published binary64 operation order.
        _require(
            prediction.predicted_value_mw
            == (
                fit.intercept_mw
                + fit.lag_24h_coefficient * row.lag_24h.record.value_mw
                + fit.lag_168h_coefficient * row.lag_168h.record.value_mw
            )
        )
        aligned.append(case)
    _require(type(fold.ols_training_count) is int and fold.ols_training_count == trained >= 3)
    _require(weekly == len(fold.weekly_cases))
    _require(len(aligned) == len(fold.common_targets) == len(fold.ols_predictions))
    _scores(fold.weekly_common_mae, fold.ols_common_mae, len(aligned))
    return tuple(aligned)


def _roll(
    consumer_id: EntityId,
    observations: tuple[SyntheticConsumerLoadObservation, ...],
    first: datetime,
) -> SyntheticConsumerLoadWalkForwardResult:
    _require(first.utcoffset() is not None)
    first = to_utc(first)
    _require(first == first.replace(hour=0, minute=0, second=0, microsecond=0))
    _require(first >= datetime.min.replace(tzinfo=UTC) + 2 * _WEEK)
    _require(first <= datetime.max.replace(tzinfo=UTC) - _WEEK)
    consumer = consumer_id.strip()
    sources = None
    cases: list[PreviousWeekPersistenceBacktestCase] = []
    predictions: list[ConsumerLoadLag24h168hLinearRegressionPrediction] = []
    folds: list[SyntheticConsumerLoadWeeklyExperimentResult] = []
    for i in range(7):
        day = first + i * _DAY
        fold = run_synthetic_consumer_load_weekly_experiment(
            consumer_id=consumer_id,
            observations=observations,
            training_start=day - _WEEK,
            evaluation_start=day,
            fit_at=day - _FIT_LEAD,
            truth_as_of=day + _DAY,
        )
        # ADR-275 has validated the full input. This index is for provenance checks only.
        if sources is None:
            sources = {to_utc(o.record.timestamp): o for o in observations}
            _require(len(sources) == len(observations))
        aligned = _aligned_cases(fold, day, consumer, sources)
        _require(all(fold.ols_fit is not prior.ols_fit for prior in folds))
        if cases:
            _require(cases[-1].target_timestamp < aligned[0].target_timestamp)
        cases.extend(aligned)
        predictions.extend(fold.ols_predictions)
        folds.append(fold)

    count = sum(len(f.common_targets) for f in folds)
    _require(len(folds) == 7 and len(cases) == len(predictions) == count)
    weekly = evaluate_previous_week_persistence_mae(cases=tuple(cases))
    ols = evaluate_consumer_load_lag_24h_168h_linear_regression_mae(predictions=tuple(predictions))
    _scores(weekly, ols, count)
    return SyntheticConsumerLoadWalkForwardResult(consumer, tuple(folds), weekly, ols)


def run_synthetic_consumer_load_walk_forward(
    *,
    consumer_id: EntityId,
    observations: tuple[SyntheticConsumerLoadObservation, ...],
    first_evaluation_start: UtcDateTime,
) -> SyntheticConsumerLoadWalkForwardResult:
    """Roll a fixed seven-day training window by one UTC day at each origin."""
    try:
        return _roll(consumer_id, observations, first_evaluation_start)
    except (
        ArithmeticError,
        ValueError,
        TypeError,
        AttributeError,
        LookupError,
        NotImplementedError,
        StopIteration,
    ):
        raise InvalidRequestError("Invalid synthetic walk-forward request or evidence.") from None
