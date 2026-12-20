from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta, timezone
from decimal import ROUND_FLOOR, Decimal, Inexact, Rounded, localcontext
from typing import Literal, cast

import pytest
from pydantic import ValidationError

from energy_trading.application.synthetic_secured_supply import (
    SyntheticSecuredSupplyContext,
    SyntheticSecuredSupplyResult,
    qualify_synthetic_secured_supply,
)
from energy_trading.domain.models.observations import (
    GenerationAvailabilityRecord,
    GenerationStatus,
    HydroRecord,
)
from energy_trading.domain.models.pricing_and_sales import (
    PricingAndSalesResult,
    SyntheticSaleEvidence,
)
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence
from energy_trading.domain.models.trading import BidSide, MarketBid
from energy_trading.domain.value_objects.money import EnergyPrice

_START = datetime(2026, 10, 1, 16, tzinfo=UTC)
_END = datetime(2026, 10, 1, 17, tzinfo=UTC)
_CUTOFF = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
_SNAPSHOT = datetime(2026, 10, 1, 9, tzinfo=UTC)


def _context(**changes: object) -> SyntheticSecuredSupplyContext:
    return SyntheticSecuredSupplyContext.model_validate(
        {
            "supplier_id": "fixture-seller",
            "portfolio_id": "fixture-portfolio",
            "market_id": "fixture-market",
            "delivery_start": _START,
            "delivery_end": _END,
            "proposal_cutoff": _CUTOFF,
        }
        | changes
    )


def _evidence(omit: tuple[str, ...] = (), /, **changes: object) -> SyntheticSecuredSupplyEvidence:
    fields: dict[str, object] = {
        "source_id": "fixture-supply-source",
        "confirmation_reference": "fixture-supply-confirmation",
        "supplier_id": "fixture-seller",
        "portfolio_id": "fixture-portfolio",
        "market_id": "fixture-market",
        "confirmed_mwh": Decimal("1.5"),
        "delivery_start": datetime(2026, 10, 1, 16, tzinfo=UTC),
        "delivery_end": datetime(2026, 10, 1, 17, tzinfo=UTC),
        "first_available_at": datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
        "source_kind": "stipulated_synthetic_confirmation",
        "entitlement_confirmed": True,
        "delivery_applicable": True,
        "deliverability_confirmed": True,
    } | changes
    for name in omit:
        del fields[name]
    return SyntheticSecuredSupplyEvidence.model_validate(fields)


def test_no_source_is_unknown() -> None:
    result = qualify_synthetic_secured_supply(evidence=None, context=_context())
    assert result.status == "unknown"
    assert result.qualified_source is None


@pytest.mark.parametrize(
    ("quantity", "status"), [("0", "explicit_zero"), ("1.5", "eligible_positive")]
)
def test_qualifying_quantity_retains_original_evidence(quantity: str, status: str) -> None:
    candidate = _evidence(confirmed_mwh=Decimal(quantity))
    result = qualify_synthetic_secured_supply(evidence=candidate, context=_context())

    assert result.status == status
    assert result.qualified_source is candidate
    assert result.qualified_source.source_id == "fixture-supply-source"
    assert result.qualified_source.confirmation_reference == "fixture-supply-confirmation"
    assert result.qualified_source.confirmed_mwh.as_tuple() == Decimal(quantity).as_tuple()
    assert (result.qualified_source.delivery_start, result.qualified_source.delivery_end) == (
        _START,
        _END,
    )


@pytest.mark.parametrize("quantity", [Decimal("0"), Decimal("1.5")])
@pytest.mark.parametrize(
    "changes",
    [
        {"supplier_id": "other-supplier"},
        {"portfolio_id": "other-portfolio"},
        {"market_id": "other-market"},
        {"delivery_start": _START - timedelta(minutes=1)},
        {"delivery_end": _END + timedelta(minutes=1)},
        {
            "delivery_start": _START + timedelta(minutes=15),
            "delivery_end": _END + timedelta(minutes=15),
        },
        {"first_available_at": _CUTOFF + timedelta(microseconds=1)},
        {"entitlement_confirmed": False},
        {"delivery_applicable": False},
        {"deliverability_confirmed": False},
        {"source_kind": "same_auction_clearing"},
        {"source_kind": "proposed_buy"},
        {"source_kind": "submitted_buy"},
    ],
)
def test_each_commercial_mismatch_rejects_zero_and_positive(
    quantity: Decimal, changes: dict[str, object]
) -> None:
    candidate = _evidence(confirmed_mwh=quantity, **changes)
    result = qualify_synthetic_secured_supply(evidence=candidate, context=_context())
    assert result.status == "ineligible"
    assert result.qualified_source is None


