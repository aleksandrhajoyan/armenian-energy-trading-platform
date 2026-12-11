"""Exercise the standalone caller with the real steps and continuation."""

from dataclasses import asdict
from unittest.mock import patch

from langgraph.graph.state import CompiledStateGraph

from energy_trading.application.agents.portfolio_risk import PortfolioRiskAgent
from energy_trading.application.agents.trading_strategy import TradingStrategyAgent
from energy_trading.application.orchestration.parallel_ingestion_success_read import (
    ParallelIngestionSuccessReadPort,
)
from energy_trading.application.orchestration.regulatory_intelligence_result_read import (
    RegulatoryIntelligenceResultReadPort,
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
from energy_trading.application.orchestration.state import WorkflowPhase, WorkflowState
from energy_trading.infrastructure.orchestration.forecasting_read_after_write_context import (
    InMemoryForecastingReadAfterWriteContext,
)
from energy_trading.infrastructure.orchestration.parallel_ingestion_context import (
    InMemoryParallelIngestionWorkflowContext,
)
from energy_trading.infrastructure.orchestration.regulatory_intelligence_context import (
    InMemoryRegulatoryIntelligenceWorkflowContext,
)


async def test_walkthrough_uses_its_recorded_results_and_returns_the_exact_handoff() -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    invoke_graph = CompiledStateGraph.ainvoke
    graph_results: list[dict[str, object]] = []
    handoffs: list[RiskAndBidProposalHandoff] = []

    async def observe_graph(
        graph: CompiledStateGraph[WorkflowState, None, WorkflowState, WorkflowState],
        state: WorkflowState,
    ) -> dict[str, object]:
        payload: dict[str, object] = await invoke_graph(graph, state)
        graph_results.append(payload)
        return payload

    async def observe_continuation(
        state: WorkflowState,
        *,
        ingestion_reader: ParallelIngestionSuccessReadPort,
        regulatory_reader: RegulatoryIntelligenceResultReadPort,
        coordinator: RiskAndBidProposalExecutionService,
    ) -> RiskAndBidProposalHandoff:
        assert graph_results == [asdict(state)]
        result = await continue_to_proposals(
            state,
            ingestion_reader=ingestion_reader,
            regulatory_reader=regulatory_reader,
            coordinator=coordinator,
        )
        handoffs.append(result)
        return result

    with (
        patch.object(CompiledStateGraph, "ainvoke", autospec=True, side_effect=observe_graph),
        patch.object(
            walkthrough, "continue_to_proposals", side_effect=observe_continuation
        ) as continuation,
        patch.object(
            InMemoryParallelIngestionWorkflowContext,
            "record_success",
            autospec=True,
            side_effect=InMemoryParallelIngestionWorkflowContext.record_success,
        ) as ingestion_write,
        patch.object(
            InMemoryRegulatoryIntelligenceWorkflowContext,
            "record_result",
            autospec=True,
            side_effect=InMemoryRegulatoryIntelligenceWorkflowContext.record_result,
        ) as regulatory_write,
        patch.object(
            InMemoryForecastingReadAfterWriteContext,
            "record_success",
            autospec=True,
            side_effect=InMemoryForecastingReadAfterWriteContext.record_success,
        ) as forecast_write,
        patch.object(
            InMemoryForecastingReadAfterWriteContext,
            "get_success",
            autospec=True,
            side_effect=InMemoryForecastingReadAfterWriteContext.get_success,
        ) as forecast_read,
        patch.object(
            PortfolioRiskAgent, "run", autospec=True, side_effect=PortfolioRiskAgent.run
        ) as assess,
        patch.object(
            TradingStrategyAgent, "run", autospec=True, side_effect=TradingStrategyAgent.run
        ) as propose,
    ):
        handoff = await walkthrough.run_proposal_walkthrough()

    (continuation_call,) = continuation.await_args_list
    (ingestion_call,) = ingestion_write.await_args_list
    (regulatory_call,) = regulatory_write.await_args_list
    (forecast_call,) = forecast_write.await_args_list
    (assessment_call,) = assess.await_args_list
    (bid_call,) = propose.await_args_list

    (state,) = continuation_call.args
    assert state.phase is WorkflowPhase.RISK_AND_BID
    assert state.workflow_id == handoff.workflow_id == "fixture-proposal-workflow"
    ingestion_context, workflow_id, ingestion = ingestion_call.args
    (regulatory_context,) = regulatory_call.args
    (forecast_context,) = forecast_call.args
    regulatory = regulatory_call.kwargs["result"]
    forecast = forecast_call.kwargs["success"]
    assert workflow_id == state.workflow_id
    assert regulatory_call.kwargs["state"].workflow_id == state.workflow_id
    assert forecast_call.kwargs["state"].workflow_id == state.workflow_id
    assert continuation_call.kwargs["ingestion_reader"] is ingestion_context
    assert continuation_call.kwargs["regulatory_reader"] is regulatory_context
    forecast_read.assert_awaited_once_with(forecast_context, workflow_id=state.workflow_id)

    risk_request = assessment_call.args[1]
    bid_request = bid_call.args[1]
    assert risk_request.workflow_id == bid_request.workflow_id == state.workflow_id
    assert risk_request.generation_availability is ingestion.generation_availability.records
    assert bid_request.generation_availability is ingestion.generation_availability.records
    assert risk_request.hydro_resources is ingestion.hydro_resources.records
    assert risk_request.regulatory_constraints is regulatory.constraints
    assert bid_request.regulatory_constraints is regulatory.constraints
    assert risk_request.forecasting_success is bid_request.forecasting_success is forecast
    assert handoff.forecasting_success is forecast
    assert bid_request.risk_assessment is handoff.risk_assessment
    assert len(handoff.bid_proposals) == 1
    (returned_handoff,) = handoffs
    assert handoff is returned_handoff
