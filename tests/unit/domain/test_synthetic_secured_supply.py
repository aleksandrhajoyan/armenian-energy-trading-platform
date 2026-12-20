from datetime import UTC, datetime, timedelta, timezone
from decimal import ROUND_FLOOR, Decimal, Inexact, Rounded, localcontext

import pytest
from pydantic import ValidationError

from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence

_START = datetime(2026, 10, 1, 16, tzinfo=UTC)
_END = datetime(2026, 10, 1, 17, tzinfo=UTC)
_CUTOFF = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
_IDENTIFIERS = ("source_id", "confirmation_reference", "supplier_id", "portfolio_id", "market_id")
_DECLARATIONS = ("entitlement_confirmed", "delivery_applicable", "deliverability_confirmed")


def _fields(**changes: object) -> dict[str, object]:
    return {
        "source_id": "fixture-supply-source",
        "confirmation_reference": "fixture-supply-confirmation",
        "supplier_id": "fixture-seller",
        "portfolio_id": "fixture-portfolio",
        "market_id": "fixture-market",
        "confirmed_mwh": Decimal("1.5"),
        "delivery_start": _START,
        "delivery_end": _END,
        "first_available_at": _CUTOFF,
        "source_kind": "stipulated_synthetic_confirmation",
        "entitlement_confirmed": True,
        "delivery_applicable": True,
        "deliverability_confirmed": True,
    } | changes


def test_canonical_evidence_preserves_asserted_facts() -> None:
    evidence = SyntheticSecuredSupplyEvidence.model_validate(_fields())
    assert evidence.model_dump() == _fields()
    assert type(evidence.confirmed_mwh) is Decimal


def test_evidence_is_frozen_and_rejects_unexpected_fields() -> None:
    evidence = SyntheticSecuredSupplyEvidence.model_validate(_fields())
    with pytest.raises(ValidationError, match="frozen"):
        evidence.source_id = "other"  # type: ignore[misc]
    with pytest.raises(ValidationError, match="Extra inputs"):
        SyntheticSecuredSupplyEvidence.model_validate(
            _fields(workflow_id="fixture-proposal-workflow")
        )


@pytest.mark.parametrize("name", _IDENTIFIERS)
def test_identifier_and_reference_fields_are_required_and_nonblank(name: str) -> None:
    fields = _fields()
    del fields[name]
    with pytest.raises(ValidationError, match=name):
        SyntheticSecuredSupplyEvidence.model_validate(fields)
    with pytest.raises(ValidationError, match=name):
        SyntheticSecuredSupplyEvidence.model_validate(_fields(**{name: "  "}))


def test_aware_offsets_normalize_to_the_same_utc_instants() -> None:
    offset = timezone(timedelta(hours=4))
    evidence = SyntheticSecuredSupplyEvidence.model_validate(
        _fields(
            delivery_start=_START.astimezone(offset),
            delivery_end=_END.astimezone(offset),
            first_available_at=_CUTOFF.astimezone(offset),
        )
    )
    assert (evidence.delivery_start, evidence.delivery_end, evidence.first_available_at) == (
        _START,
        _END,
        _CUTOFF,
    )
    assert evidence.delivery_start.tzinfo is evidence.delivery_end.tzinfo is UTC
    assert evidence.first_available_at.tzinfo is UTC


def test_first_availability_is_required() -> None:
    fields = _fields()
    del fields["first_available_at"]
    with pytest.raises(ValidationError, match="first_available_at"):
        SyntheticSecuredSupplyEvidence.model_validate(fields)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("first_available_at", _CUTOFF.replace(tzinfo=None)),
        ("delivery_start", _START.replace(tzinfo=None)),
        ("delivery_end", _END.replace(tzinfo=None)),
        ("delivery_end", _START),
        ("delivery_end", _START - timedelta(microseconds=1)),
    ],
)
def test_invalid_delivery_or_availability_time_is_rejected(name: str, value: datetime) -> None:
    with pytest.raises(ValidationError, match=name):
        SyntheticSecuredSupplyEvidence.model_validate(_fields(**{name: value}))


@pytest.mark.parametrize("name", _DECLARATIONS)
@pytest.mark.parametrize("invalid", ["true", 1, 0, Decimal("1"), object()])
def test_commercial_declarations_reject_truthiness(name: str, invalid: object) -> None:
    with pytest.raises(ValidationError, match=name):
        SyntheticSecuredSupplyEvidence.model_validate(_fields(**{name: invalid}))


@pytest.mark.parametrize("name", _DECLARATIONS)
def test_commercial_declarations_preserve_true_false_and_absence(name: str) -> None:
    for value in (True, False, None):
        evidence = SyntheticSecuredSupplyEvidence.model_validate(_fields(**{name: value}))
        assert getattr(evidence, name) is value
    fields = _fields()
    del fields[name]
    assert getattr(SyntheticSecuredSupplyEvidence.model_validate(fields), name) is None


def test_unknown_evidence_kind_is_rejected() -> None:
    with pytest.raises(ValidationError, match="source_kind"):
        SyntheticSecuredSupplyEvidence.model_validate(_fields(source_kind="physical_observation"))


@pytest.mark.parametrize(
    ("quantity", "expected"),
    [
        ("0", "0"),
        ("-0", "0"),
        ("-0E-400", "0"),
        ("1.5", "1.5"),
        ("0.123456789012345678901234567890123456789", "0.123456789012345678901234567890123456789"),
        ("1E-400", "1E-400"),
        ("1E+400", "1E+400"),
    ],
)
def test_exact_decimal_encoding_and_unsigned_zero(quantity: str, expected: str) -> None:
    evidence = SyntheticSecuredSupplyEvidence.model_validate(
        _fields(confirmed_mwh=Decimal(quantity))
    )
    assert evidence.confirmed_mwh.as_tuple() == Decimal(expected).as_tuple()


@pytest.mark.parametrize(
    "value",
    [
        Decimal("-1.5"),
        Decimal("-1E-400"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        1.5,
        True,
        False,
        0,
        1,
        "1.5",
        None,
    ],
)
def test_invalid_or_coercible_quantities_are_rejected(value: object) -> None:
    with pytest.raises(ValidationError, match="confirmed_mwh"):
        SyntheticSecuredSupplyEvidence.model_validate(_fields(confirmed_mwh=value))


def test_validation_preserves_restricted_decimal_context_and_preexisting_flags() -> None:
    with localcontext() as context:
        context.prec = 2
        context.Emin = -9
        context.Emax = 9
        context.rounding = ROUND_FLOOR
        context.traps[Inexact] = context.traps[Rounded] = True
        context.flags[Rounded] = True
        before = repr(context)

        for quantity in (Decimal("1.234567890123456789"), Decimal("1E-400"), Decimal("1E+400")):
            evidence = SyntheticSecuredSupplyEvidence.model_validate(
                _fields(confirmed_mwh=quantity)
            )
            assert evidence.confirmed_mwh.as_tuple() == quantity.as_tuple()
        with pytest.raises(ValidationError, match="confirmed_mwh"):
            SyntheticSecuredSupplyEvidence.model_validate(_fields(confirmed_mwh=Decimal("-1E-400")))

        assert repr(context) == before
