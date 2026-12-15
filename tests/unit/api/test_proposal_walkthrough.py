"""Exercise the standalone caller with the real steps and continuation."""

import asyncio
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from runpy import run_path
from unittest.mock import AsyncMock, patch

import pytest
from langgraph.graph.state import CompiledStateGraph
from scripts.run_proposal_walkthrough import _SyntheticPurchaseCap

from energy_trading.application.agents.base import AgentName
from energy_trading.application.agents.portfolio_risk import PortfolioRiskAgent
from energy_trading.application.agents.trading_strategy import TradingStrategyAgent
from energy_trading.application.errors import InvalidRequestError
from energy_trading.application.orchestration.contract_completion import (
    ContractCompletionDecision,
    continue_to_ingestion,
)
from energy_trading.application.orchestration.forecasting_executor import (
    ParallelForecastingExecutionService,
)
from energy_trading.application.orchestration.parallel_ingestion_agent_failure import (
    ParallelIngestionAgentFailure,
)
from energy_trading.application.orchestration.parallel_ingestion_success_read import (
    ParallelIngestionSuccessReadPort,
)
from energy_trading.application.orchestration.regulatory_intelligence_result_read import (
    RegulatoryIntelligenceResultReadPort,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_continuation import (
    continue_to_proposals,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_execution import (
    RiskAndBidProposalExecutionService,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_handoff import (
    RiskAndBidProposalHandoff,
)
from energy_trading.application.orchestration.state import (
    WorkflowPhase,
    WorkflowState,
    WorkflowStatus,
)
from energy_trading.application.ports.dam_price_forecast_model import DAMPriceForecastModelRequest
from energy_trading.application.ports.trading_strategy_bid import TradingStrategyBidRequest
from energy_trading.domain.models.forecasting import PriceForecastPoint
from energy_trading.domain.models.observations import ConsumptionRecord, MarketPriceRecord
from energy_trading.domain.models.trading import BidSide, MarketBid
from energy_trading.domain.value_objects.money import EnergyPrice, MoneyAmount
from energy_trading.infrastructure.orchestration.forecasting_read_after_write_context import (
    InMemoryForecastingReadAfterWriteContext,
)
from energy_trading.infrastructure.orchestration.parallel_ingestion_context import (
    InMemoryParallelIngestionWorkflowContext,
)
from energy_trading.infrastructure.orchestration.regulatory_intelligence_context import (
    InMemoryRegulatoryIntelligenceWorkflowContext,
)
from energy_trading.ml.dam_price.previous_day_persistence import (
    PreviousDayPersistenceDAMPriceForecastModel,
)

_FIXTURE_PROPOSAL_LINE = (
    "Fixture proposal: SELL 5.0 MW | delivery 2026-10-01 16:00 UTC | limit 46.00 AMD/MWh"
)
_FIXTURE_BUY_LINE = (
    "Fixture proposal: BUY 2.0 MW | delivery 2026-10-01 16:00 UTC | limit 44.00 AMD/MWh"
)
_FIXTURE_COVERAGE_LINE = (
    "Synthetic purchase coverage: fixture-sale-obligation | 2 MWh over 1 h | 2 MW | "
    "2026-10-01 16:00–17:00 UTC | purchase ceiling 44.00 AMD/MWh"
    " | full coverage cost at hypothetical BUY limit 88.00 AMD"
)
_MATCHING_PURCHASE_CAP = _SyntheticPurchaseCap(
    obligation_id="fixture-sale-obligation",
    interval_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
    interval_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
    first_available_at=datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
    price=EnergyPrice(amount_per_mwh=Decimal("44.00"), currency="AMD"),
)


def test_walkthrough_cli_displays_the_default_handoff(capsys: pytest.CaptureFixture[str]) -> None:
    script = Path(__file__).resolve().parents[3] / "scripts" / "run_proposal_walkthrough.py"

    with patch("sys.argv", [str(script)]), patch("asyncio.run", wraps=asyncio.run) as run:
        run_path(str(script), run_name="__main__")

    run.assert_called_once()
    assert capsys.readouterr().out == (
        "Offline fixture workflow fixture-proposal-workflow: 1 proposal(s)\n"
        "Synthetic position margin: +6.00 AMD\n"
        f"{_FIXTURE_PROPOSAL_LINE}\n"
    )


def test_walkthrough_cli_displays_opt_in_coverage(capsys: pytest.CaptureFixture[str]) -> None:
    script = Path(__file__).resolve().parents[3] / "scripts" / "run_proposal_walkthrough.py"

    with (
        patch("sys.argv", [str(script), "--show-coverage"]),
        patch("asyncio.run", wraps=asyncio.run) as run,
    ):
        run_path(str(script), run_name="__main__")

    run.assert_called_once()
    assert capsys.readouterr().out == (
        "Offline fixture workflow fixture-proposal-workflow: 2 proposal(s)\n"
        "Synthetic position margin: +6.00 AMD\n"
        f"{_FIXTURE_PROPOSAL_LINE}\n"
        f"{_FIXTURE_BUY_LINE}\n"
        f"{_FIXTURE_COVERAGE_LINE}\n"
    )


@pytest.mark.parametrize("show_coverage", [False, True], ids=["default", "coverage"])
def test_decision_aware_cli_positive_uses_the_authorized_graph_result(
    show_coverage: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    invoke_graph = CompiledStateGraph.ainvoke
    graph_runs: list[tuple[WorkflowState, dict[str, object]]] = []

    async def observe_graph(
        graph: CompiledStateGraph[WorkflowState, None, WorkflowState, WorkflowState],
        state: WorkflowState,
    ) -> dict[str, object]:
        payload: dict[str, object] = await invoke_graph(graph, state)
        graph_runs.append((state, payload))
        return payload

    args = ["run_proposal_walkthrough.py", "--decision-aware", "positive"]
    if show_coverage:
        args.append("--show-coverage")
    with (
        patch("sys.argv", args),
        patch.object(
            walkthrough,
            "continue_to_ingestion",
            create=True,
            new_callable=AsyncMock,
            wraps=continue_to_ingestion,
        ) as gate,
        patch.object(CompiledStateGraph, "ainvoke", autospec=True, side_effect=observe_graph),
        patch.object(
            InMemoryRegulatoryIntelligenceWorkflowContext,
            "get_result",
            autospec=True,
            side_effect=InMemoryRegulatoryIntelligenceWorkflowContext.get_result,
        ) as regulatory_read,
        patch.object(
            walkthrough._FixtureIngestion,
            "execute",
            autospec=True,
            side_effect=walkthrough._FixtureIngestion.execute,
        ) as ingest,
    ):
        walkthrough._main()

    (gate_call,) = gate.await_args_list
    (contract_state,) = gate_call.args
    assert contract_state.phase is WorkflowPhase.CONTRACT
    assert contract_state.status is WorkflowStatus.RUNNING
    assert gate_call.kwargs["decision"] == ContractCompletionDecision(
        workflow_id=contract_state.workflow_id, outcome="positive"
    )
    commercial_result = gate_call.kwargs["commercial_result"]
    assert commercial_result.workflow_id == contract_state.workflow_id
    assert commercial_result.source_reference == "fixture-sale-obligation"
    assert commercial_result.committed_mwh == 2
    gate_read, proposal_read = regulatory_read.await_args_list
    assert gate_read == proposal_read
    assert gate_read.args[0] is gate_call.kwargs["regulatory_reader"]
    assert gate_read.kwargs == {"workflow_id": contract_state.workflow_id}
    (ingestion_input, ingestion_result), (forecast_input, _) = graph_runs
    assert ingestion_input == replace(contract_state, phase=WorkflowPhase.INGESTION)
    ingest.assert_awaited_once()
    assert forecast_input.phase is WorkflowPhase.FORECASTING
    assert forecast_input.status is WorkflowStatus.RUNNING
    assert asdict(forecast_input) == ingestion_result
    count = 2 if show_coverage else 1
    expected = (
        "CONTRACT decision: operator authorized ingestion.\n"
        f"Offline fixture workflow fixture-proposal-workflow: {count} proposal(s)\n"
        "Synthetic position margin: +6.00 AMD\n"
        f"{_FIXTURE_PROPOSAL_LINE}\n"
    )
    if show_coverage:
        expected += f"{_FIXTURE_BUY_LINE}\n{_FIXTURE_COVERAGE_LINE}\n"
    assert capsys.readouterr().out == expected


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ("negative", "CONTRACT stopped: the operator declined ingestion.\n"),
        (None, "CONTRACT stopped: the operator decision is missing.\n"),
    ],
    ids=["negative", "absent"],
)
def test_decision_aware_cli_explains_stop_before_ingestion(
    outcome: str | None, expected: str, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    args = ["run_proposal_walkthrough.py", "--show-coverage", "--decision-aware"]
    if outcome is not None:
        args.append(outcome)
    with (
        patch("sys.argv", args),
        patch.object(
            walkthrough,
            "continue_to_ingestion",
            create=True,
            new_callable=AsyncMock,
            wraps=continue_to_ingestion,
        ) as gate,
        patch.object(CompiledStateGraph, "ainvoke", autospec=True) as graph,
        patch.object(walkthrough._FixtureIngestion, "execute", autospec=True) as ingest,
        patch.object(PortfolioRiskAgent, "run", autospec=True) as assess,
        patch.object(TradingStrategyAgent, "run", autospec=True) as propose,
        patch.object(walkthrough, "_print_handoff", autospec=True) as render,
        patch.object(walkthrough, "_print_purchase_coverage", autospec=True) as render_coverage,
    ):
        walkthrough._main()

    (gate_call,) = gate.await_args_list
    decision = gate_call.kwargs["decision"]
    if outcome is None:
        assert decision is None
    else:
        assert decision == ContractCompletionDecision(
            workflow_id=gate_call.args[0].workflow_id, outcome="negative"
        )
    graph.assert_not_called()
    ingest.assert_not_called()
    assess.assert_not_called()
    propose.assert_not_called()
    render.assert_not_called()
    render_coverage.assert_not_called()
    assert capsys.readouterr().out == expected


def test_decision_aware_cli_rejects_an_invalid_decision(capsys: pytest.CaptureFixture[str]) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", "--decision-aware", "approve"]),
        pytest.raises(SystemExit) as error,
    ):
        walkthrough._main()

    assert error.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "invalid choice: 'approve'" in captured.err


@pytest.mark.parametrize("missing_evidence", ["regulatory", "commercial"])
def test_decision_aware_cli_keeps_evidence_failure_distinct_from_refusal(
    missing_evidence: str, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    evidence_failure = (
        patch.object(walkthrough._FixtureRegulatorySources, "infer", return_value=())
        if missing_evidence == "regulatory"
        else patch.object(walkthrough, "qualify_synthetic_sale", return_value=None)
    )
    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", "--decision-aware", "negative"]),
        evidence_failure,
        patch.object(CompiledStateGraph, "ainvoke", autospec=True) as graph,
        pytest.raises(InvalidRequestError, match="fixture evidence is incomplete"),
    ):
        walkthrough._main()

    graph.assert_not_called()
    assert capsys.readouterr().out == ""


async def test_walkthrough_uses_its_recorded_results_and_returns_the_exact_handoff() -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    invoke_graph = CompiledStateGraph.ainvoke
    graph_runs: list[tuple[WorkflowState, dict[str, object]]] = []
    handoffs: list[RiskAndBidProposalHandoff] = []

    async def observe_graph(
        graph: CompiledStateGraph[WorkflowState, None, WorkflowState, WorkflowState],
        state: WorkflowState,
    ) -> dict[str, object]:
        payload: dict[str, object] = await invoke_graph(graph, state)
        graph_runs.append((state, payload))
        return payload

    async def observe_continuation(
        state: WorkflowState,
        *,
        ingestion_reader: ParallelIngestionSuccessReadPort,
        regulatory_reader: RegulatoryIntelligenceResultReadPort,
        coordinator: RiskAndBidProposalExecutionService,
    ) -> RiskAndBidProposalHandoff:
        assert graph_runs[-1][1] == asdict(state)
        result = await continue_to_proposals(
            state,
            ingestion_reader=ingestion_reader,
            regulatory_reader=regulatory_reader,
            coordinator=coordinator,
        )
        handoffs.append(result)
        return result

    with (
        patch.object(
            CompiledStateGraph, "ainvoke", autospec=True, side_effect=observe_graph
        ) as graph_invoke,
        patch.object(
            walkthrough, "continue_to_proposals", side_effect=observe_continuation
        ) as continuation,
        patch.object(
            InMemoryParallelIngestionWorkflowContext,
            "record_success",
            autospec=True,
            side_effect=InMemoryParallelIngestionWorkflowContext.record_success,
        ) as ingestion_write,
        patch.object(
            InMemoryRegulatoryIntelligenceWorkflowContext,
            "record_result",
            autospec=True,
            side_effect=InMemoryRegulatoryIntelligenceWorkflowContext.record_result,
        ) as regulatory_write,
        patch.object(
            InMemoryForecastingReadAfterWriteContext,
            "record_success",
            autospec=True,
            side_effect=InMemoryForecastingReadAfterWriteContext.record_success,
        ) as forecast_write,
        patch.object(
            InMemoryForecastingReadAfterWriteContext,
            "get_success",
            autospec=True,
            side_effect=InMemoryForecastingReadAfterWriteContext.get_success,
        ) as forecast_read,
        patch.object(
            PortfolioRiskAgent, "run", autospec=True, side_effect=PortfolioRiskAgent.run
        ) as assess,
        patch.object(
            TradingStrategyAgent, "run", autospec=True, side_effect=TradingStrategyAgent.run
        ) as propose,
    ):
        handoff = await walkthrough.run_proposal_walkthrough()

    (ingestion_input, ingestion_result), (forecast_input, forecast_result) = graph_runs
    first_invoke, second_invoke = graph_invoke.await_args_list
    assert first_invoke.args[0] is second_invoke.args[0]
    assert ingestion_input.phase is WorkflowPhase.INGESTION
    assert ingestion_input.status is WorkflowStatus.RUNNING
    assert ingestion_result["phase"] is WorkflowPhase.FORECASTING
    assert ingestion_result["status"] is WorkflowStatus.RUNNING
    assert asdict(forecast_input) == ingestion_result

    (continuation_call,) = continuation.await_args_list
    (ingestion_call,) = ingestion_write.await_args_list
    (regulatory_call,) = regulatory_write.await_args_list
    (forecast_call,) = forecast_write.await_args_list
    (assessment_call,) = assess.await_args_list
    (bid_call,) = propose.await_args_list

    (state,) = continuation_call.args
    assert asdict(state) == forecast_result
    assert state.phase is WorkflowPhase.RISK_AND_BID
    assert state.status is WorkflowStatus.RUNNING
    assert state.workflow_id == handoff.workflow_id == "fixture-proposal-workflow"
    ingestion_context, workflow_id, ingestion = ingestion_call.args
    (regulatory_context,) = regulatory_call.args
    (forecast_context,) = forecast_call.args
    regulatory = regulatory_call.kwargs["result"]
    forecast = forecast_call.kwargs["success"]
    assert workflow_id == state.workflow_id
    assert regulatory_call.kwargs["state"].workflow_id == state.workflow_id
    assert forecast_call.kwargs["state"].workflow_id == state.workflow_id
    assert continuation_call.kwargs["ingestion_reader"] is ingestion_context
    assert continuation_call.kwargs["regulatory_reader"] is regulatory_context
    forecast_read.assert_awaited_once_with(forecast_context, workflow_id=state.workflow_id)

    risk_request = assessment_call.args[1]
    bid_request = bid_call.args[1]
    assert risk_request.workflow_id == bid_request.workflow_id == state.workflow_id
    assert risk_request.generation_availability is ingestion.generation_availability.records
    assert bid_request.generation_availability is ingestion.generation_availability.records
    assert risk_request.hydro_resources is ingestion.hydro_resources.records
    assert risk_request.regulatory_constraints is regulatory.constraints
    assert bid_request.regulatory_constraints is regulatory.constraints
    assert risk_request.forecasting_success is bid_request.forecasting_success is forecast
    assert handoff.forecasting_success is forecast
    assert bid_request.risk_assessment is handoff.risk_assessment
    assert handoff.risk_assessment.risk_score == 0.4
    assert len(handoff.bid_proposals) == 1
    assert handoff.bid_proposals[0].limit_price == EnergyPrice(
        amount_per_mwh=Decimal("46.00"), currency="AMD"
    )
    (returned_handoff,) = handoffs
    assert handoff is returned_handoff


async def test_walkthrough_observes_purchase_coverage_only_for_matching_strategy_evidence(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    position = walkthrough._synthetic_position()
    matching: list[walkthrough._PurchaseCoverageFinding | None] = []
    absent: list[walkthrough._PurchaseCoverageFinding | None] = []
    wrong_workflow: list[walkthrough._PurchaseCoverageFinding | None] = []

    matching_handoff = await walkthrough.run_proposal_walkthrough(
        strategy_position=position, observe_purchase_coverage=matching.append
    )
    absent_handoff = await walkthrough.run_proposal_walkthrough(
        purchase_cap=_MATCHING_PURCHASE_CAP, observe_purchase_coverage=absent.append
    )
    wrong_workflow_handoff = await walkthrough.run_proposal_walkthrough(
        strategy_position=replace(position, workflow_id="fixture-other-workflow"),
        purchase_cap=_MATCHING_PURCHASE_CAP,
        observe_purchase_coverage=wrong_workflow.append,
    )

    assert matching == [
        walkthrough._PurchaseCoverageFinding(
            obligation_id="fixture-sale-obligation",
            outstanding_purchase_mwh=Decimal("2"),
            interval_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
            interval_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
        )
    ]
    (finding,) = matching
    assert finding is not None
    assert finding.purchase_ceiling is None
    assert absent == [None]
    assert wrong_workflow == [None]

    for observations in (absent, wrong_workflow):
        (finding,) = observations
        walkthrough._print_purchase_coverage(finding)
        assert capsys.readouterr().out == "Synthetic purchase coverage: unavailable\n"

    for handoff in (absent_handoff, wrong_workflow_handoff):
        assert handoff.forecasting_success == matching_handoff.forecasting_success
        assert handoff.risk_assessment == matching_handoff.risk_assessment
        assert handoff.bid_proposals == matching_handoff.bid_proposals

    (dam_point,) = matching_handoff.forecasting_success.dam_price_forecast
    assert dam_point.price == EnergyPrice(amount_per_mwh=Decimal("42.00"), currency="AMD")
    assert matching_handoff.risk_assessment.expected_margin == MoneyAmount(
        amount=Decimal("6.00"), currency="AMD"
    )
    (proposal,) = matching_handoff.bid_proposals
    assert proposal.side is BidSide.SELL
    assert proposal.quantity_mw == 5.0
    assert proposal.limit_price == EnergyPrice(amount_per_mwh=Decimal("46.00"), currency="AMD")


@pytest.mark.parametrize(
    "purchase_cap",
    [
        pytest.param(None, id="absent"),
        pytest.param(
            replace(_MATCHING_PURCHASE_CAP, obligation_id="fixture-other-obligation"),
            id="obligation",
        ),
        pytest.param(
            replace(
                _MATCHING_PURCHASE_CAP, interval_start=datetime(2026, 10, 1, 16, 30, tzinfo=UTC)
            ),
            id="start",
        ),
        pytest.param(
            replace(_MATCHING_PURCHASE_CAP, interval_end=datetime(2026, 10, 1, 17, 30, tzinfo=UTC)),
            id="end",
        ),
        pytest.param(
            replace(
                _MATCHING_PURCHASE_CAP,
                price=EnergyPrice(
                    amount_per_mwh=_MATCHING_PURCHASE_CAP.price.amount_per_mwh, currency="USD"
                ),
            ),
            id="currency",
        ),
        pytest.param(
            replace(
                _MATCHING_PURCHASE_CAP,
                first_available_at=datetime(2026, 10, 1, 10, 30, 1, tzinfo=UTC),
            ),
            id="late",
        ),
    ],
)
async def test_walkthrough_reports_coverage_without_an_applicable_purchase_cap(
    purchase_cap: _SyntheticPurchaseCap | None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    observations: list[walkthrough._PurchaseCoverageFinding | None] = []
    handoff = await walkthrough.run_proposal_walkthrough(
        strategy_position=walkthrough._synthetic_position(),
        purchase_cap=purchase_cap,
        observe_purchase_coverage=observations.append,
    )

    assert observations == [
        walkthrough._PurchaseCoverageFinding(
            obligation_id="fixture-sale-obligation",
            outstanding_purchase_mwh=Decimal("2"),
            interval_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
            interval_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
            purchase_ceiling=None,
        )
    ]
    (finding,) = observations
    walkthrough._print_purchase_coverage(finding)
    assert capsys.readouterr().out == (
        "Synthetic purchase coverage: fixture-sale-obligation | 2 MWh over 1 h | 2 MW | "
        "2026-10-01 16:00–17:00 UTC | purchase ceiling undetermined"
        " | full coverage cost at hypothetical BUY limit undetermined\n"
    )
    (proposal,) = handoff.bid_proposals
    assert proposal.side is BidSide.SELL
    assert proposal.quantity_mw == 5.0
    assert proposal.limit_price == EnergyPrice(amount_per_mwh=Decimal("46.00"), currency="AMD")


@pytest.mark.parametrize(
    ("start_offset_minutes", "end_offset_minutes", "energy_mwh", "purchase_ceiling", "expected"),
    [
        (
            30,
            0,
            Decimal("2"),
            EnergyPrice(amount_per_mwh=Decimal("43.25"), currency="AMD"),
            "2 MWh over 0.5 h | 4 MW | 2026-10-01 16:30–17:00 UTC | purchase ceiling 43.25 AMD/MWh"
            " | full coverage cost at hypothetical BUY limit 86.50 AMD",
        ),
        (
            0,
            -30,
            Decimal("2"),
            None,
            "2 MWh over 0.5 h | 4 MW | 2026-10-01 16:00–16:30 UTC | purchase ceiling undetermined"
            " | full coverage cost at hypothetical BUY limit undetermined",
        ),
        (
            0,
            0,
            Decimal("3"),
            EnergyPrice(amount_per_mwh=Decimal("43.250"), currency="AMD"),
            "3 MWh over 1 h | 3 MW | 2026-10-01 16:00–17:00 UTC | purchase ceiling 43.25 AMD/MWh"
            " | full coverage cost at hypothetical BUY limit 129.75 AMD",
        ),
    ],
)
def test_purchase_coverage_rendering_uses_both_endpoints_and_outstanding_energy(
    start_offset_minutes: int,
    end_offset_minutes: int,
    energy_mwh: Decimal,
    purchase_ceiling: EnergyPrice | None,
    expected: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    finding = walkthrough._PurchaseCoverageFinding(
        obligation_id="fixture-sale-obligation",
        outstanding_purchase_mwh=energy_mwh,
        interval_start=datetime(2026, 10, 1, 16, tzinfo=UTC)
        + timedelta(minutes=start_offset_minutes),
        interval_end=datetime(2026, 10, 1, 17, tzinfo=UTC) + timedelta(minutes=end_offset_minutes),
        purchase_ceiling=purchase_ceiling,
    )

    walkthrough._print_purchase_coverage(finding)

    assert capsys.readouterr().out == (
        f"Synthetic purchase coverage: fixture-sale-obligation | {expected}\n"
    )


async def test_walkthrough_forecasts_load_from_the_exact_previous_day_observation() -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    plan = walkthrough._forecasting_plan()
    request = plan.consumer_load_request
    history = (
        ConsumptionRecord(
            consumer_id="fixture-consumer",
            timestamp=datetime(2026, 10, 1, 9, tzinfo=UTC),
            value_mw=5.0,
        ),
        ConsumptionRecord(
            consumer_id="fixture-consumer",
            timestamp=datetime(2026, 9, 30, 16, tzinfo=UTC),
            value_mw=3.0,
        ),
        ConsumptionRecord(
            consumer_id="fixture-consumer",
            timestamp=datetime(2026, 10, 1, 11, tzinfo=UTC),
            value_mw=99.0,
        ),
    )
    changed_history = (
        history[0],
        ConsumptionRecord(
            consumer_id=history[1].consumer_id, timestamp=history[1].timestamp, value_mw=7.0
        ),
        history[2],
    )
    plans = (
        replace(plan, consumer_load_request=replace(request, history=history)),
        replace(plan, consumer_load_request=replace(request, history=changed_history)),
    )
    with patch.object(walkthrough, "_forecasting_plan", side_effect=plans):
        handoff_a = await walkthrough.run_proposal_walkthrough()
        handoff_b = await walkthrough.run_proposal_walkthrough()

    (point_a,) = handoff_a.forecasting_success.consumer_load_forecast
    (point_b,) = handoff_b.forecasting_success.consumer_load_forecast
    for point in (point_a, point_b):
        assert point.consumer_id == "fixture-consumer"
        assert point.generated_at == datetime(2026, 10, 1, 10, tzinfo=UTC)
        assert point.target_timestamp == datetime(2026, 10, 1, 16, tzinfo=UTC)
    assert (point_a.value_mw, point_b.value_mw) == (3.0, 7.0)


async def test_walkthrough_forecasts_dam_price_from_the_exact_previous_day_observation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    plan = walkthrough._forecasting_plan()
    request = plan.dam_price_request
    lag_timestamp = datetime(2026, 9, 30, 16, tzinfo=UTC)
    target = datetime(2026, 10, 1, 16, tzinfo=UTC)
    recent_observation = MarketPriceRecord(
        market_id=request.market_id,
        timestamp=datetime(2026, 10, 1, 9, tzinfo=UTC),
        price=EnergyPrice(amount_per_mwh=Decimal("55.00"), currency="AMD"),
    )
    amounts = (Decimal("42.00"), Decimal("49.00"))
    plans = []
    for amount in amounts:
        lag_observation = MarketPriceRecord(
            market_id=request.market_id,
            timestamp=lag_timestamp,
            price=EnergyPrice(amount_per_mwh=amount, currency="AMD"),
        )
        dam_request = replace(request, history=(lag_observation, recent_observation))
        plans.append(replace(plan, dam_price_request=dam_request))

    position = walkthrough._synthetic_position()
    observations_a: list[walkthrough._PurchaseCoverageFinding | None] = []
    observations_b: list[walkthrough._PurchaseCoverageFinding | None] = []
    strategy_results: list[tuple[MarketBid, ...]] = []
    propose_bids = walkthrough._FixtureBidPort.propose_bids

    async def record_proposals(
        port: walkthrough._FixtureBidPort, *, request: TradingStrategyBidRequest
    ) -> tuple[MarketBid, ...]:
        proposals = await propose_bids(port, request=request)
        strategy_results.append(proposals)
        return proposals

    with (
        patch.object(walkthrough, "_forecasting_plan", side_effect=plans),
        patch.object(
            walkthrough._FixtureBidPort, "propose_bids", autospec=True, side_effect=record_proposals
        ),
    ):
        handoff_a = await walkthrough.run_proposal_walkthrough(
            strategy_position=position,
            purchase_cap=_MATCHING_PURCHASE_CAP,
            observe_purchase_coverage=observations_a.append,
        )
        handoff_b = await walkthrough.run_proposal_walkthrough(
            strategy_position=position,
            purchase_cap=_MATCHING_PURCHASE_CAP,
            observe_purchase_coverage=observations_b.append,
        )

    margins = ((Decimal("6.00"), "+6.00 AMD"), (Decimal("-8.00"), "-8.00 AMD"))
    cutoff = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
    for handoff, observations, amount, (margin, margin_text), proposals in zip(
        (handoff_a, handoff_b),
        (observations_a, observations_b),
        amounts,
        margins,
        strategy_results,
        strict=True,
    ):
        (finding,) = observations
        assert finding is not None
        assert finding.obligation_id == "fixture-sale-obligation"
        assert finding.outstanding_purchase_mwh == Decimal("2")
        assert finding.interval_start == target
        assert finding.interval_end == datetime(2026, 10, 1, 17, tzinfo=UTC)
        assert finding.purchase_ceiling is _MATCHING_PURCHASE_CAP.price

        (point,) = handoff.forecasting_success.dam_price_forecast
        assert point.price.amount_per_mwh == amount
        assert point.price.currency == "AMD"
        assert point.target_timestamp == target
        assert point.generated_at == datetime(2026, 10, 1, 10, tzinfo=UTC)
        assert handoff.risk_assessment.assessed_at == cutoff
        assert handoff.risk_assessment.expected_margin == MoneyAmount(amount=margin, currency="AMD")

        assert handoff.bid_proposals is proposals
        sell, buy = proposals
        assert handoff.bid_proposals[0] is sell
        assert handoff.bid_proposals[1] is buy
        assert sell.bid_id == "fixture-bid-proposal"
        assert buy.bid_id != sell.bid_id
        assert sell.side is BidSide.SELL
        assert buy.side is BidSide.BUY
        assert (sell.created_at, buy.created_at) == (cutoff, cutoff)
        assert (sell.delivery_timestamp, buy.delivery_timestamp) == (target, target)
        assert (sell.quantity_mw, buy.quantity_mw) == (5.0, 2.0)
        assert sell.limit_price == EnergyPrice(amount_per_mwh=Decimal("46.00"), currency="AMD")
        assert buy.limit_price == _MATCHING_PURCHASE_CAP.price

        walkthrough._print_handoff(handoff)
        walkthrough._print_purchase_coverage(finding)
        assert capsys.readouterr().out.splitlines() == [
            "Offline fixture workflow fixture-proposal-workflow: 2 proposal(s)",
            f"Synthetic position margin: {margin_text}",
            _FIXTURE_PROPOSAL_LINE,
            _FIXTURE_BUY_LINE,
            _FIXTURE_COVERAGE_LINE,
        ]

    assert strategy_results[0][1].bid_id == strategy_results[1][1].bid_id


async def test_walkthrough_proposes_coverage_without_an_observer_for_early_evidence() -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    available_at = datetime(2026, 10, 1, 10, 29, tzinfo=UTC)
    handoff = await walkthrough.run_proposal_walkthrough(
        strategy_position=replace(
            walkthrough._synthetic_position(), first_available_at=available_at
        ),
        purchase_cap=replace(_MATCHING_PURCHASE_CAP, first_available_at=available_at),
    )

    sell, buy = handoff.bid_proposals
    assert sell.side is BidSide.SELL
    assert buy.side is BidSide.BUY
    assert buy.created_at == datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
    assert buy.delivery_timestamp == datetime(2026, 10, 1, 16, tzinfo=UTC)
    assert buy.quantity_mw == 2.0
    assert buy.limit_price == _MATCHING_PURCHASE_CAP.price


@pytest.mark.parametrize(
    ("forecast_amount", "cap_amount", "energy_mwh", "coverage_cost"),
    [
        pytest.param("42.00", "43.00", "2", "86.00", id="different-cap"),
        pytest.param("45.00", "44.00", "2", "88.00", id="different-forecast"),
        pytest.param("42.00", "44.00", "3", "132.00", id="different-position-energy"),
    ],
)
async def test_walkthrough_reports_coverage_but_sells_only_outside_approved_cases(
    forecast_amount: str,
    cap_amount: str,
    energy_mwh: str,
    coverage_cost: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    plan = walkthrough._forecasting_plan()
    dam_request = plan.dam_price_request
    (lag_observation,) = dam_request.history
    forecast_price = EnergyPrice(amount_per_mwh=Decimal(forecast_amount), currency="AMD")
    updated_lag = MarketPriceRecord(
        market_id=lag_observation.market_id,
        timestamp=lag_observation.timestamp,
        price=forecast_price,
    )
    plan = replace(plan, dam_price_request=replace(dam_request, history=(updated_lag,)))
    cap = replace(
        _MATCHING_PURCHASE_CAP,
        price=EnergyPrice(amount_per_mwh=Decimal(cap_amount), currency="AMD"),
    )
    energy = Decimal(energy_mwh)
    position = replace(
        walkthrough._synthetic_position(), committed_mwh=energy, outstanding_purchase_mwh=energy
    )
    observations: list[walkthrough._PurchaseCoverageFinding | None] = []
    with patch.object(walkthrough, "_forecasting_plan", return_value=plan):
        handoff = await walkthrough.run_proposal_walkthrough(
            strategy_position=position,
            purchase_cap=cap,
            observe_purchase_coverage=observations.append,
        )

    (sell,) = handoff.bid_proposals
    assert sell.side is BidSide.SELL
    assert sell.bid_id == "fixture-bid-proposal"
    (point,) = handoff.forecasting_success.dam_price_forecast
    assert point.price == forecast_price
    (finding,) = observations
    assert finding is not None
    assert finding.obligation_id == position.obligation_id
    assert finding.interval_start == position.interval_start
    assert finding.interval_end == position.interval_end
    assert finding.outstanding_purchase_mwh == energy
    assert finding.purchase_ceiling is cap.price

    walkthrough._print_purchase_coverage(finding)
    assert capsys.readouterr().out == (
        f"Synthetic purchase coverage: fixture-sale-obligation | {energy_mwh} MWh over 1 h | "
        f"{energy_mwh} MW | 2026-10-01 16:00–17:00 UTC | purchase ceiling {cap_amount} AMD/MWh"
        f" | full coverage cost at hypothetical BUY limit {coverage_cost} AMD\n"
    )


async def test_walkthrough_omits_margin_for_the_wrong_assessed_portfolio(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    state = replace(walkthrough._initial_workflow_state(), portfolio_id="fixture-other-portfolio")
    with patch.object(walkthrough, "_initial_workflow_state", return_value=state):
        handoff = await walkthrough.run_proposal_walkthrough()

    assert handoff.portfolio_id == "fixture-other-portfolio"
    assert handoff.risk_assessment.expected_margin is None
    assert len(handoff.bid_proposals) == 1
    walkthrough._print_handoff(handoff)
    assert capsys.readouterr().out.splitlines()[1:] == [
        "Synthetic position margin: unavailable",
        _FIXTURE_PROPOSAL_LINE,
    ]


async def test_walkthrough_omits_margin_for_the_wrong_dam_forecast_interval() -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    forecast = PreviousDayPersistenceDAMPriceForecastModel.forecast
    shifted_target = datetime(2026, 10, 1, 17, tzinfo=UTC)

    async def shift_forecast_target(
        model: PreviousDayPersistenceDAMPriceForecastModel,
        *,
        request: DAMPriceForecastModelRequest,
    ) -> tuple[PriceForecastPoint, ...]:
        (point,) = await forecast(model, request=request)
        assert point.target_timestamp == datetime(2026, 10, 1, 16, tzinfo=UTC)
        return (
            PriceForecastPoint(
                forecast_run_id=point.forecast_run_id,
                market_id=point.market_id,
                generated_at=point.generated_at,
                target_timestamp=shifted_target,
                price=point.price,
            ),
        )

    with patch.object(
        PreviousDayPersistenceDAMPriceForecastModel,
        "forecast",
        autospec=True,
        side_effect=shift_forecast_target,
    ):
        handoff = await walkthrough.run_proposal_walkthrough()

    (point,) = handoff.forecasting_success.dam_price_forecast
    assert point.target_timestamp == shifted_target
    assert point.price == EnergyPrice(amount_per_mwh=Decimal("42.00"), currency="AMD")
    assert handoff.risk_assessment.expected_margin is None
    assert len(handoff.bid_proposals) == 1


async def test_walkthrough_omits_margin_when_evidence_first_arrives_after_cutoff() -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    position = replace(
        walkthrough._synthetic_position(),
        first_available_at=datetime(2026, 10, 1, 10, 30, 1, tzinfo=UTC),
    )
    with patch.object(walkthrough, "_synthetic_position", return_value=position):
        handoff = await walkthrough.run_proposal_walkthrough()

    assert handoff.risk_assessment.expected_margin is None
    assert len(handoff.bid_proposals) == 1


async def test_walkthrough_preserves_a_calculated_zero_margin(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    plan = walkthrough._forecasting_plan()
    request = plan.dam_price_request
    (lag_observation,) = request.history
    equal_price = MarketPriceRecord(
        market_id=lag_observation.market_id,
        timestamp=lag_observation.timestamp,
        price=EnergyPrice(amount_per_mwh=Decimal("45.00"), currency="AMD"),
    )
    with patch.object(
        walkthrough,
        "_forecasting_plan",
        return_value=replace(plan, dam_price_request=replace(request, history=(equal_price,))),
    ):
        handoff = await walkthrough.run_proposal_walkthrough()

    assert handoff.risk_assessment.expected_margin == MoneyAmount(
        amount=Decimal("0.00"), currency="AMD"
    )
    walkthrough._print_handoff(handoff)
    assert capsys.readouterr().out.splitlines()[1:] == [
        "Synthetic position margin: 0.00 AMD",
        _FIXTURE_PROPOSAL_LINE,
    ]


async def test_walkthrough_stops_on_graph_returned_ingestion_failure() -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    try:
        raise ParallelIngestionAgentFailure(AgentName.MARKET_MONITORING) from InvalidRequestError(
            "Fixture market request is invalid"
        )
    except ParallelIngestionAgentFailure as failure:
        group = ExceptionGroup("Fixture ingestion failed", [failure])

    invoke_graph = CompiledStateGraph.ainvoke
    graph_results: list[dict[str, object]] = []

    async def observe_graph(
        graph: CompiledStateGraph[WorkflowState, None, WorkflowState, WorkflowState],
        state: WorkflowState,
    ) -> dict[str, object]:
        payload: dict[str, object] = await invoke_graph(graph, state)
        graph_results.append(payload)
        return payload

    with (
        patch.object(
            CompiledStateGraph, "ainvoke", autospec=True, side_effect=observe_graph
        ) as invoke,
        patch.object(walkthrough._FixtureIngestion, "execute", autospec=True, side_effect=group),
        patch.object(
            InMemoryParallelIngestionWorkflowContext,
            "record_success",
            autospec=True,
            side_effect=InMemoryParallelIngestionWorkflowContext.record_success,
        ) as ingestion_write,
        patch.object(
            ParallelForecastingExecutionService,
            "execute",
            autospec=True,
            side_effect=ParallelForecastingExecutionService.execute,
        ) as forecast_execute,
        patch.object(
            walkthrough, "continue_to_proposals", wraps=continue_to_proposals
        ) as continuation,
        pytest.raises(InvalidRequestError) as caught,
    ):
        await walkthrough.run_proposal_walkthrough()

    invoke.assert_awaited_once()
    (ingestion_result,) = graph_results
    assert ingestion_result["phase"] is WorkflowPhase.INGESTION
    assert ingestion_result["status"] is WorkflowStatus.FAILED
    assert (
        caught.value.message
        == "Expected ingestion graph result forecasting/running, got ingestion/failed."
    )
    ingestion_write.assert_not_called()
    forecast_execute.assert_not_called()
    continuation.assert_not_called()
