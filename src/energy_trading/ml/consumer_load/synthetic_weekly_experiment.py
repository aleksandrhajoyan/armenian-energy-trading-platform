"""ADR-278 offline weekly persistence and two-feature Consumer Load comparison."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import isfinite

from energy_trading.application.errors import InvalidRequestError
from energy_trading.domain.models.observations import ConsumptionRecord
from energy_trading.domain.value_objects.quantities import EntityId
from energy_trading.domain.value_objects.time import UtcDateTime, to_utc
from energy_trading.ml.consumer_load.lag_24h_168h_chronological_split import (
    ConsumerLoadLag24h168hChronologicalFeatureSplit,
    split_consumer_load_lag_24h_168h_feature_rows_chronologically,
)
from energy_trading.ml.consumer_load.lag_24h_168h_features import (
    ConsumerLoadLag24h168hFeatureRow,
    build_consumer_load_lag_24h_168h_feature_rows,
)
from energy_trading.ml.consumer_load.lag_24h_168h_linear_regression import (
    ConsumerLoadLag24h168hLinearRegressionFit,
    fit_consumer_load_lag_24h_168h_linear_regression,
)
from energy_trading.ml.consumer_load.lag_24h_168h_linear_regression_evaluation import (
    ConsumerLoadLag24h168hLinearRegressionMAEResult,
    evaluate_consumer_load_lag_24h_168h_linear_regression_mae,
)
from energy_trading.ml.consumer_load.lag_24h_168h_linear_regression_prediction import (
    ConsumerLoadLag24h168hLinearRegressionPrediction,
    predict_consumer_load_lag_24h_168h_linear_regression,
)
from energy_trading.ml.consumer_load.previous_week_persistence_backtest import (
    PreviousWeekPersistenceBacktestCase,
    build_previous_week_persistence_case,
)
from energy_trading.ml.consumer_load.previous_week_persistence_evaluation import (
    PreviousWeekPersistenceMAEResult,
    evaluate_previous_week_persistence_mae,
)
from energy_trading.ml.consumer_load.synthetic_holdout import (
    SyntheticConsumerLoadObservation,
    SyntheticConsumerLoadTargetEvidence,
    qualify_synthetic_consumer_load_holdout,
)


@dataclass(frozen=True, slots=True)
class SyntheticConsumerLoadWeeklyExperimentResult:
    """Full roster and labeled artifacts, with scores restricted to common hours."""

    training_start: UtcDateTime
    evaluation_start: UtcDateTime
    fit_at: UtcDateTime
    truth_as_of: UtcDateTime
    evidence: tuple[SyntheticConsumerLoadTargetEvidence, ...]
    ols_training_count: int
    ols_fit: ConsumerLoadLag24h168hLinearRegressionFit
    weekly_cases: tuple[PreviousWeekPersistenceBacktestCase, ...]
    ols_predictions: tuple[ConsumerLoadLag24h168hLinearRegressionPrediction, ...]
    common_targets: tuple[UtcDateTime, ...]
    weekly_common_mae: PreviousWeekPersistenceMAEResult
    ols_common_mae: ConsumerLoadLag24h168hLinearRegressionMAEResult


def _finite(value: object) -> bool:
    return isinstance(value, float) and isfinite(value)


def _matches(value: object, expected: datetime) -> bool:
    return isinstance(value, datetime) and value.tzinfo is UTC and value == expected


def _weekly_case(
    target: SyntheticConsumerLoadTargetEvidence,
) -> PreviousWeekPersistenceBacktestCase:
    if target.lag_168h is None or target.actual is None:
        raise InvalidRequestError("Expected a qualified weekly pair.")
    case = build_previous_week_persistence_case(
        lag_168h=target.lag_168h.record, actual=target.actual.record
    )
    if (
        not isinstance(case, PreviousWeekPersistenceBacktestCase)
        or case.consumer_id != target.consumer_id
        or not _matches(case.target_timestamp, target.target_timestamp)
        or not _finite(case.actual_value_mw)
        or case.actual_value_mw != target.actual.record.value_mw
        or not _finite(case.predicted_value_mw)
        or case.predicted_value_mw != target.lag_168h.record.value_mw
    ):
        raise InvalidRequestError("Unexpected weekly persistence case.")
    return case


def _row(target: SyntheticConsumerLoadTargetEvidence) -> ConsumerLoadLag24h168hFeatureRow:
    if target.lag_168h is None or target.lag_24h is None or target.actual is None:
        raise InvalidRequestError("Expected a qualified two-feature triple.")
    history: tuple[ConsumptionRecord, ...] = (
        target.lag_168h.record,
        target.lag_24h.record,
        target.actual.record,
    )
    # The historical builder also subtracts a day from the weekly source key.
    try:
        rows = build_consumer_load_lag_24h_168h_feature_rows(history=history)
    except OverflowError:
        raise InvalidRequestError("Feature construction requires representable lags.") from None
    if not isinstance(rows, tuple) or len(rows) != 1:
        raise InvalidRequestError("Expected exactly one two-feature row.")
    row = rows[0]
    if (
        not isinstance(row, ConsumerLoadLag24h168hFeatureRow)
        or row.consumer_id != target.consumer_id
        or not _matches(row.target_timestamp, target.target_timestamp)
        or not all(_finite(v) for v in (row.lag_168h_mw, row.lag_24h_mw, row.target_value_mw))
        or row.lag_168h_mw != history[0].value_mw
        or row.lag_24h_mw != history[1].value_mw
        or row.target_value_mw != history[2].value_mw
    ):
        raise InvalidRequestError("Unexpected two-feature evidence.")
    return row


def _check_alignment(
    cases: tuple[PreviousWeekPersistenceBacktestCase, ...],
    predictions: tuple[ConsumerLoadLag24h168hLinearRegressionPrediction, ...],
    roster: tuple[UtcDateTime, ...],
) -> None:
    if not roster or len(cases) != len(roster) or len(predictions) != len(roster):
        raise InvalidRequestError("Expected a complete common evaluation cohort.")
    consumer = cases[0].consumer_id
    previous = None
    for case, prediction, at in zip(cases, predictions, roster, strict=True):
        if (
            case.consumer_id != consumer
            or prediction.consumer_id != consumer
            or case.target_timestamp != at
            or prediction.target_timestamp != at
            or (previous is not None and at <= previous)
            or case.actual_value_mw != prediction.actual_value_mw
        ):
            raise InvalidRequestError("Misaligned weekly comparison evidence.")
        previous = at


def run_synthetic_consumer_load_weekly_experiment(
    *,
    consumer_id: EntityId,
    observations: tuple[SyntheticConsumerLoadObservation, ...],
    training_start: UtcDateTime,
    evaluation_start: UtcDateTime,
    fit_at: UtcDateTime,
    truth_as_of: UtcDateTime,
) -> SyntheticConsumerLoadWeeklyExperimentResult:
    """Declare both populations before constructing artifacts or fitting OLS."""
    evidence = qualify_synthetic_consumer_load_holdout(
        consumer_id=consumer_id,
        observations=observations,
        training_start=training_start,
        evaluation_start=evaluation_start,
        fit_at=fit_at,
        truth_as_of=truth_as_of,
    )
    start, cutoff = to_utc(training_start), to_utc(evaluation_start)
    if (
        not isinstance(evidence, tuple)
        or len(evidence) != (cutoff - start) // timedelta(hours=1) + 24
    ):
        raise InvalidRequestError("Incomplete weekly qualification roster.")
    for i, target in enumerate(evidence):
        at = start + timedelta(hours=i)
        if (
            not isinstance(target, SyntheticConsumerLoadTargetEvidence)
            or target.consumer_id != consumer_id.strip()
            or not _matches(target.target_timestamp, at)
            or target.partition != ("training" if at < cutoff else "evaluation")
        ):
            raise InvalidRequestError("Unexpected weekly qualification target.")

    weekly = tuple(
        t
        for t in evidence
        if t.partition == "evaluation" and t.lag_168h is not None and t.actual is not None
    )
    training = tuple(
        t
        for t in evidence
        if t.partition == "training"
        and t.lag_24h is not None
        and t.lag_168h is not None
        and t.actual is not None
    )
    # Every scoreable two-feature target also qualifies for weekly persistence.
    positions = tuple(i for i, t in enumerate(weekly) if t.lag_24h is not None)
    evaluation = tuple(weekly[i] for i in positions)
    common = tuple(t.target_timestamp for t in evaluation)
    if not common:
        raise InvalidRequestError("Weekly comparison requires common evaluation evidence.")

    cases = tuple(_weekly_case(t) for t in weekly)
    train_rows = tuple(_row(t) for t in training)
    eval_rows = tuple(_row(t) for t in evaluation)
    split = split_consumer_load_lag_24h_168h_feature_rows_chronologically(
        rows=train_rows + eval_rows, cutoff=cutoff
    )
    if (
        not isinstance(split, ConsumerLoadLag24h168hChronologicalFeatureSplit)
        or split.training_rows != train_rows
        or split.evaluation_rows != eval_rows
    ):
        raise InvalidRequestError("Split disagrees with qualified two-feature partitions.")
    fit = fit_consumer_load_lag_24h_168h_linear_regression(training_rows=split.training_rows)
    if not isinstance(fit, ConsumerLoadLag24h168hLinearRegressionFit) or not all(
        _finite(v) for v in (fit.lag_24h_coefficient, fit.lag_168h_coefficient, fit.intercept_mw)
    ):
        raise InvalidRequestError("Invalid two-feature fit.")
    predictions = predict_consumer_load_lag_24h_168h_linear_regression(
        fit=fit, evaluation_rows=split.evaluation_rows
    )
    if not isinstance(predictions, tuple) or len(predictions) != len(eval_rows):
        raise InvalidRequestError("Incomplete two-feature predictions.")
    for row, prediction in zip(eval_rows, predictions, strict=True):
        if (
            not isinstance(prediction, ConsumerLoadLag24h168hLinearRegressionPrediction)
            or prediction.consumer_id != row.consumer_id
            or not _matches(prediction.target_timestamp, row.target_timestamp)
            or not _finite(prediction.actual_value_mw)
            or prediction.actual_value_mw != row.target_value_mw
            or not _finite(prediction.predicted_value_mw)
        ):
            raise InvalidRequestError("Invalid two-feature prediction.")

    aligned = tuple(cases[i] for i in positions)
    _check_alignment(aligned, predictions, common)
    weekly_score = evaluate_previous_week_persistence_mae(cases=aligned)
    ols_score = evaluate_consumer_load_lag_24h_168h_linear_regression_mae(predictions=predictions)
    if not isinstance(weekly_score, PreviousWeekPersistenceMAEResult) or not isinstance(
        ols_score, ConsumerLoadLag24h168hLinearRegressionMAEResult
    ):
        raise InvalidRequestError("Unexpected weekly comparison scores.")
    for score in (weekly_score, ols_score):
        if (
            type(score.case_count) is not int
            or score.case_count != len(common)
            or not _finite(score.mae_mw)
            or score.mae_mw < 0
        ):
            raise InvalidRequestError("Invalid weekly comparison score.")
    return SyntheticConsumerLoadWeeklyExperimentResult(
        training_start=start,
        evaluation_start=cutoff,
        fit_at=to_utc(fit_at),
        truth_as_of=to_utc(truth_as_of),
        evidence=evidence,
        ols_training_count=len(training),
        ols_fit=fit,
        weekly_cases=cases,
        ols_predictions=predictions,
        common_targets=common,
        weekly_common_mae=weekly_score,
        ols_common_mae=ols_score,
    )
