"""Exact, independently indexed reference for EXP-20261224-02."""

import json
from contextlib import ExitStack
from dataclasses import asdict
from datetime import UTC, datetime
from fractions import Fraction
from hashlib import sha256
from typing import Any
from unittest.mock import patch

import pytest

from tests.unit.ml.consumer_load import test_synthetic_level_shift_reference as prior
from tests.unit.ml.consumer_load.test_synthetic_walk_forward_reference import _solve

WEEK, OLS = "previous_week", "lag_24h_168h"
METHODS = (WEEK, OLS)
SCENARIOS = ("control", "persistent_level_shift")
PARAMS = ("intercept_mw", "lag_24h_coefficient", "lag_168h_coefficient")
PHASES = {
    "before_weekly_arrival": (0, 96),
    "first_weekly_arrival": (96, 120),
    "weekly_in_training": (120, 168),
    "overall": (0, 168),
}
FINGERPRINTS = (
    (35281, "207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c"),
    (51745, "bef44b6cf93769a8749f15135b2f5a016965f29f49f9528d495e7626f7b05f2a"),
    (51745, "e43c54b9b384557107b820d65605db7a2ef22b6c6202036887e2efbb71870083"),
    (65857, "13e09d8829bd6dc80691059f670e746c5c8b978d95a85051d2a3c5b95fe0d4f2"),
    (65857, "e857a57243b7fad2f4afe986b5736433d36bb70ae6bde94020fcf4bb557d41dc"),
)
type Data = dict[str, Any]


def _time(i: int) -> datetime:
    day, hour = divmod(i, 24)
    return datetime(2026, 1, day + 1, hour, tzinfo=UTC)


def _available(i: int) -> datetime:
    return _time(i).replace(minute=5)


