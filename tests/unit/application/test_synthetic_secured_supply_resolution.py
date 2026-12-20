from dataclasses import FrozenInstanceError, fields
from datetime import UTC, datetime, timedelta, timezone
from decimal import ROUND_FLOOR, ROUND_UP, Decimal, Inexact, Rounded, localcontext
from itertools import permutations
from typing import cast

import pytest
from pydantic import ValidationError

from energy_trading.application.synthetic_secured_supply import (
    SyntheticSecuredSupplyConflict,
    SyntheticSecuredSupplyContext,
    SyntheticSecuredSupplyResult,
    qualify_synthetic_secured_supply,
    resolve_synthetic_secured_supply,
)
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence

_START = datetime(2026, 10, 1, 16, tzinfo=UTC)
_END = datetime(2026, 10, 1, 17, tzinfo=UTC)
_CUTOFF = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
_SOURCE_ID = "fixture-supply-source"
_TICK = timedelta(microseconds=1)
_LATE = _CUTOFF + _TICK
_DECLARATIONS = ("entitlement_confirmed", "delivery_applicable", "deliverability_confirmed")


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
    fields = {
        "source_id": _SOURCE_ID,
        "confirmation_reference": "fixture-supply-confirmation",
        "supplier_id": "fixture-seller",
        "portfolio_id": "fixture-portfolio",
        "market_id": "fixture-market",
        "delivery_start": _START,
        "delivery_end": _END,
        "first_available_at": _CUTOFF,
        "source_kind": "stipulated_synthetic_confirmation",
        "confirmed_mwh": Decimal("1.5"),
        "entitlement_confirmed": True,
        "delivery_applicable": True,
        "deliverability_confirmed": True,
    } | changes
    for name in omit:
        del fields[name]
    return SyntheticSecuredSupplyEvidence.model_validate(fields)


def _resolve(
    *assertions: SyntheticSecuredSupplyEvidence,
) -> SyntheticSecuredSupplyResult | SyntheticSecuredSupplyConflict:
    return resolve_synthetic_secured_supply(
        source_id=_SOURCE_ID, assertions=assertions, context=_context()
    )


def test_visible_conflict_precedes_individual_eligibility() -> None:
    eligible = _evidence()
    contradicts_entitlement = _evidence(entitlement_confirmed=False)

    outcome = resolve_synthetic_secured_supply(
        source_id=_SOURCE_ID, assertions=(eligible, contradicts_entitlement), context=_context()
    )

    assert outcome == SyntheticSecuredSupplyConflict(source_id=_SOURCE_ID)


def test_empty_assertions_are_unknown() -> None:
    assert _resolve() == SyntheticSecuredSupplyResult(status="unknown", qualified_source=None)


def test_late_only_assertions_are_unknown_but_direct_qualification_is_ineligible() -> None:
    late_positive = _evidence(first_available_at=_LATE)
    late_zero = _evidence(first_available_at=_LATE, confirmed_mwh=Decimal(0))
    unknown = SyntheticSecuredSupplyResult(status="unknown", qualified_source=None)

    assert _resolve(late_positive) == _resolve(late_positive, late_zero) == unknown
    assert qualify_synthetic_secured_supply(evidence=late_positive, context=_context()) == (
        SyntheticSecuredSupplyResult(status="ineligible", qualified_source=None)
    )


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"confirmed_mwh": Decimal("0")}, "explicit_zero"),
        ({}, "eligible_positive"),
        ({"source_kind": "submitted_buy"}, "ineligible"),
        ({"market_id": "other-market"}, "ineligible"),
    ],
)
def test_one_visible_assertion_preserves_direct_qualification(
    changes: dict[str, object], status: str
) -> None:
    evidence = _evidence(**changes)
    outcome = _resolve(evidence)

    assert isinstance(outcome, SyntheticSecuredSupplyResult)
    assert outcome == qualify_synthetic_secured_supply(evidence=evidence, context=_context())
    assert outcome.status == status
    assert outcome.qualified_source is (None if status == "ineligible" else evidence)


@pytest.mark.parametrize("name", _DECLARATIONS)
def test_omitted_and_explicitly_absent_declarations_are_identical_and_ineligible(name: str) -> None:
    omitted = _evidence((name,))
    absent = _evidence(**{name: None})
    ineligible = SyntheticSecuredSupplyResult(status="ineligible", qualified_source=None)

    assert _resolve(omitted) == _resolve(absent) == _resolve(omitted, absent) == ineligible
    assert _resolve(omitted, _evidence(**{name: False})) == SyntheticSecuredSupplyConflict(
        source_id=_SOURCE_ID
    )


