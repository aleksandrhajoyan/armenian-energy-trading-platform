"""Offline consumer load experiment acceptance and leakage checks."""

import json
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib import reload
from math import isfinite
from unittest.mock import Mock

import pytest

from energy_trading.application.errors import InvalidRequestError
from energy_trading.ml.consumer_load import synthetic_experiment as experiment
from energy_trading.ml.consumer_load.chronological_feature_split import (
    split_consumer_load_feature_rows_chronologically,
)
from energy_trading.ml.consumer_load.lag_24h_168h_features import (
    build_consumer_load_lag_24h_168h_feature_rows,
)
from energy_trading.ml.consumer_load.lag_24h_168h_linear_regression_prediction import (
    ConsumerLoadLag24h168hLinearRegressionPrediction,
)
from energy_trading.ml.consumer_load.lag_24h_linear_regression_prediction import (
    ConsumerLoadLag24hLinearRegressionPrediction,
)
from energy_trading.ml.consumer_load.previous_day_persistence_backtest import (
    PreviousDayPersistenceBacktestCase,
)
from energy_trading.ml.consumer_load.synthetic_holdout import SyntheticConsumerLoadObservation
from tests.unit.ml.consumer_load.test_synthetic_holdout import _history, _observation

START = datetime(2026, 1, 8, tzinfo=UTC)
DAY = datetime(2026, 1, 15, tzinfo=UTC)
FIT = datetime(2026, 1, 14, 23, 20, tzinfo=UTC)
ISSUE = datetime(2026, 1, 14, 23, 30, tzinfo=UTC)
TRUTH = datetime(2026, 1, 16, tzinfo=UTC)
HOUR = timedelta(hours=1)


def _run(
    observations: tuple[SyntheticConsumerLoadObservation, ...],
) -> experiment.SyntheticConsumerLoadExperimentResult:
    return experiment.run_synthetic_consumer_load_experiment(
        consumer_id="synthetic-load",
        observations=observations,
        training_start=START,
        evaluation_start=DAY,
        fit_at=FIT,
        truth_as_of=TRUTH,
    )


def _outputs(
    result: experiment.SyntheticConsumerLoadExperimentResult,
) -> tuple[
    tuple[
        PreviousDayPersistenceBacktestCase
        | ConsumerLoadLag24hLinearRegressionPrediction
        | ConsumerLoadLag24h168hLinearRegressionPrediction,
        ...,
    ],
    ...,
]:
    return result.persistence_cases, result.daily_predictions, result.weekly_predictions


def test_complete_experiment_preserves_the_declared_holdout() -> None:
    observations = _history()
    result = _run(observations)
    assert (result.training_start, result.evaluation_start) == (START, DAY)
    assert (result.fit_at, result.truth_as_of) == (FIT, TRUTH)
    assert len(result.evidence) == 192
    assert all(not row.exclusion_reasons for row in result.evidence)
    assert result.daily_training_count == result.weekly_training_count == 168
    targets = tuple(DAY + h * HOUR for h in range(24))
    assert result.common_targets == targets
    assert result.comparison.case_count == 24
    for score in (
        result.comparison.persistence_mae_mw,
        result.comparison.lag_24h_mae_mw,
        result.comparison.lag_24h_168h_mae_mw,
    ):
        assert isfinite(score) and score >= 0
    for artifacts in _outputs(result):
        assert tuple(p.target_timestamp for p in artifacts) == targets
        for p, obs in zip(artifacts, observations[-24:], strict=True):
            assert p.consumer_id == "synthetic-load"
            assert p.actual_value_mw == obs.record.value_mw
            assert isfinite(p.predicted_value_mw)
    assert not hasattr(result, "__dict__")
    for field in ("evidence", "daily_predictions", "weekly_predictions", "common_targets"):
        with pytest.raises(FrozenInstanceError):
            setattr(result, field, ())
    assert result == _run(observations)


def _without(index: int) -> tuple[SyntheticConsumerLoadObservation, ...]:
    history = _history()
    return history[:index] + history[index + 1 :]


def _delayed(index: int, at: datetime) -> tuple[SyntheticConsumerLoadObservation, ...]:
    history = list(_history())
    history[index] = replace(history[index], available_at=at)
    return tuple(history)


def test_missing_context_separates_training_populations() -> None:
    result = _run(_without(0))
    assert (result.daily_training_count, result.weekly_training_count) == (168, 167)
    assert result.evidence[0].exclusion_reasons == ("missing_168h_lag",)
    assert result.comparison.case_count == 24


def test_missing_weekly_input_preserves_daily_evaluation() -> None:
    result = _run(_without(168))
    assert len(result.persistence_cases) == len(result.daily_predictions) == 24
    assert len(result.weekly_predictions) == result.comparison.case_count == 23
    assert result.common_targets == tuple(DAY + h * HOUR for h in range(1, 24))
    assert result.evidence[168].exclusion_reasons == ("missing_168h_lag",)


