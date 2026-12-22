from collections.abc import Callable
from dataclasses import FrozenInstanceError, fields
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from decimal import ROUND_DOWN, Decimal, Inexact, Overflow, Rounded, localcontext
from itertools import permutations
from typing import cast

import pytest
from pydantic import ValidationError

from energy_trading.application.synthetic_secured_supply import SyntheticSecuredSupplyContext
from energy_trading.application.synthetic_supply_allocation import (
    SyntheticSupplyAllocationReason,
    SyntheticSupplyAllocationResolution,
    SyntheticSupplyAllocationResult,
    SyntheticSupplyAllocationStatus,
    qualify_synthetic_supply_allocation,
    resolve_synthetic_supply_allocation,
    resolve_synthetic_supply_allocations,
)
from energy_trading.domain.models.pricing_and_sales import SyntheticSaleEvidence
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence
from energy_trading.domain.models.synthetic_supply_allocation import (
    SyntheticOutgoingObligationEvidence,
    SyntheticSupplyAllocationEvidence,
)

_START = datetime(2026, 10, 1, 16, tzinfo=UTC)
_END = _START + timedelta(hours=1)
_CUTOFF = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
_LATE = _CUTOFF + timedelta(microseconds=1)
_SOURCE_ID = "fixture-source"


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


def _source(**changes: object) -> SyntheticSecuredSupplyEvidence:
    return SyntheticSecuredSupplyEvidence.model_validate(
        {
            "source_id": _SOURCE_ID,
            "confirmation_reference": "fixture-confirmation",
            "supplier_id": "fixture-seller",
            "portfolio_id": "fixture-portfolio",
            "market_id": "fixture-market",
            "confirmed_mwh": Decimal("3.00"),
            "delivery_start": _START,
            "delivery_end": _END,
            "first_available_at": _CUTOFF,
            "source_kind": "stipulated_synthetic_confirmation",
            "entitlement_confirmed": True,
            "delivery_applicable": True,
            "deliverability_confirmed": True,
        }
        | changes
    )


def _sale(**changes: object) -> SyntheticSaleEvidence:
    return SyntheticSaleEvidence.model_validate(
        {
            "workflow_id": "fixture-proposal-workflow",
            "seller_id": "fixture-seller",
            "direction": "SELL",
            "committed_mwh": 2,
            "source_reference": "fixture-sale-obligation",
            "source_kind": "prior_confirmation",
            "delivery_start": _START,
            "delivery_end": _END,
            "first_available_at": _CUTOFF,
        }
        | changes
    )


def _obligation(**changes: object) -> SyntheticOutgoingObligationEvidence:
    return SyntheticOutgoingObligationEvidence.model_validate(
        {
            "sale": _sale(),
            "portfolio_id": "fixture-portfolio",
            "market_id": "fixture-market",
            "consumer_id": "fixture-consumer",
            "sale_revision_reference": "fixture-sale-revision",
            "first_available_at": _CUTOFF,
        }
        | changes
    )


def _claim(**changes: object) -> SyntheticSupplyAllocationEvidence:
    return SyntheticSupplyAllocationEvidence.model_validate(
        {
            "allocation_id": "fixture-allocation",
            "assertion_reference": "fixture-allocation-assertion",
            "allocated_mwh": Decimal("1.00"),
            "first_available_at": _CUTOFF,
            "source": _source(),
            "obligation": _obligation(),
        }
        | changes
    )


_DEFAULT_SOURCES = (_source(),)
_DEFAULT_OBLIGATION = _obligation()
_DEFAULT_CONTEXT = _context()


def _evaluate(
    allocation: SyntheticSupplyAllocationEvidence | None,
    *,
    sources: tuple[SyntheticSecuredSupplyEvidence, ...] = _DEFAULT_SOURCES,
    obligation: SyntheticOutgoingObligationEvidence | None = _DEFAULT_OBLIGATION,
    context: SyntheticSecuredSupplyContext = _DEFAULT_CONTEXT,
) -> SyntheticSupplyAllocationResult:
    return qualify_synthetic_supply_allocation(
        allocation=allocation,
        source_id=" fixture-source ",
        source_assertions=sources,
        obligation=obligation,
        context=context,
    )


@pytest.mark.parametrize(
    ("claim", "sources", "obligation", "status", "reason"),
    [
        (None, (_source(),), _obligation(), "unknown", "allocation_missing"),
        (_claim(first_available_at=_LATE), (), None, "unknown", "allocation_late"),
        (_claim(), (), _obligation(), "unknown", "source_unknown"),
        (
            _claim(),
            (_source(first_available_at=_LATE),),
            _obligation(),
            "unknown",
            "source_unknown",
        ),
        (
            _claim(),
            (_source(entitlement_confirmed=False),),
            None,
            "ineligible",
            "source_ineligible",
        ),
        (
            _claim(),
            (_source(), _source(entitlement_confirmed=False)),
            None,
            "source_conflict",
            "source_conflict",
        ),
        (
            _claim(source=_source(confirmation_reference="other")),
            (_source(),),
            None,
            "unknown",
            "obligation_missing",
        ),
        (
            _claim(),
            (_source(),),
            _obligation(first_available_at=_LATE),
            "ineligible",
            "obligation_association_late",
        ),
        (
            _claim(),
            (_source(),),
            _obligation(sale=_sale(first_available_at=_LATE)),
            "ineligible",
            "sale_ineligible",
        ),
        (
            _claim(),
            (_source(),),
            _obligation(sale=_sale(source_kind="same_auction_clearing")),
            "ineligible",
            "sale_ineligible",
        ),
        (
            _claim(),
            (_source(),),
            _obligation(sale=_sale(source_kind="same_auction_clearing"), first_available_at=_LATE),
            "ineligible",
            "sale_ineligible",
        ),
    ],
)
def test_visibility_then_source_then_obligation(
    claim: SyntheticSupplyAllocationEvidence | None,
    sources: tuple[SyntheticSecuredSupplyEvidence, ...],
    obligation: SyntheticOutgoingObligationEvidence | None,
    status: SyntheticSupplyAllocationStatus,
    reason: SyntheticSupplyAllocationReason,
) -> None:
    assert _evaluate(
        claim, sources=sources, obligation=obligation
    ) == SyntheticSupplyAllocationResult(status=status, reasons=(reason,), evidence=None)


