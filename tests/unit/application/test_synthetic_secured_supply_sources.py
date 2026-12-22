from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta, timezone
from decimal import ROUND_FLOOR, Decimal, Inexact, Rounded, localcontext
from typing import cast

import pytest
from pydantic import ValidationError

from energy_trading.application import synthetic_secured_supply
from energy_trading.application.synthetic_secured_supply import (
    SyntheticSecuredSupplyConflict,
    SyntheticSecuredSupplyContext,
    SyntheticSecuredSupplyResult,
    SyntheticSecuredSupplySourceResolution,
    resolve_synthetic_secured_supply_sources,
)
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence

_START = datetime(2026, 10, 1, 16, tzinfo=UTC)
_END = _START + timedelta(hours=1)
_CUTOFF = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
_LATE = _CUTOFF + timedelta(microseconds=1)
_CONTEXT = SyntheticSecuredSupplyContext(
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    delivery_start=_START,
    delivery_end=_END,
    proposal_cutoff=_CUTOFF,
)
_UNKNOWN = SyntheticSecuredSupplyResult(status="unknown", qualified_source=None)
_INELIGIBLE = SyntheticSecuredSupplyResult(status="ineligible", qualified_source=None)


def _evidence(source_id: str, **changes: object) -> SyntheticSecuredSupplyEvidence:
    return SyntheticSecuredSupplyEvidence.model_validate(
        {
            "source_id": source_id,
            "confirmation_reference": "fixture-confirmation",
            "supplier_id": _CONTEXT.supplier_id,
            "portfolio_id": _CONTEXT.portfolio_id,
            "market_id": _CONTEXT.market_id,
            "delivery_start": _START,
            "delivery_end": _END,
            "first_available_at": _CUTOFF,
            "source_kind": "stipulated_synthetic_confirmation",
            "confirmed_mwh": Decimal("1.50"),
            "entitlement_confirmed": True,
            "delivery_applicable": True,
            "deliverability_confirmed": True,
        }
        | changes
    )


def _resolve(
    source_ids: tuple[str, ...],
    *assertions: SyntheticSecuredSupplyEvidence,
) -> tuple[SyntheticSecuredSupplySourceResolution, ...]:
    return resolve_synthetic_secured_supply_sources(
        source_ids=source_ids, assertions=assertions, context=_CONTEXT
    )


@pytest.mark.parametrize("source_ids", [(), ("first",), ("second", "first")])
def test_declared_sources_without_assertions_are_unknown(source_ids: tuple[str, ...]) -> None:
    rows = _resolve(source_ids)
    assert tuple(row.source_id for row in rows) == source_ids
    assert tuple(row.outcome for row in rows) == (_UNKNOWN,) * len(source_ids)


@pytest.mark.parametrize(
    ("first_assertions", "expected"),
    [
        ((), "unknown"),
        ((_evidence("first", confirmed_mwh=Decimal("-0.00")),), "explicit_zero"),
        ((_evidence("first", entitlement_confirmed=False),), "ineligible"),
        ((_evidence("first", first_available_at=_LATE),), "unknown"),
    ],
)
def test_per_source_outcomes_alongside_eligible_supply(
    first_assertions: tuple[SyntheticSecuredSupplyEvidence, ...], expected: str
) -> None:
    positive = _evidence("second")
    first, second = _resolve(("first", "second"), positive, *first_assertions)
    assert (first.source_id, second.source_id) == ("first", "second")
    assert isinstance(first.outcome, SyntheticSecuredSupplyResult)
    assert first.outcome.status == expected
    if expected == "explicit_zero":
        zero = first_assertions[0]
        assert first.outcome.qualified_source is zero
        assert zero.confirmed_mwh.as_tuple() == Decimal(0).as_tuple()
    else:
        assert first.outcome.qualified_source is None
    assert isinstance(second.outcome, SyntheticSecuredSupplyResult)
    assert second.outcome.status == "eligible_positive"
    assert second.outcome.qualified_source is positive


def test_conflict_is_local_even_when_a_visible_contradiction_is_ineligible() -> None:
    timely = _evidence("first")
    contradiction = _evidence("first", entitlement_confirmed=False)
    positive = _evidence("second")
    conflict, eligible = _resolve(("first", "second"), timely, positive, contradiction)
    assert conflict.outcome == SyntheticSecuredSupplyConflict(source_id="first")
    assert isinstance(eligible.outcome, SyntheticSecuredSupplyResult)
    assert eligible.outcome.qualified_source is positive


