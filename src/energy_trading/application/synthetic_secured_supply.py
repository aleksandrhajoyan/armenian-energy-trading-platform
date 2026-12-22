"""Qualify and resolve synthetic supply assertions by declared source identity."""

from dataclasses import dataclass
from typing import Literal, Self

from pydantic import model_validator

from energy_trading.domain.models.base import CanonicalModel
from energy_trading.domain.models.synthetic_secured_supply import (
    SyntheticSecuredSupplyEvidence,
    SyntheticSecuredSupplyRelationshipEvidence,
)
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


class _SourceIdentity(CanonicalModel):
    source_id: EntityId


@dataclass(frozen=True, slots=True, kw_only=True)
class SyntheticSecuredSupplyConflict:
    """Visible assertions disagree for this source identity."""

    source_id: EntityId

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_id", _validate_source_id(self.source_id))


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


def resolve_synthetic_secured_supply(
    *,
    source_id: EntityId,
    assertions: tuple[SyntheticSecuredSupplyEvidence, ...],
    context: SyntheticSecuredSupplyContext,
) -> SyntheticSecuredSupplyResult | SyntheticSecuredSupplyConflict:
    """Resolve assertions about one caller-identified source at the original cutoff."""
    target_id = _validate_source_id(source_id)
    _validate_context(context)
    _validate_assertions(assertions, target_id)
    visible = (
        assertion
        for assertion in assertions
        if assertion.first_available_at <= context.proposal_cutoff
    )
    representative = next(visible, None)
    if representative is None:
        return qualify_synthetic_secured_supply(evidence=None, context=context)

    canonical_fields = _assertion_fields(representative)
    exponent = int(representative.confirmed_mwh.as_tuple().exponent)
    for assertion in visible:
        if _assertion_fields(assertion) != canonical_fields:
            return SyntheticSecuredSupplyConflict(source_id=target_id)

        # A validated finite Decimal has an integer exponent. The comparison
        # preserves the most detailed supplied spelling of the same quantity.
        candidate_exponent = int(assertion.confirmed_mwh.as_tuple().exponent)
        if candidate_exponent < exponent:
            representative = assertion
            exponent = candidate_exponent

    return qualify_synthetic_secured_supply(evidence=representative, context=context)


@dataclass(frozen=True, slots=True, kw_only=True)
class SyntheticSecuredSupplySourceResolution:
    """Associate an existing outcome with its independently declared source."""

    source_id: EntityId
    outcome: SyntheticSecuredSupplyResult | SyntheticSecuredSupplyConflict

    def __post_init__(self) -> None:
        source_id = _validate_source_id(self.source_id)
        _validate_resolution_outcome(source_id, self.outcome)
        object.__setattr__(self, "source_id", source_id)


def resolve_synthetic_secured_supply_sources(
    *,
    source_ids: tuple[EntityId, ...],
    assertions: tuple[SyntheticSecuredSupplyEvidence, ...],
    context: SyntheticSecuredSupplyContext,
) -> tuple[SyntheticSecuredSupplySourceResolution, ...]:
    """Resolve each declared source in roster order using the shared context."""
    _validate_context(context)
    groups = _group_source_assertions(source_ids, assertions)
    return tuple(
        SyntheticSecuredSupplySourceResolution(
            source_id=source_id,
            outcome=resolve_synthetic_secured_supply(
                source_id=source_id, assertions=tuple(group), context=context
            ),
        )
        for source_id, group in groups.items()
    )


def _group_source_assertions(
    source_ids: object, assertions: object
) -> dict[EntityId, list[SyntheticSecuredSupplyEvidence]]:
    if not isinstance(source_ids, tuple):
        msg = "source_ids must be an immutable tuple"
        raise TypeError(msg)
    if not isinstance(assertions, tuple):
        msg = "assertions must be an immutable tuple"
        raise TypeError(msg)

    groups: dict[EntityId, list[SyntheticSecuredSupplyEvidence]] = {}
    for raw_source_id in source_ids:
        source_id = _validate_source_id(raw_source_id)
        if source_id in groups:
            msg = "source_ids must not contain duplicate canonical identities"
            raise ValueError(msg)
        groups[source_id] = []

    for assertion in assertions:
        if not isinstance(assertion, SyntheticSecuredSupplyEvidence):
            msg = "assertions must contain SyntheticSecuredSupplyEvidence values"
            raise TypeError(msg)
        group = groups.get(assertion.source_id)
        if group is None:
            msg = "assertion source_id must belong to the declared source roster"
            raise ValueError(msg)
        group.append(assertion)

    return groups


def _validate_resolution_outcome(source_id: EntityId, outcome: object) -> None:
    if isinstance(outcome, SyntheticSecuredSupplyConflict):
        if outcome.source_id != source_id:
            msg = "conflict source_id must match the resolution source_id"
            raise ValueError(msg)
    elif isinstance(outcome, SyntheticSecuredSupplyResult):
        source = outcome.qualified_source
        if source is not None and source.source_id != source_id:
            msg = "qualified evidence source_id must match the resolution source_id"
            raise ValueError(msg)
    else:
        msg = "outcome must be SyntheticSecuredSupplyResult or SyntheticSecuredSupplyConflict"
        raise TypeError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class SyntheticSecuredSupplyRelationshipResult:
    """An evidence outcome for a pair of independently declared source identities."""

    source_ids: tuple[EntityId, EntityId]
    status: Literal["qualified", "unknown", "ineligible", "conflict"]
    evidence: SyntheticSecuredSupplyRelationshipEvidence | None

    def __post_init__(self) -> None:
        pair = _validate_relationship_pair(self.source_ids)
        _validate_relationship_result(pair, self.status, self.evidence)
        object.__setattr__(self, "source_ids", pair)


