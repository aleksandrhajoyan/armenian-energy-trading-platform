"""Independent exact arithmetic and report checks for EXP-20261223-03."""

import json
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from hashlib import sha256
from typing import Any

import pytest

WEEK = "previous_week"
OLS = "lag_24h_168h"
METHODS = (WEEK, OLS)
HOUR = timedelta(hours=1)
START = datetime(2026, 1, 1, tzinfo=UTC)
PARAMS = ("intercept_mw", "lag_24h_coefficient", "lag_168h_coefficient")
DIGESTS = {
    360: (35281, "207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c"),
    528: (51745, "bef44b6cf93769a8749f15135b2f5a016965f29f49f9528d495e7626f7b05f2a"),
}


def _mw(index: int) -> Fraction:
    day, hour = divmod(index, 24)
    return Fraction(32 + 2 * min(hour, 24 - hour) + 2 * (day % 7) + (day // 7) * (hour % 5), 16)


def _time(i: int) -> datetime:
    return START + i * HOUR


def _available(i: int) -> datetime:
    return _time(i) + timedelta(minutes=5)


def _encoded(n: int) -> bytes:
    rows = [
        ["synthetic-load", _time(i).isoformat(), _available(i).isoformat(), float(_mw(i)).hex()]
        for i in range(n)
    ]
    return json.dumps(rows, separators=(",", ":"), allow_nan=False).encode("ascii")


def test_independent_encodings() -> None:
    from scripts import run_synthetic_consumer_load_walk_forward as runner

    history = runner._observations()
    assert len(history) == 528
    for n, identity in DIGESTS.items():
        raw = _encoded(n)
        assert (len(raw), sha256(raw).hexdigest()) == identity
        assert raw == runner._encode(history[:n])


def _solve(system: list[list[Fraction]]) -> list[Fraction]:
    """Eliminate the augmented, uncentered normal equations exactly."""
    matrix = [row[:] for row in system]
    for col in range(3):
        pivot = next(i for i in range(col, 3) if matrix[i][col])
        matrix[col], matrix[pivot] = matrix[pivot], matrix[col]
        scale = matrix[col][col]
        matrix[col] = [v / scale for v in matrix[col]]
        for i, row in enumerate(matrix):
            if i != col:
                matrix[i] = [v - row[col] * p for v, p in zip(row, matrix[col], strict=True)]
    return [row[-1] for row in matrix]


def _difference(actual: float, expected: Fraction) -> float:
    assert type(actual) is float
    delta = abs(Fraction.from_float(actual) - expected)
    assert delta <= Fraction(1, 10**12)
    return float(delta)


def _verify_counts(data: dict[str, Any], n: int) -> None:
    counts = dict.fromkeys(
        ("intended", "eligible_inputs", "eligible_truth", "scoreable", "produced", "common"), n
    )
    assert data["coverage"] == {m: counts for m in METHODS}
    assert data["exclusions"] == {
        p: {"by_reason": {}, "excluded_targets": 0} for p in ("training", "evaluation")
    }


def _verify_row(r: dict[str, Any], i: int, cutoff: int) -> None:
    issue = _time((i // 24) * 24) - timedelta(minutes=30)
    assert r["issue_at"] == issue.isoformat()
    assert r["consumer_id"] == "synthetic-load" and r["exclusion_reasons"] == []
    assert r["target_timestamp"] == _time(i).isoformat()
    assert r["partition"] == ("training" if i < cutoff else "evaluation")
    for role, j in (("lag_24h", i - 24), ("lag_168h", i - 168), ("actual", i)):
        assert r[role + "_mw"] == _mw(j)
        assert r[role + "_available_at"] == _available(j).isoformat()
        if j < i:
            assert _available(j) < issue
        if i < cutoff:
            assert _available(j) < _time(cutoff) - timedelta(minutes=40)
        else:
            assert _available(j) <= _time(cutoff + 24)


def _metrics(
    data: dict[str, Any], exact: dict[str, list[Fraction]], observed: dict[str, list[float]]
) -> dict[str, Any]:
    result = {}
    for m in METHODS:
        n = len(exact[m])
        assert data[m]["case_count"] == len(observed[m]) == n
        mean = sum(exact[m], Fraction()) / n
        biggest = max(exact[m])
        result[m] = {
            "mae": str(mean),
            "maximum": str(biggest),
            "observed_maximum_mw": max(observed[m]),
            "mae_delta": _difference(data[m]["mae_mw"], mean),
            "maximum_delta": _difference(max(observed[m]), biggest),
        }
    return result


def verify_report(report: dict[str, Any]) -> dict[str, Any]:
    """Reconstruct every hour independently and return the exact audit trail."""
    assert report["experiment_id"] == "EXP-20261223-03" and report["synthetic_only"] is True
    dataset = report["dataset"]
    assert dataset["id"] == "synthetic-consumer-load-hourly"
    assert report["consumer_id"] == "synthetic-load"
    for n, version, item in ((528, "v2", dataset), (360, "v1", dataset["prefix"])):
        assert item["version"] == version and item["observations"] == n
        assert (item["fingerprint_bytes"], item["sha256"]) == DIGESTS[n]
    assert dataset["first_timestamp"] == _time(0).isoformat()
    assert dataset["last_timestamp"] == _time(527).isoformat()
    assert dataset["availability_delay_minutes"] == 5
    assert report["policy"] == dict(
        fold_count=7,
        training_hours=168,
        context_hours=168,
        stride_hours=24,
        evaluation_hours=24,
        truth_cutoff_inclusive=True,
    )
    pooled: dict[str, list[Fraction]] = {m: [] for m in METHODS}
    observed: dict[str, list[float]] = {m: [] for m in METHODS}
    folds = []
    for day, f in zip(range(16, 23), report["folds"], strict=True):
        k = 24 * (day - 1)
        assert f["fold_id"] == f"2026-01-{day}"
        assert f["schedule"] == {
            "context_start": _time(k - 336).isoformat(),
            "training_start": _time(k - 168).isoformat(),
            "training_end": _time(k).isoformat(),
            "evaluation_start": _time(k).isoformat(),
            "fit_at": datetime(2026, 1, day - 1, 23, 20, tzinfo=UTC).isoformat(),
            "issue_at": datetime(2026, 1, day - 1, 23, 30, tzinfo=UTC).isoformat(),
            "evaluation_end": _time(k + 24).isoformat(),
            "truth_as_of": _time(k + 24).isoformat(),
        }
        _verify_counts(f, 24)
        assert f["ols_training_count"] == 168
        system = [[Fraction() for _ in range(4)] for _ in range(3)]
        for i, row in zip(range(k - 168, k), f["training"], strict=True):
            _verify_row(row, i, k)
            x = (Fraction(1), _mw(i - 24), _mw(i - 168), _mw(i))
            for a in range(3):
                for b in range(4):
                    system[a][b] += x[a] * x[b]
        fit = _solve(system)
        assert set(f["ols_fit"]) == set(PARAMS)
        params = [_difference(f["ols_fit"][name], v) for name, v in zip(PARAMS, fit, strict=True)]
        predictions = []
        pd = dict.fromkeys(METHODS, 0.0)
        ed = dict.fromkeys(METHODS, 0.0)
        for i, r in zip(range(k, k + 24), f["evaluation"], strict=True):
            _verify_row(r, i, k)
            assert r["common"] is True
            assert r["predicted_mw"][WEEK] == _mw(i - 168)
            exact = {WEEK: _mw(i - 168), OLS: fit[0] + fit[1] * _mw(i - 24) + fit[2] * _mw(i - 168)}
            errors = {m: abs(exact[m] - _mw(i)) for m in METHODS}
            for m in METHODS:
                pd[m] = max(pd[m], _difference(r["predicted_mw"][m], exact[m]))
                ed[m] = max(ed[m], _difference(r["absolute_error_mw"][m], errors[m]))
                pooled[m].append(errors[m])
                observed[m].append(r["absolute_error_mw"][m])
            predictions.append(dict(index=i, forecast=exact, error=errors))
        daily = _metrics(
            f["common_mae"],
            {m: pooled[m][-24:] for m in METHODS},
            {m: observed[m][-24:] for m in METHODS},
        )
        folds.append(
            dict(
                day=day,
                system=system,
                fit=fit,
                hours=predictions,
                metrics=daily,
                parameter_delta=max(params),
                prediction_delta=pd,
                error_delta=ed,
            )
        )
    a = report["aggregate"]
    assert a["ols_training_count"] == 1176 and a["evidence_count"] == 1344
    _verify_counts(a, 168)
    return {"folds": folds, "aggregate": _metrics(a["pooled_mae"], pooled, observed)}


def test_exact_reference(capsys: pytest.CaptureFixture[str]) -> None:
    from scripts import run_synthetic_consumer_load_walk_forward as runner

    assert runner.main() == 0
    output, err = capsys.readouterr()
    assert not err
    verify_report(json.loads(output))


def test_historical_windows_json_identities(capsys: pytest.CaptureFixture[str]) -> None:
    from scripts import run_synthetic_consumer_load_experiment as original
    from scripts import run_synthetic_consumer_load_weekly_experiment as weekly

    for main, size, digest in (
        (original.main, 54603, "b4b5fa710f0acf00517c82575156b89b16cd54c4f024a2b46e30bce891e11adb"),
        (weekly.main, 94677, "db47e4b0696a1fc7c3111ba3d06ad5fa89b2b6abd647b310f3482b44c7704f84"),
    ):
        assert main() == 0
        out, err = capsys.readouterr()
        assert not err
        raw = out.replace("\n", "\r\n").encode("ascii")
        assert (len(raw), sha256(raw).hexdigest()) == (size, digest)
