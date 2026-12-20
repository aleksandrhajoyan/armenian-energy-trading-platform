"""Coordinate the approved offline workflow through hypothetical proposals."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from energy_trading.application.agents.base import AgentName
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.orchestration.contract_completion import (
    ContractCompletionDecision,
    continue_to_ingestion,
)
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
from energy_trading.application.orchestration.state import (
    WorkflowPhase,
    WorkflowState,
    WorkflowStatus,
)
from energy_trading.domain.models.pricing_and_sales import PricingAndSalesResult


@dataclass(frozen=True, slots=True, kw_only=True)
class ChiefOrchestratorRequest:
    """Start from a CONTRACT snapshot and caller-prepared evidence."""

    state: WorkflowState
    commercial_result: PricingAndSalesResult | None
    decision: ContractCompletionDecision | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ChiefOrchestratorResult:
    """Carry the final snapshot and any hypothetical proposal handoff."""

    state: WorkflowState
    proposal_handoff: RiskAndBidProposalHandoff | None


class ChiefOrchestratorAgent:
    """Delegate cross-phase progression to the published execution owners."""

    def __init__(
        self,
        *,
        regulatory_reader: RegulatoryIntelligenceResultReadPort,
        ingestion_reader: ParallelIngestionSuccessReadPort,
        run_ingestion: Callable[[WorkflowState], Awaitable[WorkflowState]],
        run_forecasting: Callable[[WorkflowState], Awaitable[WorkflowState]],
        proposal_execution: RiskAndBidProposalExecutionService,
    ) -> None:
        self._regulatory_reader = regulatory_reader
        self._ingestion_reader = ingestion_reader
        self._run_ingestion = run_ingestion
        self._run_forecasting = run_forecasting
        self._proposal_execution = proposal_execution

    @property
    def name(self) -> AgentName:
        return AgentName.CHIEF_ORCHESTRATOR

    async def run(self, request: ChiefOrchestratorRequest) -> ChiefOrchestratorResult:
        after_ingestion = await continue_to_ingestion(
            request.state,
            regulatory_reader=self._regulatory_reader,
            commercial_result=request.commercial_result,
            decision=request.decision,
            run_ingestion=self._execute_authorized_ingestion,
        )
        if after_ingestion is request.state or after_ingestion.status is WorkflowStatus.FAILED:
            return ChiefOrchestratorResult(state=after_ingestion, proposal_handoff=None)

        after_forecasting = await self._run_forecasting(after_ingestion)
        _validate_phase_return(
            after_ingestion,
            after_forecasting,
            WorkflowPhase.FORECASTING,
            WorkflowPhase.RISK_AND_BID,
        )
        if after_forecasting.status is WorkflowStatus.FAILED:
            return ChiefOrchestratorResult(state=after_forecasting, proposal_handoff=None)

        handoff = await continue_to_proposals(
            after_forecasting,
            ingestion_reader=self._ingestion_reader,
            regulatory_reader=self._regulatory_reader,
            coordinator=self._proposal_execution,
        )
        if (
            handoff.workflow_id != after_forecasting.workflow_id
            or handoff.portfolio_id != after_forecasting.portfolio_id
            or handoff.delivery_date != after_forecasting.delivery_date
        ):
            raise InvalidRequestError("Proposal handoff identity does not match the workflow.")
        return ChiefOrchestratorResult(state=after_forecasting, proposal_handoff=handoff)

    async def _execute_authorized_ingestion(self, state: WorkflowState) -> WorkflowState:
        # Validate inside the gate's callback so an invalid graph result cannot look like a stop.
        result = await self._run_ingestion(state)
        _validate_phase_return(state, result, WorkflowPhase.INGESTION, WorkflowPhase.FORECASTING)
        return result


def _validate_phase_return(
    previous: WorkflowState,
    returned: WorkflowState,
    executed_phase: WorkflowPhase,
    next_phase: WorkflowPhase,
) -> None:
    if (returned.phase, returned.status) not in (
        (executed_phase, WorkflowStatus.FAILED),
        (next_phase, WorkflowStatus.RUNNING),
    ):
        raise InvalidRequestError(f"Unexpected {executed_phase.value} graph result.")

    if (
        returned.workflow_id != previous.workflow_id
        or returned.portfolio_id != previous.portfolio_id
        or returned.delivery_date != previous.delivery_date
        or returned.correlation_id != previous.correlation_id
    ):
        raise InvalidRequestError(f"The {executed_phase.value} graph changed workflow identity.")

    if len(returned.diagnostics) < len(previous.diagnostics) or any(
        current is not existing
        for existing, current in zip(previous.diagnostics, returned.diagnostics, strict=False)
    ):
        raise InvalidRequestError(f"The {executed_phase.value} graph changed existing diagnostics.")
