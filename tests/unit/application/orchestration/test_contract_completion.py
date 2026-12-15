from dataclasses import fields, replace
from datetime import UTC, date, datetime
from functools import partial
from typing import Literal
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from energy_trading.application.agents.base import AgentName
from energy_trading.application.agents.regulatory_intelligence import RegulatoryIntelligenceResult
from energy_trading.application.errors import (
    DependencyUnavailableError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from energy_trading.application.orchestration import graph
from energy_trading.application.orchestration.contract_completion import (
    ContractCompletionDecision,
    continue_to_ingestion,
)
from energy_trading.application.orchestration.forecasting_failure_runtime_handling import (
    ForecastingFailureRuntimeHandlingService,
)
from energy_trading.application.orchestration.forecasting_workflow import ForecastingWorkflowStep
from energy_trading.application.orchestration.parallel_ingestion import (
    ParallelIngestionExecutionPort,
)
from energy_trading.application.orchestration.parallel_ingestion_agent_failure import (
    ParallelIngestionAgentFailure,
)
from energy_trading.application.orchestration.parallel_ingestion_workflow import (
    ParallelIngestionWorkflowStep,
)
from energy_trading.application.orchestration.regulatory_intelligence_workflow_node import (
    RegulatoryIntelligenceWorkflowNodeAdapter,
)
from energy_trading.application.orchestration.state import (
    WorkflowPhase,
    WorkflowState,
    WorkflowStatus,
)
from energy_trading.application.pricing_and_sales import qualify_synthetic_sale
from energy_trading.domain.models.pricing_and_sales import (
    PricingAndSalesResult,
    SyntheticSaleEvidence,
)
from energy_trading.infrastructure.orchestration.parallel_ingestion_context import (
    InMemoryParallelIngestionWorkflowContext,
)
from tests.unit.application.orchestration.test_parallel_ingestion import _plan as _ingestion_plan
from tests.unit.application.orchestration.test_parallel_ingestion import (
    _success as _empty_ingestion,
)
from tests.unit.application.orchestration.test_parallel_ingestion_failure_runtime_handling import (
    _chained_failure,
    _real_runtime_service,
)
from tests.unit.domain._factories import constraint, diagnostic

_WORKFLOW_ID = "fixture-proposal-workflow"
_OTHER_WORKFLOW_ID = "other-workflow"


@pytest.fixture
def state() -> WorkflowState:
    return WorkflowState(
        workflow_id=_WORKFLOW_ID,
        portfolio_id="fixture-portfolio",
        delivery_date=date(2026, 10, 1),
        correlation_id="fixture-proposal-walkthrough",
        phase=WorkflowPhase.CONTRACT,
        status=WorkflowStatus.RUNNING,
        diagnostics=(diagnostic(),),
    )


@pytest.fixture
def commercial_result() -> PricingAndSalesResult:
    return _qualify_sale(_WORKFLOW_ID)


def _qualify_sale(workflow_id: str) -> PricingAndSalesResult:
    cutoff = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
    evidence = SyntheticSaleEvidence(
        workflow_id=workflow_id,
        seller_id="fixture-seller",
        direction="SELL",
        committed_mwh=2,
        delivery_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
        delivery_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
        source_reference="fixture-sale-obligation",
        first_available_at=cutoff,
        source_kind="prior_confirmation",
    )
    result = qualify_synthetic_sale(evidence=evidence, proposal_cutoff=cutoff)
    assert result is not None
    return result


class _RegulatoryReader:
    def __init__(self, records: dict[str, RegulatoryIntelligenceResult]) -> None:
        self.records = records
        self.calls: list[str] = []
        self.missing_result = ResourceNotFoundError("Regulatory result was not found.")

    async def get_result(self, *, workflow_id: str) -> RegulatoryIntelligenceResult:
        self.calls.append(workflow_id)
        try:
            return self.records[workflow_id]
        except KeyError:
            raise self.missing_result from None


@pytest.fixture
def regulatory_reader() -> _RegulatoryReader:
    result = RegulatoryIntelligenceResult(
        constraints=(constraint(constraint_id="fixture-capacity-rule"),)
    )
    return _RegulatoryReader({_WORKFLOW_ID: result})


async def test_decision_identity_controls_ingestion_entry(
    state: WorkflowState,
    regulatory_reader: _RegulatoryReader,
    commercial_result: PricingAndSalesResult,
) -> None:
    original_snapshot = replace(state)
    expected_ingestion = replace(state, phase=WorkflowPhase.INGESTION)
    handler_result = replace(state, phase=WorkflowPhase.FORECASTING)
    run_ingestion = AsyncMock(return_value=handler_result)

    stopped = await continue_to_ingestion(
        state,
        regulatory_reader=regulatory_reader,
        commercial_result=commercial_result,
        decision=ContractCompletionDecision(workflow_id=_OTHER_WORKFLOW_ID, outcome="positive"),
        run_ingestion=run_ingestion,
    )

    assert regulatory_reader.calls == [_WORKFLOW_ID]
    assert stopped is state
    run_ingestion.assert_not_called()

    continued = await continue_to_ingestion(
        state,
        regulatory_reader=regulatory_reader,
        commercial_result=commercial_result,
        decision=ContractCompletionDecision(workflow_id=_WORKFLOW_ID, outcome="positive"),
        run_ingestion=run_ingestion,
    )

    assert regulatory_reader.calls == [_WORKFLOW_ID, _WORKFLOW_ID]
    run_ingestion.assert_called_once_with(expected_ingestion)
    run_ingestion.assert_awaited_once_with(expected_ingestion)
    assert state == original_snapshot
    assert continued is handler_result


@pytest.mark.parametrize(
    "decision_workflow_id",
    [
        pytest.param(_OTHER_WORKFLOW_ID, id="foreign-decision"),
        pytest.param(_WORKFLOW_ID, id="target-decision"),
    ],
)
async def test_decision_identity_controls_real_ingestion_step(
    state: WorkflowState,
    regulatory_reader: _RegulatoryReader,
    commercial_result: PricingAndSalesResult,
    decision_workflow_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_snapshot = replace(state)
    plan = _ingestion_plan()
    success = _empty_ingestion()
    context = InMemoryParallelIngestionWorkflowContext({state.workflow_id: plan})
    resolve_plan = AsyncMock(wraps=context.resolve_plan)
    monkeypatch.setattr(context, "resolve_plan", resolve_plan)
    executor = AsyncMock(spec=ParallelIngestionExecutionPort)
    executor.execute.return_value = success
    step = ParallelIngestionWorkflowStep(context=context, executor=executor)

    returned = await continue_to_ingestion(
        state,
        regulatory_reader=regulatory_reader,
        commercial_result=commercial_result,
        decision=ContractCompletionDecision(workflow_id=decision_workflow_id, outcome="positive"),
        run_ingestion=step.run,
    )

    assert regulatory_reader.calls == [state.workflow_id]
    assert state == original_snapshot
    assert state.phase is WorkflowPhase.CONTRACT
    assert state.status is WorkflowStatus.RUNNING
    if decision_workflow_id == _OTHER_WORKFLOW_ID:
        assert returned is state
        resolve_plan.assert_not_called()
        executor.execute.assert_not_called()
        with pytest.raises(ResourceNotFoundError):
            await context.get_success(workflow_id=state.workflow_id)
        return

    resolve_plan.assert_awaited_once_with(state.workflow_id)
    executor.execute.assert_awaited_once_with(plan)
    assert executor.execute.await_args.args[0] is plan
    recorded = await context.get_success(workflow_id=state.workflow_id)
    assert recorded is success
    assert recorded.weather_and_renewable_forecast.records == ()
    assert recorded.hydro_resources.records == ()
    assert recorded.generation_availability.records == ()
    assert recorded.news_intelligence.records == ()
    assert recorded.market_monitoring.records == ()
    assert returned is not state
    assert returned == replace(original_snapshot, phase=WorkflowPhase.INGESTION)


async def test_executor_failure_propagates_without_recording_ingestion_success(
    state: WorkflowState,
    regulatory_reader: _RegulatoryReader,
    commercial_result: PricingAndSalesResult,
) -> None:
    plan = _ingestion_plan()
    context = InMemoryParallelIngestionWorkflowContext({state.workflow_id: plan})
    executor = AsyncMock(spec=ParallelIngestionExecutionPort)
    cause = DependencyUnavailableError("Weather source unavailable.")
    try:
        raise ParallelIngestionAgentFailure(AgentName.WEATHER_AND_RENEWABLE_FORECAST) from cause
    except ParallelIngestionAgentFailure as failure:
        failure_group = ExceptionGroup("Phase 2 ingestion failed", [failure])
    executor.execute.side_effect = failure_group
    step = ParallelIngestionWorkflowStep(context=context, executor=executor)

    with pytest.raises(ExceptionGroup) as raised:
        await continue_to_ingestion(
            state,
            regulatory_reader=regulatory_reader,
            commercial_result=commercial_result,
            decision=ContractCompletionDecision(workflow_id=state.workflow_id, outcome="positive"),
            run_ingestion=step.run,
        )

    executor.execute.assert_awaited_once_with(plan)
    assert executor.execute.await_args.args[0] is plan
    assert raised.value is failure_group
    with pytest.raises(ResourceNotFoundError):
        await context.get_success(workflow_id=state.workflow_id)


@pytest.mark.parametrize(
    "expected_phase, expected_status",
    [
        pytest.param(WorkflowPhase.FORECASTING, WorkflowStatus.RUNNING, id="success"),
        pytest.param(WorkflowPhase.INGESTION, WorkflowStatus.FAILED, id="handled-failure"),
    ],
)
async def test_decision_aware_graph_delegation(
    state: WorkflowState,
    regulatory_reader: _RegulatoryReader,
    commercial_result: PricingAndSalesResult,
    expected_phase: WorkflowPhase,
    expected_status: WorkflowStatus,
) -> None:
    plan = _ingestion_plan()
    success = _empty_ingestion()
    context = InMemoryParallelIngestionWorkflowContext({state.workflow_id: plan})
    executor = AsyncMock(spec=ParallelIngestionExecutionPort)
    executor.execute.return_value = success
    if expected_status is WorkflowStatus.FAILED:
        failure = _chained_failure(
            AgentName.WEATHER_AND_RENEWABLE_FORECAST,
            DependencyUnavailableError("Weather source unavailable."),
        )
        executor.execute.side_effect = ExceptionGroup("Phase 2 ingestion failed", [failure])

    forecasting_step = AsyncMock(spec=ForecastingWorkflowStep)
    compiled = graph.build_workflow_graph(
        regulatory_intelligence_node=AsyncMock(spec=RegulatoryIntelligenceWorkflowNodeAdapter),
        parallel_ingestion_step=ParallelIngestionWorkflowStep(context=context, executor=executor),
        parallel_ingestion_failure_runtime_handler=_real_runtime_service(),
        forecasting_step=forecasting_step,
        forecasting_failure_runtime_handler=AsyncMock(
            spec=ForecastingFailureRuntimeHandlingService
        ),
    )
    invoke_graph = compiled.ainvoke
    payloads: list[dict[str, object]] = []

    async def observe_graph(authorized_state: WorkflowState) -> dict[str, object]:
        payload: dict[str, object] = await invoke_graph(authorized_state)
        payloads.append(payload)
        return payload

    with patch.object(compiled, "ainvoke", side_effect=observe_graph) as graph_invoke:
        returned = await continue_to_ingestion(
            state,
            regulatory_reader=regulatory_reader,
            commercial_result=commercial_result,
            decision=ContractCompletionDecision(workflow_id=state.workflow_id, outcome="positive"),
            run_ingestion=partial(graph.run_ingestion_graph, compiled),
        )

    assert regulatory_reader.calls == [state.workflow_id]
    graph_invoke.assert_awaited_once_with(replace(state, phase=WorkflowPhase.INGESTION))
    executor.execute.assert_awaited_once_with(plan)
    assert executor.execute.await_args.args[0] is plan
    forecasting_step.run.assert_not_called()

    (payload,) = payloads
    returned_fields = {field.name: getattr(returned, field.name) for field in fields(WorkflowState)}
    assert payload.keys() == returned_fields.keys()
    assert returned_fields == payload
    assert returned.phase is expected_phase
    assert returned.status is expected_status
    assert returned.diagnostics == state.diagnostics

    if expected_status is WorkflowStatus.FAILED:
        with pytest.raises(ResourceNotFoundError):
            await context.get_success(workflow_id=state.workflow_id)
    else:
        assert await context.get_success(workflow_id=state.workflow_id) is success


@pytest.mark.parametrize(
    ("outcome", "commercial_workflow_id", "populated"),
    [
        pytest.param(None, _WORKFLOW_ID, True, id="absent-decision"),
        pytest.param("negative", _WORKFLOW_ID, True, id="negative-decision"),
        pytest.param("positive", None, True, id="absent-commercial-result"),
        pytest.param("positive", _OTHER_WORKFLOW_ID, True, id="foreign-commercial-result"),
        pytest.param("positive", _WORKFLOW_ID, False, id="empty-regulatory-constraints"),
    ],
)
async def test_ordinary_stops_return_the_original_state(
    state: WorkflowState,
    regulatory_reader: _RegulatoryReader,
    outcome: Literal["positive", "negative"] | None,
    commercial_workflow_id: str | None,
    populated: bool,
) -> None:
    if not populated:
        regulatory_reader.records[_WORKFLOW_ID] = RegulatoryIntelligenceResult(constraints=())
    decision = (
        None
        if outcome is None
        else ContractCompletionDecision(workflow_id=_WORKFLOW_ID, outcome=outcome)
    )
    commercial_result = (
        None if commercial_workflow_id is None else _qualify_sale(commercial_workflow_id)
    )
    run_ingestion = AsyncMock()

    stopped = await continue_to_ingestion(
        state,
        regulatory_reader=regulatory_reader,
        commercial_result=commercial_result,
        decision=decision,
        run_ingestion=run_ingestion,
    )

    assert stopped is state
    run_ingestion.assert_not_called()
    if not populated:
        assert regulatory_reader.calls == [_WORKFLOW_ID]


async def test_absent_regulatory_key_propagates_the_original_error(
    state: WorkflowState,
    regulatory_reader: _RegulatoryReader,
    commercial_result: PricingAndSalesResult,
) -> None:
    regulatory_reader.records[_OTHER_WORKFLOW_ID] = regulatory_reader.records.pop(_WORKFLOW_ID)
    run_ingestion = AsyncMock()

    with pytest.raises(ResourceNotFoundError) as raised:
        await continue_to_ingestion(
            state,
            regulatory_reader=regulatory_reader,
            commercial_result=commercial_result,
            decision=ContractCompletionDecision(workflow_id=_WORKFLOW_ID, outcome="positive"),
            run_ingestion=run_ingestion,
        )

    assert raised.value is regulatory_reader.missing_result
    assert regulatory_reader.calls == [_WORKFLOW_ID]
    run_ingestion.assert_not_called()


async def test_regulatory_reader_failure_propagates_unchanged(
    state: WorkflowState,
    regulatory_reader: _RegulatoryReader,
    commercial_result: PricingAndSalesResult,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = RuntimeError("Regulatory reader failed.")
    read = AsyncMock(side_effect=error)
    monkeypatch.setattr(regulatory_reader, "get_result", read)
    run_ingestion = AsyncMock()

    with pytest.raises(RuntimeError) as raised:
        await continue_to_ingestion(
            state,
            regulatory_reader=regulatory_reader,
            commercial_result=commercial_result,
            decision=ContractCompletionDecision(workflow_id=_WORKFLOW_ID, outcome="positive"),
            run_ingestion=run_ingestion,
        )

    assert raised.value is error
    read.assert_awaited_once_with(workflow_id=_WORKFLOW_ID)
    run_ingestion.assert_not_called()


@pytest.mark.parametrize(
    ("phase", "status"),
    [
        pytest.param(WorkflowPhase.INGESTION, WorkflowStatus.RUNNING, id="wrong-phase"),
        pytest.param(WorkflowPhase.CONTRACT, WorkflowStatus.FAILED, id="wrong-status"),
    ],
)
async def test_invalid_start_is_rejected_before_reading_evidence(
    state: WorkflowState,
    regulatory_reader: _RegulatoryReader,
    commercial_result: PricingAndSalesResult,
    phase: WorkflowPhase,
    status: WorkflowStatus,
) -> None:
    invalid_state = replace(state, phase=phase, status=status)
    run_ingestion = AsyncMock()

    with pytest.raises(InvalidRequestError):
        await continue_to_ingestion(
            invalid_state,
            regulatory_reader=regulatory_reader,
            commercial_result=commercial_result,
            decision=ContractCompletionDecision(workflow_id=_WORKFLOW_ID, outcome="positive"),
            run_ingestion=run_ingestion,
        )

    assert regulatory_reader.calls == []
    run_ingestion.assert_not_called()


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"workflow_id": "  ", "outcome": "positive"}, id="blank-workflow-id"),
        pytest.param({"workflow_id": _WORKFLOW_ID}, id="missing-outcome"),
        pytest.param({"workflow_id": _WORKFLOW_ID, "outcome": True}, id="implicit-outcome"),
    ],
)
def test_decision_requires_a_workflow_id_and_explicit_outcome(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ContractCompletionDecision.model_validate(fields)
