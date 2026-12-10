"""Application-owned read boundary for recorded parallel ingestion success."""

from typing import Protocol

from energy_trading.application.orchestration.parallel_ingestion import ParallelIngestionSuccess


class ParallelIngestionSuccessReadPort(Protocol):
    """Read the recorded all-five-success aggregate for an explicit workflow ID.

    Implementations must fail closed with ``ResourceNotFoundError`` when no
    success is recorded for that workflow. A missing result must never produce
    a substitute aggregate or fabricated empty records.
    """

    async def get_success(self, *, workflow_id: str) -> ParallelIngestionSuccess:
        """Return the canonical success recorded for ``workflow_id``."""
        ...
