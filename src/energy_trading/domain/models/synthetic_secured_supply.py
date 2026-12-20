"""Canonical evidence for one caller-stipulated synthetic supply source."""

from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import Field, StrictBool, field_validator, model_validator

from energy_trading.domain.models.base import CanonicalModel
from energy_trading.domain.value_objects.quantities import EntityId
from energy_trading.domain.value_objects.time import UtcDateTime


class SyntheticSecuredSupplyEvidence(CanonicalModel):
    """One assertion of confirmed energy for an exact commercial scope."""

    source_id: EntityId
    confirmation_reference: EntityId
    supplier_id: EntityId
    portfolio_id: EntityId
    market_id: EntityId
    confirmed_mwh: Annotated[Decimal, Field(strict=True, allow_inf_nan=False, ge=0)]
    delivery_start: UtcDateTime
    delivery_end: UtcDateTime
    first_available_at: UtcDateTime
    source_kind: Literal[
        "stipulated_synthetic_confirmation",
        "same_auction_clearing",
        "proposed_buy",
        "submitted_buy",
    ]
    entitlement_confirmed: StrictBool | None = None
    delivery_applicable: StrictBool | None = None
    deliverability_confirmed: StrictBool | None = None

    @field_validator("confirmed_mwh")
    @classmethod
    def normalize_zero(cls, value: Decimal) -> Decimal:
        return Decimal(0) if value.is_zero() else value

    @model_validator(mode="after")
    def validate_delivery_interval(self) -> Self:
        if self.delivery_end <= self.delivery_start:
            msg = "delivery_end must be after delivery_start"
            raise ValueError(msg)
        return self
