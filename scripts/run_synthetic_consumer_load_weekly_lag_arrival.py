"""EXP-20261224-02. Arrival of shifted weekly lags in synthetic Consumer Load."""

import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from math import isfinite

from energy_trading.domain.models.observations import ConsumptionRecord
from energy_trading.ml.consumer_load.synthetic_holdout import (
    SyntheticConsumerLoadObservation,
    SyntheticConsumerLoadTargetEvidence,
)
from energy_trading.ml.consumer_load.synthetic_walk_forward import (
    SyntheticConsumerLoadWalkForwardResult,
    run_synthetic_consumer_load_walk_forward,
)

_CONSUMER = "synthetic-load"
_START = datetime(2026, 1, 1, tzinfo=UTC)
_FIRST = datetime(2026, 1, 22, tzinfo=UTC)
_ONSET = datetime(2026, 1, 19, tzinfo=UTC)
_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)
_DELAY = timedelta(minutes=5)
_SHIFT = 0.5
_V1 = "207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c"
_V2 = "bef44b6cf93769a8749f15135b2f5a016965f29f49f9528d495e7626f7b05f2a"
_STRESS = "e43c54b9b384557107b820d65605db7a2ef22b6c6202036887e2efbb71870083"
_V3 = "13e09d8829bd6dc80691059f670e746c5c8b978d95a85051d2a3c5b95fe0d4f2"
_V3_STRESS = "e857a57243b7fad2f4afe986b5736433d36bb70ae6bde94020fcf4bb557d41dc"
_METHODS = ("previous_week", "lag_24h_168h")
type _History = tuple[SyntheticConsumerLoadObservation, ...]