@pytest.mark.parametrize(
    ("secured", "allocated", "reasons"),
    [
        ("0", "-0", ()),
        ("0", "1E-10000", ("source_limit_exceeded",)),
        ("3", "0", ()),
        ("3", "1", ()),
        ("1.5", "1.50", ()),
        ("3", "2", ()),
        ("1", "1.5", ("source_limit_exceeded",)),
        ("3", "2.5", ("obligation_limit_exceeded",)),
        ("1", "3.5", ("source_limit_exceeded", "obligation_limit_exceeded")),
        ("1E-10000", "1E-10000", ()),
        ("1E+10000", "1E+10000", ("obligation_limit_exceeded",)),
        ("3", "1.9999999999999999999999999999999999999999999", ()),
        ("3", "2.0000000000000000000000000000000000000000001", ("obligation_limit_exceeded",)),
    ],
)
def test_both_exact_bounds_are_independent_of_decimal_context(
    secured: str, allocated: str, reasons: tuple[SyntheticSupplyAllocationReason, ...]
) -> None:
    with localcontext(prec=1, Emin=-1, Emax=1, rounding=ROUND_DOWN) as ctx:
        ctx.traps[Overflow] = ctx.traps[Inexact] = True
        ctx.flags[Rounded] = True
        before = (ctx.prec, ctx.Emin, ctx.Emax, ctx.rounding, dict(ctx.traps), dict(ctx.flags))
        source = _source(confirmed_mwh=Decimal(secured))
        claim = _claim(allocated_mwh=Decimal(allocated), source=source)
        result = _evaluate(claim, sources=(source,))
        assert result.status == ("ineligible" if reasons else "locally_admissible")
        assert result.reasons == reasons
        assert result.evidence is (None if reasons else claim)
        assert (
            ctx.prec,
            ctx.Emin,
            ctx.Emax,
            ctx.rounding,
            dict(ctx.traps),
            dict(ctx.flags),
        ) == before


@pytest.mark.parametrize(
    "changes",
    [
        {"source_id": "other"},
        {"confirmation_reference": "other"},
        {"confirmed_mwh": Decimal("4")},
        {"first_available_at": _CUTOFF - timedelta(minutes=1)},
        {"entitlement_confirmed": None},
        {"delivery_applicable": False},
        {"deliverability_confirmed": None},
        {"source_kind": "same_auction_clearing"},
        {"supplier_id": "other"},
        {"portfolio_id": "other"},
        {"market_id": "other"},
        {"delivery_start": _START + timedelta(minutes=1)},
        {"delivery_end": _END + timedelta(minutes=1)},
    ],
)
def test_claimed_source_binding_requires_all_canonical_fields(changes: dict[str, object]) -> None:
    claim = _claim(source=_source(**changes), allocated_mwh=Decimal("10"))
    assert _evaluate(claim).reasons == ("source_binding_mismatch",)


@pytest.mark.parametrize(
    "changes",
    [
        {"sale": _sale(source_reference="other")},
        {"sale": _sale(committed_mwh=2.5)},
        {"sale": _sale(first_available_at=_CUTOFF - timedelta(minutes=2))},
        {"sale_revision_reference": "revised"},
        {"first_available_at": _CUTOFF - timedelta(minutes=1)},
        {"portfolio_id": "other"},
        {"market_id": "other"},
        {"consumer_id": "other"},
        {"sale": _sale(workflow_id="other")},
        {"sale": _sale(seller_id="other")},
        {"sale": _sale(delivery_start=_START + timedelta(minutes=1))},
        {"sale": _sale(delivery_end=_END + timedelta(minutes=1))},
        {"sale": _sale(source_kind="same_auction_clearing")},
    ],
)
def test_claimed_obligation_binding_requires_all_canonical_fields(
    changes: dict[str, object],
) -> None:
    claim = _claim(obligation=_obligation(**changes), allocated_mwh=Decimal("10"))
    assert _evaluate(claim).reasons == ("obligation_binding_mismatch",)


@pytest.mark.parametrize(
    "changes",
    [
        {"portfolio_id": "other"},
        {"market_id": "other"},
        {"consumer_id": "other"},
        {"sale": _sale(workflow_id="other")},
        {"sale": _sale(seller_id="other")},
        {"sale": _sale(source_reference="other")},
        {"sale": _sale(delivery_start=_START + timedelta(minutes=15))},
        {"sale": _sale(delivery_end=_END + timedelta(minutes=15))},
        {
            "sale": _sale(
                delivery_start=_START + timedelta(minutes=15),
                delivery_end=_END + timedelta(minutes=15),
            )
        },
        {"sale": _sale(committed_mwh=2.0000000000000004)},
    ],
)
def test_matching_claim_cannot_make_an_out_of_scope_obligation_eligible(
    changes: dict[str, object],
) -> None:
    obligation = _obligation(**changes)
    assert _evaluate(_claim(obligation=obligation), obligation=obligation).reasons == (
        "obligation_out_of_scope",
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"supplier_id": "other"},
        {"portfolio_id": "other"},
        {"market_id": "other"},
        {"delivery_start": _START + timedelta(minutes=1)},
        {"delivery_end": _END + timedelta(minutes=1)},
        {"proposal_cutoff": _LATE},
    ],
)
def test_agreement_with_caller_context_cannot_expand_fixture(changes: dict[str, object]) -> None:
    context = _context(**changes)
    source = _source(**{k: v for k, v in changes.items() if k != "proposal_cutoff"})
    assert _evaluate(_claim(source=source), sources=(source,), context=context).reasons == (
        "context_out_of_scope",
    )


