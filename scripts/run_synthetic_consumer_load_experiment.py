"""Run the fixed synthetic Consumer Load v1 experiment and emit deterministic JSON."""

import json
import sys
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from math import isfinite

from energy_trading.domain.models.observations import ConsumptionRecord
from energy_trading.ml.consumer_load.synthetic_experiment import (
    SyntheticConsumerLoadExperimentResult,
    run_synthetic_consumer_load_experiment,
)
from energy_trading.ml.consumer_load.synthetic_holdout import (
    SyntheticConsumerLoadObservation,
    SyntheticConsumerLoadTargetEvidence,
)

_CONSUMER = "synthetic-load"
_START = datetime(2026, 1, 1, tzinfo=UTC)
_TRAINING = datetime(2026, 1, 8, tzinfo=UTC)
_EVALUATION = datetime(2026, 1, 15, tzinfo=UTC)
_FIT = datetime(2026, 1, 14, 23, 20, tzinfo=UTC)
_TRUTH = datetime(2026, 1, 16, tzinfo=UTC)
_V1_DIGEST = "207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c"


def build_observations() -> tuple[SyntheticConsumerLoadObservation, ...]:
    """Construct fifteen days of instantaneous hourly power, final five minutes later."""
    observations = []
    for d in range(15):
        for h in range(24):
            timestamp = _START + timedelta(days=d, hours=h)
            record = ConsumptionRecord(
                consumer_id=_CONSUMER,
                timestamp=timestamp,
                value_mw=2.0 + (12 - abs(12 - h)) / 8 + (d % 7) / 8 + (d // 7) * (h % 5) / 16,
            )
            observations.append(
                SyntheticConsumerLoadObservation(record, timestamp + timedelta(minutes=5))
            )
    return tuple(observations)


def fingerprint_input(observations: tuple[SyntheticConsumerLoadObservation, ...]) -> bytes:
    """Encode v1 observations in generation order, independently of the experiment schedule."""
    rows = [
        [
            o.record.consumer_id,
            o.record.timestamp.isoformat(),
            o.available_at.isoformat(),
            o.record.value_mw.hex(),
        ]
        for o in observations
    ]
    return json.dumps(rows, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode(
        "utf-8"
    )


def coverage(result: SyntheticConsumerLoadExperimentResult) -> dict[str, dict[str, int]]:
    """Count input and truth availability over all intended evaluation targets."""
    targets = [t for t in result.evidence if t.partition == "evaluation"]
    counts = {}
    for name, produced in (
        ("persistence", len(result.persistence_cases)),
        ("lag_24h", len(result.daily_predictions)),
        ("lag_24h_168h", len(result.weekly_predictions)),
    ):
        eligible = [
            t
            for t in targets
            if t.lag_24h is not None and (name != "lag_24h_168h" or t.lag_168h is not None)
        ]
        counts[name] = {
            "intended": len(targets),
            "eligible_inputs": len(eligible),
            "eligible_truth": sum(t.actual is not None for t in targets),
            "scoreable": sum(t.actual is not None for t in eligible),
            "produced": produced,
            "common": result.comparison.case_count,
        }
    return counts


def _target(target: SyntheticConsumerLoadTargetEvidence) -> dict[str, object]:
    return {
        "target_timestamp": target.target_timestamp.isoformat(),
        "issue_at": target.issue_at.isoformat(),
        "exclusion_reasons": target.exclusion_reasons,
        "lag_24h_mw": target.lag_24h.record.value_mw if target.lag_24h else None,
        "lag_168h_mw": target.lag_168h.record.value_mw if target.lag_168h else None,
        "actual_mw": target.actual.record.value_mw if target.actual else None,
    }


def evaluation_rows(result: SyntheticConsumerLoadExperimentResult) -> list[dict[str, object]]:
    """Present even unscored targets, with nulls for missing evidence."""
    by_model = {
        "persistence": {p.target_timestamp: p.predicted_value_mw for p in result.persistence_cases},
        "lag_24h": {p.target_timestamp: p.predicted_value_mw for p in result.daily_predictions},
        "lag_24h_168h": {
            p.target_timestamp: p.predicted_value_mw for p in result.weekly_predictions
        },
    }
    rows = []
    for t in result.evidence:
        if t.partition != "evaluation":
            continue
        predicted = {name: values.get(t.target_timestamp) for name, values in by_model.items()}
        errors = {
            name: abs(mw - t.actual.record.value_mw) if mw is not None and t.actual else None
            for name, mw in predicted.items()
        }
        rows.append(
            {
                **_target(t),
                "predicted_mw": predicted,
                "absolute_error_mw": errors,
                "common": t.target_timestamp in result.common_targets,
            }
        )
    return rows


def _report() -> dict[str, object]:
    observations = build_observations()
    raw = fingerprint_input(observations)
    digest = sha256(raw).hexdigest()
    if len(observations) != 360 or len(raw) != 35281 or digest != _V1_DIGEST:
        raise ValueError("Unexpected dataset identity.")
    result = run_synthetic_consumer_load_experiment(
        consumer_id=_CONSUMER,
        observations=observations,
        training_start=_TRAINING,
        evaluation_start=_EVALUATION,
        fit_at=_FIT,
        truth_as_of=_TRUTH,
    )
    counts = coverage(result)
    exclusions = Counter(reason for t in result.evidence for reason in t.exclusion_reasons)
    comparison = result.comparison
    if (
        len(result.evidence) != 192
        or exclusions
        or result.daily_training_count != 168
        or result.weekly_training_count != 168
        or any(value != 24 for model in counts.values() for value in model.values())
        or result.common_targets != tuple(o.record.timestamp for o in observations[-24:])
        or not all(
            isfinite(v) and v >= 0
            for v in (
                comparison.persistence_mae_mw,
                comparison.lag_24h_mae_mw,
                comparison.lag_24h_168h_mae_mw,
            )
        )
    ):
        raise ValueError("Incomplete synthetic experiment.")
    return {
        "experiment_id": "EXP-20261223-01",
        "synthetic_only": True,
        "consumer_id": _CONSUMER,
        "dataset": {
            "id": "synthetic-consumer-load-hourly",
            "version": "v1",
            "sha256": digest,
            "observations": len(observations),
            "context_hours": 168,
            "first_timestamp": _START.isoformat(),
            "availability_delay_minutes": 5,
            "measurement": "instantaneous MW",
        },
        "schedule": {
            "training_start": result.training_start.isoformat(),
            "evaluation_start": result.evaluation_start.isoformat(),
            "evaluation_end": (result.evaluation_start + timedelta(days=1)).isoformat(),
            "fit_at": result.fit_at.isoformat(),
            "evaluation_issue": result.evidence[168].issue_at.isoformat(),
            "truth_as_of": result.truth_as_of.isoformat(),
        },
        "training_counts": {
            "lag_24h": result.daily_training_count,
            "lag_24h_168h": result.weekly_training_count,
        },
        "coverage": counts,
        "exclusions_by_reason": dict(exclusions),
        "fits": {"lag_24h": asdict(result.daily_fit), "lag_24h_168h": asdict(result.weekly_fit)},
        "comparison": asdict(comparison),
        "training": [_target(t) for t in result.evidence if t.partition == "training"],
        "evaluation": evaluation_rows(result),
    }


def main() -> int:
    """Serialize completely before writing any success evidence."""
    try:
        payload = json.dumps(
            _report(), sort_keys=True, ensure_ascii=True, allow_nan=False, indent=2
        )
        sys.stdout.write(payload + "\n")
    except Exception:
        sys.stderr.write("Synthetic Consumer Load experiment failed.\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