def test_identical_repeats_preserve_one_original_source_and_quantity() -> None:
    evidence = _evidence()
    same_values = _evidence()
    offset = timezone(timedelta(hours=4))
    same_instants = _evidence(
        delivery_start=_START.astimezone(offset),
        delivery_end=_END.astimezone(offset),
        first_available_at=_CUTOFF.astimezone(offset),
    )
    assert same_values is not evidence

    expected = qualify_synthetic_secured_supply(evidence=evidence, context=_context())
    for assertions in ((evidence, evidence), (evidence, same_values, same_instants)):
        outcome = _resolve(*assertions)
        assert outcome == expected
        assert isinstance(outcome, SyntheticSecuredSupplyResult)
        selected = outcome.qualified_source
        assert selected is not None
        assert any(selected is original for original in assertions)
        assert selected.confirmed_mwh.as_tuple() == Decimal("1.5").as_tuple()


def test_repeated_ineligible_source_kind_stays_ineligible() -> None:
    evidence = _evidence(source_kind="same_auction_clearing")
    assert _resolve(evidence, evidence) == SyntheticSecuredSupplyResult(
        status="ineligible", qualified_source=None
    )


def test_signed_and_unsigned_zero_are_identical() -> None:
    negative_zero = _evidence(confirmed_mwh=Decimal("-0E-400"))
    unsigned_zero = _evidence(confirmed_mwh=Decimal("0"))
    outcome = _resolve(negative_zero, unsigned_zero)
    assert isinstance(outcome, SyntheticSecuredSupplyResult)
    assert outcome.status == "explicit_zero"
    selected = outcome.qualified_source
    assert selected is negative_zero or selected is unsigned_zero
    assert selected.confirmed_mwh.as_tuple() == Decimal(0).as_tuple()


@pytest.mark.parametrize(
    "spellings",
    [
        ("1.5", "1.50"),
        ("1.5", "1.50", "1.500"),
        ("0.12345678901234567890123456789", "0.123456789012345678901234567890"),
        ("1E-400", "1.00E-400"),
        ("1E+400", "1.00E+400"),
        ("1E+3", "1000", "1000.00"),
    ],
)
def test_equal_values_preserve_the_original_representation_in_every_order(
    spellings: tuple[str, ...],
) -> None:
    assertions = tuple(_evidence(confirmed_mwh=Decimal(value)) for value in spellings)
    expected = assertions[-1]
    for ordering in permutations(assertions):
        outcome = _resolve(*ordering)
        assert isinstance(outcome, SyntheticSecuredSupplyResult)
        assert outcome.status == "eligible_positive"
        assert outcome.qualified_source is expected
        assert outcome.qualified_source.confirmation_reference == "fixture-supply-confirmation"
        assert (
            outcome.qualified_source.confirmed_mwh.as_tuple() == Decimal(spellings[-1]).as_tuple()
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"confirmation_reference": "other-confirmation"},
        {"supplier_id": "other-supplier"},
        {"portfolio_id": "other-portfolio"},
        {"market_id": "other-market"},
        {"delivery_start": _START + _TICK},
        {"delivery_end": _END - _TICK},
        {"confirmed_mwh": Decimal("2.5")},
        {"confirmed_mwh": Decimal(0)},
        {"source_kind": "proposed_buy"},
        {"entitlement_confirmed": False},
        {"delivery_applicable": False},
        {"deliverability_confirmed": False},
        {"first_available_at": _CUTOFF - _TICK},
    ],
)
def test_each_visible_field_difference_conflicts_in_either_order(
    changes: dict[str, object],
) -> None:
    first, contradicted = _evidence(), _evidence(**changes)
    expected = SyntheticSecuredSupplyConflict(source_id=_SOURCE_ID)
    assert _resolve(first, contradicted) == _resolve(contradicted, first) == expected


@pytest.mark.parametrize(
    ("first", "second"),
    [("1.000000000000000001", "1.000000000000000002"), ("1E-400", "0")],
)
def test_decimal_distinctions_beyond_float_precision_still_conflict(
    first: str, second: str
) -> None:
    assert _resolve(
        _evidence(confirmed_mwh=Decimal(first)), _evidence(confirmed_mwh=Decimal(second))
    ) == SyntheticSecuredSupplyConflict(source_id=_SOURCE_ID)


