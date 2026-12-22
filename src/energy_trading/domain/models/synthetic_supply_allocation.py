"""Caller-declared evidence for one synthetic supply allocation."""

from decimal import Decimal
from typing import Annotated

from pydantic import Field, field_validator

from energy_trading.domain.models.base import CanonicalModel
from energy_trading.domain.models.pricing_and_sales import SyntheticSaleEvidence
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence
from energy_trading.domain.value_objects.quantities import EntityId
from energy_trading.domain.value_objects.time import UtcDateTime


class SyntheticOutgoingObligationEvidence(CanonicalModel):
    """Associate an exact sale confirmation with an explicitly declared scope."""

    sale: SyntheticSaleEvidence
    portfolio_id: EntityId
    market_id: EntityId
    consumer_id: EntityId
    sale_revision_reference: EntityId
    first_available_at: UtcDateTime


class SyntheticSupplyAllocationEvidence(CanonicalModel):
    """One explicit attribution claim binding exact source and obligation evidence."""

    allocation_id: EntityId
    assertion_reference: EntityId
    allocated_mwh: Annotated[Decimal, Field(strict=True, allow_inf_nan=False, ge=0)]
    first_available_at: UtcDateTime
    source: SyntheticSecuredSupplyEvidence
    obligation: SyntheticOutgoingObligationEvidence

    @field_validator("allocated_mwh")
    @classmethod
    def normalize_zero(cls, value: Decimal) -> Decimal:
        return Decimal(0) if value.is_zero() else value