@pytest.mark.parametrize(
    ("index", "at", "reason"),
    [
        (312, None, "missing_24h_lag"),
        (312, ISSUE, "late_24h_lag"),
        (336, None, "missing_actual"),
        (336, TRUTH + timedelta(microseconds=1), "evaluation_actual_unavailable"),
    ],
)
def test_missing_or_late_evidence_stays_visible(
    index: int, at: datetime | None, reason: str
) -> None:
    result = _run(_without(index) if at is None else _delayed(index, at))
    first = result.evidence[168]
    assert first.exclusion_reasons == (reason,)
    assert first.lag_168h is not None
    assert (first.lag_24h is None) == (index == 312)
    assert (first.actual is None) == (index == 336)
    assert len(result.persistence_cases) == len(result.daily_predictions) == 23
    assert len(result.weekly_predictions) == result.comparison.case_count == 23
    assert DAY not in result.common_targets


def test_at_fit_label_can_still_be_a_daily_input_at_issue() -> None:
    result = _run(_delayed(335, FIT))
    assert result.evidence[167].exclusion_reasons == ("training_actual_unavailable",)
    assert result.daily_training_count == result.weekly_training_count == 167
    assert result.evidence[-1].lag_24h is not None
    assert result.comparison.case_count == 24


def test_truth_at_cutoff_is_included() -> None:
    result = _run(_delayed(336, TRUTH))
    assert result.evidence[168].actual is not None
    assert result.comparison.case_count == 24


def test_late_daily_role_cannot_be_restored_by_eligible_weekly_or_label_role() -> None:
    result = _run(_delayed(168, START + 25 * HOUR))
    assert result.evidence[0].actual is not None
    assert result.evidence[24].exclusion_reasons == ("late_24h_lag",)
    assert result.evidence[168].lag_168h is not None
    assert result.daily_training_count == result.weekly_training_count == 167
    assert result.comparison.case_count == 24


def _small_history(
    daily: tuple[float, ...] = (1.0, 2.0, 3.0),
    weekly: tuple[float, ...] = (1.0, 2.0, 1.0),
) -> tuple[SyntheticConsumerLoadObservation, ...]:
    # Jan 7 inputs arrive too late for Jan 8 but in time for Jan 14.
    return tuple(
        _observation(
            DAY - days * 24 * HOUR + h * HOUR, mw=mw, available_at=START if days == 8 else None
        )
        for days, values in (
            (8, weekly),
            (7, (1.0,)),
            (2, daily),
            (1, (4.0, 2.0, 0.0)),
            (0, (1.0,)),
        )
        for h, mw in enumerate(values)
    )


def test_negative_finite_evaluation_predictions_are_retained_and_scored() -> None:
    result = _run(_small_history())
    assert result.daily_predictions[0].predicted_value_mw == pytest.approx(-2.0)
    assert result.weekly_predictions[0].predicted_value_mw == pytest.approx(-2.0)
    assert result.comparison.lag_24h_mae_mw == pytest.approx(3.0)
    assert result.comparison.lag_24h_168h_mae_mw == pytest.approx(3.0)


def test_unusable_cohorts_do_not_fall_back() -> None:
    for history, message in (
        ((), "common"),
        (_history()[:168] + _history()[192:], "common"),
        (_small_history(daily=(1.0,)), "at least two"),
        (_small_history(weekly=(1.0, 2.0)), "at least three"),
        (_small_history(daily=(2.0, 2.0, 2.0)), "variance"),
        (_small_history(weekly=(1.0, 2.0, 3.0)), "full-rank"),
        (_small_history(daily=(0.0, 2.0**514, 1.0)), "finite fitted"),
    ):
        with pytest.raises(InvalidRequestError, match=message):
            _run(history)


def test_real_persistence_total_overflow_rejects_comparison() -> None:
    history = _history()
    huge = tuple(_observation(DAY + h * HOUR, mw=2.0**1023) for h in (0, 1))
    with pytest.raises(InvalidRequestError, match="persistence MAE evaluation requires a finite"):
        _run(history[:336] + huge + history[338:])


def test_evaluation_labels_cannot_affect_fits_or_predictions() -> None:
    history = _history()
    changed = history[:336] + tuple(
        _observation(o.record.timestamp, mw=90.0) for o in history[336:]
    )
    before, after = _run(history), _run(changed)
    assert before.daily_fit == after.daily_fit
    assert before.weekly_fit == after.weekly_fit
    assert before.evidence[:168] == after.evidence[:168]
    assert before.common_targets == after.common_targets
    for old, new in zip(before.evidence[168:], after.evidence[168:], strict=True):
        assert (old.lag_24h, old.lag_168h) == (new.lag_24h, new.lag_168h)
    for a, b in zip(_outputs(before), _outputs(after), strict=True):
        for first, second in zip(a, b, strict=True):
            assert first.predicted_value_mw == second.predicted_value_mw
            assert first.actual_value_mw != second.actual_value_mw


