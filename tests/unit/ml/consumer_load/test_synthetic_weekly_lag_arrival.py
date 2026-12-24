"""Behavior of the fixed paired Consumer Load weekly lag arrival experiment."""

import json
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from importlib import reload
from typing import Any
from unittest.mock import Mock

import pytest
from scripts import run_synthetic_consumer_load_experiment as daily
from scripts import run_synthetic_consumer_load_level_shift as prior
from scripts import run_synthetic_consumer_load_walk_forward as historical
from scripts import run_synthetic_consumer_load_weekly_experiment as weekly
from scripts import run_synthetic_consumer_load_weekly_lag_arrival as runner

from energy_trading.ml.consumer_load import synthetic_walk_forward as walk
from tests.unit.ml.consumer_load.test_synthetic_holdout import _history

FIRST = datetime(2026, 1, 22, tzinfo=UTC)
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
RUN = "run_synthetic_consumer_load_walk_forward"


def test_fixed_immutable_scenarios() -> None:
    control = runner._control()
    stress = runner._stress(control)
    assert isinstance(control, tuple) and isinstance(stress, tuple) and stress is not control
    assert control[:528] == historical._observations() == prior._control()
    assert stress[:528] == prior._stress(prior._control())
    assert len(control) == len(stress) == 672
    assert control[:360] == stress[:360] == _history()
    assert control[:360] == daily.build_observations() == weekly.build_observations()
    assert control[:432] == stress[:432]
    for i, (a, b) in enumerate(zip(control, stress, strict=True)):
        at = datetime(2026, 1, 1, tzinfo=UTC) + i * HOUR
        assert a.record.timestamp == b.record.timestamp == at
        assert a.available_at == b.available_at == at + timedelta(minutes=5)
        assert a.record.consumer_id == b.record.consumer_id == "synthetic-load"
        assert b.record.value_mw - a.record.value_mw == (0.5 if i >= 432 else 0.0)
        if i >= 432:
            assert b.record is not a.record
    assert stress[432].record.timestamp == FIRST - 3 * DAY
    assert stress[671].record.timestamp == FIRST + 7 * DAY - HOUR
    for history in (control, stress):
        # Same weekday and hour, one week later. The Jan 22 week term advances.
        assert history[505].record.value_mw - history[337].record.value_mw == (
            1 / 16 + (0.5 if history is stress else 0.0)
        )
        with pytest.raises(FrozenInstanceError):
            field = "available_at"
            setattr(history[432], field, FIRST)


def test_import_and_repeatability(capsys: pytest.CaptureFixture[str]) -> None:
    reload(runner)
    assert capsys.readouterr() == ("", "")
    assert runner.main() == 0
    first, err = capsys.readouterr()
    assert not err and runner.main() == 0
    assert capsys.readouterr() == (first, "")
    report = json.loads(first)
    assert first == json.dumps(report, sort_keys=True, allow_nan=False, indent=2) + "\n"
    assert report["experiment_id"] == "EXP-20261224-02" and report["synthetic_only"] is True


