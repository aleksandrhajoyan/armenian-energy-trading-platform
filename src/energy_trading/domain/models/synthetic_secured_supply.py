"""Canonical synthetic secured supply evidence for a source or a source pair."""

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


class SyntheticSecuredSupplyRelationshipEvidence(CanonicalModel):
    """One caller-stipulated relationship for an exact commercial scope."""

    source_ids: tuple[EntityId, EntityId]
    relationship_reference: EntityId
    supplier_id: EntityId
    portfolio_id: EntityId
    market_id: EntityId
    delivery_start: UtcDateTime
    delivery_end: UtcDateTime
    first_available_at: UtcDateTime
    commercial_relationship: (
        Literal["disjoint", "coextensive", "partial_overlap", "overlap_unspecified"] | None
    ) = None
    physical_backing_relationship: Literal["separate_resources", "shared_resource"] | None = None

    @field_validator("source_ids")
    @classmethod
    def normalize_pair(cls, source_ids: tuple[EntityId, EntityId]) -> tuple[EntityId, EntityId]:
        first, second = source_ids
        if first == second:
            msg = "source_ids must identify two distinct sources"
            raise ValueError(msg)
        return (first, second) if first < second else (second, first)

    @model_validator(mode="after")
    def validate_relationship(self) -> Self:
        if self.delivery_end <= self.delivery_start:
            msg = "delivery_end must be after delivery_start"
            raise ValueError(msg)
        if self.commercial_relationship is None and self.physical_backing_relationship is None:
            msg = "at least one relationship declaration is required"
            raise ValueError(msg)
        return self