def test_late_contradiction_preserves_the_original_cutoff_on_replay() -> None:
    timely = _evidence("first")
    late = _evidence("first", first_available_at=_LATE, confirmed_mwh=Decimal("8"))
    original = _resolve(("first", "missing"), timely)
    assert _resolve(("first", "missing"), late, timely) == original
    later_context = _CONTEXT.model_copy(update={"proposal_cutoff": _LATE})
    later = resolve_synthetic_secured_supply_sources(
        source_ids=("first",), assertions=(timely, late), context=later_context
    )
    assert later[0].outcome == SyntheticSecuredSupplyConflict(source_id="first")
    assert _resolve(("first", "missing"))[0].outcome == _UNKNOWN
    replay = _resolve(("first", "missing"), timely, late)
    assert replay == original
    assert isinstance(replay[0].outcome, SyntheticSecuredSupplyResult)
    assert replay[0].outcome.qualified_source is timely


def test_normalization_reorders_only_by_roster_and_keeps_distinct_source_references_local() -> None:
    first = _evidence("  Source  one ")
    second = _evidence("source  one")
    assert first.confirmation_reference == second.confirmation_reference
    roster = (" Source  one ", "source  one")
    original = _resolve(roster, second, first)
    assert tuple(row.source_id for row in original) == ("Source  one", "source  one")
    for row, evidence in zip(original, (first, second), strict=True):
        assert isinstance(row.outcome, SyntheticSecuredSupplyResult)
        assert row.outcome.status == "eligible_positive"
        assert row.outcome.qualified_source is evidence
    assert _resolve(roster, first, second) == original
    assert _resolve(tuple(reversed(roster)), second, first) == tuple(reversed(original))


def test_visible_repeats_at_equivalent_utc_instants_share_one_outcome() -> None:
    original = _evidence("first")
    offset = timezone(timedelta(hours=4))
    repeat = _evidence(
        "first ",
        delivery_start=_START.astimezone(offset),
        delivery_end=_END.astimezone(offset),
        first_available_at=_CUTOFF.astimezone(offset),
    )
    for assertions in ((original, repeat), (repeat, original)):
        (row,) = _resolve(("first",), *assertions)
        assert isinstance(row.outcome, SyntheticSecuredSupplyResult)
        assert row.outcome.status == "eligible_positive"
        assert any(row.outcome.qualified_source is item for item in assertions)


def test_decimal_representative_is_original_and_preserves_caller_context() -> None:
    coarse = _evidence("first", confirmed_mwh=Decimal("1.23456789E-400"))
    fine = _evidence("first", confirmed_mwh=Decimal("1.234567890E-400"))
    other = _evidence("second")
    with localcontext() as caller:
        caller.prec = 2
        caller.Emin = -9
        caller.Emax = 9
        caller.rounding = ROUND_FLOOR
        caller.traps[Inexact] = caller.traps[Rounded] = True
        caller.flags[Rounded] = True
        before = repr(caller)
        for assertions in ((coarse, other, fine), (fine, coarse, other)):
            chosen, _ = _resolve(("first", "second"), *assertions)
            assert isinstance(chosen.outcome, SyntheticSecuredSupplyResult)
            assert chosen.outcome.qualified_source is fine
            assert fine.confirmed_mwh.as_tuple() == Decimal("1.234567890E-400").as_tuple()
            assert repr(caller) == before


def test_delegates_once_per_source_with_original_order_context_and_outcomes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = _evidence("first")
    repeat = _evidence("first")
    second = _evidence("second")
    recorded: dict[str, SyntheticSecuredSupplyResult | SyntheticSecuredSupplyConflict] = {
        "second": SyntheticSecuredSupplyConflict(source_id="second"),
        "missing": _UNKNOWN,
        "first": SyntheticSecuredSupplyResult(status="eligible_positive", qualified_source=first),
    }
    calls: list[tuple[str, tuple[SyntheticSecuredSupplyEvidence, ...]]] = []

    def resolve_one(
        *,
        source_id: str,
        assertions: tuple[SyntheticSecuredSupplyEvidence, ...],
        context: SyntheticSecuredSupplyContext,
    ) -> SyntheticSecuredSupplyResult | SyntheticSecuredSupplyConflict:
        assert context is _CONTEXT
        calls.append((source_id, assertions))
        return recorded[source_id]

    monkeypatch.setattr(synthetic_secured_supply, "resolve_synthetic_secured_supply", resolve_one)
    rows = _resolve((" second ", "missing", "first"), first, second, repeat)
    assert len(calls) == len(rows) == 3
    groups = (("second", (second,)), ("missing", ()), ("first", (first, repeat)))
    for (source_id, assertions), (expected_id, expected_group), row in zip(
        calls, groups, rows, strict=True
    ):
        assert source_id == expected_id == row.source_id
        assert isinstance(assertions, tuple)
        assert all(
            actual is expected for actual, expected in zip(assertions, expected_group, strict=True)
        )
        assert row.outcome is recorded[source_id]


