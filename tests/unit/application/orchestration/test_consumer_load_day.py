"""Daily eligibility and one-shot load inference over canonical evidence."""

from datetime import UTC, date, datetime, timedelta
from typing import cast

import pytest

from energy_trading.application.agents.base import AgentName
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.orchestration.consumer_load_day import forecast_consumer_load_day
from energy_trading.application.ports.consumer_load_forecast_model import (
    ConsumerLoadForecastModelRequest,
)
from energy_trading.application.ports.structured_ingestion import StructuredIngestionResult
from energy_trading.domain.models import ConsumptionRecord, LoadForecastPoint

DAY = date(2026, 10, 1)
ISSUE = datetime(2026, 9, 30, 23, 30, tzinfo=UTC)
AVAILABLE = datetime(2026, 9, 30, 23, tzinfo=UTC)
TARGETS = tuple(datetime(2026, 10, 1, h, tzinfo=UTC) for h in range(24))
HISTORY = tuple(
    ConsumptionRecord(
        consumer_id="C001", timestamp=datetime(2026, 9, 30, h, tzinfo=UTC), value_mw=float(h)
    )
    for h in reversed(range(24))
)
POINTS = tuple(
    LoadForecastPoint(
        forecast_run_id="run-1",
        consumer_id="C001",
        generated_at=ISSUE,
        target_timestamp=t,
        value_mw=123.25,
    )
    for t in TARGETS
)


class Observer:
    name = AgentName.CONSUMER_LOAD_FORECAST

    def __init__(self, result: object = POINTS) -> None:
        self.requests: list[ConsumerLoadForecastModelRequest] = []
        self.result = result

    async def run(self, request: ConsumerLoadForecastModelRequest) -> tuple[LoadForecastPoint, ...]:
        self.requests.append(request)
        return cast(tuple[LoadForecastPoint, ...], self.result)


async def _execute(
    agent: Observer,
    history: tuple[ConsumptionRecord, ...] = HISTORY,
    *,
    day: date = DAY,
    available: datetime = AVAILABLE,
    issued: datetime = ISSUE,
    source: str = "local",
) -> tuple[LoadForecastPoint, ...]:
    return await forecast_consumer_load_day(
        batch=StructuredIngestionResult(source, history, (), ()),
        expected_source="local",
        consumer_id="C001",
        forecast_run_id="run-1",
        forecast_day=day,
        snapshot_available_at=available,
        generated_at=issued,
        agent=agent,
    )


async def test_preserves_history_and_delegates_once_without_recomputing_values() -> None:
    agent = Observer()
    assert await _execute(agent) is POINTS
    (request,) = agent.requests
    assert request.history is HISTORY
    assert request.target_timestamps == TARGETS
    assert request.generated_at == ISSUE
    assert request.forecast_run_id == "run-1"
    assert request.consumer_id == "C001"


@pytest.mark.parametrize("hour", [0, 12, 23])
async def test_missing_lag_identified_before_inference(hour: int) -> None:
    agent = Observer()
    with pytest.raises(InvalidRequestError, match=f"2026-09-30T{hour:02}:00:00Z"):
        await _execute(agent, tuple(r for r in HISTORY if r.timestamp.hour != hour))
    assert agent.requests == []


@pytest.mark.parametrize(
    "available,issue",
    [
        (AVAILABLE - timedelta(microseconds=1), ISSUE),
        (AVAILABLE, AVAILABLE),
        (ISSUE, AVAILABLE),
        (AVAILABLE, TARGETS[0]),
        (AVAILABLE, TARGETS[1]),
        (AVAILABLE.replace(tzinfo=None), ISSUE),
        (AVAILABLE, ISSUE.replace(tzinfo=None)),
    ],
)
async def test_timing_invalid_before_agent(available: datetime, issue: datetime) -> None:
    agent = Observer()
    with pytest.raises(InvalidRequestError):
        await _execute(agent, available=available, issued=issue)
    assert agent.requests == []


@pytest.mark.parametrize("day", [date.min, date.max, ISSUE])
async def test_requires_representable_full_day(day: date) -> None:
    agent = Observer()
    with pytest.raises(InvalidRequestError, match="representable"):
        await _execute(agent, day=day)
    assert agent.requests == []


@pytest.mark.parametrize(
    "history",
    [
        (),
        HISTORY + HISTORY[:1],
        HISTORY + (HISTORY[0].model_copy(update={"value_mw": 99.0}),),
        HISTORY + (HISTORY[0].model_copy(update={"timestamp": TARGETS[0]}),),
        HISTORY + (HISTORY[0].model_copy(update={"timestamp": AVAILABLE - timedelta(days=1)}),),
        (HISTORY[0].model_copy(update={"consumer_id": "C002"}), *HISTORY[1:]),
        (
            HISTORY[1].model_copy(update={"timestamp": AVAILABLE - timedelta(seconds=1)}),
            *HISTORY[1:],
        ),
        (HISTORY[0].model_copy(update={"value_mw": float("nan")}), *HISTORY[1:]),
    ],
)
async def test_entire_history_qualified_before_inference(
    history: tuple[ConsumptionRecord, ...],
) -> None:
    agent = Observer()
    with pytest.raises(InvalidRequestError):
        await _execute(agent, history)
    assert agent.requests == []


async def test_mismatched_source_and_observation_after_availability() -> None:
    agent = Observer()
    with pytest.raises(InvalidRequestError, match="source"):
        await _execute(agent, source="other")
    late = HISTORY[0].model_copy(update={"timestamp": AVAILABLE + timedelta(minutes=1)})
    with pytest.raises(InvalidRequestError, match="after declared"):
        await _execute(agent, (late, *HISTORY[1:]))
    assert agent.requests == []


@pytest.mark.parametrize(
    "result",
    [
        None,
        [],
        list(POINTS),
        (),
        POINTS[:-1],
        (*POINTS, POINTS[0]),
        POINTS[::-1],
        (*POINTS[:-1], POINTS[0]),
        (*POINTS[:-1], None),
        (*POINTS[:-1], object.__new__(LoadForecastPoint)),
    ],
)
async def test_rejects_malformed_forecast_without_retry(result: object) -> None:
    agent = Observer(result)
    with pytest.raises(InvalidRequestError):
        await _execute(agent)
    assert len(agent.requests) == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("consumer_id", "C002"),
        ("forecast_run_id", "another-run"),
        ("generated_at", AVAILABLE),
        ("generated_at", ISSUE.replace(tzinfo=None)),
        ("target_timestamp", ISSUE),
        ("target_timestamp", TARGETS[0].replace(tzinfo=None)),
        ("value_mw", float("nan")),
        ("value_mw", float("inf")),
        ("value_mw", -0.5),
        ("value_mw", False),
        ("value_mw", "0"),
    ],
)
async def test_invalid_forecast_field_invalidates_whole_result(field: str, value: object) -> None:
    first = POINTS[0].model_copy(update={field: value})
    agent = Observer((first, *POINTS[1:]))
    with pytest.raises(InvalidRequestError):
        await _execute(agent)
    assert len(agent.requests) == 1
