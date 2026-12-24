"""Reproduce EXP-20261223-03 over seven synthetic forecast origins."""

import json
import sys
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256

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
_FIRST = datetime(2026, 1, 16, tzinfo=UTC)
_DAY = timedelta(days=1)
_V1_DIGEST = "207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c"
_V2_DIGEST = "bef44b6cf93769a8749f15135b2f5a016965f29f49f9528d495e7626f7b05f2a"
_METHODS = ("previous_week", "lag_24h_168h")


def _observations() -> tuple[SyntheticConsumerLoadObservation, ...]:
    rows = []
    for d in range(22):
        for h in range(24):
            at = _START + timedelta(days=d, hours=h)
            record = ConsumptionRecord(
                consumer_id=_CONSUMER,
                timestamp=at,
                value_mw=2.0 + (12 - abs(12 - h)) / 8 + (d % 7) / 8 + (d // 7) * (h % 5) / 16,
            )
            rows.append(SyntheticConsumerLoadObservation(record, at + timedelta(minutes=5)))
    return tuple(rows)


def _encode(history: tuple[SyntheticConsumerLoadObservation, ...]) -> bytes:
    rows = [
        [
            o.record.consumer_id,
            o.record.timestamp.isoformat(),
            o.available_at.isoformat(),
            o.record.value_mw.hex(),
        ]
        for o in history
    ]
    return json.dumps(rows, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode(
        "ascii"
    )


def _identity(
    history: tuple[SyntheticConsumerLoadObservation, ...], version: str, size: int, digest: str
) -> dict[str, object]:
    raw = _encode(history)
    if len(raw) != size or sha256(raw).hexdigest() != digest:
        raise ValueError("Unexpected synthetic dataset.")
    return {
        "version": version,
        "observations": len(history),
        "fingerprint_bytes": size,
        "sha256": digest,
    }


def _coverage(
    result: SyntheticConsumerLoadWalkForwardResult,
    method: str,
    index: int | None = None,
) -> dict[str, int]:
    folds = result.folds if index is None else (result.folds[index],)
    targets = [r for f in folds for r in f.evidence if r.partition == "evaluation"]
    weekly = method == "previous_week"
    eligible = [r for r in targets if r.lag_168h and (weekly or r.lag_24h)]
    return {
        "intended": len(targets),
        "eligible_inputs": len(eligible),
        "eligible_truth": sum(r.actual is not None for r in targets),
        "scoreable": sum(r.actual is not None for r in eligible),
        "produced": sum(len(f.weekly_cases if weekly else f.ols_predictions) for f in folds),
        "common": sum(len(f.common_targets) for f in folds),
    }


def _exclusions(
    evidence: tuple[SyntheticConsumerLoadTargetEvidence, ...],
    partition: str,
) -> dict[str, object]:
    excluded = [r for r in evidence if r.partition == partition and r.exclusion_reasons]
    return {
        "excluded_targets": len(excluded),
        "by_reason": dict(Counter(reason for r in excluded for reason in r.exclusion_reasons)),
    }


def _target(row: SyntheticConsumerLoadTargetEvidence) -> dict[str, object]:
    data: dict[str, object] = {
        "consumer_id": row.consumer_id,
        "target_timestamp": row.target_timestamp.isoformat(),
        "issue_at": row.issue_at.isoformat(),
        "partition": row.partition,
        "exclusion_reasons": row.exclusion_reasons,
    }
    for role, o in (("lag_24h", row.lag_24h), ("lag_168h", row.lag_168h), ("actual", row.actual)):
        data[role + "_mw"] = o.record.value_mw if o else None
        data[role + "_available_at"] = o.available_at.isoformat() if o else None
    return data


def _fold(result: SyntheticConsumerLoadWalkForwardResult, index: int) -> dict[str, object]:
    f = result.folds[index]
    day = _FIRST + index * _DAY
    coverage = {m: _coverage(result, m, index) for m in _METHODS}
    if (
        f.evaluation_start != day
        or f.training_start != day - 7 * _DAY
        or f.fit_at != day - timedelta(minutes=40)
        or f.truth_as_of != day + _DAY
        or f.ols_training_count != 168
        or len(f.evidence) != 192
        or any(t.exclusion_reasons for t in f.evidence)
        or any(n != 24 for c in coverage.values() for n in c.values())
        or f.common_targets != tuple(day + timedelta(hours=h) for h in range(24))
        or f.weekly_common_mae.case_count != 24
        or f.ols_common_mae.case_count != 24
    ):
        raise ValueError("Incomplete rolling origin.")
    evaluation = []
    for row, case, pred in zip(f.evidence[168:], f.weekly_cases, f.ols_predictions, strict=True):
        values = {"previous_week": case.predicted_value_mw, "lag_24h_168h": pred.predicted_value_mw}
        evaluation.append(
            {
                **_target(row),
                "predicted_mw": values,
                "absolute_error_mw": {m: abs(v - case.actual_value_mw) for m, v in values.items()},
                "common": row.target_timestamp in f.common_targets,
            }
        )
    return {
        "fold_id": day.date().isoformat(),
        "schedule": {
            "context_start": (f.training_start - 7 * _DAY).isoformat(),
            "training_start": f.training_start.isoformat(),
            "training_end": day.isoformat(),
            "fit_at": f.fit_at.isoformat(),
            "issue_at": f.evidence[168].issue_at.isoformat(),
            "evaluation_start": day.isoformat(),
            "evaluation_end": (day + _DAY).isoformat(),
            "truth_as_of": f.truth_as_of.isoformat(),
        },
        "ols_training_count": f.ols_training_count,
        "ols_fit": asdict(f.ols_fit),
        "coverage": coverage,
        "exclusions": {p: _exclusions(f.evidence, p) for p in ("training", "evaluation")},
        "training": [_target(t) for t in f.evidence[:168]],
        "evaluation": evaluation,
        "common_mae": {
            "previous_week": asdict(f.weekly_common_mae),
            "lag_24h_168h": asdict(f.ols_common_mae),
        },
    }


def _report() -> dict[str, object]:
    history = _observations()
    if len(history) != 528:
        raise ValueError("Unexpected observation count.")
    prefix = _identity(history[:360], "v1", 35281, _V1_DIGEST)
    dataset = _identity(history, "v2", 51745, _V2_DIGEST)
    result = run_synthetic_consumer_load_walk_forward(
        consumer_id=_CONSUMER, observations=history, first_evaluation_start=_FIRST
    )
    if (
        result.consumer_id != _CONSUMER
        or len(result.folds) != 7
        or result.weekly_pooled_mae.case_count != 168
        or result.ols_pooled_mae.case_count != 168
    ):
        raise ValueError("Incomplete rolling comparison.")
    evidence = tuple(t for f in result.folds for t in f.evidence)
    return {
        "experiment_id": "EXP-20261223-03",
        "synthetic_only": True,
        "consumer_id": result.consumer_id,
        "dataset": {
            **dataset,
            "id": "synthetic-consumer-load-hourly",
            "prefix": prefix,
            "first_timestamp": _START.isoformat(),
            "last_timestamp": history[-1].record.timestamp.isoformat(),
            "measurement": "instantaneous MW",
            "availability_delay_minutes": 5,
        },
        "policy": {
            "fold_count": 7,
            "training_hours": 168,
            "context_hours": 168,
            "stride_hours": 24,
            "evaluation_hours": 24,
            "truth_cutoff_inclusive": True,
        },
        "folds": [_fold(result, i) for i in range(7)],
        "aggregate": {
            "ols_training_count": sum(f.ols_training_count for f in result.folds),
            "evidence_count": len(evidence),
            "coverage": {m: _coverage(result, m) for m in _METHODS},
            "exclusions": {p: _exclusions(evidence, p) for p in ("training", "evaluation")},
            "pooled_mae": {
                "previous_week": asdict(result.weekly_pooled_mae),
                "lag_24h_168h": asdict(result.ols_pooled_mae),
            },
        },
    }


def main() -> int:
    """Write a single complete deterministic report."""
    try:
        payload = json.dumps(
            _report(), sort_keys=True, ensure_ascii=True, allow_nan=False, indent=2
        )
        sys.stdout.write(payload + "\n")
    except Exception:
        sys.stderr.write("Synthetic Consumer Load walk-forward comparison failed.\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
