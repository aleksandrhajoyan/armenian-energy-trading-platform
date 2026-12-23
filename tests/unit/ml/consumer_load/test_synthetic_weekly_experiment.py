"""ADR-278 weekly and two-feature OLS comparison witnesses."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from energy_trading.application.errors import InvalidRequestError
from energy_trading.ml.consumer_load import synthetic_weekly_experiment as experiment
from energy_trading.ml.consumer_load.synthetic_holdout import SyntheticConsumerLoadObservation
from tests.unit.ml.consumer_load.test_synthetic_holdout import _history, _observation

START = datetime(2026, 1, 8, tzinfo=UTC)
DAY = datetime(2026, 1, 15, tzinfo=UTC)
FIT = datetime(2026, 1, 14, 23, 20, tzinfo=UTC)
ISSUE = datetime(2026, 1, 14, 23, 30, tzinfo=UTC)
TRUTH = datetime(2026, 1, 16, tzinfo=UTC)
HOUR = timedelta(hours=1)
TARGETS = tuple(DAY + i * HOUR for i in range(24))


def _run(
    observations: tuple[SyntheticConsumerLoadObservation, ...], delta: timedelta = timedelta()
) -> experiment.SyntheticConsumerLoadWeeklyExperimentResult:
    return experiment.run_synthetic_consumer_load_weekly_experiment(
        consumer_id="synthetic-load",
        observations=observations,
        training_start=START - delta,
        evaluation_start=DAY - delta,
        fit_at=FIT - delta,
        truth_as_of=TRUTH - delta,
    )


def _change(index: int, at: datetime | None = None) -> tuple[SyntheticConsumerLoadObservation, ...]:
    history = list(_history())
    if at is None:
        history.pop(index)
    else:
        history[index] = replace(history[index], available_at=at)
    return tuple(history)


def test_weekly_only_case_survives_but_is_never_scored(monkeypatch: pytest.MonkeyPatch) -> None:
    from energy_trading.ml.consumer_load.previous_week_persistence_evaluation import (
        evaluate_previous_week_persistence_mae,
    )

    score = Mock(wraps=evaluate_previous_week_persistence_mae)
    monkeypatch.setattr(experiment, "evaluate_previous_week_persistence_mae", score)
    result = _run(_change(312))
    assert len(result.weekly_cases) == 24
    assert len(result.ols_predictions) == 23
    assert result.weekly_cases[0].target_timestamp == DAY
    assert result.evidence[168].exclusion_reasons == ("missing_24h_lag",)
    assert result.common_targets == TARGETS[1:]
    assert result.weekly_common_mae.case_count == result.ols_common_mae.case_count == 23
    score.assert_called_once_with(cases=result.weekly_cases[1:])


def test_complete_and_bounded_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    names = [
        "qualify_synthetic_consumer_load_holdout",
        "build_previous_week_persistence_case",
        "build_consumer_load_lag_24h_168h_feature_rows",
        "split_consumer_load_lag_24h_168h_feature_rows_chronologically",
        "fit_consumer_load_lag_24h_168h_linear_regression",
        "predict_consumer_load_lag_24h_168h_linear_regression",
        "evaluate_previous_week_persistence_mae",
        "evaluate_consumer_load_lag_24h_168h_linear_regression_mae",
    ]
    calls = {n: Mock(wraps=getattr(experiment, n)) for n in names}
    for n, spy in calls.items():
        monkeypatch.setattr(experiment, n, spy)
    history = _history()
    result = _run(history)
    assert (result.training_start, result.evaluation_start, result.fit_at, result.truth_as_of) == (
        START,
        DAY,
        FIT,
        TRUTH,
    )
    assert len(result.evidence) == 192 and result.ols_training_count == 168
    assert result.common_targets == TARGETS
    assert result.weekly_common_mae.case_count == result.ols_common_mae.case_count == 24
    for n, spy in calls.items():
        if not n.startswith("build_"):
            spy.assert_called_once()
    pairs = calls[names[1]].call_args_list
    triples = calls[names[2]].call_args_list
    for i, (call, t) in enumerate(zip(triples, result.evidence, strict=True)):
        assert not t.exclusion_reasons
        assert call.kwargs == {
            "history": (history[i].record, history[i + 144].record, history[i + 168].record)
        }
    for i, (call, case, pred) in enumerate(
        zip(pairs, result.weekly_cases, result.ols_predictions, strict=True)
    ):
        source, truth = history[168 + i].record, history[336 + i].record
        assert call.kwargs == {"lag_168h": source, "actual": truth}
        assert case.target_timestamp == pred.target_timestamp == TARGETS[i]
        assert case.predicted_value_mw == source.value_mw
        assert case.actual_value_mw == pred.actual_value_mw == truth.value_mw
    assert len(pairs) == 24
    assert (
        calls[names[4]].call_args.kwargs["training_rows"]
        == calls[names[3]].call_args.kwargs["rows"][:168]
    )
    assert calls[names[-1]].call_args.kwargs["predictions"] == result.ols_predictions
    assert result == _run(tuple(reversed(history)))


@pytest.mark.parametrize(
    ("index", "at", "reason"),
    [
        (168, None, "missing_168h_lag"),
        (168, ISSUE, "late_168h_lag"),
        (168, ISSUE + HOUR, "late_168h_lag"),
        (336, None, "missing_actual"),
        (336, TRUTH + timedelta(microseconds=1), "evaluation_actual_unavailable"),
    ],
)
def test_missing_roles(index: int, at: datetime | None, reason: str) -> None:
    result = _run(_change(index, at))
    first = result.evidence[168]
    assert len(result.evidence) == 192 and first.exclusion_reasons == (reason,)
    assert first.lag_24h is not None
    assert (first.lag_168h is None) == (index == 168)
    assert (first.actual is None) == (index == 336)
    assert len(result.weekly_cases) == len(result.ols_predictions) == 23
    assert result.common_targets == TARGETS[1:]


@pytest.mark.parametrize("at", [FIT, ISSUE - timedelta(microseconds=1)])
def test_late_training_actual_still_timely_weekly_input(at: datetime) -> None:
    result = _run(_change(168, at))
    assert result.evidence[0].exclusion_reasons == ("training_actual_unavailable",)
    assert result.evidence[168].lag_168h == _change(168, at)[168]
    assert result.common_targets == TARGETS
    assert result.ols_training_count == 166


def test_truth_cutoff_inclusive_and_no_leakage() -> None:
    history = _change(336, TRUTH)
    original = _run(history)
    updated = _run(
        history[:336]
        + tuple(
            _observation(o.record.timestamp, mw=0.0, available_at=o.available_at)
            for o in history[336:]
        )
    )
    assert updated.ols_fit == original.ols_fit
    assert updated.evidence[:168] == original.evidence[:168]
    assert updated.common_targets == original.common_targets == TARGETS
    for a, b in zip(original.weekly_cases, updated.weekly_cases, strict=True):
        assert a.predicted_value_mw == b.predicted_value_mw
        assert a.actual_value_mw != b.actual_value_mw == 0
    for p, q in zip(original.ols_predictions, updated.ols_predictions, strict=True):
        assert p.predicted_value_mw == q.predicted_value_mw
        assert p.actual_value_mw != q.actual_value_mw == 0


def test_bad_or_empty_history_stops_before_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    fit = Mock()
    monkeypatch.setattr(experiment, "fit_consumer_load_lag_24h_168h_linear_regression", fit)
    h = _history()
    for history in (
        (),
        h[:336],
        h[:312] + h[336:],
        h + (h[0],),
        h + (_observation(TRUTH, consumer_id="other"),),
    ):
        with pytest.raises(InvalidRequestError):
            _run(history)
    fit.assert_not_called()


def test_malformed_qualification_stops_before_construction(monkeypatch: pytest.MonkeyPatch) -> None:
    history = _history()
    evidence = _run(history).evidence
    first, second, *rest = evidence
    build = Mock()
    monkeypatch.setattr(experiment, "build_previous_week_persistence_case", build)
    for invalid in (
        evidence[1:],
        list(evidence),
        (None, *evidence[1:]),
        (first, first, *rest),
        (second, first, *rest),
        (replace(first, consumer_id="other"), *evidence[1:]),
        (replace(first, partition="evaluation"), *evidence[1:]),
    ):
        monkeypatch.setattr(
            experiment, "qualify_synthetic_consumer_load_holdout", Mock(return_value=invalid)
        )
        with pytest.raises(InvalidRequestError):
            _run(history)
    build.assert_not_called()


def test_earliest_weekly_key_sanitizes_historical_underflow() -> None:
    delta = START - datetime(1, 1, 8, tzinfo=UTC)
    with pytest.raises(InvalidRequestError, match="representable"):
        _run(
            tuple(
                _observation(o.record.timestamp - delta, mw=o.record.value_mw) for o in _history()
            ),
            delta,
        )


def test_signed_ols_and_unusable_designs() -> None:
    from tests.unit.ml.consumer_load.test_synthetic_experiment import _small_history

    result = _run(_small_history())
    assert result.ols_predictions[0].predicted_value_mw == pytest.approx(-2.0)
    assert result.ols_common_mae.mae_mw == pytest.approx(3.0)
    for weekly in ((1.0, 2.0), (1.0, 2.0, 3.0)):
        with pytest.raises(InvalidRequestError):
            _run(_small_history(weekly=weekly))


@pytest.mark.parametrize("kind", ["weekly", "row", "split", "fit", "predict", "score", "ols_score"])
def test_dependency_failures_propagate(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    names = {
        "weekly": "build_previous_week_persistence_case",
        "row": "build_consumer_load_lag_24h_168h_feature_rows",
        "split": "split_consumer_load_lag_24h_168h_feature_rows_chronologically",
        "fit": "fit_consumer_load_lag_24h_168h_linear_regression",
        "predict": "predict_consumer_load_lag_24h_168h_linear_regression",
        "score": "evaluate_previous_week_persistence_mae",
        "ols_score": "evaluate_consumer_load_lag_24h_168h_linear_regression_mae",
    }
    monkeypatch.setattr(experiment, names[kind], Mock(side_effect=InvalidRequestError("sentinel")))
    with pytest.raises(InvalidRequestError, match="sentinel"):
        _run(_history())


@pytest.mark.parametrize("defect", ["missing", "consumer", "time", "label", "copy", "nan"])
def test_weekly_only_corruption_stops_both_scores(
    monkeypatch: pytest.MonkeyPatch, defect: str
) -> None:
    history = _change(312)
    cases = _run(history).weekly_cases
    first = cases[0]
    bad = {
        "missing": None,
        "consumer": replace(first, consumer_id="other"),
        "time": replace(first, target_timestamp=DAY + HOUR),
        "label": replace(first, actual_value_mw=5.0),
        "copy": replace(first, predicted_value_mw=90.0),
        "nan": replace(first, predicted_value_mw=float("nan")),
    }
    monkeypatch.setattr(
        experiment,
        "build_previous_week_persistence_case",
        Mock(side_effect=[bad[defect], *cases[1:]]),
    )
    weekly, ols = Mock(), Mock()
    monkeypatch.setattr(experiment, "evaluate_previous_week_persistence_mae", weekly)
    monkeypatch.setattr(
        experiment, "evaluate_consumer_load_lag_24h_168h_linear_regression_mae", ols
    )
    with pytest.raises(InvalidRequestError):
        _run(history)
    weekly.assert_not_called()
    ols.assert_not_called()


@pytest.mark.parametrize(
    "defect",
    [
        "empty",
        "short",
        "list",
        "type",
        "duplicate",
        "reordered",
        "time",
        "label",
        "consumer",
        "infinite",
    ],
)
def test_invalid_predictions_never_scored(monkeypatch: pytest.MonkeyPatch, defect: str) -> None:
    history = _history()
    pred = _run(history).ols_predictions
    first = pred[0]
    bad = {
        "empty": (),
        "short": pred[:-1],
        "list": list(pred),
        "type": (None, *pred[1:]),
        "duplicate": (pred[1], *pred[1:]),
        "reordered": tuple(reversed(pred)),
        "time": (replace(first, target_timestamp=DAY - HOUR), *pred[1:]),
        "label": (replace(first, actual_value_mw=90.0), *pred[1:]),
        "consumer": (replace(first, consumer_id="other"), *pred[1:]),
        "infinite": (replace(first, predicted_value_mw=float("inf")), *pred[1:]),
    }
    monkeypatch.setattr(
        experiment,
        "predict_consumer_load_lag_24h_168h_linear_regression",
        Mock(return_value=bad[defect]),
    )
    score = Mock()
    monkeypatch.setattr(experiment, "evaluate_previous_week_persistence_mae", score)
    with pytest.raises(InvalidRequestError):
        _run(history)
    score.assert_not_called()


@pytest.mark.parametrize(
    "defect", ["empty", "extra", "swapped", "label", "time", "split", "fit", "fit_type"]
)
def test_invalid_construction(monkeypatch: pytest.MonkeyPatch, defect: str) -> None:
    from energy_trading.ml.consumer_load.lag_24h_168h_features import (
        build_consumer_load_lag_24h_168h_feature_rows,
    )

    history = _history()
    row = build_consumer_load_lag_24h_168h_feature_rows(
        history=tuple(history[i].record for i in (0, 144, 168))
    )[0]
    if defect == "split":
        from energy_trading.ml.consumer_load.lag_24h_168h_chronological_split import (
            split_consumer_load_lag_24h_168h_feature_rows_chronologically,
        )

        split = Mock(wraps=split_consumer_load_lag_24h_168h_feature_rows_chronologically)
        monkeypatch.setattr(
            experiment, "split_consumer_load_lag_24h_168h_feature_rows_chronologically", split
        )
        _run(history)
        real = split(**split.call_args.kwargs)
        split.return_value = replace(
            real,
            training_rows=real.training_rows + real.evaluation_rows[:1],
            evaluation_rows=real.evaluation_rows[1:],
        )
    elif defect.startswith("fit"):
        fit = _run(history).ols_fit
        value = replace(fit, intercept_mw=float("nan")) if defect == "fit" else object()
        monkeypatch.setattr(
            experiment, "fit_consumer_load_lag_24h_168h_linear_regression", Mock(return_value=value)
        )
    else:
        bad = {
            "empty": (),
            "extra": (row, row),
            "label": (replace(row, target_value_mw=90.0),),
            "swapped": (replace(row, lag_24h_mw=row.lag_168h_mw, lag_168h_mw=row.lag_24h_mw),),
            "time": (replace(row, target_timestamp=DAY),),
        }
        monkeypatch.setattr(
            experiment,
            "build_consumer_load_lag_24h_168h_feature_rows",
            Mock(side_effect=[bad[defect]]),
        )
    with pytest.raises(InvalidRequestError):
        _run(history)


@pytest.mark.parametrize("ols", [False, True])
@pytest.mark.parametrize("defect", ["count", "nan", "negative", "type"])
def test_bad_delegated_score(monkeypatch: pytest.MonkeyPatch, ols: bool, defect: str) -> None:
    h = _history()
    result = _run(h)
    name = (
        "evaluate_consumer_load_lag_24h_168h_linear_regression_mae"
        if ols
        else "evaluate_previous_week_persistence_mae"
    )
    valid = result.ols_common_mae if ols else result.weekly_common_mae
    bad = {
        "count": replace(valid, case_count=23),
        "nan": replace(valid, mae_mw=float("nan")),
        "negative": replace(valid, mae_mw=-1.0),
        "type": object(),
    }
    monkeypatch.setattr(experiment, name, Mock(return_value=bad[defect]))
    with pytest.raises(InvalidRequestError):
        _run(h)


def test_three_generators_and_both_byte_encodings_are_identical() -> None:
    from hashlib import sha256

    from scripts import run_synthetic_consumer_load_experiment as original
    from scripts import run_synthetic_consumer_load_weekly_experiment as runner

    obs = runner.build_observations()
    assert obs == original.build_observations() == _history()
    assert len(obs) == 360
    raw = runner.fingerprint_input(obs)
    assert raw == original.fingerprint_input(original.build_observations())
    assert len(raw) == 35281
    assert (
        sha256(raw).hexdigest()
        == "207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c"
    )


def test_import_safe_repeatable_report_preserves_historical_ols(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json
    from importlib import reload

    from scripts import run_synthetic_consumer_load_experiment as original
    from scripts import run_synthetic_consumer_load_weekly_experiment as runner

    spy = Mock(wraps=experiment.run_synthetic_consumer_load_weekly_experiment)
    monkeypatch.setattr(runner, "run_synthetic_consumer_load_weekly_experiment", spy)
    with monkeypatch.context() as scope:
        scope.setattr(experiment, "run_synthetic_consumer_load_weekly_experiment", spy)
        reload(runner)
    spy.assert_not_called()
    assert capsys.readouterr() == ("", "")
    assert runner.main() == 0
    spy.assert_called_once()
    out, err = capsys.readouterr()
    assert not err
    assert runner.main() == 0 and spy.call_count == 2
    assert capsys.readouterr() == (out, "")
    parsed = json.loads(out)
    assert out == json.dumps(parsed, sort_keys=True, allow_nan=False, indent=2) + "\n"
    assert original.main() == 0
    prior = json.loads(capsys.readouterr().out)
    assert prior["experiment_id"] == "EXP-20261223-01"
    assert parsed["experiment_id"] == "EXP-20261223-02"
    assert parsed["synthetic_only"] and parsed["previously_examined_holdout"]
    assert parsed["dataset"] == prior["dataset"]
    assert parsed["schedule"] == prior["schedule"]
    assert parsed["ols_fit"] == prior["fits"]["lag_24h_168h"]
    assert parsed["comparison"]["lag_24h_168h_mae_mw"] == prior["comparison"]["lag_24h_168h_mae_mw"]
    assert parsed["comparison"]["case_count"] == 24
    assert len(parsed["training"]) == parsed["ols_training_count"] == 168
    assert parsed["exclusions_by_reason"] == {}
    for name in ("previous_week", "lag_24h_168h"):
        assert parsed["coverage"][name] == prior["coverage"]["lag_24h_168h"]
    for row, old in zip(parsed["evaluation"], prior["evaluation"], strict=True):
        assert row["common"]
        assert row["predicted_mw"]["previous_week"] == old["lag_168h_mw"]
        assert row["predicted_mw"]["lag_24h_168h"] == old["predicted_mw"]["lag_24h_168h"]
        assert row["absolute_error_mw"]["lag_24h_168h"] == old["absolute_error_mw"]["lag_24h_168h"]
        assert row["absolute_error_mw"]["previous_week"] == abs(
            old["lag_168h_mw"] - old["actual_mw"]
        )


@pytest.mark.parametrize("missing", [168, 312, 336])
def test_partial_report_has_independent_denominators_and_nulls(missing: int) -> None:
    from scripts import run_synthetic_consumer_load_weekly_experiment as runner

    result = _run(_change(missing))
    row = runner.evaluation_rows(result)[0]
    assert not row["common"] and row["exclusion_reasons"]
    counts = runner.coverage(result)
    for method, values in counts.items():
        eligible = missing == 336 or (method == "previous_week" and missing == 312)
        produced = eligible and missing != 336
        assert values == dict(
            intended=24,
            eligible_inputs=23 + int(eligible),
            eligible_truth=24 - int(missing == 336),
            scoreable=23 + int(produced),
            produced=23 + int(produced),
            common=23,
        )
        for key in ("predicted_mw", "absolute_error_mw"):
            by_method = row[key]
            assert isinstance(by_method, dict)
            assert (by_method[method] is not None) == produced
    assert row[{168: "lag_168h_mw", 312: "lag_24h_mw", 336: "actual_mw"}[missing]] is None


@pytest.mark.parametrize("failure", ["digest", "execution", "incomplete", "serialization"])
def test_no_partial_stdout(
    failure: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import run_synthetic_consumer_load_weekly_experiment as runner

    spy = Mock(side_effect=InvalidRequestError("sensitive"))
    if failure == "digest":
        monkeypatch.setattr(runner, "_V1_DIGEST", "wrong")
    if failure == "incomplete":
        spy = Mock(return_value=_run(_change(312)))
    if failure == "serialization":
        spy = Mock(return_value=_run(_history()))
        monkeypatch.setattr(
            runner, "evaluation_rows", Mock(return_value=[{"sensitive": float("nan")}])
        )
    monkeypatch.setattr(runner, "run_synthetic_consumer_load_weekly_experiment", spy)
    assert runner.main() != 0
    out, err = capsys.readouterr()
    assert not out and err and "Traceback" not in err and "sensitive" not in err
    assert spy.call_count == (0 if failure == "digest" else 1)