def test_two_explicit_calls_and_paired_propagation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    control = runner._control()
    stress = runner._stress(control)
    spy = Mock(wraps=walk.run_synthetic_consumer_load_walk_forward)
    build = Mock(return_value=stress)
    monkeypatch.setattr(runner, "_control", lambda: control)
    monkeypatch.setattr(runner, "_stress", build)
    monkeypatch.setattr(runner, RUN, spy)
    assert runner.main() == 0
    build.assert_called_once_with(control)
    assert spy.call_count == 2
    for call, history in zip(spy.call_args_list, (control, stress), strict=True):
        assert call.kwargs["observations"] is history
        assert call.kwargs["consumer_id"] == "synthetic-load"
        assert call.kwargs["first_evaluation_start"] == FIRST
    doc = json.loads(capsys.readouterr().out)
    assert doc["datasets"]["persistent_level_shift"]["parent_version"] == "v3"
    for i, f in enumerate(doc["folds"]):
        c, s = f["control"], f["persistent_level_shift"]
        assert f["schedule"]["evaluation_start"] == (FIRST + i * DAY).isoformat()
        for key, expected in (
            ("training_labels", (72, 96, 120, 144, 168, 168, 168)),
            ("training_daily", (48, 72, 96, 120, 144, 168, 168)),
            ("training_weekly", (0, 0, 0, 0, 0, 24, 48)),
            ("evaluation_labels", (24,) * 7),
            ("evaluation_daily", (24,) * 7),
            ("evaluation_weekly", (0, 0, 0, 0, 24, 24, 24)),
        ):
            assert f["shifted_sources"][key] == expected[i]
        for a, b, pair in zip(c["evaluation"], s["evaluation"], f["paired"], strict=True):
            assert b["actual_mw"] - a["actual_mw"] == 0.5
            assert pair["target_timestamp"] == b["target_timestamp"] == a["target_timestamp"]
            for m in ("previous_week", "lag_24h_168h"):
                movement = b["predicted_mw"][m] - a["predicted_mw"][m]
                assert pair["forecast_movement_mw"][m] == movement
                if m == "previous_week":
                    assert movement == (0.0 if i < 4 else 0.5)
                for row in (a, b):
                    error = row["predicted_mw"][m] - row["actual_mw"]
                    assert row["signed_error_mw"][m] == error
                    assert row["absolute_error_mw"][m] == abs(error)
                assert f["mae_change_mw"][m] == (
                    s["common_mae"][m]["mae_mw"] - c["common_mae"][m]["mae_mw"]
                )
    assert len(doc["folds"]) == 7
    for phase, hours in (
        ("before_weekly_arrival", 96),
        ("first_weekly_arrival", 24),
        ("weekly_in_training", 48),
        ("overall", 168),
    ):
        for scenario in ("control", "persistent_level_shift"):
            for coverage in doc["coverage"][phase][scenario].values():
                assert len(coverage) == 6 and set(coverage.values()) == {hours}


def _failed(capsys: pytest.CaptureFixture[str]) -> None:
    code = runner.main()
    out, err = capsys.readouterr()
    assert code == 1 and not out
    assert err == "Synthetic Consumer Load weekly lag arrival comparison failed.\n"