@pytest.mark.parametrize("quantity", [Decimal("0"), Decimal("1.5")])
@pytest.mark.parametrize(
    "missing", ["entitlement_confirmed", "delivery_applicable", "deliverability_confirmed"]
)
def test_missing_affirmative_support_is_ineligible(quantity: Decimal, missing: str) -> None:
    candidate = _evidence((missing,), confirmed_mwh=quantity)
    result = qualify_synthetic_secured_supply(evidence=candidate, context=_context())
    assert result.status == "ineligible"
    assert result.qualified_source is None


@pytest.mark.parametrize("first_available_at", [_CUTOFF - timedelta(microseconds=1), _CUTOFF])
def test_cutoff_is_inclusive(first_available_at: datetime) -> None:
    result = qualify_synthetic_secured_supply(
        evidence=_evidence(first_available_at=first_available_at), context=_context()
    )
    assert result.status == "eligible_positive"


def test_context_and_evidence_match_as_utc_instants() -> None:
    offset = timezone(timedelta(hours=-4))
    context = _context(
        delivery_start=_START.astimezone(offset),
        delivery_end=_END.astimezone(offset),
        proposal_cutoff=_CUTOFF.astimezone(offset),
    )
    candidate = _evidence(first_available_at=_CUTOFF.astimezone(timezone(timedelta(hours=4))))
    assert (context.delivery_start, context.delivery_end, context.proposal_cutoff) == (
        _START,
        _END,
        _CUTOFF,
    )
    assert context.delivery_start.tzinfo is context.delivery_end.tzinfo is UTC
    assert context.proposal_cutoff.tzinfo is UTC
    assert (
        qualify_synthetic_secured_supply(evidence=candidate, context=context).qualified_source
        is candidate
    )


def test_replay_uses_original_cutoff() -> None:
    late = _CUTOFF + timedelta(microseconds=1)
    evidence = _evidence(first_available_at=late)
    original = _context()
    assert (
        qualify_synthetic_secured_supply(evidence=evidence, context=original).status == "ineligible"
    )
    assert (
        qualify_synthetic_secured_supply(
            evidence=evidence, context=_context(proposal_cutoff=late)
        ).status
        == "eligible_positive"
    )
    replay = qualify_synthetic_secured_supply(evidence=evidence, context=original)
    assert replay.status == "ineligible"
    assert replay.qualified_source is None


@pytest.mark.parametrize(
    "kind", ["hydro", "generation", "sale_terms", "qualified_sale", "bid", "dict"]
)
def test_foreign_evidence_types_are_rejected(kind: str) -> None:
    sale = PricingAndSalesResult(
        workflow_id="fixture-proposal-workflow",
        seller_id="fixture-seller",
        direction="SELL",
        committed_mwh=2,
        delivery_start=_START,
        delivery_end=_END,
        source_reference="fixture-sale-obligation",
        first_available_at=_CUTOFF,
    )
    other: dict[str, object] = {
        "hydro": HydroRecord(
            resource_id="fixture-hydro", timestamp=_SNAPSHOT, available_generation_mw=4
        ),
        "generation": GenerationAvailabilityRecord(
            asset_id="fixture-generation",
            timestamp=_SNAPSHOT,
            status=GenerationStatus.AVAILABLE,
            available_capacity_mw=10,
        ),
        "sale_terms": SyntheticSaleEvidence.model_validate(
            sale.model_dump() | {"source_kind": "prior_confirmation"}
        ),
        "qualified_sale": sale,
        "bid": MarketBid(
            bid_id="fixture-buy",
            created_at=_CUTOFF,
            delivery_timestamp=_START,
            side=BidSide.BUY,
            quantity_mw=2,
            limit_price=EnergyPrice(amount_per_mwh=Decimal("44.00"), currency="AMD"),
        ),
        "dict": _evidence().model_dump(),
    }
    with pytest.raises(TypeError, match="evidence"):
        qualify_synthetic_secured_supply(
            evidence=cast(SyntheticSecuredSupplyEvidence, other[kind]), context=_context()
        )