def test_conflict_carries_only_the_canonical_source_identity() -> None:
    conflict = SyntheticSecuredSupplyConflict(source_id=f" {_SOURCE_ID} ")
    assert conflict.source_id == _SOURCE_ID
    assert [field.name for field in fields(conflict)] == ["source_id"]
    assert not hasattr(conflict, "__dict__")
    with pytest.raises(FrozenInstanceError):
        conflict.source_id = "other"  # type: ignore[misc]
    with pytest.raises(TypeError, match="qualified_source"):
        SyntheticSecuredSupplyConflict(  # type: ignore[call-arg]
            source_id=_SOURCE_ID, qualified_source=_evidence()
        )


@pytest.mark.parametrize("rounding", [ROUND_FLOOR, ROUND_UP])
def test_result_paths_preserve_caller_decimal_context(rounding: str) -> None:
    precise = _evidence(confirmed_mwh=Decimal("1.234567890123456789E-400"))
    equivalent = _evidence(confirmed_mwh=Decimal("1.2345678901234567890E-400"))
    ineligible = _evidence(entitlement_confirmed=False)
    zero = _evidence(confirmed_mwh=Decimal(0))
    with localcontext() as caller:
        caller.prec = 2
        caller.Emin = -9
        caller.Emax = 9
        caller.rounding = rounding
        caller.traps[Inexact] = caller.traps[Rounded] = True
        caller.flags[Rounded] = True
        before = repr(caller)

        success = _resolve(precise, equivalent)
        assert success == SyntheticSecuredSupplyResult(
            status="eligible_positive", qualified_source=equivalent
        )
        assert isinstance(success, SyntheticSecuredSupplyResult)
        assert success.qualified_source is equivalent
        assert repr(caller) == before
        assert _resolve() == SyntheticSecuredSupplyResult(status="unknown", qualified_source=None)
        assert repr(caller) == before
        assert _resolve(ineligible) == SyntheticSecuredSupplyResult(
            status="ineligible", qualified_source=None
        )
        assert repr(caller) == before
        assert _resolve(zero, precise) == SyntheticSecuredSupplyConflict(source_id=_SOURCE_ID)
        assert repr(caller) == before


@pytest.mark.parametrize(
    ("instant", "status"),
    [(_CUTOFF - _TICK, "eligible_positive"), (_CUTOFF, "eligible_positive"), (_LATE, "unknown")],
)
def test_cutoff_boundary_uses_utc_instants(instant: datetime, status: str) -> None:
    evidence = _evidence(first_available_at=instant.astimezone(timezone(timedelta(hours=4))))
    context = _context(proposal_cutoff=_CUTOFF.astimezone(timezone(timedelta(hours=-5))))
    outcome = resolve_synthetic_secured_supply(
        source_id=_SOURCE_ID, assertions=(evidence,), context=context
    )
    assert isinstance(outcome, SyntheticSecuredSupplyResult)
    assert outcome.status == status
    assert outcome.qualified_source is (None if status == "unknown" else evidence)


def test_later_conflict_does_not_change_replay_at_the_original_cutoff() -> None:
    timely = _evidence(first_available_at=datetime(2026, 10, 1, 10, 20, tzinfo=UTC))
    contradiction = _evidence(
        first_available_at=datetime(2026, 10, 1, 10, 35, tzinfo=UTC), confirmed_mwh=Decimal(0)
    )
    original = _resolve(timely)
    assert original == SyntheticSecuredSupplyResult(
        status="eligible_positive", qualified_source=timely
    )
    assert _resolve(timely, contradiction) == original
    assert resolve_synthetic_secured_supply(
        source_id=_SOURCE_ID,
        assertions=(timely, contradiction),
        context=_context(proposal_cutoff=datetime(2026, 10, 1, 10, 40, tzinfo=UTC)),
    ) == SyntheticSecuredSupplyConflict(source_id=_SOURCE_ID)
    replay = _resolve(contradiction, timely)
    assert replay == original
    assert isinstance(replay, SyntheticSecuredSupplyResult)
    assert replay.qualified_source is timely


