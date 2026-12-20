from dataclasses import FrozenInstanceError, fields, replace
from datetime import date
from unittest.mock import AsyncMock, create_autospec

import pytest
from tests.unit.application.orchestration.test_contract_completion import _qualify_sale
from tests.unit.application.orchestration.test_parallel_ingestion import _success
from tests.unit.application.orchestration.test_risk_and_bid_proposal_execution import _HANDOFF
from tests.unit.domain._factories import constraint, diagnostic

from energy_trading.application.agents.base import AgentName, AgentPort
from energy_trading.application.agents.chief_orchestrator import (
    ChiefOrchestratorAgent,
    ChiefOrchestratorRequest,
    ChiefOrchestratorResult,
)
from energy_trading.application.agents.regulatory_intelligence import RegulatoryIntelligenceResult
from energy_trading.application.errors import (
    DependencyUnavailableError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from energy_trading.application.orchestration.contract_completion import ContractCompletionDecision
from energy_trading.application.orchestration.parallel_ingestion_success_read import (
    ParallelIngestionSuccessReadPort,
)
from energy_trading.application.orchestration.regulatory_intelligence_result_read import (
    RegulatoryIntelligenceResultReadPort,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_execution import (
    RiskAndBidProposalExecutionService,
)
from energy_trading.application.orchestration.state import (
    WorkflowPhase,
    WorkflowState,
    WorkflowStatus,
)

_STATE = WorkflowState(
    workflow_id="chief-workflow",
    portfolio_id="chief-portfolio",
    delivery_date=date(2026, 10, 1),
    correlation_id="chief-correlation",
    phase=WorkflowPhase.CONTRACT,
    status=WorkflowStatus.RUNNING,
    diagnostics=(diagnostic(),),
)
_REQUEST = ChiefOrchestratorRequest(
    state=_STATE,
    commercial_result=_qualify_sale(_STATE.workflow_id),
    decision=ContractCompletionDecision(workflow_id=_STATE.workflow_id, outcome="positive"),
)
_FORECASTING = replace(
    _STATE, phase=WorkflowPhase.FORECASTING, diagnostics=(*_STATE.diagnostics, diagnostic())
)
_RISK = replace(_FORECASTING, phase=WorkflowPhase.RISK_AND_BID)
_PROPOSAL = replace(_HANDOFF, workflow_id=_STATE.workflow_id, portfolio_id=_STATE.portfolio_id)


class _Dependencies:
    def __init__(self) -> None:
        self.regulatory = create_autospec(
            RegulatoryIntelligenceResultReadPort, instance=True, spec_set=True
        )
        self.ingestion = create_autospec(
            ParallelIngestionSuccessReadPort, instance=True, spec_set=True
        )
        self.proposals = create_autospec(
            RiskAndBidProposalExecutionService, instance=True, spec_set=True
        )
        self.run_ingestion = AsyncMock(return_value=_FORECASTING)
        self.run_forecasting = AsyncMock(return_value=_RISK)
        self.regulatory.get_result.return_value = RegulatoryIntelligenceResult(
            constraints=(constraint(),)
        )
        self.ingestion.get_success.return_value = _success()
        self.proposals.execute.return_value = _PROPOSAL
        self.agent: AgentPort[ChiefOrchestratorRequest, ChiefOrchestratorResult] = (
            ChiefOrchestratorAgent(
                regulatory_reader=self.regulatory,
                ingestion_reader=self.ingestion,
                run_ingestion=self.run_ingestion,
                run_forecasting=self.run_forecasting,
                proposal_execution=self.proposals,
            )
        )

    def assert_no_proposals(self) -> None:
        self.ingestion.get_success.assert_not_awaited()
        self.proposals.execute.assert_not_awaited()


@pytest.fixture
def dependencies() -> _Dependencies:
    return _Dependencies()


async def test_typed_agent_produces_exact_result(
    dependencies: _Dependencies,
) -> None:
    assert dependencies.agent.name is AgentName.CHIEF_ORCHESTRATOR
    result = await dependencies.agent.run(_REQUEST)
    assert result.state is _RISK
    assert result.proposal_handoff is _PROPOSAL
    dependencies.run_ingestion.assert_awaited_once_with(
        replace(_STATE, phase=WorkflowPhase.INGESTION)
    )
    dependencies.run_forecasting.assert_awaited_once_with(_FORECASTING)
    assert dependencies.run_forecasting.await_args_list[0].args[0] is _FORECASTING
    dependencies.proposals.execute.assert_awaited_once()


@pytest.mark.parametrize(
    ("record", "names"),
    [
        (_REQUEST, ("state", "commercial_result", "decision")),
        (
            ChiefOrchestratorResult(state=_RISK, proposal_handoff=_PROPOSAL),
            ("state", "proposal_handoff"),
        ),
    ],
)
def test_records_are_frozen_slotted_and_keyword_only(
    record: ChiefOrchestratorRequest | ChiefOrchestratorResult, names: tuple[str, ...]
) -> None:
    assert tuple(field.name for field in fields(record)) == names
    assert all(field.kw_only for field in fields(record))
    assert not hasattr(record, "__dict__")
    with pytest.raises(FrozenInstanceError):
        setattr(record, names[0], _FORECASTING)


@pytest.mark.parametrize(
    "stop",
    ["absent-decision", "negative", "foreign-decision", "absent-sale", "foreign-sale", "empty"],
)
async def test_gate_stops_retain_original_state(dependencies: _Dependencies, stop: str) -> None:
    request = _REQUEST
    match stop:
        case "absent-decision":
            request = replace(request, decision=None)
        case "negative":
            request = replace(
                request,
                decision=ContractCompletionDecision(
                    workflow_id=_STATE.workflow_id, outcome="negative"
                ),
            )
        case "foreign-decision":
            request = replace(
                request,
                decision=ContractCompletionDecision(workflow_id="different", outcome="positive"),
            )
        case "absent-sale":
            request = replace(request, commercial_result=None)
        case "foreign-sale":
            request = replace(request, commercial_result=_qualify_sale("different"))
        case "empty":
            dependencies.regulatory.get_result.return_value = RegulatoryIntelligenceResult(
                constraints=()
            )
    result = await dependencies.agent.run(request)
    assert result.state is _STATE
    assert result.proposal_handoff is None
    dependencies.regulatory.get_result.assert_awaited_once_with(workflow_id=_STATE.workflow_id)
    dependencies.run_ingestion.assert_not_awaited()
    dependencies.run_forecasting.assert_not_awaited()
    dependencies.assert_no_proposals()


async def test_invalid_entry_is_rejected_before_reading(dependencies: _Dependencies) -> None:
    with pytest.raises(InvalidRequestError, match="CONTRACT completion"):
        await dependencies.agent.run(replace(_REQUEST, state=_FORECASTING))
    dependencies.regulatory.get_result.assert_not_awaited()
    dependencies.run_ingestion.assert_not_awaited()
    dependencies.run_forecasting.assert_not_awaited()
    dependencies.assert_no_proposals()


@pytest.mark.parametrize(
    "error", [ResourceNotFoundError("missing result"), DependencyUnavailableError("read failed")]
)
async def test_regulatory_read_error_precedes_decision_stop(
    dependencies: _Dependencies, error: Exception
) -> None:
    dependencies.regulatory.get_result.side_effect = error
    with pytest.raises(type(error)) as observed:
        await dependencies.agent.run(replace(_REQUEST, decision=None))
    assert observed.value is error
    dependencies.run_ingestion.assert_not_awaited()
    dependencies.run_forecasting.assert_not_awaited()
    dependencies.assert_no_proposals()


@pytest.mark.parametrize("phase", [WorkflowPhase.INGESTION, WorkflowPhase.FORECASTING])
async def test_returns_exact_handled_failure(
    dependencies: _Dependencies, phase: WorkflowPhase
) -> None:
    failed = replace(_FORECASTING, phase=phase, status=WorkflowStatus.FAILED)
    if phase is WorkflowPhase.INGESTION:
        dependencies.run_ingestion.return_value = failed
    else:
        dependencies.run_forecasting.return_value = failed
    result = await dependencies.agent.run(_REQUEST)
    assert result.state is failed
    assert result.proposal_handoff is None
    assert dependencies.run_forecasting.await_count == (phase is WorkflowPhase.FORECASTING)
    dependencies.assert_no_proposals()


@pytest.mark.parametrize(
    "bad",
    [
        _STATE,
        replace(_STATE, phase=WorkflowPhase.INGESTION),
        replace(_FORECASTING, status=WorkflowStatus.SUCCEEDED),
        replace(_FORECASTING, workflow_id="other"),
        replace(_FORECASTING, portfolio_id="other"),
        replace(_FORECASTING, delivery_date=date(2026, 10, 2)),
        replace(_FORECASTING, correlation_id="other"),
        replace(_FORECASTING, diagnostics=()),
        replace(_FORECASTING, diagnostics=(diagnostic(),)),
    ],
)
async def test_rejects_invalid_ingestion_return(
    dependencies: _Dependencies, bad: WorkflowState
) -> None:
    dependencies.run_ingestion.return_value = bad
    with pytest.raises(InvalidRequestError):
        await dependencies.agent.run(_REQUEST)
    dependencies.run_ingestion.assert_awaited_once()
    dependencies.run_forecasting.assert_not_awaited()
    dependencies.assert_no_proposals()


@pytest.mark.parametrize(
    "bad",
    [
        _FORECASTING,
        replace(_RISK, status=WorkflowStatus.FAILED),
        replace(_RISK, correlation_id="other"),
        replace(_RISK, diagnostics=_STATE.diagnostics),
    ],
)
async def test_rejects_invalid_forecasting_return(
    dependencies: _Dependencies, bad: WorkflowState
) -> None:
    dependencies.run_forecasting.return_value = bad
    with pytest.raises(InvalidRequestError):
        await dependencies.agent.run(_REQUEST)
    dependencies.run_forecasting.assert_awaited_once()
    dependencies.assert_no_proposals()


@pytest.mark.parametrize("stage", ["ingestion", "forecasting", "proposal"])
async def test_ordinary_delegated_errors_propagate(dependencies: _Dependencies, stage: str) -> None:
    error = DependencyUnavailableError(stage)
    callbacks = [
        dependencies.run_ingestion,
        dependencies.run_forecasting,
        dependencies.proposals.execute,
    ]
    failing_index = ["ingestion", "forecasting", "proposal"].index(stage)
    callbacks[failing_index].side_effect = error
    with pytest.raises(DependencyUnavailableError) as observed:
        await dependencies.agent.run(_REQUEST)
    assert observed.value is error
    assert [callback.await_count for callback in callbacks] == [1] * (failing_index + 1) + [0] * (
        2 - failing_index
    )


@pytest.mark.parametrize(
    "handoff",
    [
        replace(_PROPOSAL, workflow_id="other"),
        replace(_PROPOSAL, portfolio_id="other"),
        replace(_PROPOSAL, delivery_date=date(2026, 10, 2)),
    ],
)
async def test_rejects_proposal_identity_mismatch(
    dependencies: _Dependencies, handoff: object
) -> None:
    dependencies.proposals.execute.return_value = handoff
    with pytest.raises(InvalidRequestError, match="handoff"):
        await dependencies.agent.run(_REQUEST)
    dependencies.proposals.execute.assert_awaited_once()
