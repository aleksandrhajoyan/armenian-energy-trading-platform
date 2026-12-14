"""Enforce the operator's CONTRACT-completion decision for offline ingestion entry."""

from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Literal

from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.orchestration.regulatory_intelligence_result_read import (
    RegulatoryIntelligenceResultReadPort,
)
from energy_trading.application.orchestration.state import (
    WorkflowPhase,
    WorkflowState,
    WorkflowStatus,
)
from energy_trading.domain.models.base import CanonicalModel
from energy_trading.domain.models.pricing_and_sales import PricingAndSalesResult
from energy_trading.domain.value_objects.quantities import NonEmptyString

_INVALID_STATE_MESSAGE = "CONTRACT completion requires contract phase and running status."


class ContractCompletionDecision(CanonicalModel):
    """One explicit decision issued by the offline scenario operator."""

    workflow_id: NonEmptyString
    outcome: Literal["positive", "negative"]


async def continue_to_ingestion(
    state: WorkflowState,
    *,
    regulatory_reader: RegulatoryIntelligenceResultReadPort,
    commercial_result: PricingAndSalesResult | None,
    decision: ContractCompletionDecision | None,
    run_ingestion: Callable[[WorkflowState], Awaitable[WorkflowState]],
) -> WorkflowState:
    """Return the original snapshot on a stop or the handler's result on entry."""
    if state.phase is not WorkflowPhase.CONTRACT or state.status is not WorkflowStatus.RUNNING:
        raise InvalidRequestError(_INVALID_STATE_MESSAGE)

    workflow_id = state.workflow_id
    regulatory = await regulatory_reader.get_result(workflow_id=workflow_id)
    if (
        not regulatory.constraints
        or commercial_result is None
        or commercial_result.workflow_id != workflow_id
        or decision is None
        or decision.workflow_id != workflow_id
        or decision.outcome != "positive"
    ):
        return state

    return await run_ingestion(replace(state, phase=WorkflowPhase.INGESTION))
