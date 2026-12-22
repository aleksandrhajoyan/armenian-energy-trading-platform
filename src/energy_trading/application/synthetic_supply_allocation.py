"""Test local admissibility of one explicit synthetic allocation claim."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from energy_trading.application.pricing_and_sales import qualify_synthetic_sale
from energy_trading.application.synthetic_secured_supply import (
    SyntheticSecuredSupplyConflict,
    SyntheticSecuredSupplyContext,
    resolve_synthetic_secured_supply,
)
from energy_trading.domain.models.base import CanonicalModel
from energy_trading.domain.models.pricing_and_sales import PricingAndSalesResult
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence
from energy_trading.domain.models.synthetic_supply_allocation import (
    SyntheticOutgoingObligationEvidence,
    SyntheticSupplyAllocationEvidence,
)
from energy_trading.domain.value_objects.quantities import EntityId
from energy_trading.domain.value_objects.time import to_utc

SyntheticSupplyAllocationStatus = Literal[
    "locally_admissible", "unknown", "ineligible", "source_conflict"
]
SyntheticSupplyAllocationReason = Literal[
    "allocation_missing",
    "allocation_late",
    "source_unknown",
    "source_ineligible",
    "source_conflict",
    "obligation_missing",
    "sale_ineligible",
    "obligation_association_late",
    "context_out_of_scope",
    "obligation_out_of_scope",
    "source_binding_mismatch",
    "obligation_binding_mismatch",
    "source_limit_exceeded",
    "obligation_limit_exceeded",
]

_FIXTURE_CONTEXT = SyntheticSecuredSupplyContext(
    supplier_id="fixture-seller",
    portfolio_id="fixture-portfolio",
    market_id="fixture-market",
    delivery_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
    delivery_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
    proposal_cutoff=datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
)
_FIXTURE_COMMITMENT_MWH = Decimal(2)

_UNKNOWN_REASONS = ("allocation_missing", "allocation_late", "source_unknown", "obligation_missing")
_INELIGIBLE_REASONS = (
    "source_ineligible",
    "sale_ineligible",
    "obligation_association_late",
    "context_out_of_scope",
    "obligation_out_of_scope",
    "source_binding_mismatch",
    "obligation_binding_mismatch",
    "source_limit_exceeded",
    "obligation_limit_exceeded",
)
_BOTH_LIMITS = ("source_limit_exceeded", "obligation_limit_exceeded")
_RESULT_REASONS = {
    "locally_admissible": ((),),
    "unknown": tuple((reason,) for reason in _UNKNOWN_REASONS),
    "ineligible": (*((reason,) for reason in _INELIGIBLE_REASONS), _BOTH_LIMITS),
    "source_conflict": (("source_conflict",),),
}


class _DeclaredSource(CanonicalModel):
    source_id: EntityId


@dataclass(frozen=True, slots=True, kw_only=True)
class SyntheticSupplyAllocationResult:
    """Structural outcome for one claim at the caller-supplied original cutoff."""

    status: SyntheticSupplyAllocationStatus
    reasons: tuple[SyntheticSupplyAllocationReason, ...]
    evidence: SyntheticSupplyAllocationEvidence | None

    def __post_init__(self) -> None:
        _validate_result(self.status, self.reasons, self.evidence)


def qualify_synthetic_supply_allocation(
    *,
    allocation: SyntheticSupplyAllocationEvidence | None,
    source_id: EntityId,
    source_assertions: tuple[SyntheticSecuredSupplyEvidence, ...],
    obligation: SyntheticOutgoingObligationEvidence | None,
    context: SyntheticSecuredSupplyContext,
) -> SyntheticSupplyAllocationResult:
    """Evaluate a single claim against independently supplied fixture evidence."""
    canonical_source_id = _validate_invocation(
        allocation=allocation,
        source_id=source_id,
        source_assertions=source_assertions,
        obligation=obligation,
        context=context,
    )
    if allocation is None:
        return _unaccepted("unknown", "allocation_missing")
    if allocation.first_available_at > context.proposal_cutoff:
        return _unaccepted("unknown", "allocation_late")

    resolved = resolve_synthetic_secured_supply(
        source_id=canonical_source_id, assertions=source_assertions, context=context
    )
    if isinstance(resolved, SyntheticSecuredSupplyConflict):
        return _unaccepted("source_conflict", "source_conflict")
    if resolved.status == "unknown":
        return _unaccepted("unknown", "source_unknown")
    if resolved.status == "ineligible":
        return _unaccepted("ineligible", "source_ineligible")
    source = resolved.qualified_source
    assert source is not None  # Enforced by the published result constructor.

    if obligation is None:
        return _unaccepted("unknown", "obligation_missing")
    sale = qualify_synthetic_sale(evidence=obligation.sale, proposal_cutoff=context.proposal_cutoff)
    if sale is None:
        return _unaccepted("ineligible", "sale_ineligible")
    if obligation.first_available_at > context.proposal_cutoff:
        return _unaccepted("ineligible", "obligation_association_late")
    if context != _FIXTURE_CONTEXT:
        return _unaccepted("ineligible", "context_out_of_scope")
    if not _matches_fixture_obligation(sale, obligation, context):
        return _unaccepted("ineligible", "obligation_out_of_scope")
    if allocation.source != source:
        return _unaccepted("ineligible", "source_binding_mismatch")
    if allocation.obligation != obligation:
        return _unaccepted("ineligible", "obligation_binding_mismatch")

    reasons: list[SyntheticSupplyAllocationReason] = []
    if allocation.allocated_mwh > source.confirmed_mwh:
        reasons.append("source_limit_exceeded")
    if allocation.allocated_mwh > _FIXTURE_COMMITMENT_MWH:
        reasons.append("obligation_limit_exceeded")
    if reasons:
        return SyntheticSupplyAllocationResult(
            status="ineligible", reasons=tuple(reasons), evidence=None
        )
    return SyntheticSupplyAllocationResult(
        status="locally_admissible", reasons=(), evidence=allocation
    )


def _validate_invocation(
    *,
    allocation: object,
    source_id: object,
    source_assertions: object,
    obligation: object,
    context: object,
) -> EntityId:
    if not isinstance(context, SyntheticSecuredSupplyContext):
        msg = "context must be SyntheticSecuredSupplyContext"
        raise TypeError(msg)
    if allocation is not None and not isinstance(allocation, SyntheticSupplyAllocationEvidence):
        msg = "allocation must be SyntheticSupplyAllocationEvidence or None"
        raise TypeError(msg)
    if obligation is not None and not isinstance(obligation, SyntheticOutgoingObligationEvidence):
        msg = "obligation must be SyntheticOutgoingObligationEvidence or None"
        raise TypeError(msg)
    if not isinstance(source_id, str):
        msg = "source_id must be a string"
        raise TypeError(msg)
    canonical_source_id = _DeclaredSource(source_id=source_id).source_id
    # Check membership even when allocation visibility skips source resolution.
    if not isinstance(source_assertions, tuple):
        msg = "source_assertions must be an immutable tuple"
        raise TypeError(msg)
    for assertion in source_assertions:
        if not isinstance(assertion, SyntheticSecuredSupplyEvidence):
            msg = "source_assertions must contain SyntheticSecuredSupplyEvidence values"
            raise TypeError(msg)
        if assertion.source_id != canonical_source_id:
            msg = "assertion source_id must match the target source_id"
            raise ValueError(msg)
    return canonical_source_id


def _validate_result(status: object, reasons: object, evidence: object) -> None:
    if not isinstance(status, str) or status not in _RESULT_REASONS:
        msg = "unsupported synthetic supply allocation status"
        raise ValueError(msg)
    if not isinstance(reasons, tuple) or any(not isinstance(reason, str) for reason in reasons):
        msg = "reasons must be an immutable tuple of allocation reason codes"
        raise TypeError(msg)
    if reasons not in _RESULT_REASONS[status]:
        msg = "reasons must match the allocation status and precedence"
        raise ValueError(msg)
    if evidence is not None and not isinstance(evidence, SyntheticSupplyAllocationEvidence):
        msg = "evidence must be SyntheticSupplyAllocationEvidence or None"
        raise TypeError(msg)
    if (status == "locally_admissible") != (evidence is not None):
        msg = "only a locally admissible result requires and permits evidence"
        raise ValueError(msg)


def _matches_fixture_obligation(
    sale: PricingAndSalesResult,
    obligation: SyntheticOutgoingObligationEvidence,
    context: SyntheticSecuredSupplyContext,
) -> bool:
    return (
        sale.workflow_id == "fixture-proposal-workflow"
        and sale.seller_id == context.supplier_id
        and obligation.portfolio_id == context.portfolio_id
        and obligation.market_id == context.market_id
        and obligation.consumer_id == "fixture-consumer"
        and sale.source_reference == "fixture-sale-obligation"
        and sale.delivery_start == context.delivery_start
        and sale.delivery_end == context.delivery_end
        and sale.committed_mwh == 2.0
    )


def _unaccepted(
    status: SyntheticSupplyAllocationStatus, reason: SyntheticSupplyAllocationReason
) -> SyntheticSupplyAllocationResult:
    return SyntheticSupplyAllocationResult(status=status, reasons=(reason,), evidence=None)


class _DeclaredAllocation(CanonicalModel):
    allocation_id: EntityId


@dataclass(frozen=True, slots=True, kw_only=True)
class SyntheticSupplyAllocationResolution:
    """Assertion agreement for one independently declared allocation identity."""

    allocation_id: EntityId
    status: Literal["unknown", "resolved", "conflict"]
    evidence: SyntheticSupplyAllocationEvidence | None

    def __post_init__(self) -> None:
        allocation_id = _validate_allocation_id(self.allocation_id)
        _validate_resolution_result(allocation_id, self.status, self.evidence)
        object.__setattr__(self, "allocation_id", allocation_id)


def resolve_synthetic_supply_allocation(
    *,
    allocation_id: EntityId,
    assertions: tuple[SyntheticSupplyAllocationEvidence, ...],
    proposal_cutoff: datetime,
) -> SyntheticSupplyAllocationResolution:
    """Resolve visible assertions without qualifying their commercial evidence."""
    target_id = _validate_allocation_id(allocation_id)
    cutoff = _validate_allocation_cutoff(proposal_cutoff)
    _validate_allocation_assertions(assertions, target_id)

    visible = tuple(assertion for assertion in assertions if assertion.first_available_at <= cutoff)
    if not visible:
        return SyntheticSupplyAllocationResolution(
            allocation_id=target_id, status="unknown", evidence=None
        )

    first = visible[0]
    if any(assertion != first for assertion in visible[1:]):
        return SyntheticSupplyAllocationResolution(
            allocation_id=target_id, status="conflict", evidence=None
        )

    return SyntheticSupplyAllocationResolution(
        allocation_id=target_id,
        status="resolved",
        evidence=min(visible, key=_allocation_representation),
    )


def resolve_synthetic_supply_allocations(
    *,
    allocation_ids: tuple[EntityId, ...],
    assertions: tuple[SyntheticSupplyAllocationEvidence, ...],
    proposal_cutoff: datetime,
) -> tuple[SyntheticSupplyAllocationResolution, ...]:
    """Resolve the caller's declared allocation identities in roster order."""
    _validate_allocation_cutoff(proposal_cutoff)
    groups = _group_allocation_assertions(allocation_ids, assertions)
    return tuple(
        resolve_synthetic_supply_allocation(
            allocation_id=allocation_id,
            assertions=tuple(group),
            proposal_cutoff=proposal_cutoff,
        )
        for allocation_id, group in groups.items()
    )