@pytest.mark.parametrize("invalid", [None, {}, object()])
def test_wrong_context_type_is_rejected_even_when_evidence_is_absent(invalid: object) -> None:
    with pytest.raises(TypeError, match="context"):
        qualify_synthetic_secured_supply(
            evidence=None, context=cast(SyntheticSecuredSupplyContext, invalid)
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"supplier_id": " "},
        {"portfolio_id": ""},
        {"market_id": ""},
        {"delivery_start": _START.replace(tzinfo=None)},
        {"delivery_end": _END.replace(tzinfo=None)},
        {"proposal_cutoff": _CUTOFF.replace(tzinfo=None)},
        {"delivery_end": _START},
        {"delivery_end": _START - timedelta(minutes=1)},
    ],
)
def test_malformed_context_cannot_be_constructed(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _context(**changes)


def test_context_requires_cutoff_and_is_frozen() -> None:
    context = _context()
    fields = context.model_dump()
    del fields["proposal_cutoff"]
    with pytest.raises(ValidationError, match="proposal_cutoff"):
        SyntheticSecuredSupplyContext.model_validate(fields)
    with pytest.raises(ValidationError, match="frozen"):
        context.market_id = "other-market"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("status", "quantity"),
    [
        ("unknown", "1.5"),
        ("ineligible", "0"),
        ("explicit_zero", None),
        ("explicit_zero", "1.5"),
        ("eligible_positive", None),
        ("eligible_positive", "0"),
        ("unsupported", None),
    ],
)
def test_result_rejects_inconsistent_status_and_payload(status: str, quantity: str | None) -> None:
    source = None if quantity is None else _evidence(confirmed_mwh=Decimal(quantity))
    validated_status = cast(
        Literal["unknown", "ineligible", "explicit_zero", "eligible_positive"], status
    )
    with pytest.raises(ValueError):
        SyntheticSecuredSupplyResult(status=validated_status, qualified_source=source)


def test_result_rejects_a_foreign_payload_and_is_frozen() -> None:
    with pytest.raises(TypeError, match="qualified_source"):
        SyntheticSecuredSupplyResult(
            status="eligible_positive",
            qualified_source=cast(SyntheticSecuredSupplyEvidence, object()),
        )
    result = qualify_synthetic_secured_supply(evidence=_evidence(), context=_context())
    with pytest.raises(FrozenInstanceError):
        result.qualified_source = None  # type: ignore[misc]


def test_repeat_qualification_preserves_source_and_caller_decimal_context() -> None:
    source = _evidence(confirmed_mwh=Decimal("1E-400"))
    original_fields = source.model_dump()
    context = _context()
    with localcontext() as caller:
        caller.prec = 2
        caller.Emin = -9
        caller.Emax = 9
        caller.rounding = ROUND_FLOOR
        caller.traps[Inexact] = caller.traps[Rounded] = True
        caller.flags[Rounded] = True
        before = repr(caller)

        first = qualify_synthetic_secured_supply(evidence=source, context=context)
        assert (
            qualify_synthetic_secured_supply(evidence=None, context=context).qualified_source
            is None
        )
        assert (
            qualify_synthetic_secured_supply(
                evidence=source, context=_context(market_id="other-market")
            ).qualified_source
            is None
        )
        second = qualify_synthetic_secured_supply(evidence=source, context=context)

        assert first == second
        assert first.status == "eligible_positive"
        assert first.qualified_source is second.qualified_source is source
        assert source.confirmed_mwh.as_tuple() == (0, (1,), -400)
        assert source.model_dump() == original_fields
        assert repr(caller) == before