def _control_value(i: int) -> float:
    d, h = divmod(i, 24)
    return 2.0 + (12 - abs(12 - h)) / 8 + (d % 7) / 8 + (d // 7) * (h % 5) / 16


def _control() -> _History:
    rows = []
    for i in range(672):
        at = _START + i * _HOUR
        record = ConsumptionRecord(
            consumer_id=_CONSUMER,
            timestamp=at,
            value_mw=_control_value(i),
        )
        rows.append(SyntheticConsumerLoadObservation(record, at + _DELAY))
    return tuple(rows)


def _stress(control: _History) -> _History:
    return tuple(
        o
        if o.record.timestamp < _ONSET
        else SyntheticConsumerLoadObservation(
            ConsumptionRecord(
                consumer_id=o.record.consumer_id,
                timestamp=o.record.timestamp,
                value_mw=o.record.value_mw + _SHIFT,
            ),
            o.available_at,
        )
        for o in control
    )


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("Inconsistent paired evidence.")


def _finite(value: float) -> float:
    _require(type(value) is float and isfinite(value))
    return value


def _difference(left: float, right: float) -> float:
    return _finite(_finite(left) - _finite(right))


def _encode(history: _History) -> bytes:
    rows = [
        [
            o.record.consumer_id,
            o.record.timestamp.isoformat(),
            o.available_at.isoformat(),
            _finite(o.record.value_mw).hex(),
        ]
        for o in history
    ]
    return json.dumps(rows, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode(
        "ascii"
    )


def _identity(history: _History, version: str, size: int, digest: str) -> dict[str, object]:
    raw = _encode(history)
    _require(len(raw) == size and sha256(raw).hexdigest() == digest)
    return dict(version=version, observations=len(history), fingerprint_bytes=size, sha256=digest)


def _dataset(history: _History, stress: bool) -> dict[str, object]:
    suffix = "-level-shift-0p5mw-20260119" if stress else ""
    return {
        **_identity(history, "v3" + suffix, 65857, _V3_STRESS if stress else _V3),
        "id": "synthetic-consumer-load-hourly",
        "parent_version": "v3" if stress else "v2",
        "prefix": _identity(history[:360], "v1", 35281, _V1),
        "prefix_528": _identity(history[:528], "v2" + suffix, 51745, _STRESS if stress else _V2),
        "first_timestamp": _START.isoformat(),
        "last_timestamp": history[-1].record.timestamp.isoformat(),
        "measurement": "instantaneous MW",
        "availability_delay_minutes": 5,
    }


def _datasets(control: _History, stress: _History) -> dict[str, object]:
    _require(control is not stress)
    for history in (control, stress):
        _require(isinstance(history, tuple) and len(history) == 672)
        for i, o in enumerate(history):
            at = _START + i * _HOUR
            _require(isinstance(o, SyntheticConsumerLoadObservation))
            _require(isinstance(o.record, ConsumptionRecord) and o.record.consumer_id == _CONSUMER)
            _instant(o.record.timestamp, at)
            _instant(o.available_at, at + _DELAY)
            delta = _SHIFT if history is stress and at >= _ONSET else 0.0
            _require(_difference(o.record.value_mw, _control_value(i)) == delta)
    return {
        "control": _dataset(control, False),
        "persistent_level_shift": _dataset(stress, True),
    }


def _instant(value: datetime, at: datetime) -> None:
    _require(value.tzinfo is UTC and value == at)


def _score(count: int, mae: float, expected: int) -> None:
    _require(type(count) is int and count == expected and _finite(mae) >= 0)


def _validate(result: SyntheticConsumerLoadWalkForwardResult, history: _History) -> None:
    """Bind every returned role to its original fixed observation before pairing."""
    _require(isinstance(result, SyntheticConsumerLoadWalkForwardResult))
    _require(result.consumer_id == _CONSUMER)
    _require(isinstance(result.folds, tuple) and len(result.folds) == 7)
    for pool in (result.weekly_pooled_mae, result.ols_pooled_mae):
        _score(pool.case_count, pool.mae_mw, 168)
    for i, f in enumerate(result.folds):
        day = _FIRST + i * _DAY
        _instant(f.evaluation_start, day)
        _instant(f.training_start, day - 7 * _DAY)
        _instant(f.fit_at, day - timedelta(minutes=40))
        _instant(f.truth_as_of, day + _DAY)
        _require(type(f.ols_training_count) is int and f.ols_training_count == 168)
        _require(isinstance(f.evidence, tuple) and len(f.evidence) == 192)
        for items in (f.common_targets, f.weekly_cases, f.ols_predictions):
            _require(isinstance(items, tuple) and len(items) == 24)
        for score in (f.weekly_common_mae, f.ols_common_mae):
            _score(score.case_count, score.mae_mw, 24)
        _finite(f.ols_fit.intercept_mw)
        _finite(f.ols_fit.lag_24h_coefficient)
        _finite(f.ols_fit.lag_168h_coefficient)
        start = (day - _START) // _HOUR - 168
        for j, row in enumerate(f.evidence):
            position = start + j
            at = _START + position * _HOUR
            _require(isinstance(row, SyntheticConsumerLoadTargetEvidence))
            _require(row.consumer_id == _CONSUMER and row.exclusion_reasons == ())
            _require(row.partition == ("training" if j < 168 else "evaluation"))
            _instant(row.target_timestamp, at)
            _instant(row.issue_at, at.replace(hour=0) - timedelta(minutes=30))
            for lag, role in ((0, row.actual), (24, row.lag_24h), (168, row.lag_168h)):
                if role is None:
                    raise ValueError("Incomplete fixed roster.")
                source = history[position - lag]
                _require(isinstance(role, SyntheticConsumerLoadObservation))
                _require(isinstance(role.record, ConsumptionRecord) and role == source)
                _finite(role.record.value_mw)
                _instant(role.record.timestamp, source.record.timestamp)
                _instant(role.available_at, source.available_at)
                _require(not lag or role.available_at < row.issue_at)
                _require(
                    role.available_at < f.fit_at if j < 168 else role.available_at <= f.truth_as_of
                )
            if j < 168:
                continue
            k = j - 168
            _instant(f.common_targets[k], at)
            case = f.weekly_cases[k]
            for item in (case, f.ols_predictions[k]):
                _require(item.consumer_id == _CONSUMER)
                _instant(item.target_timestamp, at)
                _require(_finite(item.actual_value_mw) == history[position].record.value_mw)
                _finite(item.predicted_value_mw)
            _require(case.predicted_value_mw == history[position - 168].record.value_mw)


def _coverage(hours: int) -> dict[str, dict[str, int]]:
    # Only complete, exclusion-free rosters may reach this projection.
    fields = ("intended", "eligible_inputs", "eligible_truth", "scoreable", "produced", "common")
    return {m: dict.fromkeys(fields, hours) for m in _METHODS}


def _target(row: SyntheticConsumerLoadTargetEvidence) -> dict[str, object]:
    data: dict[str, object] = {
        "consumer_id": row.consumer_id,
        "target_timestamp": row.target_timestamp.isoformat(),
        "issue_at": row.issue_at.isoformat(),
        "partition": row.partition,
        "exclusion_reasons": row.exclusion_reasons,
    }
    for key, obs in (("lag_24h", row.lag_24h), ("lag_168h", row.lag_168h), ("actual", row.actual)):
        if obs is None:
            raise ValueError("Missing source.")
        data[key + "_mw"] = obs.record.value_mw
        data[key + "_available_at"] = obs.available_at.isoformat()
    return data


def _daily(result: SyntheticConsumerLoadWalkForwardResult, index: int) -> dict[str, object]:
    f = result.folds[index]
    evaluation = []
    for row, case, pred in zip(f.evidence[168:], f.weekly_cases, f.ols_predictions, strict=True):
        values = {"previous_week": case.predicted_value_mw, "lag_24h_168h": pred.predicted_value_mw}
        errors = {m: _difference(v, case.actual_value_mw) for m, v in values.items()}
        evaluation.append(
            {
                **_target(row),
                "predicted_mw": values,
                "signed_error_mw": errors,
                "absolute_error_mw": {m: abs(e) for m, e in errors.items()},
                "common": row.target_timestamp in f.common_targets,
            }
        )
    return {
        "ols_training_count": f.ols_training_count,
        "ols_fit": asdict(f.ols_fit),
        "training": [_target(t) for t in f.evidence[:168]],
        "evaluation": evaluation,
        "coverage": _coverage(len(f.common_targets)),
        "exclusions": {
            p: {"by_reason": {}, "excluded_targets": 0} for p in ("training", "evaluation")
        },
        "common_mae": {
            "previous_week": asdict(f.weekly_common_mae),
            "lag_24h_168h": asdict(f.ols_common_mae),
        },
    }


def _aggregate(result: SyntheticConsumerLoadWalkForwardResult) -> dict[str, object]:
    return {
        "ols_training_count": len(result.folds) * 168,
        "evidence_count": len(result.folds) * 192,
        "coverage": _coverage(result.weekly_pooled_mae.case_count),
        "exclusions": {
            p: {"by_reason": {}, "excluded_targets": 0} for p in ("training", "evaluation")
        },
        "pooled_mae": {
            "previous_week": asdict(result.weekly_pooled_mae),
            "lag_24h_168h": asdict(result.ols_pooled_mae),
        },
    }


def _paired_day(
    control: SyntheticConsumerLoadWalkForwardResult,
    stress: SyntheticConsumerLoadWalkForwardResult,
    index: int,
) -> dict[str, object]:
    a, b = control.folds[index], stress.folds[index]
    day = a.evaluation_start
    _require(a.common_targets == b.common_targets)
    movement = []
    for cw, sw, cp, sp in zip(
        a.weekly_cases, b.weekly_cases, a.ols_predictions, b.ols_predictions, strict=True
    ):
        weekly = _difference(sw.predicted_value_mw, cw.predicted_value_mw)
        _require(weekly == (_SHIFT if day >= _ONSET + 7 * _DAY else 0.0))
        movement.append(
            {
                "target_timestamp": cw.target_timestamp.isoformat(),
                "forecast_movement_mw": {
                    "previous_week": weekly,
                    "lag_24h_168h": _difference(sp.predicted_value_mw, cp.predicted_value_mw),
                },
            }
        )
    shifted = {}
    for partition in ("training", "evaluation"):
        rows = [
            (c, s) for c, s in zip(a.evidence, b.evidence, strict=True) if c.partition == partition
        ]
        shifted[partition + "_labels"] = len([1 for c, s in rows if c.actual != s.actual])
        shifted[partition + "_daily"] = len([1 for c, s in rows if c.lag_24h != s.lag_24h])
        shifted[partition + "_weekly"] = len([1 for c, s in rows if c.lag_168h != s.lag_168h])
    _require(
        shifted
        == {
            "training_labels": (72, 96, 120, 144, 168, 168, 168)[index],
            "training_daily": (48, 72, 96, 120, 144, 168, 168)[index],
            "training_weekly": (0, 0, 0, 0, 0, 24, 48)[index],
            "evaluation_labels": 24,
            "evaluation_daily": 24,
            "evaluation_weekly": (0, 0, 0, 0, 24, 24, 24)[index],
        }
    )
    return {
        "fold_id": day.date().isoformat(),
        "schedule": {
            "context_start": (day - 14 * _DAY).isoformat(),
            "training_start": a.training_start.isoformat(),
            "training_end": day.isoformat(),
            "fit_at": a.fit_at.isoformat(),
            "issue_at": a.evidence[168].issue_at.isoformat(),
            "evaluation_start": day.isoformat(),
            "evaluation_end": (day + _DAY).isoformat(),
            "truth_as_of": a.truth_as_of.isoformat(),
        },
        "shifted_sources": shifted,
        "control": _daily(control, index),
        "persistent_level_shift": _daily(stress, index),
        "paired": movement,
        "mae_change_mw": {
            "previous_week": _difference(b.weekly_common_mae.mae_mw, a.weekly_common_mae.mae_mw),
            "lag_24h_168h": _difference(b.ols_common_mae.mae_mw, a.ols_common_mae.mae_mw),
        },
    }


def _report() -> dict[str, object]:
    original = _control()
    shifted = _stress(original)
    datasets = _datasets(original, shifted)
    control = run_synthetic_consumer_load_walk_forward(
        consumer_id=_CONSUMER, observations=original, first_evaluation_start=_FIRST
    )
    stress = run_synthetic_consumer_load_walk_forward(
        consumer_id=_CONSUMER, observations=shifted, first_evaluation_start=_FIRST
    )
    _validate(control, original)
    _validate(stress, shifted)
    folds = control.folds + stress.folds
    for i, fold in enumerate(folds):
        _require(all(fold.ols_fit is not prior.ols_fit for prior in folds[:i]))
    phases = {
        "before_weekly_arrival": 96,
        "first_weekly_arrival": 24,
        "weekly_in_training": 48,
        "overall": 168,
    }
    return {
        "experiment_id": "EXP-20261224-02",
        "synthetic_only": True,
        "consumer_id": _CONSUMER,
        "datasets": datasets,
        "intervention": {
            "start": _ONSET.isoformat(),
            "last_inclusive": shifted[-1].record.timestamp.isoformat(),
            "increase_mw": _SHIFT,
            "affected_observations": 240,
            "unchanged_observations": 432,
        },
        "policy": {
            "fold_count": 7,
            "stride_hours": 24,
            "evaluation_hours": 24,
            "training_hours": 168,
            "context_hours": 168,
            "truth_cutoff_inclusive": True,
            "fit_lead_minutes": 40,
            "issue_lead_minutes": 30,
            "availability": "Lags strictly before their own daily issue. "
            "Training roles strictly before fit.",
            "signed_error_mw": "prediction minus actual",
            "forecast_movement_mw": "stress prediction minus control prediction",
            "mae_change_mw": "stress MAE minus control MAE",
            "phases": "January UTC 22-25 before shifted weekly inputs, 26 first evaluation "
            "arrival, 27-28 shifted weekly inputs also in training.",
            "overlap": "January 22 repeats the last fold of EXP-20261224-01. "
            "144 new hours, 312 unique hours across January 16-28.",
            "thresholds": "Movement above 0.5 MW and stress signed error above zero "
            "are separate strict comparisons.",
        },
        "folds": [_paired_day(control, stress, i) for i in range(7)],
        "aggregate": {
            "control": _aggregate(control),
            "persistent_level_shift": _aggregate(stress),
            "mae_change_mw": {
                "previous_week": _difference(
                    stress.weekly_pooled_mae.mae_mw, control.weekly_pooled_mae.mae_mw
                ),
                "lag_24h_168h": _difference(
                    stress.ols_pooled_mae.mae_mw, control.ols_pooled_mae.mae_mw
                ),
            },
        },
        "coverage": {
            phase: {name: _coverage(n) for name in datasets} for phase, n in phases.items()
        },
        "limitations": [
            "One synthetic series with a deterministic increase and no empirical calibration.",
            "Seven adjacent training windows overlap by 144 hours.",
            "The paired control shares the January 22 generator transition. "
            "Interaction with the shift remains possible.",
            "January 29 is only the truth cutoff. Its generator transition is outside evaluation.",
            "Only the final two fits contain shifted weekly inputs, ending at 48 of 168 rows.",
            "No causal attribution from daily changes or evidence of steady-state adaptation.",
            "No production selection, Armenian market validation, "
            "operational readiness or profitability claim.",
        ],
    }


def main() -> int:
    """Print a single complete paired report."""
    try:
        payload = json.dumps(
            _report(), sort_keys=True, ensure_ascii=True, allow_nan=False, indent=2
        )
        sys.stdout.write(payload + "\n")
    except Exception:
        sys.stderr.write("Synthetic Consumer Load weekly lag arrival comparison failed.\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