@pytest.mark.parametrize(
    ("timely_changes", "late_changes", "expected"),
    [
        ({"delivery_applicable": False}, {}, "ineligible"),
        ({"confirmed_mwh": Decimal(0)}, {}, "explicit_zero"),
        ({}, {"confirmed_mwh": Decimal("1.500")}, "eligible_positive"),
    ],
)
def test_late_evidence_never_changes_outcome_or_representative(
    timely_changes: dict[str, object], late_changes: dict[str, object], expected: str
) -> None:
    timely = _evidence(**timely_changes)
    late = _evidence(first_available_at=_LATE, **late_changes)
    outcome = _resolve(late, timely, late)
    assert isinstance(outcome, SyntheticSecuredSupplyResult)
    assert outcome.status == expected
    assert outcome.qualified_source is (None if expected == "ineligible" else timely)


@pytest.mark.parametrize(
    ("value", "error"),
    [("", ValidationError), ("  ", ValidationError), (None, TypeError), (1, TypeError)],
)
def test_resolver_and_conflict_constructor_reject_invalid_identities(
    value: object, error: type[Exception]
) -> None:
    bad_id = cast(str, value)
    with pytest.raises(error, match="source_id"):
        resolve_synthetic_secured_supply(source_id=bad_id, assertions=(), context=_context())
    with pytest.raises(error, match="source_id"):
        SyntheticSecuredSupplyConflict(source_id=bad_id)


def test_resolver_matches_the_canonical_target_identity() -> None:
    evidence = _evidence()
    assert resolve_synthetic_secured_supply(
        source_id=f" {_SOURCE_ID} ", assertions=(evidence,), context=_context()
    ) == SyntheticSecuredSupplyResult(status="eligible_positive", qualified_source=evidence)


@pytest.mark.parametrize("value", [None, {}, object()])
def test_invalid_context_is_rejected_for_an_empty_tuple(value: object) -> None:
    with pytest.raises(TypeError, match="context"):
        resolve_synthetic_secured_supply(
            source_id=_SOURCE_ID, assertions=(), context=cast(SyntheticSecuredSupplyContext, value)
        )


@pytest.mark.parametrize("value", [None, {}, [], (item for item in range(1))])
def test_non_tuple_containers_are_rejected(value: object) -> None:
    with pytest.raises(TypeError, match="tuple"):
        resolve_synthetic_secured_supply(
            source_id=_SOURCE_ID,
            assertions=cast(tuple[SyntheticSecuredSupplyEvidence, ...], value),
            context=_context(),
        )


@pytest.mark.parametrize("value", [None, {}, _context()])
def test_wrong_members_raise_even_after_apparent_success_or_conflict(value: object) -> None:
    invalid = cast(SyntheticSecuredSupplyEvidence, value)
    eligible = _evidence()
    contradictory = _evidence(confirmed_mwh=Decimal(0))
    late = _evidence(first_available_at=_LATE)
    for prefix in ((eligible,), (eligible, contradictory), (late,)):
        with pytest.raises(TypeError, match="SyntheticSecuredSupplyEvidence"):
            _resolve(*prefix, invalid)


@pytest.mark.parametrize("availability", [_CUTOFF, _LATE])
def test_mixed_source_ids_raise_even_after_an_apparent_conflict(availability: datetime) -> None:
    first = _evidence()
    contradictory = _evidence(confirmed_mwh=Decimal(0))
    other = _evidence(source_id="other-source", first_available_at=availability)
    with pytest.raises(ValueError, match="source_id"):
        _resolve(first, contradictory, other)


def test_conflict_permutations_leave_inputs_and_other_invocations_unchanged() -> None:
    first, repeat = _evidence(), _evidence(confirmed_mwh=Decimal("1.500"))
    contradictory = _evidence(confirmation_reference="changed-confirmation")
    assertions = (first, repeat, contradictory)
    snapshots = tuple(assertion.model_dump_json() for assertion in assertions)
    context = _context()
    original_context = context.model_dump_json()
    other = _evidence(source_id="other-source")
    expected_conflict = SyntheticSecuredSupplyConflict(source_id=_SOURCE_ID)

    for ordering in permutations(assertions):
        assert (
            resolve_synthetic_secured_supply(
                source_id=_SOURCE_ID, assertions=ordering, context=context
            )
            == expected_conflict
        )
        outcome = resolve_synthetic_secured_supply(
            source_id=other.source_id, assertions=(other,), context=context
        )
        assert isinstance(outcome, SyntheticSecuredSupplyResult)
        assert outcome.status == "eligible_positive"
        assert outcome.qualified_source is other

    assert tuple(assertion.model_dump_json() for assertion in assertions) == snapshots
    assert context.model_dump_json() == original_context
