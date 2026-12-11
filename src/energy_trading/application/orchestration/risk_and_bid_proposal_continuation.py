"""Continue from recorded workflow inputs to one Risk & Bid proposal handoff."""

from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.orchestration.parallel_ingestion_success_read import (
    ParallelIngestionSuccessReadPort,
)
from energy_trading.application.orchestration.regulatory_intelligence_result_read import (
    RegulatoryIntelligenceResultReadPort,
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

_INVALID_STATE_MESSAGE = (
    "Risk & Bid proposal continuation requires risk_and_bid phase and running status."
)


async def continue_to_proposals(
    state: WorkflowState,
    *,
    ingestion_reader: ParallelIngestionSuccessReadPort,
    regulatory_reader: RegulatoryIntelligenceResultReadPort,
    coordinator: RiskAndBidProposalExecutionService,
) -> RiskAndBidProposalHandoff:
    """Return the proposal handoff for a risk_and_bid/running workflow."""
    if state.phase is not WorkflowPhase.RISK_AND_BID or state.status is not WorkflowStatus.RUNNING:
        raise InvalidRequestError(_INVALID_STATE_MESSAGE)

    ingestion = await ingestion_reader.get_success(workflow_id=state.workflow_id)
    regulatory = await regulatory_reader.get_result(workflow_id=state.workflow_id)
    return await coordinator.execute(
        workflow_id=state.workflow_id,
        portfolio_id=state.portfolio_id,
        delivery_date=state.delivery_date,
        generation_availability=ingestion.generation_availability.records,
        hydro_resources=ingestion.hydro_resources.records,
        regulatory_constraints=regulatory.constraints,
    )
