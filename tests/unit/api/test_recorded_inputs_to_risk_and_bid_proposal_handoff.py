"""Offline continuation from recorded workflow inputs to the proposal handoff."""

from dataclasses import dataclass, replace
from datetime import date
from typing import Literal
from unittest.mock import DEFAULT, AsyncMock

import pytest

from energy_trading.application.agents.generation_availability import GenerationAvailabilityResult
from energy_trading.application.agents.hydro_resources import HydroResourcesResult
from energy_trading.application.agents.regulatory_intelligence import RegulatoryIntelligenceResult
from energy_trading.application.errors import InvalidRequestError, ResourceNotFoundError
from energy_trading.application.orchestration.forecasting_success import ForecastingSuccess
from energy_trading.application.orchestration.parallel_ingestion import ParallelIngestionSuccess
from energy_trading.application.orchestration.parallel_ingestion_success_read import (
    ParallelIngestionSuccessReadPort,
)
from energy_trading.application.orchestration.parallel_ingestion_workflow import (
    ParallelIngestionWorkflowStep,
)
from energy_trading.application.orchestration.regulatory_intelligence_result_read import (
    RegulatoryIntelligenceResultReadPort,
)
from energy_trading.application.orchestration.regulatory_intelligence_workflow_step import (
    RegulatoryIntelligenceWorkflowRequest,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_continuation import (
    continue_to_proposals,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_execution import (
    RiskAndBidProposalExecutionService,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_handoff import (
    RiskAndBidProposalHandoff,
)
from energy_trading.application.orchestration.state import (
    WorkflowPhase,
    WorkflowState,
    WorkflowStatus,
)
from energy_trading.application.ports.portfolio_risk_assessment import (
    PortfolioRiskAssessmentRequest,
)
from energy_trading.application.ports.trading_strategy_bid import TradingStrategyBidRequest
from energy_trading.domain.models.observations import HydroRecord
from energy_trading.domain.models.trading import MarketBid, RiskAssessment
from energy_trading.infrastructure.orchestration.parallel_ingestion_context import (
    InMemoryParallelIngestionWorkflowContext,
)
from energy_trading.infrastructure.orchestration.regulatory_intelligence_context import (
    InMemoryRegulatoryIntelligenceWorkflowContext,
)
from tests.unit.api.test_forecasting_to_risk_and_bid_proposal_handoff_vertical_slice import (
    _assessment,
    _ConsumerLoadModel,
    _DAMPriceModel,
    _HandoffConstructionRecorder,
    _load_points,
    _plan,
    _price_points,
    _proposals,
    _state,
    _Vertical,
)
from tests.unit.api.test_forecasting_to_risk_and_bid_proposal_handoff_vertical_slice import (
    handoff_recorder as handoff_recorder,
)
from tests.unit.domain._factories import availability, constraint, utc
from tests.unit.infrastructure.orchestration.test_parallel_ingestion_context import (
    _plan as _ingestion_plan,
)
from tests.unit.infrastructure.orchestration.test_parallel_ingestion_context import (
    _SequenceExecutor,
)
from tests.unit.infrastructure.orchestration.test_parallel_ingestion_context import (
    _success as _ingestion_success,
)
from tests.unit.infrastructure.orchestration.test_regulatory_intelligence_context import (
    _node,
    _QueryExecutionFake,
)


class _RecordingUpstreamReaders:
    def __init__(
        self,
        ingestion: ParallelIngestionSuccessReadPort,
        regulatory: RegulatoryIntelligenceResultReadPort,
        events: list[tuple[str, str]],
    ) -> None:
        self._ingestion = ingestion
        self._regulatory = regulatory
        self._events = events
        self.ingestion_calls: list[str] = []
        self.regulatory_calls: list[str] = []
        self.ingestion_results: dict[str, ParallelIngestionSuccess] = {}
        self.regulatory_results: dict[str, RegulatoryIntelligenceResult] = {}

    async def get_success(self, *, workflow_id: str) -> ParallelIngestionSuccess:
        self.ingestion_calls.append(workflow_id)
        result = await self._ingestion.get_success(workflow_id=workflow_id)
        self.ingestion_results[workflow_id] = result
        self._events.append(("ingestion_read", workflow_id))
        return result

    async def get_result(self, *, workflow_id: str) -> RegulatoryIntelligenceResult:
        self.regulatory_calls.append(workflow_id)
        result = await self._regulatory.get_result(workflow_id=workflow_id)
        self.regulatory_results[workflow_id] = result
        self._events.append(("regulatory_read", workflow_id))
        return result


@dataclass
class _Scenario:
    vertical: _Vertical
    readers: _RecordingUpstreamReaders
    coordinator: RiskAndBidProposalExecutionService
    coordinator_call: AsyncMock
    states: list[WorkflowState]
    forecasts: dict[str, ForecastingSuccess]
    ingestion: dict[str, ParallelIngestionSuccess]
    regulatory: dict[str, RegulatoryIntelligenceResult]
    assessments: dict[str, RiskAssessment]
    proposals: dict[str, tuple[MarketBid, ...]]


async def _prepare(
    monkeypatch: pytest.MonkeyPatch,
    states: tuple[WorkflowState, ...],
    *,
    missing: Literal["ingestion", "regulatory"] | None = None,
    empty_regulatory: bool = False,
) -> _Scenario:
    suffixes = {state.workflow_id: str(index) for index, state in enumerate(states, start=1)}
    ingestion = {
        key: replace(
            _ingestion_success(),
            generation_availability=GenerationAvailabilityResult(
                records=(availability(asset_id=f"asset-{suffix}"),)
            ),
            hydro_resources=HydroResourcesResult(
                records=(HydroRecord(resource_id=f"hydro-{suffix}", timestamp=utc()),)
            ),
        )
        for key, suffix in suffixes.items()
        if missing != "ingestion"
    }
    regulatory = {
        key: RegulatoryIntelligenceResult(
            constraints=() if empty_regulatory else (constraint(constraint_id=f"rule-{suffix}"),)
        )
        for key, suffix in suffixes.items()
        if missing != "regulatory"
    }
    assessments = {key: _assessment(f"assessment-{suffix}") for key, suffix in suffixes.items()}
    proposals = {key: _proposals(f"bid-{suffix}") for key, suffix in suffixes.items()}
    vertical = _Vertical(
        plans={key: _plan(suffix) for key, suffix in suffixes.items()},
        consumer_model=_ConsumerLoadModel(
            {f"load-run-{suffix}": _load_points(suffix) for suffix in suffixes.values()}
        ),
        dam_model=_DAMPriceModel(
            {f"price-run-{suffix}": _price_points(suffix) for suffix in suffixes.values()}
        ),
        assessment_results=assessments,
        bid_results={**proposals},
    )

    ingestion_context = InMemoryParallelIngestionWorkflowContext(
        {key: _ingestion_plan() for key in suffixes}
    )
    ingestion_step = ParallelIngestionWorkflowStep(
        context=ingestion_context,
        executor=_SequenceExecutor(tuple(ingestion.values())),
    )
    regulatory_context = InMemoryRegulatoryIntelligenceWorkflowContext(
        {
            key: RegulatoryIntelligenceWorkflowRequest(query_text=f"Rules for {key}", limit=3)
            for key in suffixes
        }
    )
    regulatory_node = _node(regulatory_context, _QueryExecutionFake(tuple(regulatory.values())))
    readers = _RecordingUpstreamReaders(ingestion_context, regulatory_context, vertical.events)

    recorded_forecasts: dict[str, ForecastingSuccess] = {}
    record_forecast = vertical.wrapper.record_success

    async def observe_forecast_write(*, state: WorkflowState, success: ForecastingSuccess) -> None:
        await record_forecast(state=state, success=success)
        recorded_forecasts[state.workflow_id] = success

    monkeypatch.setattr(vertical.wrapper, "record_success", observe_forecast_write)
    returned_states = []
    for state in states:
        if state.workflow_id in ingestion:
            await ingestion_step.run(replace(state, phase=WorkflowPhase.INGESTION))
        if state.workflow_id in regulatory:
            await regulatory_node.run(replace(state, phase=WorkflowPhase.CONTRACT))
        returned = await vertical.run_graph(state)
        assert _identity(returned) == _identity(state)
        assert returned.phase is WorkflowPhase.RISK_AND_BID
        assert returned.status is WorkflowStatus.RUNNING
        assert returned.workflow_id in recorded_forecasts
        returned_states.append(returned)

    # Confirm the other input exists before attempting either missing-record case.
    if missing == "regulatory":
        for key, success in ingestion.items():
            assert await ingestion_context.get_success(workflow_id=key) is success
    if missing == "ingestion":
        for key, result in regulatory.items():
            assert await regulatory_context.get_result(workflow_id=key) is result

    vertical.build_downstream()
    assert vertical.risk_service is not None
    assert vertical.handoff_service is not None
    coordinator = RiskAndBidProposalExecutionService(
        forecast_reader=vertical.reader,
        risk_service=vertical.risk_service,
        handoff_service=vertical.handoff_service,
    )

    def observe_coordinator_call(*, workflow_id: str, **_kwargs: object) -> object:
        vertical.events.append(("coordinate", workflow_id))
        return DEFAULT

    coordinator_call = AsyncMock(wraps=coordinator.execute, side_effect=observe_coordinator_call)
    monkeypatch.setattr(coordinator, "execute", coordinator_call)
    return _Scenario(
        vertical=vertical,
        readers=readers,
        coordinator=coordinator,
        coordinator_call=coordinator_call,
        states=returned_states,
        forecasts=recorded_forecasts,
        ingestion=ingestion,
        regulatory=regulatory,
        assessments=assessments,
        proposals=proposals,
    )


def _identity(
    value: WorkflowState
    | PortfolioRiskAssessmentRequest
    | TradingStrategyBidRequest
    | RiskAndBidProposalHandoff,
) -> tuple[str, str, date]:
    return value.workflow_id, value.portfolio_id, value.delivery_date


async def _assert_success(
    scenario: _Scenario, state: WorkflowState, recorder: _HandoffConstructionRecorder
) -> None:
    key = state.workflow_id
    vertical = scenario.vertical
    calls_before = scenario.coordinator_call.await_count
    events_before = len(vertical.events)
    handoff = await continue_to_proposals(
        state,
        ingestion_reader=scenario.readers,
        regulatory_reader=scenario.readers,
        coordinator=scenario.coordinator,
    )

    assert scenario.readers.ingestion_calls[calls_before:] == [key]
    assert scenario.readers.regulatory_calls[calls_before:] == [key]
    events = vertical.events[events_before:]
    assert sorted(events[:2]) == [("ingestion_read", key), ("regulatory_read", key)]
    assert events[2:] == [
        ("coordinate", key),
        ("risk_read", key),
        ("assess", key),
        ("propose_bids", key),
    ]
    assert (
        scenario.coordinator_call.call_count
        == scenario.coordinator_call.await_count
        == calls_before + 1
    )
    (forecast,) = vertical.reader.returned[calls_before:]
    (assessment_request,) = vertical.assessment_port.calls[calls_before:]
    (bid_request,) = vertical.bid_port.calls[calls_before:]
    (constructed,) = recorder.constructed[calls_before:]

    ingestion = scenario.readers.ingestion_results[key]
    regulatory = scenario.readers.regulatory_results[key]
    assert ingestion is scenario.ingestion[key]
    assert regulatory is scenario.regulatory[key]
    assert (
        _identity(assessment_request)
        == _identity(bid_request)
        == _identity(handoff)
        == _identity(state)
    )
    assert assessment_request.generation_availability is ingestion.generation_availability.records
    assert assessment_request.hydro_resources is ingestion.hydro_resources.records
    assert assessment_request.regulatory_constraints is regulatory.constraints
    assert bid_request.generation_availability is ingestion.generation_availability.records
    assert bid_request.regulatory_constraints is regulatory.constraints
    assert forecast is scenario.forecasts[key]
    assert assessment_request.forecasting_success is bid_request.forecasting_success is forecast
    assert handoff.forecasting_success is forecast
    assert bid_request.risk_assessment is handoff.risk_assessment is scenario.assessments[key]
    assert handoff is constructed
    assert handoff.bid_proposals is scenario.proposals[key]


async def test_continuation_uses_each_workflows_recorded_inputs(
    monkeypatch: pytest.MonkeyPatch, handoff_recorder: _HandoffConstructionRecorder
) -> None:
    first = _state(
        workflow_id="workflow-A", portfolio_id="portfolio-A", delivery_date=date(2026, 10, 1)
    )
    second = _state(
        workflow_id="workflow-B", portfolio_id="portfolio-B", delivery_date=date(2026, 10, 2)
    )
    scenario = await _prepare(monkeypatch, (first, second))
    await _assert_success(scenario, scenario.states[1], handoff_recorder)
    await _assert_success(scenario, scenario.states[0], handoff_recorder)


@pytest.mark.parametrize(
    ("missing", "message"),
    [
        ("ingestion", "Parallel-ingestion success was not found."),
        ("regulatory", "Regulatory result was not found."),
    ],
)
async def test_missing_record_blocks_the_coordinator(
    monkeypatch: pytest.MonkeyPatch,
    handoff_recorder: _HandoffConstructionRecorder,
    missing: Literal["ingestion", "regulatory"],
    message: str,
) -> None:
    scenario = await _prepare(monkeypatch, (_state(),), missing=missing)
    (state,) = scenario.states
    with pytest.raises(ResourceNotFoundError) as failure:
        await continue_to_proposals(
            state,
            ingestion_reader=scenario.readers,
            regulatory_reader=scenario.readers,
            coordinator=scenario.coordinator,
        )

    assert failure.value.message == message
    missing_calls = (
        scenario.readers.ingestion_calls
        if missing == "ingestion"
        else scenario.readers.regulatory_calls
    )
    assert missing_calls == [state.workflow_id]
    scenario.coordinator_call.assert_not_called()
    assert not scenario.vertical.reader.returned
    assert not any(event == "risk_read" for event, _ in scenario.vertical.events)
    assert not scenario.vertical.assessment_port.calls
    assert not scenario.vertical.bid_port.calls
    assert not handoff_recorder.constructed


async def test_recorded_empty_regulatory_result_reaches_both_requests(
    monkeypatch: pytest.MonkeyPatch, handoff_recorder: _HandoffConstructionRecorder
) -> None:
    scenario = await _prepare(monkeypatch, (_state(),), empty_regulatory=True)
    (state,) = scenario.states
    await _assert_success(scenario, state, handoff_recorder)
    assert scenario.readers.regulatory_results[state.workflow_id].constraints == ()


@pytest.mark.parametrize(
    ("phase", "status"),
    [
        pytest.param(WorkflowPhase.FORECASTING, WorkflowStatus.RUNNING, id="wrong-phase"),
        pytest.param(WorkflowPhase.RISK_AND_BID, WorkflowStatus.FAILED, id="wrong-status"),
    ],
)
async def test_ineligible_state_is_rejected_before_reading_inputs(
    monkeypatch: pytest.MonkeyPatch, phase: WorkflowPhase, status: WorkflowStatus
) -> None:
    scenario = await _prepare(monkeypatch, (_state(),))
    (state,) = scenario.states
    ineligible = replace(state, phase=phase, status=status)

    with pytest.raises(InvalidRequestError):
        await continue_to_proposals(
            ineligible,
            ingestion_reader=scenario.readers,
            regulatory_reader=scenario.readers,
            coordinator=scenario.coordinator,
        )

    assert scenario.readers.ingestion_calls == []
    assert scenario.readers.regulatory_calls == []
    scenario.coordinator_call.assert_not_called()
