from dataclasses import FrozenInstanceError, fields
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal, cast

import pytest
from pydantic import ValidationError

from energy_trading.application.synthetic_secured_supply import (
    SyntheticSecuredSupplyContext,
    SyntheticSecuredSupplyRelationshipResult,
    SyntheticSecuredSupplyResult,
    qualify_synthetic_secured_supply_relationship,
    resolve_synthetic_secured_supply_sources,
)
from energy_trading.domain.models.synthetic_secured_supply import (
    SyntheticSecuredSupplyEvidence,
    SyntheticSecuredSupplyRelationshipEvidence,
)

_START = datetime(2026, 10, 1, 16, tzinfo=UTC)
_END = _START + timedelta(hours=1)
_CUTOFF = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
_TICK = timedelta(microseconds=1)
_PAIR = ("source-A", "source-B")
_CONTEXT = SyntheticSecuredSupplyContext(
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    delivery_start=_START,
    delivery_end=_END,
    proposal_cutoff=_CUTOFF,
)
_SCOPE_MISMATCHES = [
    ("supplier_id", "other-supplier"),
    ("portfolio_id", "other-portfolio"),
    ("market_id", "other-market"),
    ("delivery_start", _START - _TICK),
    ("delivery_end", _END + _TICK),
]


def _payload(**changes: object) -> dict[str, object]:
    return {
        "source_ids": _PAIR,
        "relationship_reference": "fixture-pair-confirmation",
        "supplier_id": _CONTEXT.supplier_id,
        "portfolio_id": _CONTEXT.portfolio_id,
        "market_id": _CONTEXT.market_id,
        "delivery_start": _START,
        "delivery_end": _END,
        "first_available_at": _CUTOFF,
        "commercial_relationship": "disjoint",
    } | changes


def _evidence(**changes: object) -> SyntheticSecuredSupplyRelationshipEvidence:
    return SyntheticSecuredSupplyRelationshipEvidence.model_validate(_payload(**changes))


def _qualify(
    *assertions: SyntheticSecuredSupplyRelationshipEvidence,
    source_ids: tuple[str, str] = _PAIR,
    context: SyntheticSecuredSupplyContext = _CONTEXT,
) -> SyntheticSecuredSupplyRelationshipResult:
    return qualify_synthetic_secured_supply_relationship(
        source_ids=source_ids, assertions=assertions, context=context
    )


@pytest.mark.parametrize(
    ("commercial", "physical"),
    [
        ("disjoint", None),
        ("coextensive", None),
        ("partial_overlap", None),
        ("overlap_unspecified", None),
        (None, "separate_resources"),
        (None, "shared_resource"),
        ("disjoint", "shared_resource"),
        ("coextensive", "separate_resources"),
    ],
)
def test_supported_relationships_are_independent(
    commercial: str | None, physical: str | None
) -> None:
    evidence = _evidence(commercial_relationship=commercial, physical_backing_relationship=physical)
    result = _qualify(evidence)
    assert result.status == "qualified"
    assert result.source_ids == _PAIR
    assert result.evidence is evidence
    assert evidence.commercial_relationship == commercial
    assert evidence.physical_backing_relationship == physical


def test_domain_normalizes_reversed_pair_and_aware_times() -> None:
    offset = timezone(timedelta(hours=4))
    alternate = _evidence(
        source_ids=(" source-B ", " source-A "),
        relationship_reference=" fixture-pair-confirmation ",
        delivery_start=_START.astimezone(offset),
        delivery_end=_END.astimezone(offset),
        first_available_at=_CUTOFF.astimezone(offset),
    )
    assert alternate == _evidence()
    assert alternate.source_ids == _PAIR
    assert alternate.first_available_at.tzinfo is UTC
    assert alternate.delivery_start.tzinfo is UTC
    assert alternate.delivery_end.tzinfo is UTC