def test_independent_revisions_do_not_bind_to_earlier_claim() -> None:
    claim = _claim()
    assert _evaluate(claim, sources=(_source(confirmed_mwh=Decimal("4")),)).reasons == (
        "source_binding_mismatch",
    )
    assert _evaluate(claim, obligation=_obligation(sale_revision_reference="revised")).reasons == (
        "obligation_binding_mismatch",
    )


def test_equivalent_utc_instants_and_decimal_exponents_preserve_original_claim() -> None:
    offset = timezone(timedelta(hours=-4))
    times = {
        "delivery_start": _START.astimezone(offset),
        "delivery_end": _END.astimezone(offset),
        "first_available_at": _CUTOFF.astimezone(offset),
    }
    claim = _claim(
        source=_source(confirmed_mwh=Decimal("3.0000"), **times),
        obligation=_obligation(sale=_sale(**times), first_available_at=_CUTOFF.astimezone(offset)),
        first_available_at=_CUTOFF.astimezone(offset),
    )
    assert _evaluate(claim, sources=(_source(confirmed_mwh=Decimal("3")),)).evidence is claim


def test_replay_and_competing_claims_remain_invocation_local() -> None:
    source = _source(confirmed_mwh=Decimal(2))
    first = _claim(source=source, allocated_mwh=Decimal(2))
    second = _claim(allocation_id="another", source=source, allocated_mwh=Decimal(2))
    late = _source(first_available_at=_LATE, confirmed_mwh=Decimal(10))
    assert _evaluate(first, sources=(source,)).evidence is first
    assert _evaluate(second, sources=(source,)).evidence is second
    assert _evaluate(first, sources=(late, source)).evidence is first
    assert _evaluate(first, sources=(source,)).evidence is first
    assert {field.name for field in fields(SyntheticSupplyAllocationResult)} == {
        "status",
        "reasons",
        "evidence",
    }


def _invoke_untyped(**changes: object) -> object:
    arguments = {
        "allocation": None,
        "source_id": _SOURCE_ID,
        "source_assertions": (_source(),),
        "obligation": _obligation(),
        "context": _context(),
    } | changes
    return qualify_synthetic_supply_allocation(**arguments)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "changes",
    [
        {"allocation": {}},
        {"source_id": 1},
        {"source_assertions": []},
        {"source_assertions": ({},)},
        {"obligation": {}},
        {"context": {}},
    ],
)
def test_wrong_invocation_types_raise_even_with_absent_claim(changes: dict[str, object]) -> None:
    with pytest.raises(TypeError):
        _invoke_untyped(**changes)


def test_blank_source_id_and_foreign_late_assertion_raise_before_visibility() -> None:
    with pytest.raises(ValidationError, match="source_id"):
        _invoke_untyped(source_id=" ")
    with pytest.raises(ValueError, match="source_id"):
        _invoke_untyped(source_assertions=(_source(source_id="other", first_available_at=_LATE),))


def test_direct_result_construction_checks_shape_only_and_is_immutable() -> None:
    claim = _claim(allocated_mwh=Decimal(100))
    result = SyntheticSupplyAllocationResult(
        status="locally_admissible", reasons=(), evidence=claim
    )
    assert result.evidence is claim
    assert not hasattr(result, "__dict__")
    with pytest.raises(FrozenInstanceError):
        setattr(result, "status", "unknown")  # noqa: B010
    assert _evaluate(claim).status == "ineligible"


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"status": "bogus"}, ValueError),
        ({"reasons": ("bogus",)}, ValueError),
        ({"reasons": ["allocation_missing"]}, TypeError),
        ({"reasons": (7,)}, TypeError),
        ({"evidence": {}}, TypeError),
        ({"reasons": ()}, ValueError),
        ({"reasons": ("allocation_missing", "source_unknown")}, ValueError),
        ({"status": "locally_admissible", "reasons": ()}, ValueError),
        ({"status": "locally_admissible", "evidence": _claim()}, ValueError),
        ({"evidence": _claim()}, ValueError),
        ({"status": "source_conflict"}, ValueError),
        ({"status": "ineligible", "reasons": ("source_ineligible", "sale_ineligible")}, ValueError),
        (
            {"status": "ineligible", "reasons": ("source_limit_exceeded", "source_limit_exceeded")},
            ValueError,
        ),
        (
            {
                "status": "ineligible",
                "reasons": ("obligation_limit_exceeded", "source_limit_exceeded"),
            },
            ValueError,
        ),
    ],
)
def test_direct_result_rejects_impossible_combinations(
    changes: dict[str, object], error: type[Exception]
) -> None:
    arguments = {
        "status": "unknown",
        "reasons": ("allocation_missing",),
        "evidence": None,
    } | changes
    with pytest.raises(error):
        SyntheticSupplyAllocationResult(**arguments)  # type: ignore[arg-type]


def test_resolution_conflicts_on_provenance_alone() -> None:
    claim = _claim()
    other = _claim(assertion_reference="different-reference")

    result = resolve_synthetic_supply_allocation(
        allocation_id=claim.allocation_id,
        assertions=(claim, other),
        proposal_cutoff=_CUTOFF,
    )

    assert result.allocation_id == claim.allocation_id
    assert result.status == "conflict"
    assert result.evidence is None


