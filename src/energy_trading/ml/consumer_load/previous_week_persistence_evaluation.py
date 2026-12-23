"""Unweighted MW MAE over an ordered cohort of previous-week cases."""

from dataclasses import dataclass
from datetime import datetime
from math import isfinite

import energy_trading.ml.consumer_load.previous_week_persistence_backtest as backtest
from energy_trading.application.errors import InvalidRequestError
from energy_trading.domain.value_objects.quantities import NonNegativeMW
from energy_trading.domain.value_objects.time import to_utc


@dataclass(frozen=True, slots=True)
class PreviousWeekPersistenceMAEResult:
    """Score over exactly the supplied cases."""

    case_count: int
    mae_mw: NonNegativeMW


def _target(value: object) -> datetime:
    if isinstance(value, datetime) and value.tzinfo is not None:
        try:
            if value.utcoffset() is not None:
                return to_utc(value)
        except (OverflowError, ValueError, TypeError, NotImplementedError):
            pass
    raise InvalidRequestError("Weekly MAE requires representable aware target timestamps.")


def evaluate_previous_week_persistence_mae(
    *, cases: tuple[backtest.PreviousWeekPersistenceBacktestCase, ...]
) -> PreviousWeekPersistenceMAEResult:
    """Reject unsafe intermediate arithmetic even if the exact mean would fit."""
    if not isinstance(cases, tuple) or not cases:
        raise InvalidRequestError("Weekly MAE requires a nonempty tuple of cases.")
    previous = None
    total = 0.0
    for case in cases:
        if not isinstance(case, backtest.PreviousWeekPersistenceBacktestCase):
            raise InvalidRequestError("Weekly MAE requires previous-week cases.")
        consumer = case.consumer_id
        if (
            not isinstance(consumer, str)
            or not consumer
            or consumer != consumer.strip()
            or consumer != cases[0].consumer_id
        ):
            raise InvalidRequestError("Weekly MAE requires one consumer.")
        target = _target(case.target_timestamp)
        if previous is not None and target <= previous:
            raise InvalidRequestError("Weekly MAE requires strictly increasing timestamps.")
        previous = target
        for mw in (case.predicted_value_mw, case.actual_value_mw):
            if not isinstance(mw, float) or not isfinite(mw) or mw < 0:
                raise InvalidRequestError("Weekly MAE requires finite nonnegative MW.")
        error = abs(case.predicted_value_mw - case.actual_value_mw)
        if not isfinite(error):
            raise InvalidRequestError("Weekly MAE requires finite absolute errors.")
        total += error
        if not isfinite(total):
            raise InvalidRequestError("Weekly MAE requires a finite error total.")
    mae = total / len(cases)
    if not isfinite(mae) or mae < 0:
        raise InvalidRequestError("Weekly MAE requires a finite nonnegative mean.")
    return PreviousWeekPersistenceMAEResult(case_count=len(cases), mae_mw=mae)
