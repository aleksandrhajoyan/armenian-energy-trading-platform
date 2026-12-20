"""Qualify one synthetic supply assertion at the original proposal cutoff."""

from dataclasses import dataclass
from typing import Literal, Self

from pydantic import model_validator

from energy_trading.domain.models.base import CanonicalModel
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence
from energy_trading.domain.value_objects.quantities import EntityId
from energy_trading.domain.value_objects.time import UtcDateTime


class SyntheticSecuredSupplyContext(CanonicalModel):
    """Expected commercial scope and cutoff supplied independently of the source."""

    supplier_id: EntityId
    portfolio_id: EntityId
    market_id: EntityId
    delivery_start: UtcDateTime
    delivery_end: UtcDateTime
    proposal_cutoff: UtcDateTime

    @model_validator(mode="after")
    def validate_delivery_interval(self) -> Self:
        if self.delivery_end <= self.delivery_start:
            msg = "delivery_end must be after delivery_start"
            raise ValueError(msg)
        return self


@dataclass(frozen=True, slots=True, kw_only=True)
class SyntheticSecuredSupplyResult:
    """Outcome shape for qualification of a single source."""

    status: Literal["unknown", "ineligible", "explicit_zero", "eligible_positive"]
    qualified_source: SyntheticSecuredSupplyEvidence | None

    def __post_init__(self) -> None:
        _validate_result(self.status, self.qualified_source)


def qualify_synthetic_secured_supply(
    *,
    evidence: SyntheticSecuredSupplyEvidence | None,
    context: SyntheticSecuredSupplyContext,
) -> SyntheticSecuredSupplyResult:
    """Evaluate caller-supplied evidence against the expected scope and cutoff."""
    _validate_inputs(evidence, context)
    if evidence is None:
        return SyntheticSecuredSupplyResult(status="unknown", qualified_source=None)

    if (
        evidence.source_kind != "stipulated_synthetic_confirmation"
        or evidence.supplier_id != context.supplier_id
        or evidence.portfolio_id != context.portfolio_id
        or evidence.market_id != context.market_id
        or evidence.delivery_start != context.delivery_start
        or evidence.delivery_end != context.delivery_end
        or evidence.entitlement_confirmed is not True
        or evidence.delivery_applicable is not True
        or evidence.deliverability_confirmed is not True
        or evidence.first_available_at > context.proposal_cutoff
    ):
        return SyntheticSecuredSupplyResult(status="ineligible", qualified_source=None)

    return SyntheticSecuredSupplyResult(
        status="explicit_zero" if evidence.confirmed_mwh.is_zero() else "eligible_positive",
        qualified_source=evidence,
    )


def _validate_inputs(evidence: object, context: object) -> None:
    if not isinstance(context, SyntheticSecuredSupplyContext):
        msg = "context must be SyntheticSecuredSupplyContext"
        raise TypeError(msg)
    if evidence is not None and not isinstance(evidence, SyntheticSecuredSupplyEvidence):
        msg = "evidence must be SyntheticSecuredSupplyEvidence or None"
        raise TypeError(msg)


def _validate_result(status: object, source: object) -> None:
    if not isinstance(status, str) or status not in (
        "unknown",
        "ineligible",
        "explicit_zero",
        "eligible_positive",
    ):
        msg = "unsupported synthetic secured supply status"
        raise ValueError(msg)

    if status in ("unknown", "ineligible"):
        if source is not None:
            msg = "unknown or ineligible supply cannot carry a qualified_source"
            raise ValueError(msg)
        return

    if source is None:
        msg = "eligible supply requires a qualified_source"
        raise ValueError(msg)
    if not isinstance(source, SyntheticSecuredSupplyEvidence):
        msg = "qualified_source must be SyntheticSecuredSupplyEvidence"
        raise TypeError(msg)
    if source.confirmed_mwh.is_zero() != (status == "explicit_zero"):
        msg = "qualified_source quantity must match the supply status"
        raise ValueError(msg)
