"""Qualify and resolve synthetic assertions about one supply source."""

from dataclasses import dataclass
from typing import Literal, Self

from pydantic import model_validator

from energy_trading.domain.models.base import CanonicalModel
from energy_trading.domain.models.synthetic_secured_supply import SyntheticSecuredSupplyEvidence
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
