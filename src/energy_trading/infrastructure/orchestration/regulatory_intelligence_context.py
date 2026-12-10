"""Process-local context for prepared regulatory requests and recorded results."""

import asyncio
from collections.abc import Mapping

from energy_trading.application.agents.regulatory_intelligence import (
    RegulatoryIntelligenceResult,
)
from energy_trading.application.errors import ConflictError, ResourceNotFoundError
from energy_trading.application.orchestration.regulatory_intelligence_workflow_step import (
    RegulatoryIntelligenceWorkflowRequest,
)
from energy_trading.application.orchestration.state import WorkflowState

_MSG_REQUEST_NOT_FOUND = "Regulatory workflow request was not found."
_MSG_RESULT_NOT_FOUND = "Regulatory result was not found."
_MSG_RESULT_CONFLICT = "Regulatory result conflicts with the recorded result."


class InMemoryRegulatoryIntelligenceWorkflowContext:
    """Resolve caller-prepared requests and read results written to this instance."""

    def __init__(self, requests: Mapping[str, RegulatoryIntelligenceWorkflowRequest]) -> None:
        self._requests = dict(requests)
        self._results: dict[str, RegulatoryIntelligenceResult] = {}
        self._write_lock = asyncio.Lock()

    async def resolve_request(
        self, *, state: WorkflowState
    ) -> RegulatoryIntelligenceWorkflowRequest:
        try:
            return self._requests[state.workflow_id]
        except KeyError:
            raise ResourceNotFoundError(_MSG_REQUEST_NOT_FOUND) from None

    async def record_result(
        self, *, state: WorkflowState, result: RegulatoryIntelligenceResult
    ) -> None:
        async with self._write_lock:
            existing = self._results.get(state.workflow_id)
            if existing is None:
                self._results[state.workflow_id] = result
                return
            if existing == result:
                return
            raise ConflictError(_MSG_RESULT_CONFLICT)

    async def get_result(self, *, workflow_id: str) -> RegulatoryIntelligenceResult:
        async with self._write_lock:
            try:
                return self._results[workflow_id]
            except KeyError:
                raise ResourceNotFoundError(_MSG_RESULT_NOT_FOUND) from None
