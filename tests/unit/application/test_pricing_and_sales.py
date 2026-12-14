from datetime import UTC, datetime
from typing import Literal

from energy_trading.application.pricing_and_sales import qualify_synthetic_sale
from energy_trading.domain.models.pricing_and_sales import (
    PricingAndSalesResult,
    SyntheticSaleEvidence,
)

_PROPOSAL_CUTOFF = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
_LATER_AVAILABILITY = datetime(2026, 10, 1, 10, 31, tzinfo=UTC)
_DELIVERY_START = datetime(2026, 10, 1, 16, tzinfo=UTC)
_DELIVERY_END = datetime(2026, 10, 1, 17, tzinfo=UTC)


def _evidence(
    *,
    source_kind: Literal["prior_confirmation", "same_auction_clearing"],
    source_reference: str,
    first_available_at: datetime,
) -> SyntheticSaleEvidence:
    return SyntheticSaleEvidence(
        workflow_id="fixture-proposal-workflow",
        seller_id="fixture-seller",
        direction="SELL",
        committed_mwh=2,
        delivery_start=_DELIVERY_START,
        delivery_end=_DELIVERY_END,
        source_reference=source_reference,
        first_available_at=first_available_at,
        source_kind=source_kind,
    )


def test_prior_confirmation_at_cutoff_qualifies() -> None:
    evidence = _evidence(
        source_kind="prior_confirmation",
        source_reference="fixture-sale-obligation",
        first_available_at=_PROPOSAL_CUTOFF,
    )

    result = qualify_synthetic_sale(evidence=evidence, proposal_cutoff=_PROPOSAL_CUTOFF)

    assert type(result) is PricingAndSalesResult
    assert result.model_dump() == {
        "workflow_id": "fixture-proposal-workflow",
        "seller_id": "fixture-seller",
        "direction": "SELL",
        "committed_mwh": 2,
        "delivery_start": _DELIVERY_START,
        "delivery_end": _DELIVERY_END,
        "source_reference": "fixture-sale-obligation",
        "first_available_at": _PROPOSAL_CUTOFF,
    }


def test_later_same_auction_clearing_does_not_qualify_on_replay() -> None:
    evidence = _evidence(
        source_kind="same_auction_clearing",
        source_reference="fixture-same-auction-clearing",
        first_available_at=_LATER_AVAILABILITY,
    )

    assert qualify_synthetic_sale(evidence=evidence, proposal_cutoff=_PROPOSAL_CUTOFF) is None


def test_late_prior_confirmation_does_not_qualify() -> None:
    evidence = _evidence(
        source_kind="prior_confirmation",
        source_reference="fixture-sale-obligation",
        first_available_at=_LATER_AVAILABILITY,
    )

    assert qualify_synthetic_sale(evidence=evidence, proposal_cutoff=_PROPOSAL_CUTOFF) is None


def test_same_auction_clearing_at_cutoff_does_not_qualify() -> None:
    # Artificial timing isolates the source-kind check without asserting actual clearing time.
    evidence = _evidence(
        source_kind="same_auction_clearing",
        source_reference="fixture-same-auction-clearing",
        first_available_at=_PROPOSAL_CUTOFF,
    )

    assert qualify_synthetic_sale(evidence=evidence, proposal_cutoff=_PROPOSAL_CUTOFF) is None