@pytest.mark.parametrize(
    "changes",
    [
        {"commercial_relationship": None},
        {"commercial_relationship": "independent"},
        {"physical_backing_relationship": "independent"},
        {"source_ids": ("source-A", " source-A ")},
        {"source_ids": ("source-A", " ")},
        {"source_ids": ("source-A",)},
        {"relationship_reference": " "},
        {"supplier_id": " "},
        {"portfolio_id": " "},
        {"market_id": " "},
        {"delivery_end": _START},
        {"delivery_start": _START.replace(tzinfo=None)},
        {"delivery_end": _END.replace(tzinfo=None)},
        {"first_available_at": _CUTOFF.replace(tzinfo=None)},
        {"overlap_mwh": "1"},
    ],
)
def test_domain_rejects_invalid_evidence(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _evidence(**changes)


def test_evidence_is_frozen() -> None:
    evidence = _evidence()
    with pytest.raises(ValidationError, match="frozen"):
        evidence.relationship_reference = "other"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("pair", "assertions", "context", "error"),
    [
        ((), (), _CONTEXT, ValueError),
        (("source-A",), (), _CONTEXT, ValueError),
        (("source-A", "source-B", "source-C"), (), _CONTEXT, ValueError),
        (["source-A", "source-B"], (), _CONTEXT, TypeError),
        (_PAIR, [], _CONTEXT, TypeError),
        (("source-A", 2), (), _CONTEXT, TypeError),
        (("source-A", " "), (), _CONTEXT, ValidationError),
        (("source-A", " source-A "), (), _CONTEXT, ValueError),
        (_PAIR, (), None, TypeError),
        (_PAIR, (_evidence(), object()), _CONTEXT, TypeError),
        (
            _PAIR,
            (_evidence(), _evidence(source_ids=("source-A", "source-C"))),
            _CONTEXT,
            ValueError,
        ),
        (
            _PAIR,
            (
                _evidence(),
                _evidence(source_ids=("source-A", "source-C"), first_available_at=_CUTOFF + _TICK),
            ),
            _CONTEXT,
            ValueError,
        ),
        (
            _PAIR,
            (_evidence(), _evidence(source_ids=("source-A", "source-C"), market_id="other")),
            _CONTEXT,
            ValueError,
        ),
    ],
)
def test_invalid_invocation_fails_before_qualification(
    pair: object, assertions: object, context: object, error: type[Exception]
) -> None:
    with pytest.raises(error):
        qualify_synthetic_secured_supply_relationship(
            source_ids=cast(tuple[str, str], pair),
            assertions=cast(tuple[SyntheticSecuredSupplyRelationshipEvidence, ...], assertions),
            context=cast(SyntheticSecuredSupplyContext, context),
        )


def test_empty_and_late_only_assertions_are_unknown_at_original_cutoff() -> None:
    assert _qualify().status == "unknown"
    late = _evidence(first_available_at=_CUTOFF + _TICK)
    assert _qualify(late) == _qualify()
    assert _qualify(late).evidence is None


@pytest.mark.parametrize(("field", "value"), _SCOPE_MISMATCHES)
def test_scope_filter_excludes_all_five_mismatches_before_conflict(
    field: str, value: object
) -> None:
    other_scope = _evidence(**{field: value}, commercial_relationship="partial_overlap")
    result = _qualify(other_scope)
    assert result.status == "ineligible"
    assert result.evidence is None
    applicable = _evidence()
    for assertions in ((other_scope, applicable), (applicable, other_scope)):
        result = _qualify(*assertions)
        assert result.status == "qualified"
        assert result.evidence is applicable


def test_inclusive_cutoff_and_replay_with_late_contradiction() -> None:
    original = _evidence()
    late = _evidence(first_available_at=_CUTOFF + _TICK, commercial_relationship="coextensive")
    first = _qualify(original)
    assert first.status == "qualified"
    assert first.evidence is original
    assert _qualify(late, original) == first
    later_context = _CONTEXT.model_copy(update={"proposal_cutoff": _CUTOFF + _TICK})
    later = _qualify(late, original, context=later_context)
    assert later.status == "conflict"
    assert later.evidence is None
    assert _qualify(original, late).evidence is original


def test_reversed_pairs_and_canonical_repeats_preserve_an_original_object() -> None:
    original = _evidence()
    repeat = _evidence()
    reversed_pair = _evidence(
        source_ids=(" source-B ", "source-A"),
        first_available_at=_CUTOFF.astimezone(timezone(timedelta(hours=-3))),
        physical_backing_relationship=None,
    )
    for assertions in ((original, repeat, reversed_pair), (reversed_pair, repeat, original)):
        result = _qualify(*assertions, source_ids=("source-B ", " source-A"))
        assert result.source_ids == _PAIR
        assert result.status == "qualified"
        assert any(result.evidence is item for item in assertions)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({}, {"commercial_relationship": "coextensive"}),
        (
            {"physical_backing_relationship": "shared_resource"},
            {"physical_backing_relationship": "separate_resources"},
        ),
        ({}, {"relationship_reference": "other-reference"}),
        ({}, {"first_available_at": _CUTOFF - _TICK}),
        ({}, {"commercial_relationship": None, "physical_backing_relationship": "shared_resource"}),
    ],
)
def test_distinct_applicable_assertions_conflict_without_merging_or_ranking(
    first: dict[str, object], second: dict[str, object]
) -> None:
    a, b = _evidence(**first), _evidence(**second)
    for assertions in ((a, b), (b, a)):
        result = _qualify(*assertions)
        assert result.status == "conflict"
        assert result.source_ids == _PAIR
        assert result.evidence is None