def _resolve(
    *assertions: SyntheticSupplyAllocationEvidence, cutoff: datetime = _CUTOFF
) -> SyntheticSupplyAllocationResolution:
    return resolve_synthetic_supply_allocation(
        allocation_id="fixture-allocation", assertions=assertions, proposal_cutoff=cutoff
    )


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"allocation_id": 1}, TypeError),
        ({"allocation_id": " \t"}, ValidationError),
        ({"proposal_cutoff": "2026-10-01T10:30:00Z"}, TypeError),
        ({"proposal_cutoff": _CUTOFF.replace(tzinfo=None)}, ValueError),
        ({"assertions": []}, TypeError),
        ({"assertions": (_claim(), object())}, TypeError),
        ({"assertions": (_claim(allocation_id="foreign"),)}, ValueError),
        ({"assertions": (_claim(allocation_id="foreign", first_available_at=_LATE),)}, ValueError),
        ({"assertions": (_claim(), _claim(allocated_mwh=Decimal(2)), object())}, TypeError),
        (
            {
                "assertions": (
                    _claim(),
                    _claim(allocated_mwh=Decimal(2)),
                    _claim(allocation_id="foreign", first_available_at=_LATE),
                )
            },
            ValueError,
        ),
    ],
)
def test_resolution_validates_all_inputs(
    changes: dict[str, object], error: type[Exception]
) -> None:
    inputs = {"allocation_id": "fixture-allocation", "assertions": (), "proposal_cutoff": _CUTOFF}
    invoke = cast(
        Callable[..., SyntheticSupplyAllocationResolution], resolve_synthetic_supply_allocation
    )
    with pytest.raises(error):
        invoke(**(inputs | changes))


def test_resolution_canonicalizes_identity_without_folding_case_or_internal_space() -> None:
    claim = _claim(
        allocation_id="  Claim  A  ", assertion_reference="  fixture-allocation-assertion "
    )
    repeat = _claim(allocation_id="Claim  A")
    result = resolve_synthetic_supply_allocation(
        allocation_id="\tClaim  A ", assertions=(claim, repeat), proposal_cutoff=_CUTOFF
    )
    assert result.allocation_id == "Claim  A"
    assert result.status == "resolved"
    assert result.evidence is claim or result.evidence is repeat

    for foreign in ("claim  A", "Claim A"):
        with pytest.raises(ValueError, match="allocation_id"):
            resolve_synthetic_supply_allocation(
                allocation_id=foreign, assertions=(claim,), proposal_cutoff=_CUTOFF
            )


def test_resolution_empty_is_unknown() -> None:
    result = _resolve()
    assert result.allocation_id == "fixture-allocation"
    assert result.status == "unknown"
    assert result.evidence is None


@pytest.mark.parametrize("elapsed", [-1, 0, 1])
def test_resolution_uses_inclusive_utc_cutoff(elapsed: int) -> None:
    offset = timezone(timedelta(hours=4))
    first_available = (_CUTOFF + timedelta(microseconds=elapsed)).astimezone(offset)
    claim = _claim(first_available_at=first_available)
    result = _resolve(claim, cutoff=_CUTOFF.astimezone(offset))
    if elapsed <= 0:
        assert result.status == "resolved"
        assert result.evidence is claim
    else:
        assert result.status == "unknown"
        assert result.evidence is None


def test_resolution_retains_original_cutoff_on_replay() -> None:
    original = _claim()
    later = _claim(first_available_at=_LATE, assertion_reference="new-provenance")
    for assertions in ((original, later), (later, original)):
        assert _resolve(*assertions).evidence is original
        result = _resolve(*assertions, cutoff=_LATE)
        assert result.status == "conflict"
        assert result.evidence is None
        assert _resolve(*assertions).evidence is original


def test_resolution_equivalent_repeats_preserve_an_original() -> None:
    offset = timezone(timedelta(hours=-4))
    times = {
        "delivery_start": _START.astimezone(offset),
        "delivery_end": _END.astimezone(offset),
        "first_available_at": _CUTOFF.astimezone(offset),
    }
    claim = _claim()
    repeat = _claim(
        first_available_at=times["first_available_at"],
        source=_source(**times),
        obligation=_obligation(sale=_sale(**times), first_available_at=times["first_available_at"]),
    )
    for assertions in ((claim, repeat), (repeat, claim), (claim, claim)):
        result = _resolve(*assertions)
        assert result.status == "resolved"
        assert any(result.evidence is assertion for assertion in assertions)


@pytest.mark.parametrize(
    "changes",
    [
        {"allocated_mwh": Decimal("2")},
        {"allocated_mwh": Decimal("0")},
        {"allocated_mwh": Decimal("10")},
        {"first_available_at": _CUTOFF - timedelta(microseconds=1)},
    ],
)
def test_resolution_compares_all_outer_claim_values(changes: dict[str, object]) -> None:
    claim = _claim()
    other = _claim(**changes)
    for assertions in ((claim, other), (other, claim)):
        result = _resolve(*assertions)
        assert result.status == "conflict"
        assert result.evidence is None


@pytest.mark.parametrize(
    "changes",
    [
        {"source_id": "other-source"},
        {"confirmation_reference": "other-confirmation"},
        {"confirmed_mwh": Decimal("4")},
        {"first_available_at": _LATE},
        {"supplier_id": "other-supplier"},
        {"portfolio_id": "other-portfolio"},
        {"market_id": "other-market"},
        {"delivery_start": _START + timedelta(minutes=1)},
        {"delivery_end": _END + timedelta(minutes=1)},
        {"source_kind": "same_auction_clearing"},
        {"entitlement_confirmed": None},
        {"delivery_applicable": False},
        {"deliverability_confirmed": False},
    ],
)
def test_resolution_compares_all_nested_source_values(changes: dict[str, object]) -> None:
    result = _resolve(_claim(), _claim(source=_source(**changes)))
    assert result.status == "conflict"
    assert result.evidence is None