def test_earliest_qualified_weekly_key_cannot_leak_builder_underflow() -> None:
    delta = START - datetime(1, 1, 8, tzinfo=UTC)
    history = tuple(
        _observation(o.record.timestamp - delta, mw=o.record.value_mw) for o in _history()
    )
    with pytest.raises(InvalidRequestError, match="representable") as caught:
        experiment.run_synthetic_consumer_load_experiment(
            consumer_id="synthetic-load",
            observations=history,
            training_start=START - delta,
            evaluation_start=DAY - delta,
            fit_at=FIT - delta,
            truth_as_of=TRUTH - delta,
        )
    assert "synthetic-load" not in str(caught.value)


@pytest.mark.parametrize("defect", ["missing", "label", "time", "identity", "infinite"])
def test_even_daily_only_prediction_corruption_rejects_run_before_scoring(
    monkeypatch: pytest.MonkeyPatch, defect: str
) -> None:
    history = _without(168)
    predictions = _run(history).daily_predictions
    first = predictions[0]
    corrupted = {
        "missing": predictions[:-1],
        "label": (replace(first, actual_value_mw=90.0), *predictions[1:]),
        "time": (replace(first, target_timestamp=DAY - HOUR), *predictions[1:]),
        "identity": (replace(first, consumer_id="other"), *predictions[1:]),
        "infinite": (replace(first, predicted_value_mw=float("inf")), *predictions[1:]),
    }
    monkeypatch.setattr(
        experiment,
        "predict_consumer_load_lag_24h_linear_regression",
        Mock(return_value=corrupted[defect]),
    )
    compare = Mock()
    monkeypatch.setattr(
        experiment, "compare_consumer_load_persistence_vs_lag_24h_vs_lag_24h_168h_ols_mae", compare
    )
    with pytest.raises(InvalidRequestError):
        _run(history)
    compare.assert_not_called()


@pytest.mark.parametrize(
    "name",
    [
        "build_previous_day_persistence_backtest_cases",
        "build_consumer_load_lag_24h_feature_rows",
        "build_consumer_load_lag_24h_168h_feature_rows",
        "predict_consumer_load_lag_24h_168h_linear_regression",
    ],
)
def test_missing_construction_or_output_is_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr(experiment, name, Mock(return_value=()))
    with pytest.raises(InvalidRequestError):
        _run(_history())