@pytest.mark.parametrize(
    "bad",
    [
        "_V3",
        "_V3_STRESS",
        "_V1",
        "_V2",
        "_STRESS",
        "short",
        "value",
        "timestamp",
        "availability",
        "identity",
        "magnitude",
        "order",
        "nonfinite",
    ],
)
def test_rejected_before_either_call(
    bad: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    control = runner._control()
    stress = list(runner._stress(control))
    spy = Mock()
    monkeypatch.setattr(runner, RUN, spy)
    if bad.startswith("_"):
        monkeypatch.setattr(runner, bad, "bad")
    else:
        r = stress[432]
        if bad == "short":
            stress.pop()
        elif bad == "availability":
            stress[432] = replace(r, available_at=r.available_at + HOUR)
        elif bad == "order":
            stress.reverse()
        else:
            updates: dict[str, dict[str, object]] = {
                "identity": {"consumer_id": "other"},
                "value": {"value_mw": control[432].record.value_mw},
                "timestamp": {"timestamp": FIRST},
                "magnitude": {"value_mw": r.record.value_mw + 0.5},
                "nonfinite": {"value_mw": float("inf")},
            }
            stress[432] = replace(r, record=r.record.model_copy(update=updates[bad]))
        monkeypatch.setattr(runner, "_stress", Mock(return_value=tuple(stress)))
    _failed(capsys)
    spy.assert_not_called()


type Pair = tuple[
    walk.SyntheticConsumerLoadWalkForwardResult, walk.SyntheticConsumerLoadWalkForwardResult
]


@pytest.fixture(scope="module")
def results() -> Pair:
    h = runner._control()
    return (
        walk.run_synthetic_consumer_load_walk_forward(
            consumer_id="synthetic-load", observations=h, first_evaluation_start=FIRST
        ),
        walk.run_synthetic_consumer_load_walk_forward(
            consumer_id="synthetic-load",
            observations=runner._stress(h),
            first_evaluation_start=FIRST,
        ),
    )


def test_original_scores_and_parameters_preserved(results: Pair) -> None:
    report = json.loads(json.dumps(runner._report()))
    for key, res in zip(("control", "persistent_level_shift"), results, strict=True):
        for field, artifact in (
            ("previous_week", res.weekly_pooled_mae),
            ("lag_24h_168h", res.ols_pooled_mae),
        ):
            assert report["aggregate"][key]["pooled_mae"][field] == {
                "case_count": 168,
                "mae_mw": artifact.mae_mw,
            }
        for day, f in zip(report["folds"], res.folds, strict=True):
            assert day[key]["ols_fit"]["intercept_mw"] == f.ols_fit.intercept_mw
            assert day[key]["common_mae"]["previous_week"]["mae_mw"] == f.weekly_common_mae.mae_mw
            assert day[key]["common_mae"]["lag_24h_168h"]["mae_mw"] == f.ols_common_mae.mae_mw
    for name in ("previous_week", "lag_24h_168h"):
        agg = report["aggregate"]
        assert agg["mae_change_mw"][name] == (
            agg["persistent_level_shift"]["pooled_mae"][name]["mae_mw"]
            - agg["control"]["pooled_mae"][name]["mae_mw"]
        )


@pytest.mark.parametrize(
    "defect",
    [
        "type",
        "consumer",
        "scenario",
        "short",
        "extra",
        "duplicate",
        "reversed",
        "bad_fold",
        "schedule",
        "fit_time",
        "truth",
        "training",
        "training_bool",
        "missing",
        "reorder",
        "issue",
        "reason",
        "role",
        "availability",
        "training_source",
        "incorrect_shift",
        "actual",
        "case_identity",
        "copy",
        "pred_time",
        "pred_identity",
        "pred_label",
        "shared_fit",
        "weekly_after_arrival",
        "shared_fold",
        "wrong_training_weekly",
        "source_type",
        "fit_nan",
        "prediction_inf",
        "missing_prediction",
        "extra_case",
        "targets",
        "common_order",
        "daily_count",
        "daily_bool",
        "daily_nan",
        "negative",
        "pool_count",
        "pool_bool",
        "pool_inf",
        "pool_negative",
        "control_failure",
        "stress_failure",
        "serialization",
    ],
)
def test_invalid_pair_never_publishes(
    results: Pair, defect: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    control, stress = results
    f = stress.folds[3]
    row = f.evidence[168]
    other = control.folds[3].evidence[168]
    assert row.actual and row.lag_24h
    case, pred = f.weekly_cases[0], f.ols_predictions[0]
    invalid_rows = {
        "issue": replace(row, issue_at=FIRST),
        "reason": replace(row, exclusion_reasons=("missing_actual",)),
        "role": replace(row, lag_24h=row.lag_168h),
        "availability": replace(row, lag_24h=replace(row.lag_24h, available_at=FIRST)),
        "incorrect_shift": replace(row, actual=other.actual),
    }
    cases = {
        "actual": replace(case, actual_value_mw=5.125),
        "case_identity": replace(case, consumer_id="wrong"),
        "copy": replace(case, predicted_value_mw=12.0),
    }
    preds = {
        "pred_identity": replace(pred, consumer_id="wrong"),
        "pred_time": replace(pred, target_timestamp=FIRST),
        "pred_label": replace(pred, actual_value_mw=5.125),
        "prediction_inf": replace(pred, predicted_value_mw=float("inf")),
    }
    invalid: dict[str, Any] = {
        "type": object(),
        "consumer": replace(stress, consumer_id="other"),
        "scenario": control,
        "short": replace(stress, folds=stress.folds[:-1]),
        "extra": replace(stress, folds=stress.folds + (f,)),
        "duplicate": replace(stress, folds=(f,) * 7),
        "reversed": replace(stress, folds=stress.folds[::-1]),
        "pool_count": replace(
            stress, weekly_pooled_mae=replace(stress.weekly_pooled_mae, case_count=167)
        ),
        "pool_bool": replace(
            stress, ols_pooled_mae=replace(stress.ols_pooled_mae, case_count=True)
        ),
        "pool_inf": replace(
            stress, ols_pooled_mae=replace(stress.ols_pooled_mae, mae_mw=float("inf"))
        ),
        "pool_negative": replace(
            stress, weekly_pooled_mae=replace(stress.weekly_pooled_mae, mae_mw=-1.0)
        ),
        "stress_failure": RuntimeError("secret"),
        "control_failure": stress,
        "serialization": stress,
    }
    folds: dict[str, Any] = {
        "shared_fit": replace(f, ols_fit=control.folds[3].ols_fit),
        "bad_fold": None,
        "schedule": replace(f, training_start=FIRST),
        "fit_time": replace(f, fit_at=FIRST),
        "truth": replace(f, truth_as_of=FIRST),
        "training": replace(f, ols_training_count=167),
        "training_bool": replace(f, ols_training_count=True),
        "missing": replace(f, evidence=f.evidence[1:]),
        "reorder": replace(f, evidence=f.evidence[::-1]),
        "training_source": replace(f, evidence=(f.evidence[1], *f.evidence[1:])),
        "fit_nan": replace(f, ols_fit=replace(f.ols_fit, lag_168h_coefficient=float("nan"))),
        "missing_prediction": replace(f, ols_predictions=f.ols_predictions[:-1]),
        "extra_case": replace(f, weekly_cases=f.weekly_cases + (case,)),
        "targets": replace(f, common_targets=f.common_targets[1:]),
        "common_order": replace(f, common_targets=f.common_targets[::-1]),
        "daily_count": replace(f, weekly_common_mae=replace(f.weekly_common_mae, case_count=23)),
        "daily_bool": replace(f, ols_common_mae=replace(f.ols_common_mae, case_count=True)),
        "daily_nan": replace(
            f, weekly_common_mae=replace(f.weekly_common_mae, mae_mw=float("nan"))
        ),
        "negative": replace(f, ols_common_mae=replace(f.ols_common_mae, mae_mw=-0.2)),
    }
    if defect in invalid_rows:
        folds[defect] = replace(
            f, evidence=(*f.evidence[:168], invalid_rows[defect], *f.evidence[169:])
        )
    if defect in cases:
        folds[defect] = replace(f, weekly_cases=(cases[defect], *f.weekly_cases[1:]))
    if defect in preds:
        folds[defect] = replace(f, ols_predictions=(preds[defect], *f.ols_predictions[1:]))
    if defect in folds:
        invalid[defect] = replace(
            stress, folds=(*stress.folds[:3], folds[defect], *stress.folds[4:])
        )
    last = stress.folds[-1]
    if defect == "weekly_after_arrival":
        wrong = replace(
            last.weekly_cases[0],
            predicted_value_mw=control.folds[-1].weekly_cases[0].predicted_value_mw,
        )
        invalid[defect] = replace(
            stress,
            folds=(*stress.folds[:-1], replace(last, weekly_cases=(wrong, *last.weekly_cases[1:]))),
        )
    if defect == "shared_fold":
        invalid[defect] = replace(stress, folds=(*stress.folds[:-1], control.folds[-1]))
    if defect in {"wrong_training_weekly", "source_type"}:
        target = last.evidence[167]
        role = control.folds[-1].evidence[167].lag_168h
        if defect == "source_type":
            role = target.lag_168h
            assert role
            role = replace(
                role, record=role.record.model_copy(update={"value_mw": int(role.record.value_mw)})
            )
        evidence = (*last.evidence[:167], replace(target, lag_168h=role), *last.evidence[168:])
        invalid[defect] = replace(
            stress, folds=(*stress.folds[:-1], replace(last, evidence=evidence))
        )
    if defect == "serialization":
        monkeypatch.setattr(runner, "_target", Mock(return_value={"private": float("nan")}))
    delegate = Mock(
        side_effect=[
            RuntimeError("secret") if defect == "control_failure" else control,
            invalid[defect],
        ]
    )
    monkeypatch.setattr(runner, RUN, delegate)
    _failed(capsys)
    assert delegate.call_count == (1 if defect == "control_failure" else 2)


@pytest.mark.parametrize(("a", "b"), [(1e308, -1e308), (float("inf"), 1.0), (0.0, float("nan"))])
def test_unsafe_subtraction(a: float, b: float) -> None:
    with pytest.raises(ValueError):
        runner._difference(a, b)


def test_signed_projection_and_unsafe_movement(
    results: Pair, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def changed(
        r: walk.SyntheticConsumerLoadWalkForwardResult, value: float
    ) -> walk.SyntheticConsumerLoadWalkForwardResult:
        last = r.folds[-1]
        preds = last.ols_predictions
        f = replace(
            last, ols_predictions=(*preds[:-1], replace(preds[-1], predicted_value_mw=value))
        )
        return replace(r, folds=(*r.folds[:-1], f))

    c, s = results
    projected = runner._daily(changed(s, -1.0), 6)
    rows = projected["evaluation"]
    assert isinstance(rows, list)
    assert rows[-1]["predicted_mw"]["lag_24h_168h"] == -1.0
    monkeypatch.setattr(runner, RUN, Mock(side_effect=[changed(c, -1e308), changed(s, 1e308)]))
    _failed(capsys)


def test_row_verification_is_independent_of_fingerprint(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    original = runner._control()
    shifted = runner._stress(original)
    # A shifted record at the wrong position must fail even with a substituted digest gate.
    monkeypatch.setattr(runner, "_identity", Mock(return_value={}))
    monkeypatch.setattr(runner, "_stress", Mock(return_value=original[:433] + shifted[433:]))
    delegate = Mock()
    monkeypatch.setattr(runner, RUN, delegate)
    _failed(capsys)
    delegate.assert_not_called()


@pytest.mark.parametrize("scenario", [False, True])
@pytest.mark.parametrize("length", [360, 528, 672])
def test_each_fingerprint_precedes_execution(
    scenario: bool, length: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    encode = runner._encode
    seen = 0

    def corrupt(history: tuple[Any, ...]) -> bytes:
        nonlocal seen
        raw = encode(history)
        if len(history) == length:
            seen += 1
            if seen == 1 + int(scenario):
                return raw[:-1] + b"!"
        return raw

    delegate = Mock()
    monkeypatch.setattr(runner, "_encode", corrupt)
    monkeypatch.setattr(runner, RUN, delegate)
    _failed(capsys)
    assert seen == 1 + int(scenario)
    delegate.assert_not_called()


def test_reject_wrong_control_even_if_shift_is_correct(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    h = runner._control()
    last = h[-1]
    changed = replace(last, record=last.record.model_copy(update={"value_mw": 8.0}))
    monkeypatch.setattr(runner, "_control", Mock(return_value=(*h[:-1], changed)))
    monkeypatch.setattr(runner, "_identity", Mock(return_value={}))
    delegate = Mock()
    monkeypatch.setattr(runner, RUN, delegate)
    _failed(capsys)
    delegate.assert_not_called()


@pytest.mark.parametrize("shifted", [False, True])
def test_future_and_current_truth_cannot_change_issued_values(shifted: bool) -> None:
    original = runner._control()
    history = runner._stress(original) if shifted else original

    def run(h: tuple[Any, ...]) -> walk.SyntheticConsumerLoadWalkForwardResult:
        return walk.run_synthetic_consumer_load_walk_forward(
            consumer_id="synthetic-load", observations=h, first_evaluation_start=FIRST
        )

    base = run(history)
    assert run(history[::-1]) == base  # The fixed runner separately enforces input order.
    for i in (0, 4, 5, 6):
        pos = 504 + 24 * i
        label = history[pos]
        changed = replace(label, record=label.record.model_copy(update={"value_mw": 17.0}))
        after = run((*history[:pos], changed, *history[pos + 1 :]))
        assert base.folds[:i] == after.folds[:i]
        a, b = base.folds[i], after.folds[i]
        assert a.evidence[:168] == b.evidence[:168] and a.ols_fit == b.ols_fit
        assert a.evidence[168].actual != b.evidence[168].actual
        for left, right in (
            (a.weekly_cases, b.weekly_cases),
            (a.ols_predictions, b.ols_predictions),
        ):
            assert [p.predicted_value_mw for p in left] == [p.predicted_value_mw for p in right]
        if i < 6:
            assert after.folds[i + 1].evidence[144].actual == changed


@pytest.mark.parametrize(
    ("minute", "truth", "train", "daily"),
    [
        (19, True, True, True),
        (20, True, False, True),
        (29, True, False, True),
        (30, True, False, False),
        (60, True, False, False),
        (61, False, False, False),
    ],
)
def test_prior_truth_and_cutoff_edges(minute: int, truth: bool, train: bool, daily: bool) -> None:
    h = runner._stress(runner._control())
    at = FIRST + 4 * DAY + 23 * HOUR + timedelta(minutes=minute)
    rows = (*h[:623], replace(h[623], available_at=at), *h[624:])
    folds = walk.run_synthetic_consumer_load_walk_forward(
        consumer_id="synthetic-load", observations=rows, first_evaluation_start=FIRST
    ).folds
    assert (folds[4].evidence[-1].actual is not None) == truth
    assert (folds[5].evidence[167].actual is not None) == train
    assert (folds[5].evidence[-1].lag_24h is not None) == daily