@pytest.mark.parametrize(
    ("source_ids", "assertions", "context", "error", "message"),
    [
        ([], (), _CONTEXT, TypeError, "source_ids"),
        ((), [], _CONTEXT, TypeError, "assertions"),
        (("first", 1), (_evidence("first"),), _CONTEXT, TypeError, "source_id"),
        (("first", " "), (), _CONTEXT, ValidationError, "source_id"),
        ((), (), None, TypeError, "context"),
        (("first", "first"), (), _CONTEXT, ValueError, "duplicate"),
        (("first", " first "), (), _CONTEXT, ValueError, "duplicate"),
        ((), (_evidence("first"),), _CONTEXT, ValueError, "roster"),
        (("first",), (_evidence("first"), None), _CONTEXT, TypeError, "assertions"),
        (("first",), (_evidence("first"), _evidence("First")), _CONTEXT, ValueError, "roster"),
        (
            ("first",),
            (_evidence("first"), _evidence("other", first_available_at=_LATE)),
            _CONTEXT,
            ValueError,
            "roster",
        ),
        (
            ("first",),
            (_evidence("first"), _evidence("other", entitlement_confirmed=False)),
            _CONTEXT,
            ValueError,
            "roster",
        ),
    ],
)
def test_malformed_invocation_never_delegates(
    monkeypatch: pytest.MonkeyPatch,
    source_ids: object,
    assertions: object,
    context: object,
    error: type[Exception],
    message: str,
) -> None:
    def unexpected_delegation(**kwargs: object) -> None:
        pytest.fail("resolution started before validation completed")

    monkeypatch.setattr(
        synthetic_secured_supply, "resolve_synthetic_secured_supply", unexpected_delegation
    )
    with pytest.raises(error, match=message):
        resolve_synthetic_secured_supply_sources(
            source_ids=cast(tuple[str, ...], source_ids),
            assertions=cast(tuple[SyntheticSecuredSupplyEvidence, ...], assertions),
            context=cast(SyntheticSecuredSupplyContext, context),
        )


@pytest.mark.parametrize("outcome", [_UNKNOWN, _INELIGIBLE])
def test_direct_payload_free_result_is_canonical_frozen_and_slotted(
    outcome: SyntheticSecuredSupplyResult,
) -> None:
    row = SyntheticSecuredSupplySourceResolution(source_id=" first ", outcome=outcome)
    assert row.source_id == "first"
    assert row.outcome is outcome
    assert not hasattr(row, "__dict__")
    with pytest.raises(FrozenInstanceError):
        row.source_id = "second"  # type: ignore[misc]
    with pytest.raises(TypeError):
        SyntheticSecuredSupplySourceResolution("first", outcome)  # type: ignore[call-arg]


def test_direct_result_preserves_matching_conflict_and_qualified_evidence() -> None:
    evidence = _evidence("first")
    qualified = SyntheticSecuredSupplyResult(status="eligible_positive", qualified_source=evidence)
    conflict = SyntheticSecuredSupplyConflict(source_id="first")
    row = SyntheticSecuredSupplySourceResolution(source_id=" first ", outcome=qualified)
    assert row.outcome is qualified
    assert qualified.qualified_source is evidence
    assert (
        SyntheticSecuredSupplySourceResolution(source_id="first", outcome=conflict).outcome
        is conflict
    )


@pytest.mark.parametrize(
    ("source_id", "outcome", "error"),
    [
        ("first", object(), TypeError),
        (1, _UNKNOWN, TypeError),
        (" ", _UNKNOWN, ValidationError),
        ("first", SyntheticSecuredSupplyConflict(source_id="other"), ValueError),
        (
            "first",
            SyntheticSecuredSupplyResult(
                status="eligible_positive", qualified_source=_evidence("other")
            ),
            ValueError,
        ),
    ],
)
def test_direct_result_rejects_invalid_identity_outcome_or_association(
    source_id: object, outcome: object, error: type[Exception]
) -> None:
    with pytest.raises(error):
        SyntheticSecuredSupplySourceResolution(
            source_id=cast(str, source_id),
            outcome=cast(SyntheticSecuredSupplyResult | SyntheticSecuredSupplyConflict, outcome),
        )