def test_calls_are_bounded_and_histories_are_target_specific(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {}
    for name in (
        "qualify_synthetic_consumer_load_holdout",
        "split_consumer_load_feature_rows_chronologically",
        "split_consumer_load_lag_24h_168h_feature_rows_chronologically",
        "fit_consumer_load_lag_24h_linear_regression",
        "fit_consumer_load_lag_24h_168h_linear_regression",
        "predict_consumer_load_lag_24h_linear_regression",
        "predict_consumer_load_lag_24h_168h_linear_regression",
        "compare_consumer_load_persistence_vs_lag_24h_vs_lag_24h_168h_ols_mae",
        "build_previous_day_persistence_backtest_cases",
        "build_consumer_load_lag_24h_feature_rows",
        "build_consumer_load_lag_24h_168h_feature_rows",
    ):
        calls[name] = Mock(wraps=getattr(experiment, name))
        monkeypatch.setattr(experiment, name, calls[name])
    result = _run(_history())
    for name, spy in calls.items():
        if not name.startswith("build_"):
            spy.assert_called_once()
            continue
        roster = result.evidence[168:] if "persistence" in name else result.evidence
        for call, t in zip(spy.call_args_list, roster, strict=True):
            assert t.actual and t.lag_24h and t.lag_168h
            pair = (t.lag_24h.record, t.actual.record)
            assert call.kwargs["history"] == (
                (t.lag_168h.record, *pair) if "168h" in name else pair
            )


def test_v1_matches_the_historical_fixture_and_fingerprint() -> None:
    from scripts import run_synthetic_consumer_load_experiment as runner

    observations = runner.build_observations()
    assert len(observations) == 360
    assert observations == _history()
    raw = runner.fingerprint_input(observations)
    assert len(raw) == 35281
    assert (
        sha256(raw).hexdigest()
        == "207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c"
    )


def test_runner_is_import_safe_and_reproducible(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import run_synthetic_consumer_load_experiment as runner

    spy = Mock(wraps=experiment.run_synthetic_consumer_load_experiment)
    monkeypatch.setattr(runner, "run_synthetic_consumer_load_experiment", spy)
    with monkeypatch.context() as scoped:
        scoped.setattr(experiment, "run_synthetic_consumer_load_experiment", spy)
        reload(runner)
    spy.assert_not_called()
    assert capsys.readouterr() == ("", "")
    assert runner.main() == 0
    spy.assert_called_once()
    first = capsys.readouterr()
    assert first.err == ""
    assert runner.main() == 0
    assert capsys.readouterr() == first
    report = json.loads(first.out)
    assert report["experiment_id"] == "EXP-20261223-01"
    assert report["synthetic_only"] is True
    assert report["dataset"]["id"] == "synthetic-consumer-load-hourly"
    assert report["dataset"]["version"] == "v1"
    assert (
        report["dataset"]["sha256"]
        == "207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c"
    )
    assert report["dataset"]["observations"] == 360
    assert report["schedule"] == {
        "training_start": START.isoformat(),
        "evaluation_start": DAY.isoformat(),
        "evaluation_end": TRUTH.isoformat(),
        "fit_at": FIT.isoformat(),
        "evaluation_issue": ISSUE.isoformat(),
        "truth_as_of": TRUTH.isoformat(),
    }
    assert report["training_counts"] == {"lag_24h": 168, "lag_24h_168h": 168}
    assert report["exclusions_by_reason"] == {}
    assert len(report["training"]) == 168
    assert len(report["evaluation"]) == 24
    assert report["comparison"]["case_count"] == 24
    for name in ("persistence", "lag_24h", "lag_24h_168h"):
        assert report["coverage"][name] == {
            "intended": 24,
            "eligible_inputs": 24,
            "eligible_truth": 24,
            "scoreable": 24,
            "produced": 24,
            "common": 24,
        }
        for h, row in enumerate(report["evaluation"]):
            assert row["target_timestamp"] == (DAY + h * HOUR).isoformat()
            assert row["issue_at"] == ISSUE.isoformat()
            assert row["common"]
            assert row["absolute_error_mw"][name] == abs(
                row["actual_mw"] - row["predicted_mw"][name]
            )


@pytest.mark.parametrize("failure", ["identity", "execution", "incomplete"])
def test_runner_rejects_failures_without_partial_json(
    failure: str, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import run_synthetic_consumer_load_experiment as runner

    spy = Mock(side_effect=InvalidRequestError("sensitive"))
    if failure == "identity":
        monkeypatch.setattr(runner, "build_observations", lambda: _without(0))
    if failure == "incomplete":
        spy = Mock(return_value=_run(_without(336)))
    monkeypatch.setattr(runner, "run_synthetic_consumer_load_experiment", spy)
    assert runner.main() != 0
    out, err = capsys.readouterr()
    assert not out and err and "sensitive" not in err and "Traceback" not in err
    assert spy.call_count == (0 if failure == "identity" else 1)


def test_partial_report_distinguishes_input_and_truth_coverage() -> None:
    from scripts import run_synthetic_consumer_load_experiment as runner

    result = _run(_without(336))
    rows = runner.evaluation_rows(result)
    assert rows[0]["actual_mw"] is None
    assert rows[0]["exclusion_reasons"] == ("missing_actual",)
    assert rows[0]["common"] is False
    for coverage in runner.coverage(result).values():
        assert coverage["eligible_inputs"] == 24
        assert coverage["eligible_truth"] == coverage["scoreable"] == coverage["produced"] == 23
        assert rows[0]["predicted_mw"] == dict.fromkeys(runner.coverage(result))
        assert rows[0]["absolute_error_mw"] == dict.fromkeys(runner.coverage(result))


def test_split_cannot_move_evaluation_rows_into_training(monkeypatch: pytest.MonkeyPatch) -> None:
    split = split_consumer_load_feature_rows_chronologically
    history = _history()
    spy = Mock(wraps=split)
    monkeypatch.setattr(experiment, "split_consumer_load_feature_rows_chronologically", spy)
    _run(history)
    original = split(**spy.call_args.kwargs)
    spy.return_value = replace(
        original,
        training_rows=original.training_rows + original.evaluation_rows[:1],
        evaluation_rows=original.evaluation_rows[1:],
    )
    with pytest.raises(InvalidRequestError, match="split"):
        _run(history)


def test_builder_cannot_swap_qualified_lag_values(monkeypatch: pytest.MonkeyPatch) -> None:
    history = _history()
    (row,) = build_consumer_load_lag_24h_168h_feature_rows(
        history=(history[0].record, history[144].record, history[168].record)
    )
    swapped = replace(row, lag_24h_mw=row.lag_168h_mw, lag_168h_mw=row.lag_24h_mw)
    monkeypatch.setattr(
        experiment, "build_consumer_load_lag_24h_168h_feature_rows", Mock(return_value=(swapped,))
    )
    with pytest.raises(InvalidRequestError, match="two-feature"):
        _run(history)
