"""Qualify caller-supplied synthetic sale evidence at the original proposal cutoff."""

from datetime import datetime

from energy_trading.domain.models.pricing_and_sales import (
    PricingAndSalesResult,
    SyntheticSaleEvidence,
)
from energy_trading.domain.value_objects.time import to_utc


def qualify_synthetic_sale(
    *, evidence: SyntheticSaleEvidence, proposal_cutoff: datetime
) -> PricingAndSalesResult | None:
    """Return the sale supported by timely evidence of prior confirmation.

    The caller establishes provenance, auction and workflow association, and first availability.
    """
    _validate_inputs(evidence, proposal_cutoff)
    cutoff_utc = to_utc(proposal_cutoff)
    if evidence.first_available_at > cutoff_utc or evidence.source_kind != "prior_confirmation":
        return None

    return PricingAndSalesResult(
        workflow_id=evidence.workflow_id,
        seller_id=evidence.seller_id,
        direction=evidence.direction,
        committed_mwh=evidence.committed_mwh,
        delivery_start=evidence.delivery_start,
        delivery_end=evidence.delivery_end,
        source_reference=evidence.source_reference,
        first_available_at=evidence.first_available_at,
    )


def _validate_inputs(evidence: object, proposal_cutoff: object) -> None:
    if not isinstance(evidence, SyntheticSaleEvidence):
        msg = "evidence must be SyntheticSaleEvidence"
        raise TypeError(msg)
    if not isinstance(proposal_cutoff, datetime):
        msg = "proposal_cutoff must be a datetime"
        raise TypeError(msg)
    if proposal_cutoff.utcoffset() is None:
        msg = "proposal_cutoff must be timezone-aware"
        raise ValueError(msg)
