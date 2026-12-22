from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal, Inexact, Rounded, localcontext

import pytest
from pydantic import ValidationError

from energy_trading.domain.models.synthetic_supply_allocation import (
    SyntheticOutgoingObligationEvidence,
    SyntheticSupplyAllocationEvidence,
)

_START = datetime(2026, 10, 1, 16, tzinfo=UTC)
_END = _START + timedelta(hours=1)
_CUTOFF = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)


def _obligation() -> dict[str, object]:
    return {
        "sale": {
            "workflow_id": "fixture-proposal-workflow",
            "seller_id": "fixture-seller",
            "direction": "SELL",
            "committed_mwh": 2,
            "source_reference": "fixture-sale-obligation",
            "source_kind": "prior_confirmation",
            "delivery_start": _START,
            "delivery_end": _END,
            "first_available_at": _CUTOFF,
        },
        "portfolio_id": "fixture-portfolio",
        "market_id": "fixture-market",
        "consumer_id": "fixture-consumer",
        "sale_revision_reference": "fixture-sale-revision",
        "first_available_at": _CUTOFF,
    }


def _claim() -> dict[str, object]:
    return {
        "allocation_id": " allocation ",
        "assertion_reference": " assertion ",
        "allocated_mwh": Decimal("1.00"),
        "first_available_at": _CUTOFF,
        "source": {
            "source_id": "fixture-source",
            "confirmation_reference": "fixture-confirmation",
            "supplier_id": "fixture-seller",
            "portfolio_id": "fixture-portfolio",
            "market_id": "fixture-market",
            "confirmed_mwh": Decimal("1.50"),
            "delivery_start": _START,
            "delivery_end": _END,
            "first_available_at": _CUTOFF,
            "source_kind": "stipulated_synthetic_confirmation",
        },
        "obligation": _obligation(),
    }


def test_intrinsic_evidence_is_canonical_and_frozen() -> None:
    claim = SyntheticSupplyAllocationEvidence.model_validate(_claim())
    assert claim.allocation_id == "allocation"
    assert claim.assertion_reference == "assertion"
    assert claim.source.confirmation_reference == "fixture-confirmation"
    assert claim.obligation.sale.source_reference == "fixture-sale-obligation"
    assert claim.obligation.sale_revision_reference == "fixture-sale-revision"
    with pytest.raises(ValidationError, match="frozen"):
        setattr(claim, "allocated_mwh", Decimal(0))  # noqa: B010
    with pytest.raises(ValidationError, match="frozen"):
        setattr(claim.obligation, "consumer_id", "another")  # noqa: B010


@pytest.mark.parametrize(
    "value",
    [
        True,
        1,
        1.0,
        "1",
        None,
        Decimal("-0.01"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
    ],
)
def test_quantity_requires_finite_nonnegative_decimal(value: object) -> None:
    with pytest.raises(ValidationError, match="allocated_mwh"):
        SyntheticSupplyAllocationEvidence.model_validate(_claim() | {"allocated_mwh": value})


@pytest.mark.parametrize(
    ("quantity", "expected"),
    [
        ("-0E-70", "0"),
        ("0.000", "0"),
        ("1.00", "1.00"),
        ("1E-10000", "1E-10000"),
        ("1E+10000", "1E+10000"),
    ],
)
def test_quantity_preserves_representation_and_ambient_context(
    quantity: str, expected: str
) -> None:
    with localcontext(prec=1, Emin=-1, Emax=1) as ctx:
        ctx.traps[Inexact] = True
        ctx.flags[Rounded] = True
        before = (ctx.prec, ctx.Emin, ctx.Emax, ctx.rounding, dict(ctx.flags), dict(ctx.traps))
        result = SyntheticSupplyAllocationEvidence.model_validate(
            _claim() | {"allocated_mwh": Decimal(quantity)}
        )
        assert str(result.allocated_mwh) == expected
        assert (
            ctx.prec,
            ctx.Emin,
            ctx.Emax,
            ctx.rounding,
            dict(ctx.flags),
            dict(ctx.traps),
        ) == before


@pytest.mark.parametrize("field", ["allocation_id", "assertion_reference"])
def test_claim_identifiers_must_be_nonblank(field: str) -> None:
    with pytest.raises(ValidationError, match=field):
        SyntheticSupplyAllocationEvidence.model_validate(_claim() | {field: "  "})


@pytest.mark.parametrize(
    "field", ["portfolio_id", "market_id", "consumer_id", "sale_revision_reference"]
)
def test_obligation_identifiers_must_be_nonblank(field: str) -> None:
    with pytest.raises(ValidationError, match=field):
        SyntheticOutgoingObligationEvidence.model_validate(_obligation() | {field: "  "})


@pytest.mark.parametrize(
    "override",
    [
        {"extra": 1},
        {"source": {}},
        {"obligation": {"sale": {}}},
        {"first_available_at": _CUTOFF.replace(tzinfo=None)},
    ],
)
def test_malformed_claims_are_rejected(override: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SyntheticSupplyAllocationEvidence.model_validate(_claim() | override)


@pytest.mark.parametrize(
    "override", [{"extra": 1}, {"sale": {}}, {"first_available_at": _CUTOFF.replace(tzinfo=None)}]
)
def test_malformed_obligations_are_rejected(override: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SyntheticOutgoingObligationEvidence.model_validate(_obligation() | override)


def test_association_requires_its_own_timestamp_and_normalizes_aware_offsets() -> None:
    obligation = _obligation()
    del obligation["first_available_at"]
    with pytest.raises(ValidationError, match="first_available_at"):
        SyntheticOutgoingObligationEvidence.model_validate(obligation)
    offset = timezone(timedelta(hours=4))
    available = _CUTOFF.astimezone(offset)
    associated = SyntheticOutgoingObligationEvidence.model_validate(
        obligation | {"first_available_at": available}
    )
    claim = SyntheticSupplyAllocationEvidence.model_validate(
        _claim() | {"obligation": associated, "first_available_at": available}
    )
    assert claim.first_available_at.tzinfo is UTC
    assert claim.obligation.first_available_at.tzinfo is UTC
    assert claim.first_available_at == claim.obligation.first_available_at == _CUTOFF