@pytest.mark.parametrize(
    "changes",
    [
        {"sale": _sale(source_reference="other-obligation")},
        {"sale": _sale(workflow_id="other-workflow")},
        {"sale": _sale(seller_id="other-seller")},
        {"sale": _sale(committed_mwh=2.5)},
        {"sale": _sale(delivery_start=_START + timedelta(minutes=1))},
        {"sale": _sale(delivery_end=_END + timedelta(minutes=1))},
        {"sale": _sale(source_kind="same_auction_clearing")},
        {"sale": _sale(first_available_at=_LATE)},
        {"sale_revision_reference": "other-revision"},
        {"consumer_id": "other-consumer"},
        {"portfolio_id": "other-portfolio"},
        {"market_id": "other-market"},
        {"first_available_at": _LATE},
    ],
)
def test_resolution_compares_all_nested_obligation_values(changes: dict[str, object]) -> None:
    result = _resolve(_claim(), _claim(obligation=_obligation(**changes)))
    assert result.status == "conflict"
    assert result.evidence is None


def test_resolution_never_calls_commercial_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected_qualification(**_inputs: object) -> None:
        pytest.fail("assertion resolution invoked commercial qualification")

    for name in (
        "resolve_synthetic_secured_supply",
        "qualify_synthetic_sale",
        "qualify_synthetic_supply_allocation",
    ):
        monkeypatch.setattr(
            f"energy_trading.application.synthetic_supply_allocation.{name}",
            unexpected_qualification,
        )

    changes = {
        "allocated_mwh": Decimal(10),
        "source": _source(first_available_at=_LATE, source_kind="same_auction_clearing"),
        "obligation": _obligation(first_available_at=_LATE, sale=_sale(first_available_at=_LATE)),
    }
    inadmissible = _claim(**changes)
    assert _resolve(inadmissible).evidence is inadmissible
    equivalent = _claim(**changes)
    assert _resolve(inadmissible, equivalent).status == "resolved"
    assert _resolve(_claim(), inadmissible).status == "conflict"


def test_resolution_then_qualification_uses_independent_inputs() -> None:
    claim = _claim()
    resolved = _resolve(claim, _claim())
    assert resolved.status == "resolved"
    assert resolved.evidence is not None
    assert _evaluate(resolved.evidence).evidence is resolved.evidence

    revised = _claim(obligation=_obligation(sale_revision_reference="other-revision"))
    resolved_revision = _resolve(revised)
    assert resolved_revision.status == "resolved"
    assert resolved_revision.evidence is revised
    assert _evaluate(resolved_revision.evidence).reasons == ("obligation_binding_mismatch",)
    assert _resolve(claim, revised).status == "conflict"

    for foreign in (
        _claim(source=_source(source_id="other-source")),
        _claim(obligation=_obligation(sale=_sale(source_reference="other-obligation"))),
        _claim(allocated_mwh=Decimal(10)),
    ):
        assert _evaluate(foreign).status == "ineligible"
        assert _resolve(claim, foreign).status == "conflict"


def test_resolution_keeps_distinct_allocations_invocation_local() -> None:
    first = _claim()
    second = _claim(allocation_id="other-allocation")
    assert _resolve(first).evidence is first
    result = resolve_synthetic_supply_allocation(
        allocation_id=second.allocation_id, assertions=(second,), proposal_cutoff=_CUTOFF
    )
    assert result.allocation_id == second.allocation_id
    assert result.status == "resolved"
    assert result.evidence is second
    assert _resolve(first).evidence is first


def test_resolution_prefers_allocation_exponent_then_source_exponent() -> None:
    preferred = _claim(allocated_mwh=Decimal("1.00"), source=_source(confirmed_mwh=Decimal("3.00")))
    preferred_source_only = _claim(
        allocated_mwh=Decimal("1.0"), source=_source(confirmed_mwh=Decimal("3.000"))
    )
    same_allocation_exponent = _claim(
        allocated_mwh=Decimal("1.00"), source=_source(confirmed_mwh=Decimal("3"))
    )
    for assertions in permutations((preferred_source_only, same_allocation_exponent, preferred)):
        result = _resolve(*assertions)
        assert result.status == "resolved"
        assert result.evidence is preferred


def test_resolution_preserves_canonical_decimal_zero_and_prefers_positive_float_zero() -> None:
    positive = _claim(
        allocated_mwh=Decimal("0"),
        source=_source(confirmed_mwh=Decimal("0")),
        obligation=_obligation(sale=_sale(committed_mwh=0.0)),
    )
    negative = _claim(
        allocated_mwh=Decimal("-0e-200"),
        source=_source(confirmed_mwh=Decimal("-0e200")),
        obligation=_obligation(sale=_sale(committed_mwh=-0.0)),
    )
    assert negative.allocated_mwh.as_tuple() == Decimal(0).as_tuple()
    assert negative.source.confirmed_mwh.as_tuple() == Decimal(0).as_tuple()
    assert negative.obligation.sale.committed_mwh.hex() == "-0x0.0p+0"
    for assertions in ((positive, negative), (negative, positive)):
        result = _resolve(*assertions)
        assert result.status == "resolved"
        assert result.evidence is positive


@pytest.mark.parametrize("exponent", [999999, -999999])
def test_resolution_compares_extreme_decimals_without_touching_context(exponent: int) -> None:
    value, equivalent, different = (
        Decimal(f"{coefficient}e{exponent}") for coefficient in ("1", "1.00", "1.00000000000000001")
    )
    claim = _claim(allocated_mwh=value, source=_source(confirmed_mwh=value))
    preferred = _claim(allocated_mwh=equivalent, source=_source(confirmed_mwh=equivalent))
    different_quantity = _claim(allocated_mwh=different, source=_source(confirmed_mwh=value))
    different_source = _claim(allocated_mwh=value, source=_source(confirmed_mwh=different))
    with localcontext(prec=2, Emin=-9, Emax=9, rounding=ROUND_DOWN) as context:
        context.traps[Inexact] = context.traps[Overflow] = context.traps[Rounded] = True
        context.flags[Inexact] = True
        before = context.copy()
        for assertions in ((claim, preferred), (preferred, claim)):
            assert _resolve(*assertions).evidence is preferred
        assert _resolve(claim, different_quantity).status == "conflict"
        assert _resolve(claim, different_source).status == "conflict"
        assert str(context) == str(before)


