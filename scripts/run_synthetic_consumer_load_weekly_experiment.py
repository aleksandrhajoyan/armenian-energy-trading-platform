"""Reproduce the fixed v1 comparison on the previously examined synthetic holdout."""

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
from energy_trading.ml.consumer_load.synthetic_weekly_experiment import (
    SyntheticConsumerLoadWeeklyExperimentResult,
    run_synthetic_consumer_load_weekly_experiment,
)

_CONSUMER = "synthetic-load"
_START = datetime(2026, 1, 1, tzinfo=UTC)
_TRAINING = datetime(2026, 1, 8, tzinfo=UTC)
_EVALUATION = datetime(2026, 1, 15, tzinfo=UTC)
_FIT = datetime(2026, 1, 14, 23, 20, tzinfo=UTC)
_TRUTH = datetime(2026, 1, 16, tzinfo=UTC)
_V1_DIGEST = "207d77d999a5f0a3b6108b4a5eca73e479f7e3ee69abe966c39e7c50fa2b188c"


def build_observations() -> tuple[SyntheticConsumerLoadObservation, ...]:
    """Reproduce the independently pinned v1 formula in DATA_CONTRACTS.md."""
    observations = []
    for i in range(360):
        d, h = divmod(i, 24)
        at = _START + timedelta(hours=i)
        record = ConsumptionRecord(
            consumer_id=_CONSUMER,
            timestamp=at,
            value_mw=2.0 + (12 - abs(12 - h)) / 8 + (d % 7) / 8 + (d // 7) * (h % 5) / 16,
        )
        observations.append(SyntheticConsumerLoadObservation(record, at + timedelta(minutes=5)))
    return tuple(observations)


def fingerprint_input(observations: tuple[SyntheticConsumerLoadObservation, ...]) -> bytes:
    """Encode chronological observations independently of the comparison schedule."""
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
        "ascii"
    )


def coverage(result: SyntheticConsumerLoadWeeklyExperimentResult) -> dict[str, dict[str, int]]:
    """Keep each input denominator independent of truth and common membership."""
    targets = [t for t in result.evidence if t.partition == "evaluation"]
    weekly = [t for t in targets if t.lag_168h is not None]
    both = [t for t in weekly if t.lag_24h is not None]
    return {
        name: {
            "intended": len(targets),
            "eligible_inputs": len(inputs),
            "eligible_truth": sum(t.actual is not None for t in targets),
            "scoreable": sum(t.actual is not None for t in inputs),
            "produced": produced,
            "common": len(result.common_targets),
        }
        for name, inputs, produced in (
            ("previous_week", weekly, len(result.weekly_cases)),
            ("lag_24h_168h", both, len(result.ols_predictions)),
        )
    }


def _target(t: SyntheticConsumerLoadTargetEvidence) -> dict[str, object]:
    row: dict[str, object] = {
        "consumer_id": t.consumer_id,
        "target_timestamp": t.target_timestamp.isoformat(),
        "issue_at": t.issue_at.isoformat(),
        "exclusion_reasons": t.exclusion_reasons,
    }
    for role, obs in (("lag_24h", t.lag_24h), ("lag_168h", t.lag_168h), ("actual", t.actual)):
        row[role + "_mw"] = obs.record.value_mw if obs else None
        row[role + "_available_at"] = obs.available_at.isoformat() if obs else None
    return row


def evaluation_rows(result: SyntheticConsumerLoadWeeklyExperimentResult) -> list[dict[str, object]]:
    """Show labeled artifacts and errors even for weekly-only hours."""
    weekly = {c.target_timestamp: c.predicted_value_mw for c in result.weekly_cases}
    ols = {p.target_timestamp: p.predicted_value_mw for p in result.ols_predictions}
    rows = []
    for t in result.evidence:
        if t.partition == "evaluation":
            at = t.target_timestamp
            values = {"previous_week": weekly.get(at), "lag_24h_168h": ols.get(at)}
            errors = {
                name: abs(value - t.actual.record.value_mw)
                if value is not None and t.actual is not None
                else None
                for name, value in values.items()
            }
            rows.append(
                {
                    **_target(t),
                    "predicted_mw": values,
                    "absolute_error_mw": errors,
                    "common": at in result.common_targets,
                }
            )
    return rows


def _report() -> dict[str, object]:
    observations = build_observations()
    raw = fingerprint_input(observations)
    digest = sha256(raw).hexdigest()
    if len(observations) != 360 or len(raw) != 35281 or digest != _V1_DIGEST:
        raise ValueError("Unexpected v1 observations.")
    result = run_synthetic_consumer_load_weekly_experiment(
        consumer_id=_CONSUMER,
        observations=observations,
        training_start=_TRAINING,
        evaluation_start=_EVALUATION,
        fit_at=_FIT,
        truth_as_of=_TRUTH,
    )
    counts = coverage(result)
    reasons = Counter(reason for t in result.evidence for reason in t.exclusion_reasons)
    training = [_target(t) for t in result.evidence if t.partition == "training"]
    if (
        len(result.evidence) != 192
        or len(training) != 168
        or result.ols_training_count != 168
        or reasons
        or any(n != 24 for model in counts.values() for n in model.values())
        or result.common_targets != tuple(o.record.timestamp for o in observations[-24:])
        or result.weekly_common_mae.case_count != 24
        or result.ols_common_mae.case_count != 24
        or result.weekly_common_mae.mae_mw < 0
        or result.ols_common_mae.mae_mw < 0
    ):
        raise ValueError("Incomplete weekly comparison.")
    return {
        "experiment_id": "EXP-20261223-02",
        "synthetic_only": True,
        "previously_examined_holdout": True,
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
        "ols_training_count": result.ols_training_count,
        "ols_fit": asdict(result.ols_fit),
        "coverage": counts,
        "exclusions_by_reason": dict(reasons),
        "training": training,
        "evaluation": evaluation_rows(result),
        "comparison": {
            "case_count": len(result.common_targets),
            "previous_week_mae_mw": result.weekly_common_mae.mae_mw,
            "lag_24h_168h_mae_mw": result.ols_common_mae.mae_mw,
        },
    }


def main() -> int:
    """Serialize the entire report before exposing a successful result."""
    try:
        payload = json.dumps(
            _report(), sort_keys=True, ensure_ascii=True, allow_nan=False, indent=2
        )
        sys.stdout.write(payload + "\n")
    except Exception:
        sys.stderr.write("Synthetic weekly Consumer Load comparison failed.\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
