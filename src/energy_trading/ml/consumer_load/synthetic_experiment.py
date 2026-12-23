"""Compose the offline ADR-277 comparison from individually authorized observations."""

from dataclasses import dataclass
from math import isfinite

from energy_trading.application.errors import InvalidRequestError
from energy_trading.domain.models.observations import ConsumptionRecord
from energy_trading.domain.value_objects.quantities import EntityId
from energy_trading.domain.value_objects.time import UtcDateTime, to_utc
from energy_trading.ml.consumer_load.chronological_feature_split import (
    split_consumer_load_feature_rows_chronologically,
)
from energy_trading.ml.consumer_load.lag_24h_168h_chronological_split import (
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
from energy_trading.ml.consumer_load.lag_24h_168h_linear_regression_prediction import (
    ConsumerLoadLag24h168hLinearRegressionPrediction,
    predict_consumer_load_lag_24h_168h_linear_regression,
)
from energy_trading.ml.consumer_load.lag_24h_features import (
    ConsumerLoadLag24hFeatureRow,
    build_consumer_load_lag_24h_feature_rows,
)
from energy_trading.ml.consumer_load.lag_24h_linear_regression import (
    ConsumerLoadLag24hLinearRegressionFit,
    fit_consumer_load_lag_24h_linear_regression,
)
from energy_trading.ml.consumer_load.lag_24h_linear_regression_prediction import (
    ConsumerLoadLag24hLinearRegressionPrediction,
    predict_consumer_load_lag_24h_linear_regression,
)
from energy_trading.ml.consumer_load.persistence_vs_lag_24h_vs_lag_24h_168h_ols_comparison import (
    ConsumerLoadPersistenceVsLag24hVsLag24h168hOLSMAEComparison,
    compare_consumer_load_persistence_vs_lag_24h_vs_lag_24h_168h_ols_mae,
)
from energy_trading.ml.consumer_load.previous_day_persistence_backtest import (
    PreviousDayPersistenceBacktestCase,
    build_previous_day_persistence_backtest_cases,
)
from energy_trading.ml.consumer_load.synthetic_holdout import (
    SyntheticConsumerLoadObservation,
    SyntheticConsumerLoadTargetEvidence,
    qualify_synthetic_consumer_load_holdout,
)


@dataclass(frozen=True, slots=True)
class SyntheticConsumerLoadExperimentResult:
    """Preserve the intended roster and all labeled outputs, including daily-only cases."""

    training_start: UtcDateTime
    evaluation_start: UtcDateTime
    fit_at: UtcDateTime
    truth_as_of: UtcDateTime
    evidence: tuple[SyntheticConsumerLoadTargetEvidence, ...]
    daily_training_count: int
    weekly_training_count: int
    daily_fit: ConsumerLoadLag24hLinearRegressionFit
    weekly_fit: ConsumerLoadLag24h168hLinearRegressionFit
    persistence_cases: tuple[PreviousDayPersistenceBacktestCase, ...]
    daily_predictions: tuple[ConsumerLoadLag24hLinearRegressionPrediction, ...]
    weekly_predictions: tuple[ConsumerLoadLag24h168hLinearRegressionPrediction, ...]
    common_targets: tuple[UtcDateTime, ...]
    comparison: ConsumerLoadPersistenceVsLag24hVsLag24h168hOLSMAEComparison


def _pair(
    target: SyntheticConsumerLoadTargetEvidence,
) -> tuple[ConsumptionRecord, ConsumptionRecord]:
    if target.lag_24h is None or target.actual is None:
        raise InvalidRequestError("Synthetic construction requires a qualified pair.")
    return target.lag_24h.record, target.actual.record


def _daily_row(target: SyntheticConsumerLoadTargetEvidence) -> ConsumerLoadLag24hFeatureRow:
    daily, actual = _pair(target)
    rows = build_consumer_load_lag_24h_feature_rows(history=(daily, actual))
    if len(rows) != 1 or (
        rows[0].consumer_id != target.consumer_id
        or rows[0].target_timestamp != target.target_timestamp
        or rows[0].target_value_mw != actual.value_mw
        or rows[0].lag_24h_mw != daily.value_mw
    ):
        raise InvalidRequestError("Unexpected synthetic daily feature evidence.")
    return rows[0]


def _weekly_row(target: SyntheticConsumerLoadTargetEvidence) -> ConsumerLoadLag24h168hFeatureRow:
    if target.lag_168h is None:
        raise InvalidRequestError("Synthetic construction requires a qualified weekly lag.")
    weekly = target.lag_168h.record
    daily, actual = _pair(target)
    # The builder also tries subtracting a day from the weekly key itself.
    try:
        rows = build_consumer_load_lag_24h_168h_feature_rows(history=(weekly, daily, actual))
    except OverflowError:
        raise InvalidRequestError(
            "Synthetic history requires representable builder lags."
        ) from None
    if len(rows) != 1 or (
        rows[0].consumer_id != target.consumer_id
        or rows[0].target_timestamp != target.target_timestamp
        or rows[0].target_value_mw != actual.value_mw
        or rows[0].lag_24h_mw != daily.value_mw
        or rows[0].lag_168h_mw != weekly.value_mw
    ):
        raise InvalidRequestError("Unexpected synthetic two-feature evidence.")
    return rows[0]


def _persistence_case(
    target: SyntheticConsumerLoadTargetEvidence,
) -> PreviousDayPersistenceBacktestCase:
    daily, actual = _pair(target)
    cases = build_previous_day_persistence_backtest_cases(history=(daily, actual))
    if len(cases) != 1 or (
        cases[0].consumer_id != target.consumer_id
        or cases[0].target_timestamp != target.target_timestamp
        or cases[0].actual_value_mw != actual.value_mw
        or cases[0].predicted_value_mw != daily.value_mw
    ):
        raise InvalidRequestError("Unexpected synthetic persistence evidence.")
    return cases[0]


def _check_predictions(
    targets: tuple[SyntheticConsumerLoadTargetEvidence, ...],
    predictions: tuple[
        ConsumerLoadLag24hLinearRegressionPrediction
        | ConsumerLoadLag24h168hLinearRegressionPrediction,
        ...,
    ],
) -> None:
    if not isinstance(predictions, tuple) or len(predictions) != len(targets):
        raise InvalidRequestError("Incomplete synthetic evaluation predictions.")
    for target, prediction in zip(targets, predictions, strict=True):
        if (
            target.actual is None
            or prediction.consumer_id != target.consumer_id
            or prediction.target_timestamp != target.target_timestamp
            or prediction.actual_value_mw != target.actual.record.value_mw
            or not isfinite(prediction.predicted_value_mw)
        ):
            raise InvalidRequestError("Unexpected synthetic evaluation prediction.")


def run_synthetic_consumer_load_experiment(
    *,
    consumer_id: EntityId,
    observations: tuple[SyntheticConsumerLoadObservation, ...],
    training_start: UtcDateTime,
    evaluation_start: UtcDateTime,
    fit_at: UtcDateTime,
    truth_as_of: UtcDateTime,
) -> SyntheticConsumerLoadExperimentResult:
    """Qualify once, train independently and score only the predeclared common targets."""
    evidence = qualify_synthetic_consumer_load_holdout(
        consumer_id=consumer_id,
        observations=observations,
        training_start=training_start,
        evaluation_start=evaluation_start,
        fit_at=fit_at,
        truth_as_of=truth_as_of,
    )
    daily = tuple(t for t in evidence if t.lag_24h is not None and t.actual is not None)
    weekly = tuple(t for t in daily if t.lag_168h is not None)
    daily_train = tuple(t for t in daily if t.partition == "training")
    weekly_train = tuple(t for t in weekly if t.partition == "training")
    daily_eval = tuple(t for t in daily if t.partition == "evaluation")
    weekly_eval = tuple(t for t in weekly if t.partition == "evaluation")
    # Every labeled two-feature evaluation target also qualifies for both daily methods.
    common = tuple(i for i, t in enumerate(daily_eval) if t.lag_168h is not None)
    common_targets = tuple(t.target_timestamp for t in weekly_eval)
    if not common:
        raise InvalidRequestError("Synthetic comparison requires common evaluation evidence.")

    daily_rows = tuple(_daily_row(t) for t in daily)
    weekly_rows = tuple(_weekly_row(t) for t in weekly)
    cases = tuple(_persistence_case(t) for t in daily_eval)
    cutoff = to_utc(evaluation_start)
    daily_split = split_consumer_load_feature_rows_chronologically(rows=daily_rows, cutoff=cutoff)
    weekly_split = split_consumer_load_lag_24h_168h_feature_rows_chronologically(
        rows=weekly_rows, cutoff=cutoff
    )
    if (
        daily_split.training_rows != daily_rows[: len(daily_train)]
        or daily_split.evaluation_rows != daily_rows[len(daily_train) :]
        or weekly_split.training_rows != weekly_rows[: len(weekly_train)]
        or weekly_split.evaluation_rows != weekly_rows[len(weekly_train) :]
    ):
        raise InvalidRequestError("Synthetic split disagrees with qualified partitions.")

    daily_fit = fit_consumer_load_lag_24h_linear_regression(training_rows=daily_split.training_rows)
    weekly_fit = fit_consumer_load_lag_24h_168h_linear_regression(
        training_rows=weekly_split.training_rows
    )
    daily_predictions = predict_consumer_load_lag_24h_linear_regression(
        fit=daily_fit, evaluation_rows=daily_split.evaluation_rows
    )
    weekly_predictions = predict_consumer_load_lag_24h_168h_linear_regression(
        fit=weekly_fit, evaluation_rows=weekly_split.evaluation_rows
    )
    _check_predictions(daily_eval, daily_predictions)
    _check_predictions(weekly_eval, weekly_predictions)
    comparison = compare_consumer_load_persistence_vs_lag_24h_vs_lag_24h_168h_ols_mae(
        persistence_cases=tuple(cases[i] for i in common),
        lag_24h_predictions=tuple(daily_predictions[i] for i in common),
        lag_24h_168h_predictions=weekly_predictions,
    )
    if comparison.case_count != len(common_targets) or not all(
        isfinite(score) and score >= 0
        for score in (
            comparison.persistence_mae_mw,
            comparison.lag_24h_mae_mw,
            comparison.lag_24h_168h_mae_mw,
        )
    ):
        raise InvalidRequestError("Invalid synthetic comparison evidence.")
    return SyntheticConsumerLoadExperimentResult(
        training_start=to_utc(training_start),
        evaluation_start=cutoff,
        fit_at=to_utc(fit_at),
        truth_as_of=to_utc(truth_as_of),
        evidence=evidence,
        daily_training_count=len(daily_train),
        weekly_training_count=len(weekly_train),
        daily_fit=daily_fit,
        weekly_fit=weekly_fit,
        persistence_cases=cases,
        daily_predictions=daily_predictions,
        weekly_predictions=weekly_predictions,
        common_targets=common_targets,
        comparison=comparison,
    )