def test_direct_result_canonicalizes_pair_and_keeps_original_evidence() -> None:
    evidence = _evidence()
    result = SyntheticSecuredSupplyRelationshipResult(
        source_ids=(" source-B ", "source-A"), status="qualified", evidence=evidence
    )
    assert result.source_ids == _PAIR
    assert result.evidence is evidence
    assert not hasattr(result, "__dict__")
    with pytest.raises(FrozenInstanceError):
        result.status = "unknown"  # type: ignore[misc]
    with pytest.raises(TypeError):
        SyntheticSecuredSupplyRelationshipResult(_PAIR, "qualified", evidence)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("pair", "status", "evidence", "error"),
    [
        (_PAIR, "qualified", None, ValueError),
        (_PAIR, "unknown", _evidence(), ValueError),
        (_PAIR, "ineligible", _evidence(), ValueError),
        (_PAIR, "conflict", _evidence(), ValueError),
        (("source-A", "source-C"), "qualified", _evidence(), ValueError),
        (_PAIR, "unexpected", None, ValueError),
        (("source-A", " source-A "), "unknown", None, ValueError),
        (("source-A",), "unknown", None, ValueError),
        (["source-A", "source-B"], "unknown", None, TypeError),
        (_PAIR, "qualified", object(), TypeError),
    ],
)
def test_direct_result_rejects_invalid_contents(
    pair: object, status: object, evidence: object, error: type[Exception]
) -> None:
    with pytest.raises(error):
        SyntheticSecuredSupplyRelationshipResult(
            source_ids=cast(tuple[str, str], pair),
            status=cast(Literal["qualified", "unknown", "ineligible", "conflict"], status),
            evidence=cast(SyntheticSecuredSupplyRelationshipEvidence | None, evidence),
        )


@pytest.mark.parametrize("second_reference", ["source-confirmation", "different-confirmation"])
def test_source_confirmation_references_do_not_establish_pair_relationship(
    second_reference: str,
) -> None:
    assertions = tuple(
        SyntheticSecuredSupplyEvidence(
            source_id=source_id,
            confirmation_reference=reference,
            supplier_id=_CONTEXT.supplier_id,
            portfolio_id=_CONTEXT.portfolio_id,
            market_id=_CONTEXT.market_id,
            confirmed_mwh=Decimal("1"),
            delivery_start=_START,
            delivery_end=_END,
            first_available_at=_CUTOFF,
            source_kind="stipulated_synthetic_confirmation",
            entitlement_confirmed=True,
            delivery_applicable=True,
            deliverability_confirmed=True,
        )
        for source_id, reference in zip(
            _PAIR, ("source-confirmation", second_reference), strict=True
        )
    )
    local = resolve_synthetic_secured_supply_sources(
        source_ids=_PAIR, assertions=assertions, context=_CONTEXT
    )
    for row in local:
        assert isinstance(row.outcome, SyntheticSecuredSupplyResult)
        assert row.outcome.status == "eligible_positive"
    assert _qualify(source_ids=(local[0].source_id, local[1].source_id)).status == "unknown"


def test_qualified_overlap_carries_only_the_pair_and_original_declaration() -> None:
    evidence = _evidence(commercial_relationship="partial_overlap")
    result = _qualify(evidence)
    assert result.status == "qualified"
    assert result.evidence is evidence
    assert tuple(field.name for field in fields(result)) == ("source_ids", "status", "evidence")
    assert "confirmed_mwh" not in evidence.model_dump()


def test_independent_pair_invocations_do_not_infer_transitivity() -> None:
    bc_ids = ("source-B", "source-C")
    assert _qualify(_evidence()).status == "qualified"
    assert _qualify(_evidence(source_ids=bc_ids), source_ids=bc_ids).status == "qualified"
    assert _qualify(source_ids=("source-A", "source-C")).status == "unknown"