def _group_allocation_assertions(
    allocation_ids: object, assertions: object
) -> dict[EntityId, list[SyntheticSupplyAllocationEvidence]]:
    if not isinstance(allocation_ids, tuple):
        msg = "allocation_ids must be an immutable tuple"
        raise TypeError(msg)
    if not isinstance(assertions, tuple):
        msg = "assertions must be an immutable tuple"
        raise TypeError(msg)

    groups: dict[EntityId, list[SyntheticSupplyAllocationEvidence]] = {}
    for raw_id in allocation_ids:
        allocation_id = _validate_allocation_id(raw_id)
        if allocation_id in groups:
            msg = "allocation_ids must not contain duplicate canonical identities"
            raise ValueError(msg)
        groups[allocation_id] = []

    for assertion in assertions:
        if not isinstance(assertion, SyntheticSupplyAllocationEvidence):
            msg = "assertions must contain SyntheticSupplyAllocationEvidence values"
            raise TypeError(msg)
        group = groups.get(assertion.allocation_id)
        if group is None:
            msg = "assertion allocation_id must belong to the declared allocation roster"
            raise ValueError(msg)
        group.append(assertion)

    return groups


def _allocation_representation(
    assertion: SyntheticSupplyAllocationEvidence,
) -> tuple[int, int, bool]:
    # Only signed zero has a negative sign in the nonnegative sale commitment.
    return (
        int(assertion.allocated_mwh.as_tuple().exponent),
        int(assertion.source.confirmed_mwh.as_tuple().exponent),
        assertion.obligation.sale.committed_mwh.hex().startswith("-"),
    )


