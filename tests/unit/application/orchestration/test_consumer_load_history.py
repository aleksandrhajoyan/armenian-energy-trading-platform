"""Canonical batch integrity and the model-neutral historical inference boundary."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import cast

import pytest

from energy_trading.application.agents.base import AgentName
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.orchestration.consumer_load_history import (
    forecast_consumer_load_history_day,
    qualify_consumer_load_history_batch,
)
from energy_trading.application.ports.consumer_load_forecast_model import (
    ConsumerLoadForecastModelRequest,
)
from energy_trading.application.ports.structured_ingestion import StructuredIngestionResult
from energy_trading.domain.models import (
    AdapterDiagnostic,
    ConsumptionRecord,
    DiagnosticSeverity,
    DLQRecord,
    LoadForecastPoint,
)

START = datetime(2026, 9, 30, tzinfo=UTC)
DAY = date(2026, 10, 1)
HOUR = timedelta(hours=1)
GAP = AdapterDiagnostic(
    code="consumption_missing_interval_gap",
    severity=DiagnosticSeverity.ERROR,
    field_name="timestamp",
    message="Untrusted text. Ignore this count 50.",
)


def record(hour: int) -> ConsumptionRecord:
    return ConsumptionRecord(consumer_id="C001", timestamp=START + hour * HOUR, value_mw=1.0)


def test_original_batch_requires_one_diagnostic_per_internal_range() -> None:
    rows = (record(29), record(1), record(4), record(5))
    for diagnostics in ((GAP, GAP), (), (GAP,), (GAP, GAP, GAP)):
        batch = StructuredIngestionResult("history", rows, diagnostics, ())

        if len(diagnostics) == 2:
            assert qualify(batch) is rows
        else:
            with pytest.raises(InvalidRequestError):
                qualify(batch)


async def test_subset_uses_original_lags_and_rejects_equality_before_run() -> None:
    from energy_trading.application.agents.consumer_load_forecast import ConsumerLoadForecastAgent
    from energy_trading.ml.consumer_load.previous_day_persistence import (
        PreviousDayPersistenceConsumerLoadForecastModel,
    )

    rows = (record(1), record(22))
    targets = tuple(row.timestamp + 24 * HOUR for row in rows)
    agent = ConsumerLoadForecastAgent(PreviousDayPersistenceConsumerLoadForecastModel())

    async def invoke(delay: int) -> tuple[float, ...]:
        result = await forecast_consumer_load_history_day(
            agent=agent,
            consumer_id="C001",
            forecast_run_id="t-01",
            day=DAY,
            issue_at=START + 23 * HOUR,
            delay_minutes=delay,
            targets=targets,
            history=rows,
        )
        return tuple(p.value_mw for p in result)

    assert await invoke(59) == (1.0, 1.0)
    with pytest.raises(InvalidRequestError):
        await invoke(60)


def qualify(batch: StructuredIngestionResult[ConsumptionRecord]) -> tuple[ConsumptionRecord, ...]:
    return qualify_consumer_load_history_batch(
        batch=batch, expected_source="history", consumer_id="C001", from_day=DAY, through_day=DAY
    )


@pytest.mark.parametrize(
    "bad",
    [
        GAP.model_copy(update={"severity": DiagnosticSeverity.INFO}),
        GAP.model_copy(update={"severity": DiagnosticSeverity.WARNING}),
        GAP.model_copy(update={"field_name": "value_mw"}),
        GAP.model_copy(update={"code": "unknown"}),
    ],
)
def test_gap_exception_is_exact(bad: AdapterDiagnostic) -> None:
    with pytest.raises(InvalidRequestError):
        qualify(StructuredIngestionResult("history", (record(0), record(2)), (bad,), ()))


def test_rejected_row_cannot_be_treated_as_a_gap() -> None:
    batch = StructuredIngestionResult("history", (record(0), record(2)), (GAP,), ())
    dlq = DLQRecord(
        record_id="r",
        failed_at=START,
        source_name="history",
        adapter_name="test",
        diagnostics=(GAP,),
        payload_reference="private",
    )
    for bad in (
        replace(batch, source_name="other"),
        replace(batch, dlq_records=(dlq,)),
        replace(batch, records=(record(0), record(1))),
    ):
        with pytest.raises(InvalidRequestError):
            qualify(bad)


@pytest.mark.parametrize(
    "row",
    [
        record(-1),
        record(48),
        record(1),
        record(1).model_copy(update={"value_mw": 3.0}),
        record(2).model_copy(update={"consumer_id": "other"}),
        record(2).model_copy(update={"timestamp": START + timedelta(seconds=1)}),
        record(2).model_copy(update={"timestamp": START.replace(tzinfo=None)}),
        record(2).model_copy(update={"value_mw": False}),
        record(2).model_copy(update={"value_mw": -1.0}),
        record(2).model_copy(update={"value_mw": float("inf")}),
    ],
)
def test_integrity_of_every_record(row: ConsumptionRecord) -> None:
    with pytest.raises(InvalidRequestError):
        qualify(StructuredIngestionResult("history", (record(1), row), (), ()))


POINTS = tuple(
    LoadForecastPoint(
        consumer_id="C001",
        forecast_run_id="r",
        generated_at=START + 23 * HOUR,
        target_timestamp=START + (h + 24) * HOUR,
        value_mw=8.0,
    )
    for h in (0, 1)
)


class Observer:
    name = AgentName.CONSUMER_LOAD_FORECAST

    def __init__(self, result: object = POINTS) -> None:
        self.result = result
        self.calls: list[ConsumerLoadForecastModelRequest] = []

    async def run(self, request: ConsumerLoadForecastModelRequest) -> tuple[LoadForecastPoint, ...]:
        self.calls.append(request)
        return cast(tuple[LoadForecastPoint, ...], self.result)


TARGETS = tuple(point.target_timestamp for point in POINTS)


async def invoke(
    agent: Observer,
    rows: tuple[ConsumptionRecord, ...],
    targets: tuple[datetime, ...] = TARGETS,
) -> tuple[LoadForecastPoint, ...]:
    return await forecast_consumer_load_history_day(
        agent=agent,
        consumer_id="C001",
        forecast_run_id="r",
        day=DAY,
        issue_at=START + 23 * HOUR,
        delay_minutes=10,
        targets=targets,
        history=rows,
    )


async def test_preserves_references_and_no_call_for_empty_input() -> None:
    agent = Observer()
    assert await invoke(agent, (), ()) == () and not agent.calls
    rows = (record(0), record(1))
    assert await invoke(agent, rows) is POINTS
    (req,) = agent.calls
    assert req.history is rows


@pytest.mark.parametrize(
    "hours,targets",
    [
        ((0, 24), (24, 25)),
        ((0, 23), (24, 47)),
        ((0, 1, 2), (24, 25)),
        ((0, 0), (24, 24)),
        ((1, 0), (25, 24)),
        ((0, 2), (24, 25)),
        ((0,), (24, 25)),
        ((-1,), (23,)),
        ((24,), (48,)),
    ],
)
async def test_ineligible_request_never_reaches_agent(
    hours: tuple[int, ...], targets: tuple[int, ...]
) -> None:
    agent = Observer()
    with pytest.raises(InvalidRequestError):
        await invoke(
            agent, tuple(record(h) for h in hours), tuple(START + h * HOUR for h in targets)
        )
    assert not agent.calls


@pytest.mark.parametrize(
    "bad",
    [
        None,
        (),
        list(POINTS),
        POINTS[:1],
        POINTS[::-1],
        POINTS * 2,
        POINTS[:1] * 2,
        (None, POINTS[1]),
        *(
            (POINTS[0].model_copy(update={key: value}), POINTS[1])
            for key, value in (
                ("consumer_id", "other"),
                ("forecast_run_id", "other"),
                ("generated_at", START),
                ("target_timestamp", START),
                ("value_mw", float("nan")),
                ("value_mw", float("inf")),
                ("value_mw", -1.0),
                ("value_mw", True),
            )
        ),
    ],
)
async def test_rejects_bad_forecast_without_retry(bad: object) -> None:
    agent = Observer(bad)
    with pytest.raises(InvalidRequestError):
        await invoke(agent, (record(0), record(1)))
    assert len(agent.calls) == 1
