"""Application-owned read boundary for a recorded Regulatory Intelligence result."""

from typing import Protocol

from energy_trading.application.agents.regulatory_intelligence import (
    RegulatoryIntelligenceResult,
)


class RegulatoryIntelligenceResultReadPort(Protocol):
    """Read the authoritative result recorded for an exact workflow ID.

    A recorded result can contain an empty constraints tuple. An absent record
    raises ResourceNotFoundError.
    """

    async def get_result(self, *, workflow_id: str) -> RegulatoryIntelligenceResult:
        """Return the recorded result for the exact supplied workflow ID."""
        ...