def _validate_allocation_id(allocation_id: object) -> EntityId:
    if not isinstance(allocation_id, str):
        msg = "allocation_id must be a string"
        raise TypeError(msg)
    return _DeclaredAllocation(allocation_id=allocation_id).allocation_id


def _validate_allocation_cutoff(proposal_cutoff: object) -> datetime:
    if not isinstance(proposal_cutoff, datetime):
        msg = "proposal_cutoff must be a datetime"
        raise TypeError(msg)
    if proposal_cutoff.utcoffset() is None:
        msg = "proposal_cutoff must be timezone-aware"
        raise ValueError(msg)
    return to_utc(proposal_cutoff)


def _validate_allocation_assertions(assertions: object, allocation_id: EntityId) -> None:
    if not isinstance(assertions, tuple):
        msg = "assertions must be an immutable tuple"
        raise TypeError(msg)
    for assertion in assertions:
        if not isinstance(assertion, SyntheticSupplyAllocationEvidence):
            msg = "assertions must contain SyntheticSupplyAllocationEvidence values"
            raise TypeError(msg)
        if assertion.allocation_id != allocation_id:
            msg = "assertion allocation_id must match the target allocation_id"
            raise ValueError(msg)


def _validate_resolution_result(allocation_id: EntityId, status: object, evidence: object) -> None:
    if not isinstance(status, str) or status not in ("unknown", "resolved", "conflict"):
        msg = "unsupported synthetic supply allocation resolution status"
        raise ValueError(msg)
    if evidence is not None and not isinstance(evidence, SyntheticSupplyAllocationEvidence):
        msg = "evidence must be SyntheticSupplyAllocationEvidence or None"
        raise TypeError(msg)
    if (status == "resolved") != (evidence is not None):
        msg = "only a resolved allocation requires and permits evidence"
        raise ValueError(msg)
    if evidence is not None and evidence.allocation_id != allocation_id:
        msg = "evidence allocation_id must match the resolution allocation_id"
        raise ValueError(msg)