def test_resolution_result_is_canonical_frozen_and_slotted() -> None:
    claim = _claim(first_available_at=_LATE)
    result = SyntheticSupplyAllocationResolution(
        allocation_id=" fixture-allocation ", status="resolved", evidence=claim
    )
    assert result.allocation_id == claim.allocation_id
    assert result.evidence is claim
    assert not hasattr(result, "__dict__")
    assert {field.name for field in fields(result)} == {"allocation_id", "status", "evidence"}
    with pytest.raises(FrozenInstanceError):
        setattr(result, fields(result)[0].name, "different")

    unknown = SyntheticSupplyAllocationResolution(
        allocation_id=" fixture-allocation ", status="unknown", evidence=None
    )
    conflict = SyntheticSupplyAllocationResolution(
        allocation_id=" fixture-allocation ", status="conflict", evidence=None
    )
    assert (unknown.status, conflict.status) == ("unknown", "conflict")
    for unaccepted in (unknown, conflict):
        assert unaccepted.allocation_id == "fixture-allocation"
        assert unaccepted.evidence is None


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"allocation_id": 5}, TypeError),
        ({"allocation_id": " "}, ValidationError),
        ({"status": "ineligible"}, ValueError),
        ({"status": []}, ValueError),
        ({"evidence": _source()}, TypeError),
        ({"evidence": None}, ValueError),
        ({"status": "unknown"}, ValueError),
        ({"status": "conflict"}, ValueError),
        ({"allocation_id": "other-allocation"}, ValueError),
    ],
)
def test_resolution_result_rejects_invalid_contents(
    changes: dict[str, object], error: type[Exception]
) -> None:
    inputs = {"allocation_id": "fixture-allocation", "status": "resolved", "evidence": _claim()}
    invoke = cast(
        Callable[..., SyntheticSupplyAllocationResolution], SyntheticSupplyAllocationResolution
    )
    with pytest.raises(error):
        invoke(**(inputs | changes))


def test_roster_rejects_later_foreign_evidence_before_delegation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_resolution(**_arguments: object) -> SyntheticSupplyAllocationResolution:
        pytest.fail("resolution started before complete roster validation")

    monkeypatch.setattr(
        "energy_trading.application.synthetic_supply_allocation.resolve_synthetic_supply_allocation",
        unexpected_resolution,
    )
    first = _claim(allocation_id="first")
    second = _claim(allocation_id="second")
    contradiction = _claim(allocation_id="second", assertion_reference="different")
    late_foreign = _claim(allocation_id="foreign", first_available_at=_LATE)

    with pytest.raises(ValueError, match="declared allocation roster"):
        resolve_synthetic_supply_allocations(
            allocation_ids=("first", "second"),
            assertions=(first, second, contradiction, late_foreign),
            proposal_cutoff=_CUTOFF,
        )


