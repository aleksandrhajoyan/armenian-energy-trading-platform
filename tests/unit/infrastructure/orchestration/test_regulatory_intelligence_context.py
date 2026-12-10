"""Exercise same-instance regulatory request resolution and result retrieval."""

from collections.abc import Sequence
from datetime import date
from typing import cast

import pytest

from energy_trading.application.agents.regulatory_intelligence import RegulatoryIntelligenceResult
from energy_trading.application.errors import ConflictError, ResourceNotFoundError
from energy_trading.application.orchestration import (
    RegulatoryIntelligenceQueryExecutionService,
    RegulatoryIntelligenceWorkflowContextPort,
    RegulatoryIntelligenceWorkflowNodeAdapter,
    RegulatoryIntelligenceWorkflowRequest,
    RegulatoryIntelligenceWorkflowStep,
    WorkflowPhase,
    WorkflowState,
    WorkflowStatus,
)
from energy_trading.application.orchestration.regulatory_intelligence_result_read import (
    RegulatoryIntelligenceResultReadPort,
)
from energy_trading.infrastructure.orchestration.regulatory_intelligence_context import (
    InMemoryRegulatoryIntelligenceWorkflowContext,
)
from tests.unit.domain._factories import constraint


class _QueryExecutionFake:
    def __init__(self, results: Sequence[RegulatoryIntelligenceResult]) -> None:
        self._results = iter(results)
        self.calls: list[tuple[str, int]] = []

    async def execute(self, *, query_text: str, limit: int) -> RegulatoryIntelligenceResult:
        self.calls.append((query_text, limit))
        return next(self._results)


def _state(workflow_id: str) -> WorkflowState:
    return WorkflowState(
        workflow_id=workflow_id,
        portfolio_id="portfolio-1",
        delivery_date=date(2026, 10, 1),
        correlation_id="corr-1",
        phase=WorkflowPhase.CONTRACT,
        status=WorkflowStatus.RUNNING,
    )


def _node(
    writer: RegulatoryIntelligenceWorkflowContextPort, execution: _QueryExecutionFake
) -> RegulatoryIntelligenceWorkflowNodeAdapter:
    step = RegulatoryIntelligenceWorkflowStep(
        cast(RegulatoryIntelligenceQueryExecutionService, execution)
    )
    return RegulatoryIntelligenceWorkflowNodeAdapter(context=writer, workflow_step=step)


async def test_real_node_records_populated_and_empty_results_in_the_shared_context() -> None:
    workflow_a = _state("workflow-A")
    workflow_b = _state("workflow-B")
    unknown = _state("workflow-a")
    request_a = RegulatoryIntelligenceWorkflowRequest(query_text="Capacity limits", limit=3)
    request_b = RegulatoryIntelligenceWorkflowRequest(query_text="Storage rules", limit=7)
    requests = {workflow_a.workflow_id: request_a, workflow_b.workflow_id: request_b}
    context = InMemoryRegulatoryIntelligenceWorkflowContext(requests)
    writer: RegulatoryIntelligenceWorkflowContextPort = context
    reader: RegulatoryIntelligenceResultReadPort = context

    requests[workflow_a.workflow_id] = request_b
    del requests[workflow_b.workflow_id]
    assert await writer.resolve_request(state=workflow_a) is request_a
    assert await writer.resolve_request(state=workflow_b) is request_b
    with pytest.raises(ResourceNotFoundError) as unrecorded:
        await reader.get_result(workflow_id=workflow_a.workflow_id)
    assert unrecorded.value.message == "Regulatory result was not found."

    populated = RegulatoryIntelligenceResult(constraints=(constraint(),))
    empty = RegulatoryIntelligenceResult(constraints=())
    execution = _QueryExecutionFake((populated, empty))
    node = _node(writer, execution)
    assert await node.run(workflow_a) is workflow_a
    assert await node.run(workflow_b) is workflow_b
    assert execution.calls == [("Capacity limits", 3), ("Storage rules", 7)]
    assert await reader.get_result(workflow_id=workflow_a.workflow_id) is populated
    assert await reader.get_result(workflow_id=workflow_b.workflow_id) is empty

    with pytest.raises(ResourceNotFoundError) as missing_request:
        await writer.resolve_request(state=unknown)
    assert missing_request.value.message == "Regulatory workflow request was not found."
    with pytest.raises(ResourceNotFoundError) as missing_result:
        await reader.get_result(workflow_id=unknown.workflow_id)
    assert missing_result.value.message == "Regulatory result was not found."


@pytest.mark.parametrize("change", ["field-value", "tuple-order", "empty"])
async def test_node_retries_preserve_the_first_result(change: str) -> None:
    state = _state("workflow-A")
    request = RegulatoryIntelligenceWorkflowRequest(query_text="Capacity limits", limit=3)
    context = InMemoryRegulatoryIntelligenceWorkflowContext({state.workflow_id: request})
    first = constraint(constraint_id="first")
    second = constraint(constraint_id="second")
    original = RegulatoryIntelligenceResult(constraints=(first, second))
    retry = RegulatoryIntelligenceResult(
        constraints=(constraint(constraint_id="first"), constraint(constraint_id="second"))
    )
    conflicts = {
        "field-value": (constraint(constraint_id="first", description="Changed bound"), second),
        "tuple-order": (second, first),
        "empty": (),
    }
    conflicting = RegulatoryIntelligenceResult(constraints=conflicts[change])
    assert retry == original
    assert retry is not original
    assert conflicting != original

    execution = _QueryExecutionFake((original, retry, conflicting))
    node = _node(context, execution)
    assert await node.run(state) is state
    assert await context.get_result(workflow_id=state.workflow_id) is original
    assert await node.run(state) is state
    assert await context.get_result(workflow_id=state.workflow_id) is original

    with pytest.raises(ConflictError) as conflict:
        await node.run(state)
    assert conflict.value.message == "Regulatory result conflicts with the recorded result."
    assert await context.get_result(workflow_id=state.workflow_id) is original
    assert execution.calls == [("Capacity limits", 3)] * 3