def qualify_synthetic_secured_supply_relationship(
    *,
    source_ids: tuple[EntityId, EntityId],
    assertions: tuple[SyntheticSecuredSupplyRelationshipEvidence, ...],
    context: SyntheticSecuredSupplyContext,
) -> SyntheticSecuredSupplyRelationshipResult:
    """Qualify visible, in-scope relationship evidence for the declared pair."""
    _validate_context(context)
    pair = _validate_relationship_pair(source_ids)
    _validate_relationship_assertions(assertions, pair)
    visible = tuple(
        assertion
        for assertion in assertions
        if assertion.first_available_at <= context.proposal_cutoff
    )
    if not visible:
        return SyntheticSecuredSupplyRelationshipResult(
            source_ids=pair, status="unknown", evidence=None
        )

    applicable = (
        assertion
        for assertion in visible
        if assertion.supplier_id == context.supplier_id
        and assertion.portfolio_id == context.portfolio_id
        and assertion.market_id == context.market_id
        and assertion.delivery_start == context.delivery_start
        and assertion.delivery_end == context.delivery_end
    )
    representative = next(applicable, None)
    if representative is None:
        return SyntheticSecuredSupplyRelationshipResult(
            source_ids=pair, status="ineligible", evidence=None
        )
    if any(assertion != representative for assertion in applicable):
        return SyntheticSecuredSupplyRelationshipResult(
            source_ids=pair, status="conflict", evidence=None
        )
    return SyntheticSecuredSupplyRelationshipResult(
        source_ids=pair, status="qualified", evidence=representative
    )


def _validate_relationship_pair(source_ids: object) -> tuple[EntityId, EntityId]:
    if not isinstance(source_ids, tuple):
        msg = "source_ids must be an immutable tuple"
        raise TypeError(msg)
    if len(source_ids) != 2:
        msg = "source_ids must contain exactly two identities"
        raise ValueError(msg)
    first = _validate_source_id(source_ids[0])
    second = _validate_source_id(source_ids[1])
    if first == second:
        msg = "source_ids must identify two distinct sources"
        raise ValueError(msg)
    return (first, second) if first < second else (second, first)


def _validate_relationship_assertions(assertions: object, pair: tuple[EntityId, EntityId]) -> None:
    if not isinstance(assertions, tuple):
        msg = "assertions must be an immutable tuple"
        raise TypeError(msg)
    for assertion in assertions:
        if not isinstance(assertion, SyntheticSecuredSupplyRelationshipEvidence):
            msg = "assertions must contain SyntheticSecuredSupplyRelationshipEvidence values"
            raise TypeError(msg)
        if assertion.source_ids != pair:
            msg = "assertion source_ids must match the declared source pair"
            raise ValueError(msg)


def _validate_relationship_result(
    pair: tuple[EntityId, EntityId], status: object, evidence: object
) -> None:
    if not isinstance(status, str) or status not in (
        "qualified",
        "unknown",
        "ineligible",
        "conflict",
    ):
        msg = "unsupported synthetic secured supply relationship status"
        raise ValueError(msg)
    if evidence is not None and not isinstance(
        evidence, SyntheticSecuredSupplyRelationshipEvidence
    ):
        msg = "evidence must be SyntheticSecuredSupplyRelationshipEvidence or None"
        raise TypeError(msg)
    if status != "qualified":
        if evidence is not None:
            msg = "an unqualified relationship result cannot carry evidence"
            raise ValueError(msg)
        return
    if evidence is None:
        msg = "a qualified relationship result requires evidence"
        raise ValueError(msg)
    if evidence.source_ids != pair:
        msg = "evidence source_ids must match the result source pair"
        raise ValueError(msg)


def _assertion_fields(assertion: SyntheticSecuredSupplyEvidence) -> tuple[object, ...]:
    return (
        assertion.source_id,
        assertion.confirmation_reference,
        assertion.supplier_id,
        assertion.portfolio_id,
        assertion.market_id,
        assertion.confirmed_mwh,
        assertion.delivery_start,
        assertion.delivery_end,
        assertion.first_available_at,
        assertion.source_kind,
        assertion.entitlement_confirmed,
        assertion.delivery_applicable,
        assertion.deliverability_confirmed,
    )


def _validate_source_id(source_id: object) -> EntityId:
    if not isinstance(source_id, str):
        msg = "source_id must be a string"
        raise TypeError(msg)
    return _SourceIdentity(source_id=source_id).source_id


def _validate_assertions(assertions: object, source_id: EntityId) -> None:
    if not isinstance(assertions, tuple):
        msg = "assertions must be an immutable tuple"
        raise TypeError(msg)
    for assertion in assertions:
        if not isinstance(assertion, SyntheticSecuredSupplyEvidence):
            msg = "assertions must contain SyntheticSecuredSupplyEvidence values"
            raise TypeError(msg)
        if assertion.source_id != source_id:
            msg = "assertion source_id must match the target source_id"
            raise ValueError(msg)


def _validate_context(context: object) -> None:
    if not isinstance(context, SyntheticSecuredSupplyContext):
        msg = "context must be SyntheticSecuredSupplyContext"
        raise TypeError(msg)


def _validate_inputs(evidence: object, context: object) -> None:
    _validate_context(context)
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