class _NoOffset(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta | None:
        return None

    def dst(self, dt: datetime | None) -> timedelta | None:
        return None

    def tzname(self, dt: datetime | None) -> str | None:
        return None


@pytest.mark.parametrize(
    ("changes", "error", "message"),
    [
        ({"allocation_ids": ["first", "second"]}, TypeError, "allocation_ids.*tuple"),
        ({"allocation_ids": "first"}, TypeError, "allocation_ids.*tuple"),
        ({"assertions": [_claim()]}, TypeError, "assertions.*tuple"),
        ({"allocation_ids": ("first", 7)}, TypeError, "allocation_id.*string"),
        ({"allocation_ids": ("first", " \t ")}, ValidationError, "allocation_id"),
        ({"allocation_ids": ("first", "first")}, ValueError, "duplicate canonical"),
        ({"allocation_ids": ("first", " first ")}, ValueError, "duplicate canonical"),
        ({"proposal_cutoff": 0}, TypeError, "proposal_cutoff.*datetime"),
        ({"proposal_cutoff": _CUTOFF.replace(tzinfo=None)}, ValueError, "timezone-aware"),
        (
            {"proposal_cutoff": _CUTOFF.replace(tzinfo=_NoOffset())},
            ValueError,
            "timezone-aware",
        ),
        (
            {"allocation_ids": (), "assertions": (), "proposal_cutoff": None},
            TypeError,
            "proposal_cutoff.*datetime",
        ),
        (
            {"allocation_ids": (), "assertions": (), "proposal_cutoff": datetime(2026, 10, 1)},
            ValueError,
            "timezone-aware",
        ),
        ({"assertions": (_claim(),)}, ValueError, "declared allocation roster"),
        (
            {"assertions": (_claim(allocated_mwh=Decimal("10")),)},
            ValueError,
            "declared allocation roster",
        ),
        (
            {"allocation_ids": (), "assertions": (_claim(),)},
            ValueError,
            "declared allocation roster",
        ),
        (
            {
                "assertions": (
                    _claim(allocation_id="first"),
                    _claim(allocation_id="second"),
                    _claim(allocation_id="second", assertion_reference="different"),
                    object(),
                )
            },
            TypeError,
            "SyntheticSupplyAllocationEvidence",
        ),
    ],
)
def test_roster_validation_precedes_every_delegation(
    monkeypatch: pytest.MonkeyPatch,
    changes: dict[str, object],
    error: type[Exception],
    message: str,
) -> None:
    def unexpected_resolution(**_arguments: object) -> SyntheticSupplyAllocationResolution:
        pytest.fail("resolution started before complete roster validation")

    monkeypatch.setattr(
        "energy_trading.application.synthetic_supply_allocation.resolve_synthetic_supply_allocation",
        unexpected_resolution,
    )
    invoke = cast(
        Callable[..., tuple[SyntheticSupplyAllocationResolution, ...]],
        resolve_synthetic_supply_allocations,
    )
    inputs = {
        "allocation_ids": ("first", "second"),
        "assertions": (_claim(allocation_id="first"),),
        "proposal_cutoff": _CUTOFF,
    }
    with pytest.raises(error, match=message):
        invoke(**(inputs | changes))


@pytest.mark.parametrize(
    ("roster", "canonical_ids"),
    [
        ((), ()),
        ((" first ",), ("first",)),
        (
            (" Item ", "item", "two  spaces", "two spaces"),
            ("Item", "item", "two  spaces", "two spaces"),
        ),
    ],
)
def test_roster_returns_unknown_for_every_declared_id_without_evidence(
    roster: tuple[str, ...], canonical_ids: tuple[str, ...]
) -> None:
    results = resolve_synthetic_supply_allocations(
        allocation_ids=roster, assertions=(), proposal_cutoff=_CUTOFF
    )
    assert isinstance(results, tuple)
    assert tuple(
        (result.allocation_id, result.status, result.evidence) for result in results
    ) == tuple((allocation_id, "unknown", None) for allocation_id in canonical_ids)


@pytest.mark.parametrize("conflict_position", (0, 1, 4))
def test_roster_keeps_visible_conflict_local_at_any_position(conflict_position: int) -> None:
    order = ["at-cutoff", "late-only", "missing", "other"]
    order.insert(conflict_position, "conflict")
    conflict = _claim(allocation_id="conflict")
    at_cutoff = _claim(allocation_id="at-cutoff", first_available_at=_CUTOFF)
    other = _claim(allocation_id="other", first_available_at=_CUTOFF - timedelta(minutes=1))
    assertions = (
        conflict,
        at_cutoff,
        _claim(allocation_id="late-only", first_available_at=_LATE),
        other,
        _claim(allocation_id="conflict", assertion_reference="different"),
    )
    outcomes = {
        "conflict": ("conflict", None),
        "at-cutoff": ("resolved", at_cutoff),
        "late-only": ("unknown", None),
        "missing": ("unknown", None),
        "other": ("resolved", other),
    }
    results = resolve_synthetic_supply_allocations(
        allocation_ids=tuple(order), assertions=assertions, proposal_cutoff=_CUTOFF
    )
    assert tuple(result.allocation_id for result in results) == tuple(order)
    for result in results:
        status, original = outcomes[result.allocation_id]
        assert result.status == status
        assert result.evidence is original


def test_roster_passes_original_inputs_and_returns_exact_resolutions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cutoff = _CUTOFF.astimezone(timezone(timedelta(hours=4)))
    second = _claim(allocation_id="Second")
    first = _claim(allocation_id="first")
    late = _claim(allocation_id="Second", first_available_at=_LATE)
    repeat = _claim(allocation_id="first")
    outputs = (
        SyntheticSupplyAllocationResolution(
            allocation_id="Second", status="resolved", evidence=second
        ),
        SyntheticSupplyAllocationResolution(allocation_id="empty", status="unknown", evidence=None),
        SyntheticSupplyAllocationResolution(
            allocation_id="first", status="resolved", evidence=first
        ),
    )
    calls: list[tuple[str, tuple[SyntheticSupplyAllocationEvidence, ...], datetime]] = []
    returned = iter(outputs)

    def capture_resolution(
        *,
        allocation_id: str,
        assertions: tuple[SyntheticSupplyAllocationEvidence, ...],
        proposal_cutoff: datetime,
    ) -> SyntheticSupplyAllocationResolution:
        calls.append((allocation_id, assertions, proposal_cutoff))
        return next(returned)

    monkeypatch.setattr(
        "energy_trading.application.synthetic_supply_allocation.resolve_synthetic_supply_allocation",
        capture_resolution,
    )
    results = resolve_synthetic_supply_allocations(
        allocation_ids=(" Second ", "empty", "first"),
        assertions=(first, second, late, repeat),
        proposal_cutoff=cutoff,
    )
    assert isinstance(results, tuple)
    assert tuple(call[0] for call in calls) == ("Second", "empty", "first")
    for call, expected_group in zip(calls, ((second, late), (), (first, repeat)), strict=True):
        _, group, passed_cutoff = call
        assert isinstance(group, tuple)
        assert passed_cutoff is cutoff
        assert all(
            actual is original for actual, original in zip(group, expected_group, strict=True)
        )
    assert all(actual is original for actual, original in zip(results, outputs, strict=True))


@pytest.mark.parametrize(
    "changes",
    [
        {"first_available_at": _CUTOFF - timedelta(microseconds=1)},
        {"source": _source(confirmation_reference="other-source-revision")},
        {"obligation": _obligation(sale_revision_reference="other-sale-revision")},
    ],
)
def test_roster_inherits_canonical_conflicts(changes: dict[str, object]) -> None:
    claim = _claim()
    different = _claim(**changes)
    for assertions in permutations((claim, different)):
        presumed, missing = resolve_synthetic_supply_allocations(
            allocation_ids=(claim.allocation_id, "missing"),
            assertions=assertions,
            proposal_cutoff=_CUTOFF,
        )
        assert (presumed.status, presumed.evidence, missing.status) == ("conflict", None, "unknown")


def test_roster_assertion_and_roster_permutations_preserve_utc_and_decimal_agreement() -> None:
    offset = timezone(timedelta(hours=-4))
    claim = _claim(allocated_mwh=Decimal("1.0"))
    tied = _claim()
    preferred = _claim(
        allocated_mwh=Decimal("1.00"),
        first_available_at=_CUTOFF.astimezone(offset),
        source=_source(confirmed_mwh=Decimal("3.000")),
    )
    exact_tie = _claim(
        allocated_mwh=Decimal("1.00"), source=_source(confirmed_mwh=Decimal("3.000"))
    )
    independent = _claim(allocation_id="other")
    for roster in permutations((claim.allocation_id, independent.allocation_id)):
        for assertions in permutations((claim, tied, preferred, exact_tie, independent)):
            results = resolve_synthetic_supply_allocations(
                allocation_ids=roster, assertions=assertions, proposal_cutoff=_CUTOFF
            )
            assert tuple(result.allocation_id for result in results) == roster
            assert all(result.status == "resolved" for result in results)
            by_id = {result.allocation_id: result.evidence for result in results}
            selected = by_id[claim.allocation_id]
            assert selected is preferred or selected is exact_tie
            assert by_id[independent.allocation_id] is independent


@pytest.mark.parametrize("exponent", [999999, -999999])
def test_roster_preserves_restrictive_decimal_context_and_signed_zero(exponent: int) -> None:
    value = Decimal(f"1e{exponent}")
    precise = Decimal(f"1.00e{exponent}")
    ordinary = _claim(allocated_mwh=value, source=_source(confirmed_mwh=value))
    preferred = _claim(allocated_mwh=precise, source=_source(confirmed_mwh=precise))
    negative = _claim(
        allocation_id="zero",
        allocated_mwh=Decimal("-0e-200"),
        source=_source(confirmed_mwh=Decimal("-0e200")),
        obligation=_obligation(sale=_sale(committed_mwh=-0.0)),
    )
    positive = _claim(
        allocation_id="zero",
        allocated_mwh=Decimal(0),
        source=_source(confirmed_mwh=Decimal(0)),
        obligation=_obligation(sale=_sale(committed_mwh=0.0)),
    )
    with localcontext(prec=2, Emin=-9, Emax=9, rounding=ROUND_DOWN) as context:
        context.traps[Inexact] = context.traps[Overflow] = context.traps[Rounded] = True
        context.flags[Inexact] = True
        before = context.copy()
        for claims in (
            (ordinary, negative, preferred, positive),
            (positive, preferred, negative, ordinary),
        ):
            extreme, zero = resolve_synthetic_supply_allocations(
                allocation_ids=(ordinary.allocation_id, "zero"),
                assertions=claims,
                proposal_cutoff=_CUTOFF,
            )
            assert extreme.evidence is preferred
            assert zero.evidence is positive
            assert positive.allocated_mwh.as_tuple() == Decimal(0).as_tuple()
        assert str(context) == str(before)


def test_roster_replays_original_cutoff_and_later_cutoff_reveals_one_conflict() -> None:
    claim = _claim()
    other = _claim(allocation_id="other")
    late = _claim(first_available_at=_LATE)
    roster = (claim.allocation_id, other.allocation_id)
    original = resolve_synthetic_supply_allocations(
        allocation_ids=roster, assertions=(claim, other), proposal_cutoff=_CUTOFF
    )
    replay = resolve_synthetic_supply_allocations(
        allocation_ids=roster, assertions=(late, other, claim), proposal_cutoff=_CUTOFF
    )
    later = resolve_synthetic_supply_allocations(
        allocation_ids=roster, assertions=(late, other, claim), proposal_cutoff=_LATE
    )
    assert replay == original
    assert replay[0].evidence is claim
    assert later[0].status == "conflict"
    assert later[0].evidence is None
    assert later[1].evidence is other


def test_roster_preserves_independent_claims_without_commercial_or_aggregate_qualification(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shared = _claim(
        allocated_mwh=Decimal("1.75"), source=_DEFAULT_SOURCES[0], obligation=_DEFAULT_OBLIGATION
    )
    second = _claim(
        allocation_id="second",
        allocated_mwh=shared.allocated_mwh,
        source=shared.source,
        obligation=shared.obligation,
    )
    inadmissible = _claim(
        allocation_id="third",
        allocated_mwh=Decimal("9"),
        source=shared.source,
        obligation=shared.obligation,
    )
    assert (shared.assertion_reference, shared.allocated_mwh) == (
        second.assertion_reference,
        second.allocated_mwh,
    )
    assert shared.source is second.source and shared.obligation is second.obligation
    assert _evaluate(shared).status == _evaluate(second).status == "locally_admissible"
    assert shared.allocated_mwh + second.allocated_mwh > shared.source.confirmed_mwh
    assert shared.allocated_mwh + second.allocated_mwh > Decimal(2)
    assert _evaluate(inadmissible).reasons == ("source_limit_exceeded", "obligation_limit_exceeded")

    def unexpected_qualification(**_arguments: object) -> None:
        pytest.fail("roster resolution invoked commercial qualification")

    for name in (
        "resolve_synthetic_secured_supply",
        "qualify_synthetic_sale",
        "qualify_synthetic_supply_allocation",
    ):
        monkeypatch.setattr(
            f"energy_trading.application.synthetic_supply_allocation.{name}",
            unexpected_qualification,
        )

    order = (shared, inadmissible, second)
    results = resolve_synthetic_supply_allocations(
        allocation_ids=tuple(claim.allocation_id for claim in order),
        assertions=(second, shared, inadmissible),
        proposal_cutoff=_CUTOFF,
    )
    assert tuple(result.status for result in results) == ("resolved", "resolved", "resolved")
    for result, claim in zip(results, order, strict=True):
        assert result.allocation_id == claim.allocation_id
        assert result.evidence is claim
