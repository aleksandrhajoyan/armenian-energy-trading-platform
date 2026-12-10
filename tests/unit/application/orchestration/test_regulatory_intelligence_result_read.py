"""Exercise regulatory result retrieval through the real workflow node and step."""

from datetime import date
from typing import cast

import pytest

from energy_trading.application.agents.regulatory_intelligence import (
    RegulatoryIntelligenceResult,
)
from energy_trading.application.errors import ResourceNotFoundError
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
from tests.unit.domain._factories import constraint


class _RecordingContext:
    def __init__(self) -> None:
        self._results: dict[str, RegulatoryIntelligenceResult] = {}

    async def resolve_request(
        self, *, state: WorkflowState
    ) -> RegulatoryIntelligenceWorkflowRequest:
        return RegulatoryIntelligenceWorkflowRequest(query_text=state.workflow_id, limit=1)

    async def record_result(
        self, *, state: WorkflowState, result: RegulatoryIntelligenceResult
    ) -> None:
        self._results[state.workflow_id] = result

    async def get_result(self, *, workflow_id: str) -> RegulatoryIntelligenceResult:
        try:
            return self._results[workflow_id]
        except KeyError:
            raise ResourceNotFoundError("Regulatory result is missing.") from None


class _QueryExecutionFake:
    def __init__(self, results: dict[str, RegulatoryIntelligenceResult]) -> None:
        self._results = results

    async def execute(self, *, query_text: str, limit: int) -> RegulatoryIntelligenceResult:
        return self._results[query_text]


def _state(workflow_id: str) -> WorkflowState:
    return WorkflowState(
        workflow_id=workflow_id,
        portfolio_id="portfolio-1",
        delivery_date=date(2026, 10, 1),
        correlation_id="corr-1",
        phase=WorkflowPhase.CONTRACT,
        status=WorkflowStatus.RUNNING,
    )


async def test_node_records_populated_and_empty_results_under_exact_workflow_ids() -> None:
    workflow_a = _state("workflow-A")
    workflow_b = _state("workflow-B")
    recorded_constraint = constraint()
    populated = RegulatoryIntelligenceResult(constraints=(recorded_constraint,))
    empty = RegulatoryIntelligenceResult(constraints=())
    execution = _QueryExecutionFake(
        {workflow_a.workflow_id: populated, workflow_b.workflow_id: empty}
    )
    step = RegulatoryIntelligenceWorkflowStep(
        cast(RegulatoryIntelligenceQueryExecutionService, execution)
    )
    context = _RecordingContext()
    writer: RegulatoryIntelligenceWorkflowContextPort = context
    reader: RegulatoryIntelligenceResultReadPort = context
    node = RegulatoryIntelligenceWorkflowNodeAdapter(context=writer, workflow_step=step)

    await node.run(workflow_a)
    await node.run(workflow_b)

    result_a = await reader.get_result(workflow_id=workflow_a.workflow_id)
    result_b = await reader.get_result(workflow_id=workflow_b.workflow_id)

    assert result_a is populated
    assert result_a.constraints == (recorded_constraint,)
    assert result_b is empty
    assert result_b.constraints == ()
    with pytest.raises(ResourceNotFoundError):
        await reader.get_result(workflow_id="workflow-C")
