"""Rolling-origin comparison on seven synthetic Consumer Load days."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, cast
from unittest.mock import Mock

import pytest

from energy_trading.application.errors import InvalidRequestError
from energy_trading.ml.consumer_load import synthetic_walk_forward as walk
from energy_trading.ml.consumer_load import synthetic_weekly_experiment as daily
from energy_trading.ml.consumer_load.lag_24h_168h_linear_regression_evaluation import (
    evaluate_consumer_load_lag_24h_168h_linear_regression_mae,
)
from energy_trading.ml.consumer_load.previous_week_persistence_evaluation import (
    evaluate_previous_week_persistence_mae,
)
from energy_trading.ml.consumer_load.synthetic_holdout import (
    SyntheticConsumerLoadObservation,
    SyntheticConsumerLoadTargetEvidence,
)
from tests.unit.ml.consumer_load.test_synthetic_holdout import _observation

FIRST = datetime(2026, 1, 16, tzinfo=UTC)
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)


def _history() -> tuple[SyntheticConsumerLoadObservation, ...]:
    return tuple(
        _observation(
            datetime(2026, 1, 1, tzinfo=UTC) + i * HOUR,
            mw=(32 + 2 * min(h, 24 - h) + 2 * (d % 7) + (d // 7) * (h % 5)) / 16,
        )
        for i in range(528)
        for d, h in (divmod(i, 24),)
    )


def _run(
    history: tuple[SyntheticConsumerLoadObservation, ...], first: datetime = FIRST
) -> walk.SyntheticConsumerLoadWalkForwardResult:
    return walk.run_synthetic_consumer_load_walk_forward(
        consumer_id="synthetic-load", observations=history, first_evaluation_start=first
    )


def test_exact_seven_origins() -> None:
    result = _run(_history())
    assert result.consumer_id == "synthetic-load"
    assert len(result.folds) == 7
    for i, fold in enumerate(result.folds):
        start = datetime(2026, 1, 9 + i, tzinfo=UTC)
        t = datetime(2026, 1, 16 + i, tzinfo=UTC)
        assert fold.training_start == start and fold.evaluation_start == t
        assert fold.fit_at == datetime(2026, 1, 15 + i, 23, 20, tzinfo=UTC)
        assert fold.truth_as_of == datetime(2026, 1, 17 + i, tzinfo=UTC)
        assert len(fold.evidence) == 192 and fold.ols_training_count == 168
        for j, row in enumerate(fold.evidence):
            assert row.target_timestamp == start + j * HOUR
            assert row.issue_at == datetime(2026, 1, 8 + i + j // 24, 23, 30, tzinfo=UTC)
            assert row.partition == ("training" if j < 168 else "evaluation")
            assert row.consumer_id == result.consumer_id and not row.exclusion_reasons
        assert fold.common_targets == tuple(t + j * HOUR for j in range(24))
    assert result.weekly_pooled_mae.case_count == result.ols_pooled_mae.case_count == 168


@pytest.mark.parametrize(
    "defect",
    [
        "type",
        "start",
        "fit_time",
        "truth",
        "count",
        "bool",
        "duplicate",
        "partition",
        "issue",
        "availability",
        "absent",
        "reasons",
        "late",
        "case",
        "label",
        "missing_case",
        "common",
        "finite_prediction",
        "ols_count",
        "reversed",
        "nan",
        "bad_fit",
        "bad_score",
        "overlap",
        "missing_record",
        "consumer",
        "offset",
        "short",
        "training_lag",
        "wrong_target",
    ],
)
def test_invalid_delegation_rejected_before_pooling(
    defect: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    history = _history()
    folds = _run(history).folds
    f = folds[1]
    e = f.evidence[168]
    t = e.target_timestamp
    assert e.actual and e.lag_168h and e.lag_24h
    case = f.weekly_cases[0]
    pred = f.ols_predictions[0]
    invalid_evidence = {
        "duplicate": f.evidence[169],
        "consumer": replace(e, consumer_id="other"),
        "partition": replace(e, partition="training"),
        "issue": replace(e, issue_at=t),
        "availability": replace(e, actual=replace(e.actual, available_at=t)),
        "absent": replace(e, actual=None, exclusion_reasons=("missing_actual",)),
        "reasons": replace(e, exclusion_reasons=("missing_24h_lag",)),
        "late": replace(e, lag_24h=None, exclusion_reasons=("late_24h_lag",)),
        "missing_record": cast(SyntheticConsumerLoadTargetEvidence, None),
    }
    bad: dict[str, object] = {
        "type": object(),
        "start": replace(f, training_start=t),
        "fit_time": replace(f, fit_at=t),
        "truth": replace(f, truth_as_of=t),
        "count": replace(f, ols_training_count=169),
        "bool": replace(f, weekly_common_mae=replace(f.weekly_common_mae, case_count=True)),
        "case": replace(
            f, weekly_cases=(replace(case, predicted_value_mw=98.0), *f.weekly_cases[1:])
        ),
        "label": replace(
            f, ols_predictions=(replace(pred, actual_value_mw=98.0), *f.ols_predictions[1:])
        ),
        "wrong_target": replace(
            f, weekly_cases=(replace(case, target_timestamp=FIRST), *f.weekly_cases[1:])
        ),
        "missing_case": replace(f, weekly_cases=f.weekly_cases[:-1]),
        "common": replace(f, common_targets=(FIRST, *f.common_targets[1:])),
        "finite_prediction": replace(
            f, ols_predictions=(replace(pred, predicted_value_mw=98.0), *f.ols_predictions[1:])
        ),
        "ols_count": replace(f, ols_predictions=f.ols_predictions[:-1]),
        "reversed": replace(f, ols_predictions=f.ols_predictions[::-1]),
        "nan": replace(f, ols_fit=replace(f.ols_fit, intercept_mw=float("nan"))),
        "bad_fit": replace(f, ols_fit=folds[0].ols_fit),
        "bad_score": replace(f, ols_common_mae=replace(f.ols_common_mae, mae_mw=-1.0)),
        "overlap": folds[0],
        "offset": replace(f, evaluation_start=t.astimezone(timezone(HOUR))),
        "short": replace(f, evidence=f.evidence[:-1]),
        "training_lag": replace(
            f, evidence=(replace(f.evidence[0], lag_24h=e.lag_24h), *f.evidence[1:])
        ),
    }
    if defect in invalid_evidence:
        bad[defect] = replace(
            f, evidence=(*f.evidence[:168], invalid_evidence[defect], *f.evidence[169:])
        )
    spy = Mock(side_effect=[folds[0], bad[defect], *folds[2:]])
    monkeypatch.setattr(walk, "run_synthetic_consumer_load_weekly_experiment", spy)
    pool = Mock(wraps=evaluate_previous_week_persistence_mae)
    monkeypatch.setattr(walk, "evaluate_previous_week_persistence_mae", pool)
    with pytest.raises(InvalidRequestError):
        _run(history)
    pool.assert_not_called()


@pytest.mark.parametrize("method", ["weekly", "ols"])
@pytest.mark.parametrize("bad", ["wrong_type", "count", "infinite", "negative"])
def test_malformed_pooled_score(method: str, bad: str, monkeypatch: pytest.MonkeyPatch) -> None:
    result = _run(_history())
    score = result.weekly_pooled_mae if method == "weekly" else result.ols_pooled_mae
    name = (
        "evaluate_previous_week_persistence_mae"
        if method == "weekly"
        else "evaluate_consumer_load_lag_24h_168h_linear_regression_mae"
    )
    values = {
        "wrong_type": object(),
        "count": replace(score, case_count=167),
        "infinite": replace(score, mae_mw=float("inf")),
        "negative": replace(score, mae_mw=-1.0),
    }
    monkeypatch.setattr(walk, name, Mock(return_value=values[bad]))
    with pytest.raises(InvalidRequestError):
        _run(_history())


@pytest.mark.parametrize(
    "start",
    [
        datetime.min.replace(tzinfo=UTC),
        datetime(9999, 12, 25, tzinfo=UTC),
        datetime.min.replace(tzinfo=timezone(HOUR)),
        FIRST.replace(tzinfo=None),
        FIRST + timedelta(microseconds=1),
        FIRST + HOUR,
    ],
)
def test_invalid_window_is_sanitized(start: datetime) -> None:
    with pytest.raises(InvalidRequestError) as error:
        _run(_history(), start)
    assert "synthetic-load" not in str(error.value)


def test_fresh_sliding_designs_and_evaluator_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    from energy_trading.ml.consumer_load.lag_24h_168h_features import (
        ConsumerLoadLag24h168hFeatureRow,
    )

    history = _history()
    delegate = Mock(wraps=daily.run_synthetic_consumer_load_weekly_experiment)
    monkeypatch.setattr(walk, "run_synthetic_consumer_load_weekly_experiment", delegate)
    names = [
        "qualify_synthetic_consumer_load_holdout",
        "split_consumer_load_lag_24h_168h_feature_rows_chronologically",
        "fit_consumer_load_lag_24h_168h_linear_regression",
        "predict_consumer_load_lag_24h_168h_linear_regression",
        "evaluate_previous_week_persistence_mae",
        "evaluate_consumer_load_lag_24h_168h_linear_regression_mae",
    ]
    spies = [Mock(wraps=getattr(daily, n)) for n in names]
    for n, spy in zip(names, spies, strict=True):
        monkeypatch.setattr(daily, n, spy)
        if n.startswith("evaluate"):
            monkeypatch.setattr(walk, n, spy)
    result = _run(history)
    assert delegate.call_count == 7
    assert [s.call_count for s in spies] == [7, 7, 7, 7, 8, 8]
    assert len({id(f.ols_fit) for f in result.folds}) == 7
    for i, f in enumerate(result.folds):
        t = FIRST + i * DAY
        args = delegate.call_args_list[i].kwargs
        assert args["observations"] is history
        assert args == spies[0].call_args_list[i].kwargs
        assert args["evaluation_start"] == spies[1].call_args_list[i].kwargs["cutoff"] == t
        assert spies[2].call_args_list[i].kwargs["training_rows"] == tuple(
            ConsumerLoadLag24h168hFeatureRow(
                "synthetic-load",
                history[j].record.timestamp,
                history[j - 24].record.value_mw,
                history[j - 168].record.value_mw,
                history[j].record.value_mw,
            )
            for j in range(192 + i * 24, 360 + i * 24)
        )
        assert spies[3].call_args_list[i].kwargs["fit"] is f.ols_fit
    for field in ("consumer_id", "folds", "weekly_pooled_mae", "ols_pooled_mae"):
        with pytest.raises(FrozenInstanceError):
            setattr(result, field, ())
    assert not hasattr(result, "__dict__")


@pytest.mark.parametrize(
    ("minutes", "label", "lag"),
    [
        (5, True, True),
        (20, False, True),
        (25, False, True),
        (30, False, False),
        (60, False, False),
        (61, False, False),
    ],
)
def test_prior_truth_and_new_roles(minutes: int, label: bool, lag: bool) -> None:
    h = list(_history())
    at = FIRST + 23 * HOUR + timedelta(minutes=minutes)
    h[383] = replace(h[383], available_at=at)
    a, b, c, *_ = _run(tuple(h)).folds
    assert (a.evidence[-1].actual is not None) == (minutes <= 60)
    assert (b.evidence[167].actual is not None) == label
    assert b.ols_training_count == 167 + int(label)
    assert (b.evidence[-1].lag_24h is not None) == lag
    assert len(b.weekly_cases) == 24
    assert len(b.ols_predictions) == 23 + int(lag)
    assert c.evidence[143].actual == h[383]
    assert (c.evidence[167].lag_24h is not None) == lag


def test_label_and_future_value_isolation() -> None:
    original = _history()
    before = _run(original)
    changed = list(original)
    for i in range(432, 456):
        changed[i] = _observation(original[i].record.timestamp, mw=20.0)
    after = _run(tuple(changed))
    assert before.folds[:3] == after.folds[:3]
    a, b = before.folds[3], after.folds[3]
    assert a.ols_fit == b.ols_fit and a.evidence[:168] == b.evidence[:168]
    for x, y in zip(a.weekly_cases, b.weekly_cases, strict=True):
        assert (
            x.predicted_value_mw == y.predicted_value_mw and x.actual_value_mw != y.actual_value_mw
        )
    for p, q in zip(a.ols_predictions, b.ols_predictions, strict=True):
        assert (
            p.predicted_value_mw == q.predicted_value_mw and p.actual_value_mw != q.actual_value_mw
        )
    assert before.folds[4].ols_fit != after.folds[4].ols_fit
    assert _run(original[::-1], FIRST.astimezone(timezone(4 * HOUR))) == before


@pytest.mark.parametrize(
    "first",
    [
        datetime(1, 1, 16, tzinfo=UTC),
        datetime(9999, 12, 24, tzinfo=UTC),
    ],
)
def test_representable_edges(first: datetime) -> None:
    shifted = tuple(
        _observation(first + (i - 360) * HOUR, mw=o.record.value_mw)
        for i, o in enumerate(_history())
    )
    assert _run(shifted, first).folds[-1].truth_as_of == first + 7 * DAY


def test_invalid_history_and_unusable_folds() -> None:
    h = _history()
    offset = h[0].record.timestamp.astimezone(timezone(2 * HOUR))
    duplicate = replace(h[0], record=h[0].record.model_copy(update={"timestamp": offset}))
    flat = tuple(_observation(o.record.timestamp) for o in h)
    # Keep the last 24 hours scoreable but remove most training context.
    for history in (
        h + (duplicate,),
        h + (h[-1],),
        h[:-24],
        (),
        flat,
        h[:24] + h[192:],
        h[:120] + h[288:],
        h[:-1] + (_observation(h[-1].record.timestamp, consumer_id="other"),),
    ):
        with pytest.raises(InvalidRequestError):
            _run(history)


def test_only_two_qualified_training_rows() -> None:
    h = list(_history())
    for j in range(194, 360):
        h[j] = replace(h[j], available_at=FIRST - timedelta(minutes=40))
    with pytest.raises(InvalidRequestError, match="at least three"):
        _run(tuple(h))


def test_dependency_failure_stops_comparison(monkeypatch: pytest.MonkeyPatch) -> None:
    history = _history()
    first = _run(history).folds[0]
    delegate = Mock(side_effect=[first, InvalidRequestError("Unavailable fold.")])
    pool = Mock()
    monkeypatch.setattr(walk, "run_synthetic_consumer_load_weekly_experiment", delegate)
    monkeypatch.setattr(walk, "evaluate_previous_week_persistence_mae", pool)
    with pytest.raises(InvalidRequestError):
        _run(history)
    assert delegate.call_count == 2
    pool.assert_not_called()


def test_signed_prediction_survives() -> None:
    h = list(_history())
    for j in range(192, 360):
        h[j] = _observation(h[j].record.timestamp, mw=10.0 - h[j - 168].record.value_mw)
    h[192] = _observation(
        h[192].record.timestamp, mw=30.0, available_at=FIRST - timedelta(minutes=40)
    )
    f = _run(tuple(h)).folds[0]
    assert f.ols_predictions[0].predicted_value_mw < 0


@pytest.mark.parametrize("which", ["daily", "pooled"])
def test_real_unsafe_arithmetic(which: str, monkeypatch: pytest.MonkeyPatch) -> None:
    h = list(_history())
    for i in (504, 505) if which == "daily" else (480, 505):
        h[i] = _observation(
            h[i].record.timestamp,
            mw=2.0**1023,
            available_at=h[i].record.timestamp.replace(hour=0) + DAY,
        )
    complete: list[daily.SyntheticConsumerLoadWeeklyExperimentResult] = []

    def capture(**kwargs: Any) -> daily.SyntheticConsumerLoadWeeklyExperimentResult:
        result = daily.run_synthetic_consumer_load_weekly_experiment(**kwargs)
        complete.append(result)
        return complete[-1]

    pool = Mock(wraps=evaluate_previous_week_persistence_mae)
    monkeypatch.setattr(walk, "run_synthetic_consumer_load_weekly_experiment", capture)
    monkeypatch.setattr(walk, "evaluate_previous_week_persistence_mae", pool)
    with pytest.raises(InvalidRequestError, match="finite error total"):
        _run(tuple(h))
    if which == "daily":
        assert len(complete) == 6
        pool.assert_not_called()
    else:
        assert len(complete) == 7
        assert complete[-1].evidence[144].actual is None
        assert complete[-1].evidence[168].lag_24h is None
        pool.assert_called_once()
        with pytest.raises(InvalidRequestError):
            evaluate_consumer_load_lag_24h_168h_linear_regression_mae(
                predictions=tuple(p for f in complete for p in f.ols_predictions)
            )


def test_partial_pool_uses_predeclared_positions(monkeypatch: pytest.MonkeyPatch) -> None:
    h = list(_history())
    h[360] = _observation(FIRST, mw=12.0, available_at=FIRST + DAY)
    w = Mock(wraps=evaluate_previous_week_persistence_mae)
    o = Mock(wraps=evaluate_consumer_load_lag_24h_168h_linear_regression_mae)
    monkeypatch.setattr(walk, "evaluate_previous_week_persistence_mae", w)
    monkeypatch.setattr(walk, "evaluate_consumer_load_lag_24h_168h_linear_regression_mae", o)
    result = _run(tuple(h))
    assert [len(f.common_targets) for f in result.folds] == [24, 23, 24, 24, 24, 24, 24]
    assert result.folds[1].weekly_cases[0].target_timestamp == FIRST + DAY
    selected = tuple(
        c for f in result.folds for c in f.weekly_cases if c.target_timestamp != FIRST + DAY
    )
    expected = tuple(p for f in result.folds for p in f.ols_predictions)
    w.assert_called_once()
    o.assert_called_once()
    assert all(x is y for x, y in zip(w.call_args.kwargs["cases"], selected, strict=True))
    assert all(x is y for x, y in zip(o.call_args.kwargs["predictions"], expected, strict=True))
    assert result.weekly_pooled_mae.case_count == result.ols_pooled_mae.case_count == 167
    assert (
        result.weekly_pooled_mae.mae_mw != sum(f.weekly_common_mae.mae_mw for f in result.folds) / 7
    )


def test_identity_and_historical_control() -> None:
    from scripts import run_synthetic_consumer_load_experiment as one
    from scripts import run_synthetic_consumer_load_walk_forward as runner
    from scripts import run_synthetic_consumer_load_weekly_experiment as two

    from tests.unit.ml.consumer_load.test_synthetic_holdout import _history as fixture

    h = runner._observations()
    assert h == _history()
    assert h[:360] == one.build_observations() == two.build_observations() == fixture()
    assert (
        runner._encode(h[:360])
        == one.fingerprint_input(fixture())
        == two.fingerprint_input(fixture())
    )

    def control(
        history: tuple[SyntheticConsumerLoadObservation, ...],
    ) -> daily.SyntheticConsumerLoadWeeklyExperimentResult:
        return daily.run_synthetic_consumer_load_weekly_experiment(
            consumer_id="synthetic-load",
            observations=history,
            training_start=FIRST - 8 * DAY,
            evaluation_start=FIRST - DAY,
            fit_at=FIRST - DAY - timedelta(minutes=40),
            truth_as_of=FIRST,
        )

    assert control(h[:360]) == control(fixture()) == control(h)


def test_safe_import_repeated_strict_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json
    from importlib import reload

    from scripts import run_synthetic_consumer_load_walk_forward as runner

    spy = Mock(wraps=walk.run_synthetic_consumer_load_walk_forward)
    with monkeypatch.context() as scope:
        scope.setattr(walk, "run_synthetic_consumer_load_walk_forward", spy)
        reload(runner)
    spy.assert_not_called()
    assert capsys.readouterr() == ("", "")
    with monkeypatch.context() as scope:
        scope.setattr(runner, "run_synthetic_consumer_load_walk_forward", spy)
        assert runner.main() == 0
        out, err = capsys.readouterr()
        assert runner.main() == 0 and capsys.readouterr() == (out, "")
        assert spy.call_count == 2 and not err
    reload(runner)
    parsed = json.loads(out)
    assert out == json.dumps(parsed, sort_keys=True, allow_nan=False, indent=2) + "\n"
    assert parsed["experiment_id"] == "EXP-20261223-03" and parsed["synthetic_only"]


@pytest.mark.parametrize("failure", ["v1", "v2", "incomplete", "execution", "serialization"])
def test_no_partial_stdout(
    failure: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import run_synthetic_consumer_load_walk_forward as runner

    spy = Mock(side_effect=InvalidRequestError("private"))
    if failure in ("v1", "v2"):
        monkeypatch.setattr(runner, "_" + failure.upper() + "_DIGEST", "bad")
    elif failure == "incomplete":
        spy = Mock(return_value=_run(_history()[1:335] + _history()[336:]))
    elif failure == "serialization":
        spy = Mock(return_value=_run(_history()))
        monkeypatch.setattr(runner, "_target", Mock(return_value={"private": float("nan")}))
    monkeypatch.setattr(runner, "run_synthetic_consumer_load_walk_forward", spy)
    assert runner.main() != 0
    out, err = capsys.readouterr()
    assert not out and err and "Traceback" not in err and "private" not in err
    assert spy.call_count == int(failure not in ("v1", "v2"))


@pytest.mark.parametrize("index", [192, 336, 360])
def test_partial_coverage_and_exclusions(index: int) -> None:
    from scripts import run_synthetic_consumer_load_walk_forward as runner

    h = _history()
    result = _run(h[:index] + h[index + 1 :])
    first = result.folds[0]
    for name in ("previous_week", "lag_24h_168h"):
        inputs = index == 360 or (name == "previous_week" and index == 336)
        produced = inputs and index != 360
        assert runner._coverage(result, name, 0) == dict(
            intended=24,
            eligible_inputs=23 + int(inputs),
            eligible_truth=24 - int(index == 360),
            scoreable=23 + int(produced),
            produced=23 + int(produced),
            common=23,
        )
    assert runner._coverage(result, "previous_week")["intended"] == 168
    assert runner._exclusions(first.evidence, "evaluation")["excluded_targets"] == 1


def test_multiple_reasons_are_one_excluded_target() -> None:
    from scripts import run_synthetic_consumer_load_walk_forward as runner

    f = _run(tuple(o for i, o in enumerate(_history()) if i not in (192, 336, 360))).folds[0]
    assert runner._exclusions(f.evidence, "evaluation") == {
        "excluded_targets": 1,
        "by_reason": {"missing_24h_lag": 1, "missing_168h_lag": 1, "missing_actual": 1},
    }
