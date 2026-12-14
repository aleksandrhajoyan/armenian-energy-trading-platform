"""Canonical terms and evidence for the offline synthetic sale."""

from typing import Literal, Self

from pydantic import model_validator

from energy_trading.domain.models.base import CanonicalModel
from energy_trading.domain.value_objects.quantities import EntityId, NonEmptyString, NonNegativeMWh
from energy_trading.domain.value_objects.time import UtcDateTime


class PricingAndSalesResult(CanonicalModel):
    """One qualifying existing sale commitment for a workflow."""

    workflow_id: NonEmptyString
    seller_id: EntityId
    direction: Literal["SELL"]
    committed_mwh: NonNegativeMWh
    delivery_start: UtcDateTime
    delivery_end: UtcDateTime
    source_reference: EntityId
    first_available_at: UtcDateTime

    @model_validator(mode="after")
    def validate_delivery_interval(self) -> Self:
        _require_ordered_delivery_interval(self.delivery_start, self.delivery_end)
        return self


class SyntheticSaleEvidence(CanonicalModel):
    """Asserted sale terms with provenance and availability supplied by the caller."""

    workflow_id: NonEmptyString
    seller_id: EntityId
    direction: Literal["SELL"]
    committed_mwh: NonNegativeMWh
    delivery_start: UtcDateTime
    delivery_end: UtcDateTime
    source_reference: EntityId
    first_available_at: UtcDateTime
    source_kind: Literal["prior_confirmation", "same_auction_clearing"]

    @model_validator(mode="after")
    def validate_delivery_interval(self) -> Self:
        _require_ordered_delivery_interval(self.delivery_start, self.delivery_end)
        return self


def _require_ordered_delivery_interval(start: UtcDateTime, end: UtcDateTime) -> None:
    if end <= start:
        msg = "delivery_end must be after delivery_start"
        raise ValueError(msg)