def _mw(i: int, stress: bool) -> Fraction:
    d, h = divmod(i, 24)
    units = 32 + 2 * min(h, 24 - h) + 2 * (d % 7) + (d // 7) * (h % 5)
    return Fraction(units + (8 if stress and i >= 432 else 0), 16)


def fingerprint(n: int, stress: bool) -> bytes:
    rows = [
        [
            "synthetic-load",
            _time(i).isoformat(),
            _available(i).isoformat(),
            float(_mw(i, stress)).hex(),
        ]
        for i in range(n)
    ]
    return json.dumps(rows, separators=(",", ":"), allow_nan=False).encode("ascii")


def test_exact_fingerprints() -> None:
    from scripts import run_synthetic_consumer_load_weekly_lag_arrival as runner

    base = runner._control()
    for stress, history in enumerate((base, runner._stress(base))):
        for n, pos in ((360, 0), (528, stress + 1), (672, stress + 3)):
            raw = fingerprint(n, bool(stress))
            assert raw == runner._encode(history[:n])
            assert (len(raw), sha256(raw).hexdigest()) == FINGERPRINTS[pos]


def _evidence(row: Data, i: int, start: int, stress: bool) -> None:
    issue = datetime(2026, 1, i // 24, 23, 30, tzinfo=UTC)
    assert row["target_timestamp"] == _time(i).isoformat()
    assert row["consumer_id"] == "synthetic-load" and row["exclusion_reasons"] == []
    assert row["issue_at"] == issue.isoformat()
    assert row["partition"] == ("training" if i < start else "evaluation")
    for role, src in (("actual", i), ("lag_24h", i - 24), ("lag_168h", i - 168)):
        assert row[role + "_mw"] == _mw(src, stress)
        assert row[role + "_available_at"] == _available(src).isoformat()
        if src != i:
            assert _available(src) < issue
        if i < start:
            assert _available(src) < datetime(2026, 1, start // 24, 23, 20, tzinfo=UTC)
        else:
            assert _available(src) <= _time(start + 24)


def _design(f: Data, start: int, stress: bool) -> Data:
    matrix = [[Fraction() for _ in range(4)] for _ in range(3)]
    triples = []
    for i, row in zip(range(start - 168, start), f["training"], strict=True):
        _evidence(row, i, start, stress)
        x = (Fraction(1), _mw(i - 24, stress), _mw(i - 168, stress), _mw(i, stress))
        triples.append(x[1:])
        for j in range(3):
            for k in range(4):
                matrix[j][k] += x[j] * x[k]
    a, b, c = matrix
    determinant = (
        a[0] * (b[1] * c[2] - b[2] * c[1])
        - a[1] * (b[0] * c[2] - b[2] * c[0])
        + a[2] * (b[0] * c[1] - b[1] * c[0])
    )
    assert determinant > 0
    return dict(rows=triples, system=matrix, gram_determinant=determinant, fit=_solve(matrix))


def _fold(f: Data, start: int, stress: bool) -> Data:
    errors: dict[str, float] = {}
    assert f["coverage"] == prior._counts(24) and f["ols_training_count"] == 168
    assert f["exclusions"] == {
        p: {"by_reason": {}, "excluded_targets": 0} for p in ("training", "evaluation")
    }
    design = _design(f, start, stress)
    fit = design["fit"]
    assert set(f["ols_fit"]) == set(PARAMS)
    for key, v in zip(PARAMS, fit, strict=True):
        prior._check(errors, "parameters", f["ols_fit"][key], v)
    hours = []
    for i, row in zip(range(start, start + 24), f["evaluation"], strict=True):
        _evidence(row, i, start, stress)
        daily, weekly, actual = _mw(i - 24, stress), _mw(i - 168, stress), _mw(i, stress)
        predictions = {WEEK: weekly, OLS: fit[0] + fit[1] * daily + fit[2] * weekly}
        assert row["common"] is True and row["predicted_mw"][WEEK] == weekly
        signed = {m: predictions[m] - actual for m in METHODS}
        for m in METHODS:
            prior._check(errors, "prediction", row["predicted_mw"][m], predictions[m])
            prior._check(errors, "signed_error", row["signed_error_mw"][m], signed[m])
            prior._check(errors, "absolute_error", row["absolute_error_mw"][m], abs(signed[m]))
            if m == WEEK:
                assert row["signed_error_mw"][m] == signed[m]
                assert row["absolute_error_mw"][m] == abs(signed[m])
        hours.append(
            dict(
                index=i,
                actual=actual,
                prediction=predictions,
                signed=signed,
                observed=row["signed_error_mw"],
                absolute={m: abs(signed[m]) for m in METHODS},
            )
        )
    metrics = prior._metrics(hours, f["common_mae"], errors)
    return dict(design=design, hours=hours, metrics=metrics, discrepancies=errors)


def _thresholds(moves: list[Data]) -> Data:
    """Count strict comparisons before display rounding. Keep exact ties visible."""
    result: Data = {}
    for m in METHODS:
        counts: Data = {}
        for kind in ("exact", "observed"):
            above = [x[kind][m] > 0.5 for x in moves]
            positive = [x[kind + "_stress_error"][m] > 0 for x in moves]
            counts[kind] = dict(
                n=len(moves),
                above_shift=sum(above),
                overprediction=sum(positive),
                both=sum(a and b for a, b in zip(above, positive, strict=True)),
            )
        counts["near"] = [
            dict(
                index=x["index"],
                quantity=label,
                exact=exact,
                observed=observed,
                classification_differs=(exact > boundary) != (observed > boundary),
            )
            for x in moves
            for label, suffix, boundary in (
                ("movement", "", Fraction(1, 2)),
                ("stress_error", "_stress_error", Fraction()),
            )
            for exact, observed in [(x["exact" + suffix][m], x["observed" + suffix][m])]
            if abs(exact - boundary) <= Fraction(1, 10**12)
            or abs(Fraction.from_float(observed) - boundary) <= Fraction(1, 10**12)
            or (exact > boundary) != (observed > boundary)
        ]
        result[m] = counts
    return result


def verify_report(report: Data, historical: Data) -> Data:
    """Reconstruct both complete schedules, with the old final fold as an exact witness."""
    assert report["experiment_id"] == "EXP-20261224-02" and report["synthetic_only"] is True
    assert report["consumer_id"] == "synthetic-load"
    assert historical["experiment_id"] == "EXP-20261224-01"
    assert report["folds"][0] == historical["folds"][-1]
    assert json.dumps(report["folds"][0], sort_keys=True) == json.dumps(
        historical["folds"][-1], sort_keys=True
    )
    for key in (
        "fold_count",
        "stride_hours",
        "evaluation_hours",
        "training_hours",
        "context_hours",
        "truth_cutoff_inclusive",
        "fit_lead_minutes",
        "issue_lead_minutes",
        "availability",
        "signed_error_mw",
        "forecast_movement_mw",
        "mae_change_mw",
    ):
        assert report["policy"][key] == historical["policy"][key]
    for idx, name in enumerate(SCENARIOS):
        dataset = report["datasets"][name]
        old = historical["datasets"][name]
        assert dataset["observations"] == 672 and dataset["id"] == "synthetic-consumer-load-hourly"
        assert dataset["prefix"] == old["prefix"]
        assert dataset["prefix_528"] == {
            k: old[k] for k in ("observations", "version", "fingerprint_bytes", "sha256")
        }
        assert (dataset["fingerprint_bytes"], dataset["sha256"]) == FINGERPRINTS[idx + 3]
        assert dataset["version"] == ("v3-level-shift-0p5mw-20260119" if idx else "v3")
        assert dataset["parent_version"] == ("v3" if idx else "v2")
        assert dataset["first_timestamp"] == _time(0).isoformat()
        assert dataset["last_timestamp"] == _time(671).isoformat()
        assert dataset["availability_delay_minutes"] == 5
    assert report["intervention"] == dict(
        start=_time(432).isoformat(),
        last_inclusive=_time(671).isoformat(),
        increase_mw=0.5,
        affected_observations=240,
        unchanged_observations=432,
    )
    audit: Data = {s: {"daily": {}, "periods": {}} for s in SCENARIOS}
    movements = []
    daily = {}
    paired = {}
    residuals: dict[str, float] = {}
    for day, pair in zip(range(22, 29), report["folds"], strict=True):
        start = 24 * (day - 1)
        assert pair["fold_id"] == f"2026-01-{day}"
        assert pair["schedule"] == dict(
            context_start=_time(start - 336).isoformat(),
            training_start=_time(start - 168).isoformat(),
            training_end=_time(start).isoformat(),
            evaluation_start=_time(start).isoformat(),
            fit_at=datetime(2026, 1, day - 1, 23, 20, tzinfo=UTC).isoformat(),
            issue_at=datetime(2026, 1, day - 1, 23, 30, tzinfo=UTC).isoformat(),
            evaluation_end=_time(start + 24).isoformat(),
            truth_as_of=_time(start + 24).isoformat(),
        )
        c, s = (pair[name] for name in SCENARIOS)
        expected = {}
        for part, indices in (
            ("training", range(start - 168, start)),
            ("evaluation", range(start, start + 24)),
        ):
            for role, lag in (("labels", 0), ("daily", 24), ("weekly", 168)):
                expected[part + "_" + role] = sum(i - lag >= 432 for i in indices)
        assert pair["shifted_sources"] == expected
        a = audit["control"]["daily"][day] = _fold(c, start, False)
        b = audit["persistent_level_shift"]["daily"][day] = _fold(s, start, True)
        for x, y, row in zip(a["hours"], b["hours"], pair["paired"], strict=True):
            assert x["index"] == y["index"]
            assert row["target_timestamp"] == _time(x["index"]).isoformat()
            observed = row["forecast_movement_mw"]
            assert observed[WEEK] == (0.5 if day >= 26 else 0.0)
            exact = {m: y["prediction"][m] - x["prediction"][m] for m in METHODS}
            for m in METHODS:
                assert y["signed"][m] - x["signed"][m] == exact[m] - Fraction(1, 2)
                difference = y["observed"][m] - x["observed"][m]
                prior._check(residuals, "signed_difference", difference, exact[m] - Fraction(1, 2))
                prior._check(
                    residuals, "identity_residual", difference - (observed[m] - 0.5), Fraction()
                )
            movements.append(
                dict(
                    index=x["index"],
                    observed=observed,
                    exact=exact,
                    exact_stress_error=y["signed"],
                    observed_stress_error=y["observed"],
                )
            )
        daily[day] = prior._contrast(
            a["metrics"], b["metrics"], pair["mae_change_mw"], movements[-24:]
        )
        daily[day]["thresholds"] = _thresholds(movements[-24:])
    assert [m["index"] for m in movements] == list(range(504, 672))
    for name in SCENARIOS:
        data = audit[name]
        all_hours = [row for f in data["daily"].values() for row in f["hours"]]
        agg = report["aggregate"][name]
        assert agg["coverage"] == prior._counts(168) and agg["ols_training_count"] == 1176
        assert (
            agg["evidence_count"] == 1344
            and agg["exclusions"] == historical["aggregate"][name]["exclusions"]
        )
        for phase, (lo, hi) in PHASES.items():
            assert report["coverage"][phase][name] == prior._counts(hi - lo)
            errors: dict[str, float] = {}
            scores = agg["pooled_mae"] if phase == "overall" else None
            metrics = prior._metrics(all_hours[lo:hi], scores, errors)
            data["periods"][phase] = dict(metrics=metrics, discrepancies=errors)
        data["maximum_discrepancies"] = prior._maxima(
            [v["discrepancies"] for group in ("daily", "periods") for v in data[group].values()]
        )
    for phase, (lo, hi) in PHASES.items():
        paired[phase] = prior._contrast(
            audit["control"]["periods"][phase]["metrics"],
            audit["persistent_level_shift"]["periods"][phase]["metrics"],
            report["aggregate"]["mae_change_mw"] if phase == "overall" else None,
            movements[lo:hi],
        )
        paired[phase]["thresholds"] = _thresholds(movements[lo:hi])
    audit["paired"] = dict(daily=daily, periods=paired, hours=movements)
    audit["maximum_discrepancies"] = prior._maxima(
        [residuals]
        + [audit[s]["maximum_discrepancies"] for s in SCENARIOS]
        + [v["discrepancies"] for v in (*daily.values(), *paired.values())]
    )
    return audit


def test_independent_paired_reference_and_historical_bytes(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_synthetic_consumer_load_level_shift as historical
    from scripts import run_synthetic_consumer_load_weekly_lag_arrival as runner

    assert historical.main() == 0
    original, err = capsys.readouterr()
    assert not err
    raw = original.replace("\n", "\r\n").encode("ascii")
    assert len(raw) == 1733738
    assert (
        sha256(raw).hexdigest()
        == "0087c5b59e4fc36621e8a1c280794ec0ef56a235448d5ee043982e68e873251c"
    )
    assert runner.main() == 0
    out, err = capsys.readouterr()
    assert not err
    verify_report(json.loads(out), json.loads(original))


def observe_calls() -> Data:
    """Trace real inputs and returned artifacts in a separate, fully delegated run."""
    from scripts import run_synthetic_consumer_load_weekly_lag_arrival as runner

    from energy_trading.ml.consumer_load import synthetic_walk_forward as rolling
    from energy_trading.ml.consumer_load import synthetic_weekly_experiment as daily

    calls: dict[str, list[tuple[Data, Any]]] = {}

    def trace(owner: Any, symbol: str, key: str) -> None:
        real = getattr(owner, symbol)
        calls[key] = []

        def record(**kwargs: Any) -> Any:
            result = real(**kwargs)
            calls[key].append((kwargs, result))
            return result

        stack.enter_context(patch.object(owner, symbol, record))

    with ExitStack() as stack:
        trace(runner, "run_synthetic_consumer_load_walk_forward", "walk")
        trace(rolling, "run_synthetic_consumer_load_weekly_experiment", "weekly")
        trace(daily, "qualify_synthetic_consumer_load_holdout", "qualify")
        trace(daily, "split_consumer_load_lag_24h_168h_feature_rows_chronologically", "split")
        trace(daily, "fit_consumer_load_lag_24h_168h_linear_regression", "fit")
        trace(daily, "predict_consumer_load_lag_24h_168h_linear_regression", "predict")
        for owner, suffix in ((rolling, "pool"), (daily, "day")):
            trace(owner, "evaluate_previous_week_persistence_mae", WEEK + suffix)
            trace(owner, "evaluate_consumer_load_lag_24h_168h_linear_regression_mae", OLS + suffix)
        report = runner._report()
    counts = {k: len(v) for k, v in calls.items()}
    assert counts == {
        "walk": 2,
        "weekly": 14,
        "qualify": 14,
        "split": 14,
        "fit": 14,
        "predict": 14,
        WEEK + "pool": 2,
        OLS + "pool": 2,
        WEEK + "day": 14,
        OLS + "day": 14,
    }
    assert len({id(fit) for _, fit in calls["fit"]}) == 14
    assert calls["walk"][0][0]["observations"] is not calls["walk"][1][0]["observations"]
    artifacts = []
    for scenario, (request, result) in enumerate(calls["walk"]):
        history = request["observations"]
        assert len(history) == 672 and isinstance(history, tuple)
        assert request["first_evaluation_start"] == _time(504)
        for i, o in enumerate(history):
            assert o.record.timestamp == _time(i) and o.available_at == _available(i)
            assert o.record.value_mw == _mw(i, bool(scenario))
        pooled: dict[str, list[Any]] = {m: [] for m in METHODS}
        for j, f in enumerate(result.folds):
            k = 7 * scenario + j
            start = 504 + 24 * j
            weekly_args, day = calls["weekly"][k]
            qualified, evidence = calls["qualify"][k]
            assert day is f and evidence is f.evidence
            assert weekly_args == qualified and weekly_args["observations"] is history
            assert qualified["observations"] is history
            split_args, split = calls["split"][k]
            assert split_args["cutoff"] == _time(start)
            assert split_args["rows"] == split.training_rows + split.evaluation_rows
            assert calls["fit"][k][0]["training_rows"] is split.training_rows
            assert calls["fit"][k][1] is f.ols_fit
            predict, values = calls["predict"][k]
            assert predict["evaluation_rows"] is split.evaluation_rows
            assert predict["fit"] is f.ols_fit and values is f.ols_predictions
            for i, r in zip(range(start - 168, start + 24), split_args["rows"], strict=True):
                assert r.consumer_id == "synthetic-load" and r.target_timestamp == _time(i)
                assert (r.lag_24h_mw, r.lag_168h_mw, r.target_value_mw) == tuple(
                    _mw(t, bool(scenario)) for t in (i - 24, i - 168, i)
                )
            for m, arg, sequence, score in (
                (WEEK, "cases", f.weekly_cases, f.weekly_common_mae),
                (OLS, "predictions", f.ols_predictions, f.ols_common_mae),
            ):
                inputs, returned = calls[m + "day"][k]
                assert score is returned and len(sequence) == 24
                assert all(x is y for x, y in zip(inputs[arg], sequence, strict=True))
                pooled[m].extend(sequence)
            artifacts.append(
                dict(scenario=SCENARIOS[scenario], day=22 + j, fold=asdict(f), split=asdict(split))
            )
        for m, arg, score in (
            (WEEK, "cases", result.weekly_pooled_mae),
            (OLS, "predictions", result.ols_pooled_mae),
        ):
            inputs, returned = calls[m + "pool"][scenario]
            assert returned is score and len(pooled[m]) == 168
            assert all(x is y for x, y in zip(inputs[arg], pooled[m], strict=True))
    return dict(report=report, counts=counts, artifacts=artifacts)


def test_real_artifact_order_and_call_counts() -> None:
    observed = observe_calls()
    previous = prior.observe_calls()
    for i in (0, 1):
        assert observed["artifacts"][7 * i] == previous["artifacts"][7 * i + 6]
