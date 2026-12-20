"""Exercise the Chief Orchestrator with real graph slices and proposal services."""

from dataclasses import replace
from datetime import date
from functools import partial
from typing import Literal
from unittest.mock import AsyncMock, create_autospec

import pytest

from energy_trading.api.composition.portfolio_risk_stack import (
    build_portfolio_risk_execution_service,
)
from energy_trading.api.composition.trading_strategy_proposal_handoff_stack import (
    build_trading_strategy_proposal_handoff_service,
)
from energy_trading.application.agents import chief_orchestrator
from energy_trading.application.agents.base import AgentName
from energy_trading.application.agents.chief_orchestrator import (
    ChiefOrchestratorAgent,
    ChiefOrchestratorRequest,
)
from energy_trading.application.agents.generation_availability import GenerationAvailabilityResult
from energy_trading.application.agents.regulatory_intelligence import RegulatoryIntelligenceResult
from energy_trading.application.errors import (
    DependencyUnavailableError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from energy_trading.application.orchestration.contract_completion import (
    ContractCompletionDecision,
    continue_to_ingestion,
)
from energy_trading.application.orchestration.forecasting_execution import ForecastingExecutionPort
from energy_trading.application.orchestration.forecasting_success import ForecastingSuccess
from energy_trading.application.orchestration.forecasting_workflow import ForecastingWorkflowStep
from energy_trading.application.orchestration.graph import (
    build_workflow_graph,
    run_forecasting_graph,
    run_ingestion_graph,
)
from energy_trading.application.orchestration.parallel_ingestion import (
    ParallelIngestionExecutionPort,
)
from energy_trading.application.orchestration.parallel_ingestion_workflow import (
    ParallelIngestionWorkflowStep,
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
from energy_trading.application.orchestration.state import (
    WorkflowPhase,
    WorkflowState,
    WorkflowStatus,
)
from energy_trading.application.ports.portfolio_risk_assessment import PortfolioRiskAssessmentPort
from energy_trading.application.ports.trading_strategy_bid import TradingStrategyBidPort
from energy_trading.application.pricing_and_sales import qualify_synthetic_sale
from energy_trading.infrastructure.orchestration.forecasting_context import (
    InMemoryForecastingWorkflowContext,
)
from energy_trading.infrastructure.orchestration.forecasting_read_after_write_context import (
    InMemoryForecastingReadAfterWriteContext,
)
from energy_trading.infrastructure.orchestration.parallel_ingestion_context import (
    InMemoryParallelIngestionWorkflowContext,
)
from energy_trading.infrastructure.orchestration.regulatory_intelligence_context import (
    InMemoryRegulatoryIntelligenceWorkflowContext,
)
from tests.unit.api.test_forecasting_to_risk_and_bid_proposal_handoff_vertical_slice import (
    _assessment,
    _load_points,
    _plan,
    _price_points,
    _proposals,
)
from tests.unit.application.orchestration.test_contract_completion import _qualify_sale
from tests.unit.application.orchestration.test_forecasting_failure_runtime_handling import (
    _chained_failure as _forecast_failure,
)
from tests.unit.application.orchestration.test_forecasting_failure_runtime_handling import (
    _real_runtime_service as _forecast_handler,
)
from tests.unit.application.orchestration.test_parallel_ingestion import (
    _plan as _ingestion_plan,
)
from tests.unit.application.orchestration.test_parallel_ingestion import (
    _success as _ingestion_success,
)
from tests.unit.application.orchestration.test_parallel_ingestion_failure_runtime_handling import (
    _chained_failure as _ingestion_failure,
)
from tests.unit.application.orchestration.test_parallel_ingestion_failure_runtime_handling import (
    _real_runtime_service as _ingestion_handler,
)
from tests.unit.application.test_pricing_and_sales import (
    _LATER_AVAILABILITY,
    _PROPOSAL_CUTOFF,
    _evidence,
)
from tests.unit.domain._factories import availability, constraint, diagnostic
from tests.unit.infrastructure.orchestration.test_regulatory_intelligence_context import (
    _node,
    _QueryExecutionFake,
)

_TARGET = WorkflowState(
    workflow_id="target",
    portfolio_id="target-portfolio",
    delivery_date=date(2026, 10, 1),
    correlation_id="target-correlation",
    phase=WorkflowPhase.CONTRACT,
    status=WorkflowStatus.RUNNING,
    diagnostics=(diagnostic(),),
)
_OTHER = replace(_TARGET, workflow_id="other", portfolio_id="other-portfolio")
_REGULATORY = RegulatoryIntelligenceResult(constraints=(constraint(constraint_id="target-rule"),))
_OTHER_REGULATORY = RegulatoryIntelligenceResult(
    constraints=(constraint(constraint_id="other-rule"),)
)
_INGESTION = replace(
    _ingestion_success(),
    generation_availability=GenerationAvailabilityResult(
        records=(availability(asset_id="target"),)
    ),
)
_FORECAST = ForecastingSuccess(
    consumer_load_forecast=_load_points(), dam_price_forecast=_price_points()
)
_ASSESSMENT = _assessment()
_PROPOSALS = _proposals()
_REQUEST = ChiefOrchestratorRequest(
    state=_TARGET,
    commercial_result=_qualify_sale(_TARGET.workflow_id),
    decision=ContractCompletionDecision(workflow_id=_TARGET.workflow_id, outcome="positive"),
)


class _Scenario:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.ingestion_plan = _ingestion_plan()
        self.forecast_plan = _plan()
        self.ingestion_context = InMemoryParallelIngestionWorkflowContext(
            {_TARGET.workflow_id: self.ingestion_plan}
        )
        self.forecast_context = InMemoryForecastingReadAfterWriteContext(
            context=InMemoryForecastingWorkflowContext({_TARGET.workflow_id: self.forecast_plan})
        )
        self.regulatory_context = InMemoryRegulatoryIntelligenceWorkflowContext(
            {
                state.workflow_id: RegulatoryIntelligenceWorkflowRequest(
                    query_text=state.workflow_id, limit=1
                )
                for state in (_TARGET, _OTHER)
            }
        )
        self.regulatory_node = _node(
            self.regulatory_context, _QueryExecutionFake((_OTHER_REGULATORY, _REGULATORY))
        )
        self.ingestion_executor = create_autospec(
            ParallelIngestionExecutionPort, instance=True, spec_set=True
        )
        self.ingestion_executor.execute.return_value = _INGESTION
        self.forecast_executor = create_autospec(
            ForecastingExecutionPort, instance=True, spec_set=True
        )
        self.forecast_executor.execute.return_value = _FORECAST
        self.graph = build_workflow_graph(
            regulatory_intelligence_node=self.regulatory_node,
            parallel_ingestion_step=ParallelIngestionWorkflowStep(
                self.ingestion_context, self.ingestion_executor
            ),
            parallel_ingestion_failure_runtime_handler=_ingestion_handler(),
            forecasting_step=ForecastingWorkflowStep(self.forecast_context, self.forecast_executor),
            forecasting_failure_runtime_handler=_forecast_handler(),
        )
        self.graph_call = AsyncMock(wraps=self.graph.ainvoke)
        monkeypatch.setattr(self.graph, "ainvoke", self.graph_call)
        self.gate = AsyncMock(wraps=continue_to_ingestion)
        self.continuation = AsyncMock(wraps=continue_to_proposals)
        monkeypatch.setattr(chief_orchestrator, "continue_to_ingestion", self.gate)
        monkeypatch.setattr(chief_orchestrator, "continue_to_proposals", self.continuation)

        self.regulatory_read = AsyncMock(wraps=self.regulatory_context.get_result)
        self.ingestion_read = AsyncMock(wraps=self.ingestion_context.get_success)
        self.forecast_read = AsyncMock(wraps=self.forecast_context.get_success)
        monkeypatch.setattr(self.regulatory_context, "get_result", self.regulatory_read)
        monkeypatch.setattr(self.ingestion_context, "get_success", self.ingestion_read)
        monkeypatch.setattr(self.forecast_context, "get_success", self.forecast_read)

        self.assessment_port = create_autospec(
            PortfolioRiskAssessmentPort, instance=True, spec_set=True
        )
        self.assessment_port.assess.return_value = _ASSESSMENT
        self.bid_port = create_autospec(TradingStrategyBidPort, instance=True, spec_set=True)
        self.bid_port.propose_bids.return_value = _PROPOSALS
        risk_service = build_portfolio_risk_execution_service(
            forecast_reader=self.forecast_context, assessment_port=self.assessment_port
        )
        handoff_service = build_trading_strategy_proposal_handoff_service(bid_port=self.bid_port)
        self.assess = AsyncMock(wraps=risk_service.execute_with_forecast)
        self.handoff = AsyncMock(wraps=handoff_service.execute)
        monkeypatch.setattr(risk_service, "execute_with_forecast", self.assess)
        monkeypatch.setattr(handoff_service, "execute", self.handoff)
        self.proposal_execution = RiskAndBidProposalExecutionService(
            forecast_reader=self.forecast_context,
            risk_service=risk_service,
            handoff_service=handoff_service,
        )

        self.states: list[WorkflowState] = []
        self.handoffs: list[object] = []

        async def ingest(state: WorkflowState) -> WorkflowState:
            returned = await run_ingestion_graph(self.graph, state)
            self.states.append(returned)
            return returned

        async def forecast(state: WorkflowState) -> WorkflowState:
            returned = await run_forecasting_graph(self.graph, state)
            self.states.append(returned)
            return returned

        execute_proposals = self.proposal_execution.execute

        async def observe_proposals(**kwargs: object) -> object:
            # Let the real proposal service construct the handoff through the published stack.
            result = await proposal_call(**kwargs)
            self.handoffs.append(result)
            return result

        proposal_call = AsyncMock(wraps=execute_proposals)
        monkeypatch.setattr(self.proposal_execution, "execute", observe_proposals)
        self.agent = ChiefOrchestratorAgent(
            regulatory_reader=self.regulatory_context,
            ingestion_reader=self.ingestion_context,
            run_ingestion=ingest,
            run_forecasting=forecast,
            proposal_execution=self.proposal_execution,
        )


@pytest.fixture
async def scenario(monkeypatch: pytest.MonkeyPatch) -> _Scenario:
    combined = _Scenario(monkeypatch)
    await combined.regulatory_node.run(_OTHER)
    await combined.regulatory_node.run(_TARGET)
    await combined.ingestion_context.record_success(_OTHER.workflow_id, _ingestion_success())
    await combined.forecast_context.record_success(
        state=_OTHER, success=ForecastingSuccess(consumer_load_forecast=(), dam_price_forecast=())
    )
    return combined


async def test_authorized_sequence_uses_exact_graph_results_and_evidence(
    scenario: _Scenario,
) -> None:
    result = await scenario.agent.run(_REQUEST)

    scenario.gate.assert_awaited_once()
    gate_call = scenario.gate.await_args_list[0]
    assert gate_call.args[0] is _TARGET
    assert gate_call.kwargs["commercial_result"] is _REQUEST.commercial_result
    assert gate_call.kwargs["decision"] is _REQUEST.decision
    assert gate_call.kwargs["regulatory_reader"] is scenario.regulatory_context
    authorized, forecast_input = [call.args[0] for call in scenario.graph_call.await_args_list]
    assert authorized == replace(_TARGET, phase=WorkflowPhase.INGESTION)
    assert forecast_input is scenario.states[0]
    assert forecast_input == replace(_TARGET, phase=WorkflowPhase.FORECASTING)
    scenario.ingestion_executor.execute.assert_awaited_once_with(scenario.ingestion_plan)
    assert scenario.ingestion_executor.execute.await_args.args[0] is scenario.ingestion_plan
    scenario.forecast_executor.execute.assert_awaited_once_with(plan=scenario.forecast_plan)
    assert scenario.forecast_executor.execute.await_args.kwargs["plan"] is scenario.forecast_plan
    scenario.continuation.assert_awaited_once()
    assert scenario.continuation.await_args_list[0].args[0] is scenario.states[1] is result.state
    assert result.state == replace(_TARGET, phase=WorkflowPhase.RISK_AND_BID)
    assert result.state.diagnostics[0] is _TARGET.diagnostics[0]

    assert [call.kwargs["workflow_id"] for call in scenario.regulatory_read.await_args_list] == [
        _TARGET.workflow_id,
        _TARGET.workflow_id,
    ]
    scenario.ingestion_read.assert_awaited_once_with(workflow_id=_TARGET.workflow_id)
    scenario.forecast_read.assert_awaited_once_with(workflow_id=_TARGET.workflow_id)
    scenario.assess.assert_awaited_once()
    scenario.handoff.assert_awaited_once()
    assessment_input = scenario.assess.await_args_list[0].kwargs
    handoff_input = scenario.handoff.await_args_list[0].kwargs
    assert assessment_input["forecasting_success"] is _FORECAST
    assert handoff_input["forecasting_success"] is _FORECAST
    assert handoff_input["risk_assessment"] is _ASSESSMENT
    assert assessment_input["generation_availability"] is _INGESTION.generation_availability.records
    assert assessment_input["regulatory_constraints"] is _REGULATORY.constraints
    scenario.assessment_port.assess.assert_awaited_once()
    scenario.bid_port.propose_bids.assert_awaited_once()
    assert len(scenario.handoffs) == 1
    assert result.proposal_handoff is scenario.handoffs[0]
    assert result.proposal_handoff is not None
    assert result.proposal_handoff.bid_proposals is _PROPOSALS


@pytest.mark.parametrize(
    "stop",
    ["absent-decision", "negative", "foreign-decision", "absent-sale", "foreign-sale", "empty"],
)
async def test_ordinary_stop_skips_both_compiled_graph_slices(
    scenario: _Scenario, stop: str
) -> None:
    request = _REQUEST
    match stop:
        case "absent-decision":
            request = replace(request, decision=None)
        case "negative":
            request = replace(
                request,
                decision=ContractCompletionDecision(
                    workflow_id=_TARGET.workflow_id, outcome="negative"
                ),
            )
        case "foreign-decision":
            request = replace(
                request,
                decision=ContractCompletionDecision(
                    workflow_id=_OTHER.workflow_id, outcome="positive"
                ),
            )
        case "absent-sale":
            request = replace(request, commercial_result=None)
        case "foreign-sale":
            request = replace(request, commercial_result=_qualify_sale(_OTHER.workflow_id))
        case "empty":
            empty_context = InMemoryRegulatoryIntelligenceWorkflowContext({})
            await empty_context.record_result(
                state=_TARGET, result=RegulatoryIntelligenceResult(constraints=())
            )
            scenario.regulatory_read.side_effect = empty_context.get_result

    result = await scenario.agent.run(request)

    assert result.state is _TARGET
    assert result.proposal_handoff is None
    scenario.regulatory_read.assert_awaited_once_with(workflow_id=_TARGET.workflow_id)
    scenario.graph_call.assert_not_awaited()
    scenario.ingestion_executor.execute.assert_not_awaited()
    scenario.forecast_executor.execute.assert_not_awaited()
    scenario.continuation.assert_not_awaited()


async def test_missing_prepared_regulatory_record_precedes_graph_entry(
    scenario: _Scenario,
) -> None:
    missing = replace(_TARGET, workflow_id="unrecorded")
    with pytest.raises(ResourceNotFoundError):
        await scenario.agent.run(replace(_REQUEST, state=missing, decision=None))
    scenario.regulatory_read.assert_awaited_once_with(workflow_id=missing.workflow_id)
    scenario.graph_call.assert_not_awaited()


@pytest.mark.parametrize("phase", [WorkflowPhase.INGESTION, WorkflowPhase.FORECASTING])
async def test_real_graph_failure_retains_exact_snapshot(
    scenario: _Scenario, phase: WorkflowPhase
) -> None:
    error = DependencyUnavailableError("offline failure")
    if phase is WorkflowPhase.INGESTION:
        scenario.ingestion_executor.execute.side_effect = ExceptionGroup(
            "ingestion", [_ingestion_failure(AgentName.MARKET_MONITORING, error)]
        )
        read = scenario.ingestion_read
        graph_calls = 1
    else:
        scenario.forecast_executor.execute.side_effect = ExceptionGroup(
            "forecasting", [_forecast_failure(AgentName.DAM_PRICE_FORECAST, error)]
        )
        read = scenario.forecast_read
        graph_calls = 2

    result = await scenario.agent.run(_REQUEST)

    assert result.state is scenario.states[-1]
    assert result.state == replace(_TARGET, phase=phase, status=WorkflowStatus.FAILED)
    assert result.state.diagnostics[0] is _TARGET.diagnostics[0]
    assert result.proposal_handoff is None
    assert scenario.graph_call.await_count == graph_calls
    scenario.ingestion_executor.execute.assert_awaited_once()
    assert scenario.forecast_executor.execute.await_count == graph_calls - 1
    scenario.continuation.assert_not_awaited()
    scenario.assess.assert_not_awaited()
    scenario.handoff.assert_not_awaited()
    scenario.forecast_read.assert_not_awaited()
    with pytest.raises(ResourceNotFoundError):
        await read(workflow_id=_TARGET.workflow_id)


async def test_unattributed_failure_is_rejected_by_existing_graph_policy(
    scenario: _Scenario,
) -> None:
    scenario.ingestion_executor.execute.side_effect = ExceptionGroup(
        "unsupported", [DependencyUnavailableError("unattributed")]
    )
    with pytest.raises(InvalidRequestError, match="attributed"):
        await scenario.agent.run(_REQUEST)
    scenario.graph_call.assert_awaited_once()
    scenario.forecast_executor.execute.assert_not_awaited()
    scenario.continuation.assert_not_awaited()


async def test_missing_proposal_evidence_blocks_service(scenario: _Scenario) -> None:
    absent_context = InMemoryParallelIngestionWorkflowContext({})
    scenario.ingestion_read.side_effect = absent_context.get_success
    with pytest.raises(ResourceNotFoundError):
        await scenario.agent.run(_REQUEST)
    assert scenario.graph_call.await_count == 2
    scenario.forecast_read.assert_not_awaited()
    scenario.assess.assert_not_awaited()
    scenario.handoff.assert_not_awaited()


async def test_empty_record_at_proposal_boundary_is_forwarded(scenario: _Scenario) -> None:
    empty = RegulatoryIntelligenceResult(constraints=())
    empty_context = InMemoryRegulatoryIntelligenceWorkflowContext({})
    await empty_context.record_result(state=_TARGET, result=empty)
    scenario.regulatory_read.side_effect = [
        _REGULATORY,
        await empty_context.get_result(workflow_id=_TARGET.workflow_id),
    ]
    result = await scenario.agent.run(_REQUEST)
    assert result.proposal_handoff is scenario.handoffs[0]
    assert scenario.assess.await_args_list[0].kwargs["regulatory_constraints"] is empty.constraints
    assert scenario.handoff.await_args_list[0].kwargs["regulatory_constraints"] is empty.constraints


@pytest.mark.parametrize(
    ("source_kind", "at_cutoff"),
    [
        ("prior_confirmation", False),
        ("same_auction_clearing", False),
        ("same_auction_clearing", True),
    ],
)
async def test_fixture_qualification_at_original_cutoff_blocks_ingestion(
    scenario: _Scenario,
    source_kind: Literal["prior_confirmation", "same_auction_clearing"],
    at_cutoff: bool,
) -> None:
    evidence = _evidence(
        source_kind=source_kind,
        source_reference="cutoff-case",
        first_available_at=_PROPOSAL_CUTOFF if at_cutoff else _LATER_AVAILABILITY,
    ).model_copy(update={"workflow_id": _TARGET.workflow_id})
    commercial = qualify_synthetic_sale(evidence=evidence, proposal_cutoff=_PROPOSAL_CUTOFF)
    assert commercial is None
    result = await scenario.agent.run(replace(_REQUEST, commercial_result=commercial))
    assert result.state is _TARGET
    assert result.proposal_handoff is None
    scenario.regulatory_read.assert_awaited_once_with(workflow_id=_TARGET.workflow_id)
    scenario.graph_call.assert_not_awaited()
    scenario.continuation.assert_not_awaited()


@pytest.mark.parametrize(
    "entry",
    [_TARGET, replace(_TARGET, phase=WorkflowPhase.FORECASTING, status=WorkflowStatus.PENDING)],
)
async def test_forecasting_adapter_rejects_invalid_entry(
    scenario: _Scenario, entry: WorkflowState
) -> None:
    run = partial(run_forecasting_graph, scenario.graph)
    with pytest.raises(InvalidRequestError, match="Forecasting graph requires"):
        await run(entry)
    scenario.graph_call.assert_not_awaited()
