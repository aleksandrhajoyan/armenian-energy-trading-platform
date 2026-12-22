"""Exercise the standalone caller with the real steps and continuation."""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal, Inexact, InvalidOperation, getcontext, localcontext
from fractions import Fraction
from functools import partial
from pathlib import Path
from runpy import run_path
from typing import Literal, cast
from unittest.mock import AsyncMock, patch

import pytest
from langgraph.graph.state import CompiledStateGraph
from scripts import run_proposal_walkthrough as walkthrough
from scripts.run_proposal_walkthrough import _SyntheticPurchaseCap

from energy_trading.application.agents import chief_orchestrator
from energy_trading.application.agents.base import AgentName
from energy_trading.application.agents.chief_orchestrator import (
    ChiefOrchestratorAgent,
    ChiefOrchestratorRequest,
    ChiefOrchestratorResult,
)
from energy_trading.application.agents.generation_availability import GenerationAvailabilityAgent
from energy_trading.application.agents.hydro_resources import HydroResourcesAgent
from energy_trading.application.agents.market_monitoring import (
    MarketMonitoringAgent,
    MarketMonitoringRequest,
    MarketMonitoringResult,
)
from energy_trading.application.agents.news_intelligence import NewsIntelligenceAgent
from energy_trading.application.agents.portfolio_risk import PortfolioRiskAgent
from energy_trading.application.agents.trading_strategy import TradingStrategyAgent
from energy_trading.application.agents.weather_and_renewable_forecast import (
    WeatherAndRenewableForecastAgent,
)
from energy_trading.application.errors import (
    DependencyUnavailableError,
    InvalidRequestError,
    ResourceNotFoundError,
)
from energy_trading.application.orchestration import graph as workflow_graph
from energy_trading.application.orchestration.contract_completion import (
    ContractCompletionDecision,
    continue_to_ingestion,
)
from energy_trading.application.orchestration.forecasting_agent_failure import (
    ForecastingAgentFailure,
)
from energy_trading.application.orchestration.forecasting_exception_group import (
    extract_forecasting_agent_failures,
)
from energy_trading.application.orchestration.forecasting_executor import (
    ParallelForecastingExecutionService,
)
from energy_trading.application.orchestration.forecasting_failure_runtime_handling import (
    ForecastingFailureRuntimeHandlingService,
)
from energy_trading.application.orchestration.forecasting_plan import ForecastingPlan
from energy_trading.application.orchestration.forecasting_success import ForecastingSuccess
from energy_trading.application.orchestration.graph import (
    build_workflow_graph,
    run_forecasting_graph,
    run_ingestion_graph,
)
from energy_trading.application.orchestration.parallel_ingestion import (
    ParallelIngestionPlan,
    ParallelIngestionSuccess,
)
from energy_trading.application.orchestration.parallel_ingestion_agent_failure import (
    ParallelIngestionAgentFailure,
)
from energy_trading.application.orchestration.parallel_ingestion_exception_group import (
    extract_parallel_ingestion_agent_failures,
)
from energy_trading.application.orchestration.parallel_ingestion_executor import (
    ConcurrentParallelIngestionExecutor,
)
from energy_trading.application.orchestration.parallel_ingestion_failure_runtime_handling import (
    ParallelIngestionFailureRuntimeHandlingService,
)
from energy_trading.application.orchestration.parallel_ingestion_success_read import (
    ParallelIngestionSuccessReadPort,
)
from energy_trading.application.orchestration.parallel_ingestion_transition import (
    advance_after_parallel_ingestion,
)
from energy_trading.application.orchestration.parallel_ingestion_workflow import (
    ParallelIngestionWorkflowStep,
)
from energy_trading.application.orchestration.regulatory_intelligence_result_read import (
    RegulatoryIntelligenceResultReadPort,
)
from energy_trading.application.orchestration.regulatory_intelligence_workflow_node import (
    RegulatoryIntelligenceWorkflowNodeAdapter,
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
from energy_trading.application.ports.structured_ingestion import (
    StructuredIngestionPort,
    StructuredIngestionResult,
)
from energy_trading.application.ports.trading_strategy_bid import TradingStrategyBidRequest
from energy_trading.application.pricing_and_sales import qualify_synthetic_sale
from energy_trading.domain.models.forecasting import LoadForecastPoint, PriceForecastPoint
from energy_trading.domain.models.ingestion import DiagnosticSeverity
from energy_trading.domain.models.observations import (
    ConsumptionRecord,
    GenerationAvailabilityRecord,
    GenerationStatus,
    HydroRecord,
    MarketPriceRecord,
)
from energy_trading.domain.models.pricing_and_sales import (
    PricingAndSalesResult,
    SyntheticSaleEvidence,
)
from energy_trading.domain.models.regulatory import RegulatoryConstraint
from energy_trading.domain.models.trading import BidSide, MarketBid, RiskAssessment
from energy_trading.domain.value_objects.money import EnergyPrice, MoneyAmount
from energy_trading.infrastructure.adapters.structured.csv.consumption import ConsumptionCsvAdapter
from energy_trading.infrastructure.orchestration.forecasting_read_after_write_context import (
    InMemoryForecastingReadAfterWriteContext,
)
from energy_trading.infrastructure.orchestration.parallel_ingestion_context import (
    InMemoryParallelIngestionWorkflowContext,
)
from energy_trading.infrastructure.orchestration.regulatory_intelligence_context import (
    InMemoryRegulatoryIntelligenceWorkflowContext,
)
from energy_trading.ml.consumer_load.previous_day_persistence import (
    PreviousDayPersistenceConsumerLoadForecastModel,
)
from energy_trading.ml.dam_price.previous_day_persistence import (
    PreviousDayPersistenceDAMPriceForecastModel,
)
from tests.unit.domain._factories import diagnostic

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
_FIXTURE_RECONCILIATION_LABEL = (
    "Synthetic demand reconciliation: fixture-consumer | confirmed sale fixture-sale-obligation"
    " | 2026-10-01T16:00Z to 2026-10-01T17:00Z"
)
_FIXTURE_RECONCILIATION_LINE = (
    f"{_FIXTURE_RECONCILIATION_LABEL} | forecast 3 MWh | committed 2 MWh | variance +1 MWh"
)
_RECONCILIATION_FLAG = "--print-reconciliation"
_MATCHING_PURCHASE_CAP = _SyntheticPurchaseCap(
    obligation_id="fixture-sale-obligation",
    interval_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
    interval_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
    first_available_at=datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
    price=EnergyPrice(amount_per_mwh=Decimal("44.00"), currency="AMD"),
)
_MATCHING_RELATIONSHIP = walkthrough._SyntheticConsumerSaleRelationship(
    workflow_id="fixture-proposal-workflow",
    portfolio_id="fixture-portfolio",
    seller_id="fixture-seller",
    consumer_id="fixture-consumer",
    obligation_id="fixture-sale-obligation",
    market_id="fixture-market",
    delivery_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
    delivery_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
    first_available_at=datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
    interval_average_active_power=True,
)


@pytest.mark.parametrize("mode", ["legacy", "positive"])
async def test_reconciliation_opt_in_reports_missing_relationship_after_success(mode: str) -> None:
    async def run(
        observer: Callable[[walkthrough._DemandReconciliationFinding | None], None] | None,
    ) -> RiskAndBidProposalHandoff | None:
        if mode == "legacy":
            return await walkthrough.run_proposal_walkthrough(observe_reconciliation=observer)
        return await walkthrough._execute_walkthrough(
            decision_outcome="positive",
            strategy_position=None,
            purchase_cap=None,
            observe_purchase_coverage=None,
            observe_reconciliation=observer,
        )

    default_handoff = await run(None)
    assert default_handoff is not None
    assert default_handoff.forecasting_success.consumer_load_forecast[0].value_mw == 3.0

    findings: list[walkthrough._DemandReconciliationFinding | None] = []
    requested_handoff = await run(findings.append)

    assert requested_handoff == default_handoff
    assert findings == [None]


@pytest.mark.parametrize(
    ("power", "energy", "variance"),
    [
        (0.0, "0", "-2"),
        (-0.0, "0", "-2"),
        (0.1, "0.1", "-1.9"),
        (1.0, "1", "-1"),
        (1.9999999999999998, "1.9999999999999998", "-2E-16"),
        (2.0, "2", "0"),
        (2.0000000000000004, "2.0000000000000004", "4E-16"),
        (3.0, "3", "1"),
        (7.0, "7", "5"),
    ],
)
def test_reconciliation_exact_numerical_matrix(power: float, energy: str, variance: str) -> None:
    actual_energy, actual_variance = walkthrough._calculate_demand_variance(
        average_power_mw=power,
        delivery_start=_MATCHING_RELATIONSHIP.delivery_start,
        delivery_end=_MATCHING_RELATIONSHIP.delivery_end,
        committed_sale_mwh=Decimal("2"),
    )
    assert isinstance(actual_energy, Decimal) and actual_energy == Decimal(energy)
    assert isinstance(actual_variance, Decimal) and actual_variance == Decimal(variance)
    for value in (actual_energy, actual_variance):
        if value.is_zero():
            assert value.as_tuple() == Decimal(0).as_tuple()


@pytest.mark.parametrize(
    "power", [float.fromhex("0x0.0000000000001p-1022"), float.fromhex("0x1.fffffffffffffp+1023")]
)
def test_reconciliation_extremes_are_independent_of_caller_context(power: float) -> None:
    with localcontext() as caller:
        caller.prec = 3
        caller.Emin = -1
        caller.Emax = 1
        caller.rounding = ROUND_DOWN
        caller.clamp = 1
        for signal in caller.traps:
            caller.traps[signal] = False
        caller.traps[Inexact] = True
        caller.flags[InvalidOperation] = True
        before = repr(caller)

        energy, variance = walkthrough._calculate_demand_variance(
            average_power_mw=power,
            delivery_start=_MATCHING_RELATIONSHIP.delivery_start,
            delivery_end=_MATCHING_RELATIONSHIP.delivery_end,
            committed_sale_mwh=Decimal("2"),
        )

        assert getcontext() is caller
        assert repr(caller) == before
        expected = Fraction(str(power))
        assert Fraction(energy) == expected
        assert Fraction(variance) == expected - 2


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"workflow_id": "other"}, id="workflow"),
        pytest.param({"portfolio_id": "other"}, id="portfolio"),
        pytest.param({"seller_id": "other"}, id="seller"),
        pytest.param({"consumer_id": "other"}, id="consumer"),
        pytest.param({"obligation_id": "other"}, id="obligation"),
        pytest.param({"market_id": "other"}, id="market"),
        pytest.param({"interval_average_active_power": False}, id="unsupported-interpretation"),
        pytest.param({"interval_average_active_power": None}, id="missing-interpretation"),
        pytest.param({"first_available_at": None}, id="missing-availability"),
        pytest.param(
            {"first_available_at": datetime(2026, 10, 1, 10, 30)}, id="naive-availability"
        ),
        pytest.param(
            {"first_available_at": datetime(2026, 10, 1, 10, 30, 0, 1, tzinfo=UTC)},
            id="after-original-cutoff",
        ),
        pytest.param({"delivery_start": datetime(2026, 10, 1, 16)}, id="naive-start"),
        pytest.param({"delivery_end": datetime(2026, 10, 1, 17)}, id="naive-end"),
        pytest.param({"delivery_start": datetime(2026, 10, 1, 15, tzinfo=UTC)}, id="wrong-start"),
        pytest.param({"delivery_end": datetime(2026, 10, 1, 18, tzinfo=UTC)}, id="wrong-end"),
        pytest.param({"delivery_end": datetime(2026, 10, 1, 16, tzinfo=UTC)}, id="zero-duration"),
        pytest.param({"delivery_end": datetime(2026, 10, 1, 15, tzinfo=UTC)}, id="reversed"),
        pytest.param({"delivery_end": datetime(2026, 10, 1, 16, 30, tzinfo=UTC)}, id="half-hour"),
        pytest.param(
            {"delivery_end": datetime(2026, 10, 1, 17, 0, 0, 1, tzinfo=UTC)}, id="hour-plus-us"
        ),
        pytest.param(
            {"delivery_end": datetime(2026, 10, 1, 16, 59, 59, 999999, tzinfo=UTC)},
            id="hour-minus-us",
        ),
        pytest.param(
            {
                "delivery_start": datetime(2026, 10, 1, 17, tzinfo=UTC),
                "delivery_end": datetime(2026, 10, 1, 18, tzinfo=UTC),
            },
            id="different-exact-hour",
        ),
    ],
)
async def test_reconciliation_rejects_ineligible_relationship(changes: dict[str, object]) -> None:
    findings: list[walkthrough._DemandReconciliationFinding | None] = []
    fields = asdict(_MATCHING_RELATIONSHIP)
    fields.update(changes)
    await walkthrough.run_proposal_walkthrough(
        relationships=(walkthrough._SyntheticConsumerSaleRelationship(**fields),),
        observe_reconciliation=findings.append,
    )
    assert findings == [None]


@pytest.mark.parametrize("conflicts", [False, True])
async def test_reconciliation_rejects_ambiguous_or_conflicting_relationships(
    conflicts: bool,
) -> None:
    relationship = _MATCHING_RELATIONSHIP
    other = replace(relationship, seller_id="other") if conflicts else relationship
    findings: list[walkthrough._DemandReconciliationFinding | None] = []
    await walkthrough.run_proposal_walkthrough(
        relationships=(relationship, other), observe_reconciliation=findings.append
    )
    assert findings == [None]


async def test_reconciliation_accepts_aware_offsets_and_reports_determined_zero(
    tmp_path: Path,
) -> None:
    path = tmp_path / "zero-variance.csv"
    _write_consumption_csv(path, "fixture-consumer,2026-09-30T16:00:00Z,2.0\n")
    offset = timezone(timedelta(hours=4))
    relationship = replace(
        _MATCHING_RELATIONSHIP,
        delivery_start=datetime(2026, 10, 1, 20, tzinfo=offset),
        delivery_end=datetime(2026, 10, 1, 21, tzinfo=offset),
        first_available_at=datetime(2026, 10, 1, 14, 15, tzinfo=offset),
    )
    findings: list[walkthrough._DemandReconciliationFinding | None] = []
    with patch.object(walkthrough, "_CONSUMPTION_HISTORY_PATH", path):
        handoff = await walkthrough.run_proposal_walkthrough(
            strategy_position=walkthrough._synthetic_position(),
            purchase_cap=_MATCHING_PURCHASE_CAP,
            relationships=(relationship,),
            observe_reconciliation=findings.append,
        )
    (finding,) = findings
    assert finding is not None
    assert finding.forecast_energy_mwh == Decimal("2")
    assert finding.signed_variance_mwh.as_tuple() == Decimal(0).as_tuple()
    assert tuple(bid.quantity_mw for bid in handoff.bid_proposals) == (5.0, 2.0)


@pytest.mark.parametrize(
    "case", ["missing", "consumer", "target", "duplicate", "late", "at-cutoff"]
)
async def test_reconciliation_requires_one_timely_matching_recorded_forecast(case: str) -> None:
    handoff = await walkthrough.run_proposal_walkthrough()
    forecast = handoff.forecasting_success
    (point,) = forecast.consumer_load_forecast
    cutoff = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
    points = {
        "missing": (),
        "consumer": (point.model_copy(update={"consumer_id": "other"}),),
        "target": (
            point.model_copy(
                update={"target_timestamp": point.target_timestamp + timedelta(hours=1)}
            ),
        ),
        "duplicate": (point, point),
        "late": (point.model_copy(update={"generated_at": cutoff + timedelta(microseconds=1)}),),
        "at-cutoff": (point.model_copy(update={"generated_at": cutoff}),),
    }[case]
    supplied = replace(
        handoff, forecasting_success=replace(forecast, consumer_load_forecast=points)
    )
    position = walkthrough._synthetic_position()
    finding = walkthrough._reconcile_consumer_demand(
        handoff=supplied,
        position=position,
        sale=walkthrough._qualify_fixture_sale(position),
        relationships=(_MATCHING_RELATIONSHIP,),
    )
    if case == "at-cutoff":
        assert finding is not None and finding.forecast is points[0]
    else:
        assert finding is None


@pytest.mark.parametrize(
    "case", ["late-confirmation", "same-auction", "wrong-commitment", "wrong-end"]
)
async def test_legacy_reconciliation_reuses_original_sale_qualification(case: str) -> None:
    findings: list[walkthrough._DemandReconciliationFinding | None] = []

    def qualify(
        *, evidence: SyntheticSaleEvidence, proposal_cutoff: datetime
    ) -> PricingAndSalesResult | None:
        assert proposal_cutoff == datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
        edits: dict[str, dict[str, object]] = {
            "late-confirmation": {"first_available_at": proposal_cutoff + timedelta(minutes=1)},
            "same-auction": {"source_kind": "same_auction_clearing"},
            "wrong-commitment": {"committed_mwh": 1.0},
            "wrong-end": {"delivery_end": evidence.delivery_end + timedelta(hours=1)},
        }
        altered = SyntheticSaleEvidence.model_validate(evidence.model_dump() | edits[case])
        return qualify_synthetic_sale(evidence=altered, proposal_cutoff=proposal_cutoff)

    with patch.object(walkthrough, "qualify_synthetic_sale", side_effect=qualify) as qualification:
        handoff = await walkthrough.run_proposal_walkthrough(
            relationships=(_MATCHING_RELATIONSHIP,), observe_reconciliation=findings.append
        )
    qualification.assert_called_once()
    assert findings == [None]
    assert [bid.side for bid in handoff.bid_proposals] == [BidSide.SELL]


@pytest.mark.parametrize("value", [-1.0, float("nan"), float("inf"), -float("inf")])
def test_reconciliation_leaves_invalid_load_to_canonical_validation(value: float) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="value_mw"):
        LoadForecastPoint(
            forecast_run_id="test-load",
            consumer_id=_MATCHING_RELATIONSHIP.consumer_id,
            generated_at=datetime(2026, 10, 1, 10, tzinfo=UTC),
            target_timestamp=_MATCHING_RELATIONSHIP.delivery_start,
            value_mw=value,
        )


async def test_reconciliation_does_no_work_without_an_observer() -> None:
    with (
        patch.object(walkthrough, "_reconcile_consumer_demand") as reconcile,
        patch.object(walkthrough, "qualify_synthetic_sale") as qualify,
    ):
        handoff = await walkthrough.run_proposal_walkthrough(
            relationships=(_MATCHING_RELATIONSHIP,)
        )
    reconcile.assert_not_called()
    qualify.assert_not_called()
    assert handoff.risk_assessment.expected_margin == MoneyAmount(
        amount=Decimal("6.00"), currency="AMD"
    )


async def test_reconciliation_does_not_reuse_relationships_or_forecasts_across_runs() -> None:
    findings: list[walkthrough._DemandReconciliationFinding | None] = []
    first = await walkthrough.run_proposal_walkthrough(
        relationships=(_MATCHING_RELATIONSHIP,), observe_reconciliation=findings.append
    )
    second = await walkthrough.run_proposal_walkthrough(observe_reconciliation=findings.append)
    third = await walkthrough.run_proposal_walkthrough(
        relationships=(_MATCHING_RELATIONSHIP,), observe_reconciliation=findings.append
    )
    first_finding, missing, third_finding = findings
    assert missing is None
    assert first_finding is not None and third_finding is not None
    assert first_finding.forecast is first.forecasting_success.consumer_load_forecast[0]
    assert third_finding.forecast is third.forecasting_success.consumer_load_forecast[0]
    assert second.forecasting_success is not first.forecasting_success
    assert third.forecasting_success is not first.forecasting_success


@pytest.mark.parametrize("mode", ["legacy", "positive"])
@pytest.mark.parametrize("cancelled", [False, True])
async def test_reconciliation_preserves_proposal_error_or_cancellation(
    mode: str, cancelled: bool
) -> None:
    error = (
        asyncio.CancelledError()
        if cancelled
        else ResourceNotFoundError("Fixture forecast read failed.")
    )
    with (
        patch.object(
            InMemoryForecastingReadAfterWriteContext,
            "get_success",
            autospec=True,
            side_effect=error,
        ) as read,
        patch.object(walkthrough, "_reconcile_consumer_demand") as reconcile,
        pytest.raises(type(error)) as caught,
    ):
        await walkthrough._execute_walkthrough(
            decision_outcome=None if mode == "legacy" else "positive",
            strategy_position=None,
            purchase_cap=None,
            observe_purchase_coverage=None,
            relationships=(_MATCHING_RELATIONSHIP,),
            observe_reconciliation=lambda _: None,
        )
    assert caught.value is error
    read.assert_awaited_once()
    reconcile.assert_not_called()


async def test_reconciliation_propagates_arithmetic_failure_without_notification() -> None:
    error = Inexact("Fixture arithmetic failed.")
    findings: list[walkthrough._DemandReconciliationFinding | None] = []
    with (
        patch.object(walkthrough, "_calculate_demand_variance", side_effect=error),
        pytest.raises(Inexact) as caught,
    ):
        await walkthrough.run_proposal_walkthrough(
            relationships=(_MATCHING_RELATIONSHIP,), observe_reconciliation=findings.append
        )
    assert caught.value is error
    assert findings == []


def _lagged_market_record(
    amount: str, *, market_id: str = "fixture-market", currency: str = "AMD"
) -> MarketPriceRecord:
    return MarketPriceRecord(
        market_id=market_id,
        timestamp=datetime(2026, 9, 30, 16, tzinfo=UTC),
        price=EnergyPrice(amount_per_mwh=Decimal(amount), currency=currency),
    )


@contextmanager
def _fixture_market_histories(*histories: tuple[MarketPriceRecord, ...]) -> Iterator[None]:
    build_snapshot = walkthrough._market_snapshot
    pending = iter(histories)

    def with_history(
        *, workflow_id: str, request: MarketMonitoringRequest
    ) -> walkthrough._SyntheticMarketSnapshot:
        return replace(
            build_snapshot(workflow_id=workflow_id, request=request), records=next(pending)
        )

    with patch.object(walkthrough, "_market_snapshot", side_effect=with_history):
        yield


@pytest.mark.parametrize("mode", ["positive", "legacy"])
async def test_walkthrough_uses_the_published_ingestion_executor(mode: str) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    with patch.object(
        ConcurrentParallelIngestionExecutor,
        "execute",
        autospec=True,
        side_effect=ConcurrentParallelIngestionExecutor.execute,
    ) as execute:
        if mode == "positive":
            handoff = await walkthrough._execute_walkthrough(
                decision_outcome="positive",
                strategy_position=None,
                purchase_cap=None,
                observe_purchase_coverage=None,
            )
        else:
            handoff = await walkthrough.run_proposal_walkthrough()

    assert handoff is not None
    execute.assert_awaited_once()


def test_walkthrough_cli_displays_the_default_handoff(capsys: pytest.CaptureFixture[str]) -> None:
    script = Path(__file__).resolve().parents[3] / "scripts" / "run_proposal_walkthrough.py"

    with (
        patch("sys.argv", [str(script)]),
        patch("asyncio.run", wraps=asyncio.run) as run,
        patch.object(ChiefOrchestratorAgent, "run", autospec=True) as chief_run,
    ):
        run_path(str(script), run_name="__main__")

    run.assert_called_once()
    chief_run.assert_not_awaited()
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
        patch.object(ChiefOrchestratorAgent, "run", autospec=True) as chief_run,
    ):
        run_path(str(script), run_name="__main__")

    run.assert_called_once()
    chief_run.assert_not_awaited()
    assert capsys.readouterr().out == (
        "Offline fixture workflow fixture-proposal-workflow: 2 proposal(s)\n"
        "Synthetic position margin: +6.00 AMD\n"
        f"{_FIXTURE_PROPOSAL_LINE}\n"
        f"{_FIXTURE_BUY_LINE}\n"
        f"{_FIXTURE_COVERAGE_LINE}\n"
    )


def test_reconciliation_cli_legacy_sell_only(capsys: pytest.CaptureFixture[str]) -> None:
    with patch("sys.argv", ["run_proposal_walkthrough.py", _RECONCILIATION_FLAG]):
        walkthrough._main()

    assert capsys.readouterr().out.splitlines() == [
        "Offline fixture workflow fixture-proposal-workflow: 1 proposal(s)",
        "Synthetic position margin: +6.00 AMD",
        _FIXTURE_PROPOSAL_LINE,
        _FIXTURE_RECONCILIATION_LINE,
    ]


@pytest.mark.parametrize(
    ("args", "positive", "coverage"),
    [
        ([_RECONCILIATION_FLAG, "--show-coverage"], False, True),
        (["--show-coverage", _RECONCILIATION_FLAG], False, True),
        (["--decision-aware", "positive", _RECONCILIATION_FLAG], True, False),
        ([_RECONCILIATION_FLAG, "--decision-aware=positive"], True, False),
        (["--d=positive", "--s", _RECONCILIATION_FLAG, _RECONCILIATION_FLAG], True, True),
        ([_RECONCILIATION_FLAG, "--show-coverage", "--decision-aware", "positive"], True, True),
    ],
)
def test_reconciliation_cli_success_preserves_execution(
    args: list[str], positive: bool, coverage: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    handoffs: list[RiskAndBidProposalHandoff] = []
    with ExitStack() as spies:
        spies.enter_context(patch("sys.argv", ["run_proposal_walkthrough.py", *args]))
        execute = spies.enter_context(
            patch.object(
                walkthrough, "_execute_walkthrough", wraps=walkthrough._execute_walkthrough
            )
        )
        proposal = _watch_async(
            spies,
            RiskAndBidProposalExecutionService,
            "execute",
            forward=_record_async_result(RiskAndBidProposalExecutionService.execute, handoffs),
        )
        ingest = _watch_async(spies, ConsumptionCsvAdapter, "ingest")
        read = _watch_async(spies, InMemoryForecastingReadAfterWriteContext, "get_success")
        qualify = spies.enter_context(
            patch.object(walkthrough, "qualify_synthetic_sale", wraps=qualify_synthetic_sale)
        )
        calculate = spies.enter_context(
            patch.object(
                walkthrough,
                "_calculate_demand_variance",
                wraps=walkthrough._calculate_demand_variance,
            )
        )
        render = spies.enter_context(
            patch.object(walkthrough, "_print_handoff", wraps=walkthrough._print_handoff)
        )
        walkthrough._main()

    execute.assert_awaited_once()
    (call,) = execute.await_args_list
    inputs = call.kwargs
    assert inputs["relationships"] == (_MATCHING_RELATIONSHIP,)
    assert (inputs["strategy_position"] is not None) is coverage
    assert (inputs["purchase_cap"] is not None) is coverage
    assert (inputs["observe_purchase_coverage"] is not None) is coverage
    ingest.assert_awaited_once()
    read.assert_awaited_once()
    proposal.assert_awaited_once()
    qualify.assert_called_once()
    (qualification,) = qualify.call_args_list
    assert qualification.kwargs["proposal_cutoff"] == datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
    calculate.assert_called_once()
    (render_call,) = render.call_args_list
    assert render_call.args[0] is handoffs[0]
    expected = ["CONTRACT decision: operator authorized ingestion."] if positive else []
    expected += [
        f"Offline fixture workflow fixture-proposal-workflow: {2 if coverage else 1} proposal(s)",
        "Synthetic position margin: +6.00 AMD",
        _FIXTURE_PROPOSAL_LINE,
    ]
    if coverage:
        expected.extend((_FIXTURE_BUY_LINE, _FIXTURE_COVERAGE_LINE))
    assert capsys.readouterr().out.splitlines() == [*expected, _FIXTURE_RECONCILIATION_LINE]


@pytest.mark.parametrize("args", [[], ["--d=positive", "--s"]])
def test_reconciliation_cli_disabled(args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", *args]),
        patch.object(walkthrough, "_SyntheticConsumerSaleRelationship") as relationship,
        patch.object(walkthrough, "_reconcile_consumer_demand") as reconcile,
        patch.object(
            walkthrough, "qualify_synthetic_sale", wraps=qualify_synthetic_sale
        ) as qualify,
    ):
        walkthrough._main()

    relationship.assert_not_called()
    reconcile.assert_not_called()
    assert qualify.call_count == bool(args)
    assert "Synthetic demand reconciliation" not in capsys.readouterr().out


@pytest.mark.parametrize("decision", [["--decision-aware", "negative"], ["--decision-aware"]])
@pytest.mark.parametrize("before", [True, False])
def test_reconciliation_cli_stops_before_ingestion(
    decision: list[str], before: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    display = [_RECONCILIATION_FLAG, "--show-coverage"]
    args = display + decision if before else decision + display[::-1]
    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", *args]),
        patch.object(ConcurrentParallelIngestionExecutor, "execute") as ingestion,
        patch.object(ConsumptionCsvAdapter, "ingest") as acquire,
        patch.object(RiskAndBidProposalExecutionService, "execute") as proposal,
        patch.object(walkthrough, "_reconcile_consumer_demand") as reconcile,
    ):
        walkthrough._main()

    ingestion.assert_not_called()
    acquire.assert_not_called()
    proposal.assert_not_called()
    reconcile.assert_not_called()
    message = (
        "the operator declined ingestion"
        if len(decision) == 2
        else "the operator decision is missing"
    )
    assert capsys.readouterr().out == f"CONTRACT stopped: {message}.\n"


@pytest.mark.parametrize(
    "args",
    [
        ["--p"],
        ["--print"],
        ["--print-reconciliation=yes"],
        [_RECONCILIATION_FLAG, "unexpected"],
        [_RECONCILIATION_FLAG, "--unknown"],
        [_RECONCILIATION_FLAG, "--p"],
        ["--", _RECONCILIATION_FLAG],
        ["--decision-aware", _RECONCILIATION_FLAG, "positive"],
    ],
)
def test_reconciliation_cli_invalid_grammar(
    args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", *args]),
        patch.dict("os.environ", {"COLUMNS": "80"}),
        patch.object(walkthrough, "_execute_walkthrough") as execute,
        pytest.raises(SystemExit) as error,
    ):
        walkthrough._main()

    assert error.value.code == 2
    execute.assert_not_called()
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(
        "usage: run_proposal_walkthrough.py [--show-coverage]\n"
        "                                   [--decision-aware [{positive,negative}]]\n"
    )
    assert "error: unrecognized arguments:" in captured.err


@pytest.mark.parametrize("notifications", [0, 1, 2])
def test_reconciliation_cli_observer_cardinality(
    notifications: int, capsys: pytest.CaptureFixture[str]
) -> None:
    handoff = asyncio.run(walkthrough.run_proposal_walkthrough())

    async def execute(
        *,
        observe_reconciliation: Callable[[walkthrough._DemandReconciliationFinding | None], None],
        **_unused: object,
    ) -> RiskAndBidProposalHandoff:
        for _ in range(notifications):
            observe_reconciliation(None)
        return handoff

    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", _RECONCILIATION_FLAG]),
        patch.object(walkthrough, "_execute_walkthrough", side_effect=execute),
    ):
        if notifications == 1:
            walkthrough._main()
        else:
            with pytest.raises(
                RuntimeError, match="Expected exactly one demand reconciliation observation"
            ):
                walkthrough._main()

    output = capsys.readouterr().out.splitlines()
    if notifications == 1:
        assert output == [
            "Offline fixture workflow fixture-proposal-workflow: 1 proposal(s)",
            "Synthetic position margin: +6.00 AMD",
            _FIXTURE_PROPOSAL_LINE,
            "Synthetic demand reconciliation: undetermined",
        ]
    else:
        assert output == []


@pytest.mark.parametrize(
    "error",
    [ResourceNotFoundError("fixture forecast read failed"), asyncio.CancelledError()],
)
def test_reconciliation_cli_propagates_execution_failures(
    error: BaseException, capsys: pytest.CaptureFixture[str]
) -> None:
    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", _RECONCILIATION_FLAG]),
        patch.object(
            InMemoryForecastingReadAfterWriteContext, "get_success", side_effect=error
        ) as read,
        patch.object(walkthrough, "_reconcile_consumer_demand") as reconcile,
        pytest.raises(type(error)) as raised,
    ):
        walkthrough._main()

    assert raised.value is error
    read.assert_awaited_once()
    reconcile.assert_not_called()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("power", "expected"),
    [
        (0.0, ("0", "-2")),
        (-0.0, ("0", "-2")),
        (0.1, ("0.1", "-1.9")),
        (1.0, ("1", "-1")),
        (2.0, ("2", "0")),
        (3.0, ("3", "+1")),
        (7.0, ("7", "+5")),
        (10.0, ("10", "+8")),
        (1.9999999999999998, ("1.9999999999999998", "-2E-16")),
        (2.0000000000000004, ("2.0000000000000004", "+4E-16")),
        (float.fromhex("0x0.0000000000001p-1022"), None),
        (float.fromhex("0x1.fffffffffffffp+1023"), None),
    ],
)
def test_reconciliation_cli_renders_exact_observed_values(
    power: float, expected: tuple[str, str] | None, capsys: pytest.CaptureFixture[str]
) -> None:
    start = datetime(2026, 10, 2, 9, tzinfo=timezone(timedelta(hours=4)))
    end = start + timedelta(hours=1)
    sale = PricingAndSalesResult(
        workflow_id="render-workflow",
        seller_id="render-seller",
        direction="SELL",
        committed_mwh=2.0,
        delivery_start=start,
        delivery_end=end,
        source_reference="render-obligation",
        first_available_at=start - timedelta(hours=6),
    )
    point = LoadForecastPoint(
        forecast_run_id="render-run",
        consumer_id="render-consumer",
        generated_at=start - timedelta(hours=6),
        target_timestamp=start,
        value_mw=0.0,
    )
    energy, variance = walkthrough._calculate_demand_variance(
        average_power_mw=power,
        delivery_start=start,
        delivery_end=end,
        committed_sale_mwh=Decimal("2.0"),
    )
    finding = walkthrough._DemandReconciliationFinding(
        sale=sale, forecast=point, forecast_energy_mwh=energy, signed_variance_mwh=variance
    )
    with localcontext() as caller:
        caller.prec = 2
        caller.Emin = -1
        caller.Emax = 1
        caller.rounding = ROUND_DOWN
        caller.capitals = 0
        caller.clamp = 1
        for signal in caller.traps:
            caller.traps[signal] = True
        caller.flags[InvalidOperation] = True
        before = repr(caller)
        walkthrough._print_demand_reconciliation(finding)
        assert getcontext() is caller and repr(caller) == before

    heading, obligation, delivery, forecast_text, committed, variance_text = (
        capsys.readouterr().out.strip().split(" | ")
    )
    assert heading == "Synthetic demand reconciliation: render-consumer"
    assert obligation == "confirmed sale render-obligation"
    assert delivery == "2026-10-02T05:00Z to 2026-10-02T06:00Z"
    assert committed == "committed 2 MWh"
    actual = (
        forecast_text.removeprefix("forecast ").removesuffix(" MWh"),
        variance_text.removeprefix("variance ").removesuffix(" MWh"),
    )
    if expected is None:
        assert "E" in actual[0]
        assert actual[1].startswith("+" if power > 2 else "-")
        assert len(actual[1]) > 300
        assert Fraction(Decimal(actual[0])) == Fraction(str(power))
        assert Fraction(Decimal(actual[1])) == Fraction(str(power)) - 2
    else:
        assert actual == expected


def _record_async_result[**P, T](
    operation: Callable[P, Awaitable[T]], results: list[T]
) -> Callable[P, Awaitable[T]]:
    async def record(*args: P.args, **kwargs: P.kwargs) -> T:
        result = await operation(*args, **kwargs)
        results.append(result)
        return result

    return record


@dataclass(frozen=True, slots=True)
class _IngestionBranch:
    name: AgentName
    field: str
    agent: type[
        WeatherAndRenewableForecastAgent
        | HydroResourcesAgent
        | GenerationAvailabilityAgent
        | NewsIntelligenceAgent
        | MarketMonitoringAgent
    ]
    source: type[
        walkthrough._FixtureWeatherSource
        | walkthrough._FixtureHydroSource
        | walkthrough._FixtureGenerationAvailabilitySource
        | walkthrough._FixtureNewsSource
        | walkthrough._FixtureMarketPriceSource
    ]
    scope: tuple[str, str] | None = None


_INGESTION_BRANCHES = (
    _IngestionBranch(
        AgentName.WEATHER_AND_RENEWABLE_FORECAST,
        "weather_and_renewable_forecast",
        WeatherAndRenewableForecastAgent,
        walkthrough._FixtureWeatherSource,
        ("location_id", "fixture-location"),
    ),
    _IngestionBranch(
        AgentName.HYDRO_RESOURCES,
        "hydro_resources",
        HydroResourcesAgent,
        walkthrough._FixtureHydroSource,
        ("resource_id", "fixture-hydro"),
    ),
    _IngestionBranch(
        AgentName.GENERATION_AVAILABILITY,
        "generation_availability",
        GenerationAvailabilityAgent,
        walkthrough._FixtureGenerationAvailabilitySource,
        ("asset_id", "fixture-asset"),
    ),
    _IngestionBranch(
        AgentName.NEWS_INTELLIGENCE,
        "news_intelligence",
        NewsIntelligenceAgent,
        walkthrough._FixtureNewsSource,
    ),
    _IngestionBranch(
        AgentName.MARKET_MONITORING,
        "market_monitoring",
        MarketMonitoringAgent,
        walkthrough._FixtureMarketPriceSource,
        ("market_id", "fixture-market"),
    ),
)


def _watch_async[**P, T](
    spies: ExitStack,
    owner: type[object],
    method: str,
    *,
    forward: Callable[P, Awaitable[T]] | None = None,
) -> AsyncMock:
    return cast(
        AsyncMock,
        spies.enter_context(
            patch.object(
                owner, method, autospec=True, side_effect=forward or getattr(owner, method)
            )
        ),
    )


def _watch_ingestion_branches(spies: ExitStack) -> list[AsyncMock]:
    return [
        _watch_async(spies, owner, method)
        for branch in _INGESTION_BRANCHES
        for owner, method in ((branch.agent, "run"), (branch.source, "fetch"))
    ]


class _GatedIngestionSources:
    def __init__(self) -> None:
        self.arrived = {branch.name: asyncio.Event() for branch in _INGESTION_BRANCHES}
        self.releases = {name: asyncio.Event() for name in self.arrived}
        self.completed: set[AgentName] = set()
        self.cancelled: set[AgentName] = set()

    def gate(
        self,
        name: AgentName,
        fetch: Callable[..., Awaitable[tuple[object, ...]]],
        *,
        error: Exception | None = None,
        cancellation_error: Exception | None = None,
    ) -> Callable[..., Awaitable[tuple[object, ...]]]:
        async def gated(*args: object, **kwargs: object) -> tuple[object, ...]:
            self.arrived[name].set()
            try:
                await self.releases[name].wait()
            except asyncio.CancelledError:
                self.cancelled.add(name)
                if cancellation_error is not None:
                    raise cancellation_error from None
                raise
            if error is not None:
                raise error
            records = await fetch(*args, **kwargs)
            self.completed.add(name)
            return records

        return gated

    async def run[T](self, operation: Awaitable[T], *, release: AgentName | None = None) -> T:
        async def wait_for_all_arrivals() -> None:
            for event in self.arrived.values():
                await event.wait()

        task = asyncio.ensure_future(operation)
        try:
            await asyncio.wait_for(wait_for_all_arrivals(), timeout=10)
            assert not task.done()
            assert not self.completed
            if release is None:
                for event in self.releases.values():
                    event.set()
            else:
                self.releases[release].set()
            return await asyncio.wait_for(task, timeout=10)
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("mode", ["positive", "legacy"])
async def test_walkthrough_runs_and_records_all_five_ingestion_branches(mode: str) -> None:
    gates = _GatedIngestionSources()
    prepared = replace(walkthrough._initial_workflow_state(), diagnostics=(diagnostic(),))
    step_results: list[WorkflowState] = []
    resolved_plans: list[ParallelIngestionPlan] = []
    aggregate_results: list[ParallelIngestionSuccess] = []
    recorded_reads: list[ParallelIngestionSuccess] = []
    assessments: list[RiskAssessment] = []
    handoffs: list[RiskAndBidProposalHandoff] = []
    source_returns: dict[AgentName, list[tuple[object, ...]]] = {}
    agent_returns: dict[AgentName, list[object]] = {}
    fetches: dict[AgentName, AsyncMock] = {}
    agents: dict[AgentName, AsyncMock] = {}
    evidence_events: list[str] = []

    async def record_evidence(
        context: InMemoryParallelIngestionWorkflowContext,
        workflow_id: str,
        success: ParallelIngestionSuccess,
    ) -> None:
        evidence_events.append("record ingestion")
        await record_success(context, workflow_id, success)

    record_success = InMemoryParallelIngestionWorkflowContext.record_success
    get_success = InMemoryParallelIngestionWorkflowContext.get_success
    run_forecast = ParallelForecastingExecutionService.execute

    async def read_evidence(
        context: InMemoryParallelIngestionWorkflowContext, *, workflow_id: str
    ) -> ParallelIngestionSuccess:
        evidence_events.append("read ingestion")
        return await get_success(context, workflow_id=workflow_id)

    async def forecast_from_plan(
        executor: ParallelForecastingExecutionService, *, plan: ForecastingPlan
    ) -> ForecastingSuccess:
        evidence_events.append("execute forecasting")
        return await run_forecast(executor, plan=plan)

    with ExitStack() as spies:
        spies.enter_context(
            patch.object(walkthrough, "_initial_workflow_state", return_value=prepared)
        )
        for branch in _INGESTION_BRANCHES:
            records = source_returns.setdefault(branch.name, [])
            results = agent_returns.setdefault(branch.name, [])
            fetch = gates.gate(branch.name, branch.source.fetch)
            fetches[branch.name] = _watch_async(
                spies, branch.source, "fetch", forward=_record_async_result(fetch, records)
            )
            run: Callable[..., Awaitable[object]] = branch.agent.run
            agents[branch.name] = _watch_async(
                spies,
                branch.agent,
                "run",
                forward=_record_async_result(run, results),
            )
        compiled = spies.enter_context(
            patch.object(walkthrough, "build_workflow_graph", wraps=build_workflow_graph)
        )
        invoke = _watch_async(spies, CompiledStateGraph, "ainvoke")
        chief = _watch_async(spies, ChiefOrchestratorAgent, "run")
        regulatory = _watch_async(spies, RegulatoryIntelligenceWorkflowNodeAdapter, "run")
        regulatory_write = _watch_async(
            spies, InMemoryRegulatoryIntelligenceWorkflowContext, "record_result"
        )
        regulatory_read = _watch_async(
            spies, InMemoryRegulatoryIntelligenceWorkflowContext, "get_result"
        )
        step = _watch_async(
            spies,
            ParallelIngestionWorkflowStep,
            "run",
            forward=_record_async_result(ParallelIngestionWorkflowStep.run, step_results),
        )
        resolve = _watch_async(
            spies,
            InMemoryParallelIngestionWorkflowContext,
            "resolve_plan",
            forward=_record_async_result(
                InMemoryParallelIngestionWorkflowContext.resolve_plan, resolved_plans
            ),
        )
        execute = _watch_async(
            spies,
            ConcurrentParallelIngestionExecutor,
            "execute",
            forward=_record_async_result(
                ConcurrentParallelIngestionExecutor.execute, aggregate_results
            ),
        )
        write = _watch_async(
            spies,
            InMemoryParallelIngestionWorkflowContext,
            "record_success",
            forward=record_evidence,
        )
        read = _watch_async(
            spies,
            InMemoryParallelIngestionWorkflowContext,
            "get_success",
            forward=_record_async_result(read_evidence, recorded_reads),
        )
        transition = spies.enter_context(
            patch.object(
                workflow_graph,
                "advance_after_parallel_ingestion",
                wraps=advance_after_parallel_ingestion,
            )
        )
        forecast = _watch_async(
            spies, ParallelForecastingExecutionService, "execute", forward=forecast_from_plan
        )
        forecast_read = _watch_async(spies, InMemoryForecastingReadAfterWriteContext, "get_success")
        assess = _watch_async(
            spies,
            PortfolioRiskAgent,
            "run",
            forward=_record_async_result(PortfolioRiskAgent.run, assessments),
        )
        propose = _watch_async(spies, TradingStrategyAgent, "run")
        _watch_async(
            spies,
            RiskAndBidProposalExecutionService,
            "execute",
            forward=_record_async_result(RiskAndBidProposalExecutionService.execute, handoffs),
        )
        if mode == "positive":
            result = await gates.run(
                walkthrough._execute_walkthrough(
                    decision_outcome="positive",
                    strategy_position=None,
                    purchase_cap=None,
                    observe_purchase_coverage=None,
                )
            )
        else:
            result = await gates.run(walkthrough.run_proposal_walkthrough())

    assert result is not None
    assert gates.completed == set(gates.arrived)
    assert gates.cancelled == set()
    compiled.assert_called_once()
    regulatory.assert_awaited_once()
    if mode == "positive":
        chief.assert_awaited_once()
    else:
        chief.assert_not_awaited()
    ingestion_call, forecasting_call = invoke.await_args_list
    assert ingestion_call.args[0] is forecasting_call.args[0]
    assert ingestion_call.args[1].phase is WorkflowPhase.INGESTION
    assert forecasting_call.args[1].phase is WorkflowPhase.FORECASTING
    assert forecasting_call.args[1].status is WorkflowStatus.RUNNING
    (step_call,) = step.await_args_list
    (step_result,) = step_results
    assert step_result is step_call.args[1]
    assert step_result == ingestion_call.args[1] == replace(prepared, phase=WorkflowPhase.INGESTION)
    assert forecasting_call.args[1] == replace(prepared, phase=WorkflowPhase.FORECASTING)
    assert forecasting_call.args[1].diagnostics[0] is prepared.diagnostics[0]
    transition.assert_called_once_with(step_result)
    (execute_call,) = execute.await_args_list
    (plan,) = resolved_plans
    assert execute_call.args[1] is plan
    (resolve_call,) = resolve.await_args_list
    workflow_id = result.workflow_id
    context = resolve_call.args[0]
    assert resolve_call.args[1] == workflow_id
    (aggregate,) = aggregate_results
    write.assert_awaited_once_with(context, workflow_id, aggregate)
    (write_call,) = write.await_args_list
    assert write_call.args[2] is aggregate
    assert read.await_count == 2
    for evidence_call in read.await_args_list:
        assert evidence_call.args == (context,)
        assert evidence_call.kwargs == {"workflow_id": workflow_id}
    first_read, second_read = recorded_reads
    assert first_read is second_read is aggregate
    assert evidence_events == [
        "record ingestion",
        "read ingestion",
        "execute forecasting",
        "read ingestion",
    ]
    for branch in _INGESTION_BRANCHES:
        (agent_call,) = agents[branch.name].await_args_list
        (fetch_call,) = fetches[branch.name].await_args_list
        assert agent_call.args[1] is getattr(plan, branch.field)
        expected: dict[str, object] = {
            "horizon_start": datetime(2026, 10, 1, 9, tzinfo=UTC),
            "horizon_end": datetime(2026, 10, 2, tzinfo=UTC),
        }
        if branch.name is AgentName.MARKET_MONITORING:
            expected.update(
                horizon_start=datetime(2026, 9, 30, 15, tzinfo=UTC),
                horizon_end=datetime(2026, 9, 30, 17, tzinfo=UTC),
            )
        if branch.scope is not None:
            scope, value = branch.scope
            expected[scope] = value
        assert fetch_call.kwargs == expected
        (returned_records,) = source_returns[branch.name]
        (agent_result,) = agent_returns[branch.name]
        branch_result = getattr(aggregate, branch.field)
        assert branch_result.records is returned_records
        assert branch_result is agent_result

    assert aggregate.weather_and_renewable_forecast.records == ()
    assert aggregate.news_intelligence.records == ()
    assert aggregate.market_monitoring.records == (_lagged_market_record("42.00"),)
    assert aggregate.hydro_resources.records == (
        HydroRecord(
            resource_id="fixture-hydro",
            timestamp=datetime(2026, 10, 1, 9, tzinfo=UTC),
            available_generation_mw=4.0,
        ),
    )
    assert aggregate.generation_availability.records == (
        GenerationAvailabilityRecord(
            asset_id="fixture-asset",
            timestamp=datetime(2026, 10, 1, 9, tzinfo=UTC),
            status=GenerationStatus.AVAILABLE,
            available_capacity_mw=10.0,
        ),
    )
    (forecast_call,) = forecast.await_args_list
    forecast_plan = forecast_call.kwargs["plan"]
    assert forecast_plan.consumer_load_request.history == (
        ConsumptionRecord(
            consumer_id="fixture-consumer",
            timestamp=datetime(2026, 9, 30, 16, tzinfo=UTC),
            value_mw=3.0,
        ),
    )
    assert forecast_plan.dam_price_request.history is aggregate.market_monitoring.records
    for request in (forecast_plan.consumer_load_request, forecast_plan.dam_price_request):
        assert request.generated_at == datetime(2026, 10, 1, 10, tzinfo=UTC)
        assert request.target_timestamps == (datetime(2026, 10, 1, 16, tzinfo=UTC),)

    (regulatory_call,) = regulatory_write.await_args_list
    assert regulatory_call.kwargs["state"].workflow_id == workflow_id
    regulatory_reads = regulatory_read.await_args_list
    assert len(regulatory_reads) == (2 if mode == "positive" else 1)
    for read_call in regulatory_reads:
        assert read_call.args[0] is regulatory_call.args[0]
        assert read_call.kwargs == {"workflow_id": workflow_id}
    constraints = regulatory_call.kwargs["result"].constraints
    (risk_call,) = assess.await_args_list
    (strategy_call,) = propose.await_args_list
    risk = risk_call.args[1]
    strategy = strategy_call.args[1]
    assert risk.hydro_resources is aggregate.hydro_resources.records
    assert (
        risk.generation_availability
        is strategy.generation_availability
        is aggregate.generation_availability.records
    )
    assert risk.regulatory_constraints is strategy.regulatory_constraints is constraints
    (forecast_read_call,) = forecast_read.await_args_list
    assert forecast_read_call.kwargs == {"workflow_id": workflow_id}
    assert result.forecasting_success is risk.forecasting_success is strategy.forecasting_success
    (assessment,) = assessments
    assert result.risk_assessment is strategy.risk_assessment is assessment
    (handoff,) = handoffs
    assert result is handoff


def test_decision_aware_cli_invokes_the_published_chief() -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    chief_results: list[ChiefOrchestratorResult] = []
    ingestion_results: list[WorkflowState] = []
    forecast_results: list[WorkflowState] = []
    handoffs: list[RiskAndBidProposalHandoff] = []
    assessments: list[RiskAssessment] = []
    forecasts: list[ForecastingSuccess] = []
    walkthrough_results: list[RiskAndBidProposalHandoff | None] = []
    sales: list[PricingAndSalesResult | None] = []
    decisions: list[ContractCompletionDecision] = []

    def qualify(
        *, evidence: SyntheticSaleEvidence, proposal_cutoff: datetime
    ) -> PricingAndSalesResult | None:
        result = qualify_synthetic_sale(evidence=evidence, proposal_cutoff=proposal_cutoff)
        sales.append(result)
        return result

    def decide(
        *, workflow_id: str, outcome: Literal["positive", "negative"]
    ) -> ContractCompletionDecision:
        decision = ContractCompletionDecision(workflow_id=workflow_id, outcome=outcome)
        decisions.append(decision)
        return decision

    args = ["run_proposal_walkthrough.py", "--decision-aware", "positive", "--show-coverage"]
    with ExitStack() as spies:
        spies.enter_context(patch("sys.argv", args))
        construct = spies.enter_context(
            patch.object(walkthrough, "ChiefOrchestratorAgent", wraps=ChiefOrchestratorAgent)
        )
        qualification = spies.enter_context(
            patch.object(walkthrough, "qualify_synthetic_sale", side_effect=qualify)
        )
        spies.enter_context(
            patch.object(walkthrough, "ContractCompletionDecision", side_effect=decide)
        )
        compile_graph = spies.enter_context(
            patch.object(walkthrough, "build_workflow_graph", wraps=build_workflow_graph)
        )
        prepare_regulatory = spies.enter_context(
            patch.object(
                RegulatoryIntelligenceWorkflowNodeAdapter,
                "run",
                autospec=True,
                side_effect=RegulatoryIntelligenceWorkflowNodeAdapter.run,
            )
        )
        record_regulatory = spies.enter_context(
            patch.object(
                InMemoryRegulatoryIntelligenceWorkflowContext,
                "record_result",
                autospec=True,
                side_effect=InMemoryRegulatoryIntelligenceWorkflowContext.record_result,
            )
        )
        read_regulatory = spies.enter_context(
            patch.object(
                InMemoryRegulatoryIntelligenceWorkflowContext,
                "get_result",
                autospec=True,
                side_effect=InMemoryRegulatoryIntelligenceWorkflowContext.get_result,
            )
        )
        chief_run = spies.enter_context(
            patch.object(
                ChiefOrchestratorAgent,
                "run",
                autospec=True,
                side_effect=_record_async_result(ChiefOrchestratorAgent.run, chief_results),
            )
        )
        ingestion_graph = spies.enter_context(
            patch.object(
                walkthrough,
                "run_ingestion_graph",
                side_effect=_record_async_result(run_ingestion_graph, ingestion_results),
            )
        )
        forecasting_graph = spies.enter_context(
            patch.object(
                walkthrough,
                "run_forecasting_graph",
                side_effect=_record_async_result(run_forecasting_graph, forecast_results),
            )
        )
        invoke = spies.enter_context(
            patch.object(
                CompiledStateGraph,
                "ainvoke",
                autospec=True,
                side_effect=CompiledStateGraph.ainvoke,
            )
        )
        ingestion_execute = spies.enter_context(
            patch.object(
                ConcurrentParallelIngestionExecutor,
                "execute",
                autospec=True,
                side_effect=ConcurrentParallelIngestionExecutor.execute,
            )
        )
        forecast_execute = spies.enter_context(
            patch.object(
                ParallelForecastingExecutionService,
                "execute",
                autospec=True,
                side_effect=ParallelForecastingExecutionService.execute,
            )
        )
        continuation = spies.enter_context(
            patch.object(
                chief_orchestrator,
                "continue_to_proposals",
                wraps=continue_to_proposals,
            )
        )
        read_ingestion = spies.enter_context(
            patch.object(
                InMemoryParallelIngestionWorkflowContext,
                "get_success",
                autospec=True,
                side_effect=InMemoryParallelIngestionWorkflowContext.get_success,
            )
        )
        read_forecast = spies.enter_context(
            patch.object(
                InMemoryForecastingReadAfterWriteContext,
                "get_success",
                autospec=True,
                side_effect=_record_async_result(
                    InMemoryForecastingReadAfterWriteContext.get_success, forecasts
                ),
            )
        )
        write_forecast = spies.enter_context(
            patch.object(
                InMemoryForecastingReadAfterWriteContext,
                "record_success",
                autospec=True,
                side_effect=InMemoryForecastingReadAfterWriteContext.record_success,
            )
        )
        execute_proposals = spies.enter_context(
            patch.object(
                RiskAndBidProposalExecutionService,
                "execute",
                autospec=True,
                side_effect=_record_async_result(
                    RiskAndBidProposalExecutionService.execute, handoffs
                ),
            )
        )
        assess = spies.enter_context(
            patch.object(
                PortfolioRiskAgent,
                "run",
                autospec=True,
                side_effect=_record_async_result(PortfolioRiskAgent.run, assessments),
            )
        )
        propose = spies.enter_context(
            patch.object(
                TradingStrategyAgent,
                "run",
                autospec=True,
                side_effect=TradingStrategyAgent.run,
            )
        )
        execute_walkthrough = spies.enter_context(
            patch.object(
                walkthrough,
                "_execute_walkthrough",
                side_effect=_record_async_result(
                    walkthrough._execute_walkthrough, walkthrough_results
                ),
            )
        )
        render = spies.enter_context(
            patch.object(walkthrough, "_print_handoff", wraps=walkthrough._print_handoff)
        )
        render_coverage = spies.enter_context(
            patch.object(
                walkthrough,
                "_print_purchase_coverage",
                wraps=walkthrough._print_purchase_coverage,
            )
        )
        walkthrough._main()

    construct.assert_called_once()
    compile_graph.assert_called_once()
    prepare_regulatory.assert_awaited_once()
    record_regulatory.assert_awaited_once()
    qualification.assert_called_once()
    assert qualification.call_args.kwargs["proposal_cutoff"] == datetime(
        2026, 10, 1, 10, 30, tzinfo=UTC
    )
    chief_run.assert_awaited_once()
    (chief_call,) = chief_run.await_args_list
    (preparation_call,) = prepare_regulatory.await_args_list
    (regulatory_write,) = record_regulatory.await_args_list
    request: ChiefOrchestratorRequest = chief_call.args[1]
    (sale,) = sales
    (decision,) = decisions
    assert request.state is preparation_call.args[1]
    assert request.state is regulatory_write.kwargs["state"]
    assert request.commercial_result is sale
    assert request.decision is decision

    (ingestion_state,) = ingestion_results
    (forecast_state,) = forecast_results
    (ingestion_call,) = ingestion_graph.await_args_list
    (forecasting_call,) = forecasting_graph.await_args_list
    graph, ingestion_entry = ingestion_call.args
    assert ingestion_entry == replace(request.state, phase=WorkflowPhase.INGESTION)
    assert forecasting_call.args[0] is graph
    assert forecasting_call.args[1] is ingestion_state
    bound = construct.call_args.kwargs["run_ingestion"]
    assert isinstance(bound, partial)
    assert bound.func is ingestion_graph
    assert bound.args == (graph,)
    first_graph_call, second_graph_call = invoke.await_args_list
    assert first_graph_call.args[0] is second_graph_call.args[0] is graph
    assert first_graph_call.args[1] is ingestion_entry
    assert second_graph_call.args[1] is ingestion_state
    ingestion_execute.assert_awaited_once()
    forecast_execute.assert_awaited_once()

    (continuation_call,) = continuation.await_args_list
    assert continuation_call.args[0] is forecast_state
    workflow_id = request.state.workflow_id
    regulatory_context = regulatory_write.args[0]
    assert construct.call_args.kwargs["regulatory_reader"] is regulatory_context
    gate_read, proposal_read = read_regulatory.await_args_list
    for call in (gate_read, proposal_read):
        assert call.args[0] is regulatory_context
        assert call.kwargs == {"workflow_id": workflow_id}
    preparation_read, proposal_read = read_ingestion.await_args_list
    for call in (preparation_read, proposal_read):
        assert call.args == (construct.call_args.kwargs["ingestion_reader"],)
        assert call.kwargs == {"workflow_id": workflow_id}
    (forecast_write,) = write_forecast.await_args_list
    read_forecast.assert_awaited_once_with(forecast_write.args[0], workflow_id=workflow_id)
    (proposal_call,) = execute_proposals.await_args_list
    assert proposal_call.args[0] is construct.call_args.kwargs["proposal_execution"]
    (assessment_call,) = assess.await_args_list
    (strategy_call,) = propose.await_args_list
    risk_request = assessment_call.args[1]
    strategy_request = strategy_call.args[1]
    (handoff,) = handoffs
    (result,) = chief_results
    (forecast,) = forecasts
    (assessment,) = assessments
    assert forecast is forecast_write.kwargs["success"]
    assert risk_request.forecasting_success is strategy_request.forecasting_success is forecast
    assert handoff.forecasting_success is forecast
    assert handoff.risk_assessment is strategy_request.risk_assessment is assessment
    assert result.state is forecast_state
    assert (result.state.phase, result.state.status) == (
        WorkflowPhase.RISK_AND_BID,
        WorkflowStatus.RUNNING,
    )
    assert result.proposal_handoff is handoff
    (returned_handoff,) = walkthrough_results
    assert returned_handoff is handoff
    render.assert_called_once()
    assert render.call_args.args[0] is handoff
    render_coverage.assert_called_once()
    observer = execute_walkthrough.call_args.kwargs["observe_purchase_coverage"]
    (finding,) = observer.__self__
    assert finding is not None
    assert render_coverage.call_args.args[0] is finding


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
            chief_orchestrator,
            "continue_to_ingestion",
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
            ConcurrentParallelIngestionExecutor,
            "execute",
            autospec=True,
            side_effect=ConcurrentParallelIngestionExecutor.execute,
        ) as ingest,
        patch.object(
            ChiefOrchestratorAgent, "run", autospec=True, side_effect=ChiefOrchestratorAgent.run
        ) as chief_run,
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
    chief_run.assert_awaited_once()
    (chief_call,) = chief_run.await_args_list
    request = chief_call.args[1]
    assert request.state is contract_state
    assert request.commercial_result is commercial_result
    assert request.decision is gate_call.kwargs["decision"]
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


@pytest.mark.parametrize("show_coverage", [False, True], ids=["default", "coverage"])
@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ("negative", "CONTRACT stopped: the operator declined ingestion.\n"),
        (None, "CONTRACT stopped: the operator decision is missing.\n"),
    ],
    ids=["negative", "absent"],
)
def test_decision_aware_cli_explains_stop_before_ingestion(
    outcome: str | None, expected: str, show_coverage: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    args = ["run_proposal_walkthrough.py"]
    if show_coverage:
        args.append("--show-coverage")
    args.append("--decision-aware")
    if outcome is not None:
        args.append(outcome)
    with (
        ExitStack() as branch_spies,
        patch("sys.argv", args),
        patch.object(
            chief_orchestrator,
            "continue_to_ingestion",
            new_callable=AsyncMock,
            wraps=continue_to_ingestion,
        ) as gate,
        patch.object(CompiledStateGraph, "ainvoke", autospec=True) as graph,
        patch.object(
            ConcurrentParallelIngestionExecutor,
            "execute",
            autospec=True,
            side_effect=ConcurrentParallelIngestionExecutor.execute,
        ) as ingest,
        patch.object(
            InMemoryParallelIngestionWorkflowContext, "record_success", autospec=True
        ) as write,
        patch.object(
            InMemoryParallelIngestionWorkflowContext, "get_success", autospec=True
        ) as read,
        patch.object(walkthrough, "_forecasting_plan", autospec=True) as prepare,
        patch.object(ParallelForecastingExecutionService, "execute", autospec=True) as forecast,
        patch.object(RiskAndBidProposalExecutionService, "execute", autospec=True) as proposals,
        patch.object(PortfolioRiskAgent, "run", autospec=True) as assess,
        patch.object(TradingStrategyAgent, "run", autospec=True) as propose,
        patch.object(walkthrough._FixtureBidPort, "propose_bids", autospec=True) as bid_port,
        patch.object(
            ChiefOrchestratorAgent, "run", autospec=True, side_effect=ChiefOrchestratorAgent.run
        ) as chief_run,
        patch.object(walkthrough, "_print_handoff", autospec=True) as render,
        patch.object(walkthrough, "_print_purchase_coverage", autospec=True) as render_coverage,
    ):
        branches = _watch_ingestion_branches(branch_spies)
        walkthrough._main()

    (gate_call,) = gate.await_args_list
    decision = gate_call.kwargs["decision"]
    chief_run.assert_awaited_once()
    (chief_call,) = chief_run.await_args_list
    request = chief_call.args[1]
    assert request.state is gate_call.args[0]
    assert request.commercial_result is gate_call.kwargs["commercial_result"]
    assert request.decision is decision
    if outcome is None:
        assert decision is None
    else:
        assert decision == ContractCompletionDecision(
            workflow_id=gate_call.args[0].workflow_id, outcome="negative"
        )
    graph.assert_not_called()
    ingest.assert_not_called()
    for branch_call in branches:
        branch_call.assert_not_called()
    write.assert_not_called()
    read.assert_not_called()
    prepare.assert_not_called()
    forecast.assert_not_called()
    proposals.assert_not_called()
    assess.assert_not_called()
    propose.assert_not_called()
    bid_port.assert_not_called()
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


def test_decision_aware_cli_propagates_a_missing_regulatory_record(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", "--decision-aware"]),
        patch.object(InMemoryRegulatoryIntelligenceWorkflowContext, "record_result", autospec=True),
        patch.object(CompiledStateGraph, "ainvoke", autospec=True) as graph,
        pytest.raises(ResourceNotFoundError),
    ):
        walkthrough._main()

    graph.assert_not_awaited()
    assert capsys.readouterr().out == ""


def test_decision_aware_cli_propagates_the_original_regulatory_read_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    error = DependencyUnavailableError("offline Regulatory read failed")
    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", "--decision-aware", "negative"]),
        patch.object(
            InMemoryRegulatoryIntelligenceWorkflowContext,
            "get_result",
            autospec=True,
            side_effect=error,
        ) as read,
        patch.object(CompiledStateGraph, "ainvoke", autospec=True) as graph,
        pytest.raises(DependencyUnavailableError) as raised,
    ):
        walkthrough._main()

    assert raised.value is error
    read.assert_awaited_once()
    graph.assert_not_awaited()
    assert capsys.readouterr().out == ""


def test_decision_aware_cli_distinguishes_an_unexpected_positive_stop(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", "--decision-aware", "positive"]),
        patch.object(
            walkthrough,
            "ContractCompletionDecision",
            return_value=ContractCompletionDecision(
                workflow_id="foreign-workflow", outcome="positive"
            ),
        ),
        patch.object(CompiledStateGraph, "ainvoke", autospec=True) as graph,
        pytest.raises(InvalidRequestError) as raised,
    ):
        walkthrough._main()

    assert raised.value.message == "CONTRACT stopped despite a positive operator decision."
    graph.assert_not_awaited()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("phase", "message"),
    [
        (
            WorkflowPhase.INGESTION,
            "Expected ingestion graph result forecasting/running, got ingestion/failed.",
        ),
        (
            WorkflowPhase.FORECASTING,
            "Risk & Bid proposal continuation requires risk_and_bid phase and running status.",
        ),
    ],
)
@pytest.mark.parametrize("reconciliation", [[], [_RECONCILIATION_FLAG]])
def test_decision_aware_cli_translates_handled_graph_failures(
    phase: WorkflowPhase,
    message: str,
    reconciliation: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    in_ingestion = phase is WorkflowPhase.INGESTION
    failure = (
        ParallelIngestionAgentFailure(AgentName.MARKET_MONITORING)
        if in_ingestion
        else ForecastingAgentFailure(AgentName.DAM_PRICE_FORECAST)
    )
    failure.__cause__ = DependencyUnavailableError("fixture phase failure")
    group = ExceptionGroup("fixture graph execution failed", [failure])
    chief_results: list[ChiefOrchestratorResult] = []
    with (
        patch(
            "sys.argv",
            [
                "run_proposal_walkthrough.py",
                "--decision-aware",
                "positive",
                "--show-coverage",
                *reconciliation,
            ],
        ),
        patch.object(
            ChiefOrchestratorAgent,
            "run",
            autospec=True,
            side_effect=_record_async_result(ChiefOrchestratorAgent.run, chief_results),
        ),
        patch.object(
            CompiledStateGraph,
            "ainvoke",
            autospec=True,
            side_effect=CompiledStateGraph.ainvoke,
        ) as invoke,
        patch.object(
            ConcurrentParallelIngestionExecutor,
            "execute",
            autospec=True,
            side_effect=group if in_ingestion else ConcurrentParallelIngestionExecutor.execute,
        ) as ingest,
        patch.object(
            ParallelForecastingExecutionService,
            "execute",
            autospec=True,
            side_effect=group,
        ) as forecast,
        patch.object(
            chief_orchestrator, "continue_to_proposals", wraps=continue_to_proposals
        ) as continuation,
        patch.object(PortfolioRiskAgent, "run", autospec=True) as assess,
        patch.object(walkthrough._FixtureBidPort, "propose_bids", autospec=True) as strategy,
        patch.object(walkthrough, "_print_handoff", wraps=walkthrough._print_handoff) as render,
        patch.object(
            walkthrough,
            "_print_purchase_coverage",
            wraps=walkthrough._print_purchase_coverage,
        ) as render_coverage,
        patch.object(walkthrough, "_reconcile_consumer_demand") as reconcile,
        pytest.raises(InvalidRequestError) as raised,
    ):
        walkthrough._main()

    assert raised.value.message == message
    (result,) = chief_results
    assert (result.state.phase, result.state.status) == (phase, WorkflowStatus.FAILED)
    assert result.proposal_handoff is None
    assert invoke.await_count == (1 if in_ingestion else 2)
    ingest.assert_awaited_once()
    assert forecast.await_count == (0 if in_ingestion else 1)
    continuation.assert_not_awaited()
    assess.assert_not_awaited()
    strategy.assert_not_awaited()
    reconcile.assert_not_called()
    render.assert_not_called()
    render_coverage.assert_not_called()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("phase", "change", "message"),
    [
        (
            WorkflowPhase.INGESTION,
            {"status": WorkflowStatus.PENDING},
            "Unexpected ingestion graph result.",
        ),
        (
            WorkflowPhase.FORECASTING,
            {"status": WorkflowStatus.PENDING},
            "Unexpected forecasting graph result.",
        ),
        (
            WorkflowPhase.INGESTION,
            {"correlation_id": "foreign"},
            "The ingestion graph changed workflow identity.",
        ),
        (
            WorkflowPhase.FORECASTING,
            {"diagnostics": ()},
            "The forecasting graph changed existing diagnostics.",
        ),
    ],
)
def test_decision_aware_cli_rejects_anomalous_graph_results(
    phase: WorkflowPhase,
    change: dict[str, object],
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    invoke_graph = CompiledStateGraph.ainvoke
    prepared = replace(walkthrough._initial_workflow_state(), diagnostics=(diagnostic(),))

    async def alter_result(
        graph: CompiledStateGraph[WorkflowState, None, WorkflowState, WorkflowState],
        state: WorkflowState,
    ) -> dict[str, object]:
        result: dict[str, object] = await invoke_graph(graph, state)
        if state.phase is phase:
            return {**result, **change}
        return result

    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", "--decision-aware", "positive"]),
        patch.object(walkthrough, "_initial_workflow_state", return_value=prepared),
        patch.object(
            CompiledStateGraph, "ainvoke", autospec=True, side_effect=alter_result
        ) as invoke,
        patch.object(
            chief_orchestrator, "continue_to_proposals", wraps=continue_to_proposals
        ) as continuation,
        pytest.raises(InvalidRequestError) as raised,
    ):
        walkthrough._main()

    assert raised.value.message == message
    assert invoke.await_count == (1 if phase is WorkflowPhase.INGESTION else 2)
    continuation.assert_not_awaited()
    assert capsys.readouterr().out == ""


def test_decision_aware_cli_propagates_the_original_graph_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    error = DependencyUnavailableError("fixture ingestion unavailable")
    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", "--decision-aware", "positive"]),
        patch.object(
            ConcurrentParallelIngestionExecutor, "execute", autospec=True, side_effect=error
        ),
        patch.object(
            CompiledStateGraph,
            "ainvoke",
            autospec=True,
            side_effect=CompiledStateGraph.ainvoke,
        ) as invoke,
        patch.object(
            chief_orchestrator, "continue_to_proposals", wraps=continue_to_proposals
        ) as continuation,
        pytest.raises(DependencyUnavailableError) as raised,
    ):
        walkthrough._main()

    assert raised.value is error
    invoke.assert_awaited_once()
    continuation.assert_not_awaited()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("failed_branch", "cleanup_failure"),
    [
        *(pytest.param(branch.name, None, id=branch.field) for branch in _INGESTION_BRANCHES),
        pytest.param(
            AgentName.WEATHER_AND_RENEWABLE_FORECAST, AgentName.HYDRO_RESOURCES, id="multiple"
        ),
    ],
)
def test_decision_aware_cli_cancels_siblings_after_a_real_source_failure(
    failed_branch: AgentName,
    cleanup_failure: AgentName | None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gates = _GatedIngestionSources()
    original = DependencyUnavailableError("synthetic source failure")
    cleanup_error = InvalidRequestError("synthetic error during sibling cancellation")
    prepared = replace(walkthrough._initial_workflow_state(), diagnostics=(diagnostic(),))
    terminal_states: list[WorkflowState] = []
    chief_results: list[ChiefOrchestratorResult] = []
    real_run = asyncio.run

    def run_gated(operation: Awaitable[object]) -> object:
        return real_run(gates.run(operation, release=failed_branch))

    args = ["run_proposal_walkthrough.py", "--decision-aware", "positive", "--show-coverage"]
    with ExitStack() as spies:
        spies.enter_context(patch("sys.argv", args))
        spies.enter_context(
            patch.object(walkthrough, "_initial_workflow_state", return_value=prepared)
        )
        spies.enter_context(patch.object(asyncio, "run", side_effect=run_gated))
        sources = [
            _watch_async(
                spies,
                branch.source,
                "fetch",
                forward=gates.gate(
                    branch.name,
                    branch.source.fetch,
                    error=original if branch.name is failed_branch else None,
                    cancellation_error=cleanup_error if branch.name is cleanup_failure else None,
                ),
            )
            for branch in _INGESTION_BRANCHES
        ]
        handle = _watch_async(
            spies,
            ParallelIngestionFailureRuntimeHandlingService,
            "handle",
            forward=_record_async_result(
                ParallelIngestionFailureRuntimeHandlingService.handle, terminal_states
            ),
        )
        _watch_async(
            spies,
            ChiefOrchestratorAgent,
            "run",
            forward=_record_async_result(ChiefOrchestratorAgent.run, chief_results),
        )
        graph = _watch_async(spies, CompiledStateGraph, "ainvoke")
        resolve = _watch_async(spies, InMemoryParallelIngestionWorkflowContext, "resolve_plan")
        no_downstream_calls = [
            spies.enter_context(patch.object(owner, method, autospec=True))
            for owner, method in (
                (InMemoryParallelIngestionWorkflowContext, "record_success"),
                (InMemoryParallelIngestionWorkflowContext, "get_success"),
                (walkthrough, "_forecasting_plan"),
                (ParallelForecastingExecutionService, "execute"),
                (RiskAndBidProposalExecutionService, "execute"),
                (PortfolioRiskAgent, "run"),
                (walkthrough._FixtureBidPort, "propose_bids"),
                (walkthrough, "_print_handoff"),
                (walkthrough, "_print_purchase_coverage"),
            )
        ]
        with pytest.raises(InvalidRequestError) as raised:
            walkthrough._main()

    graph.assert_awaited_once()
    for source in sources:
        source.assert_awaited_once()
    assert gates.cancelled == set(gates.arrived) - {failed_branch}
    assert not gates.completed
    (handler_call,) = handle.await_args_list
    group = handler_call.kwargs["failure_group"]
    assert isinstance(group, ExceptionGroup)
    attributed = extract_parallel_ingestion_agent_failures(group)
    expected: dict[AgentName, Exception] = {failed_branch: original}
    if cleanup_failure is not None:
        expected[cleanup_failure] = cleanup_error
    assert len(group.exceptions) == len(attributed) == len(expected)
    assert {failure.agent_name for failure in attributed} == set(expected)
    for failure in attributed:
        assert failure.__cause__ is expected[failure.agent_name]

    if cleanup_failure is None:
        (terminal,) = terminal_states
        (chief_result,) = chief_results
        assert (
            chief_result.state
            == terminal
            == replace(
                prepared,
                phase=WorkflowPhase.INGESTION,
                status=WorkflowStatus.FAILED,
            )
        )
        assert (
            terminal.diagnostics[0] is chief_result.state.diagnostics[0] is prepared.diagnostics[0]
        )
        assert chief_result.proposal_handoff is None
        assert raised.value.message == (
            "Expected ingestion graph result forecasting/running, got ingestion/failed."
        )
    else:
        assert not terminal_states
        assert not chief_results
        assert raised.value.message == (
            "Parallel-ingestion failure selection requires exactly one failure fact."
        )
    for call in no_downstream_calls:
        call.assert_not_called()
    (resolve_call,) = resolve.await_args_list
    context: InMemoryParallelIngestionWorkflowContext = resolve_call.args[0]
    with pytest.raises(ResourceNotFoundError):
        real_run(context.get_success(workflow_id=prepared.workflow_id))
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("blocked", "message"),
    [
        ("foreign-decision", "CONTRACT stopped despite a positive operator decision."),
        ("foreign-commercial", "CONTRACT stopped: fixture evidence is incomplete."),
        ("missing-commercial", "CONTRACT stopped: fixture evidence is incomplete."),
        ("empty-regulatory", "CONTRACT stopped: fixture evidence is incomplete."),
    ],
)
def test_decision_aware_cli_blocks_all_ingestion_on_invalid_authority_or_evidence(
    blocked: str,
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = ["run_proposal_walkthrough.py", "--decision-aware", "positive", "--show-coverage"]
    with ExitStack() as spies:
        spies.enter_context(patch("sys.argv", args))
        if blocked == "foreign-decision":
            spies.enter_context(
                patch.object(
                    walkthrough,
                    "ContractCompletionDecision",
                    return_value=ContractCompletionDecision(
                        workflow_id="other", outcome="positive"
                    ),
                )
            )
        elif blocked == "foreign-commercial":
            position = replace(walkthrough._synthetic_position(), workflow_id="other")
            spies.enter_context(
                patch.object(walkthrough, "_synthetic_position", return_value=position)
            )
        elif blocked == "missing-commercial":
            spies.enter_context(
                patch.object(walkthrough, "qualify_synthetic_sale", return_value=None)
            )
        else:
            spies.enter_context(
                patch.object(walkthrough._FixtureRegulatorySources, "infer", return_value=())
            )
        no_execution = _watch_ingestion_branches(spies)
        no_execution.extend(
            spies.enter_context(patch.object(owner, method, autospec=True))
            for owner, method in (
                (CompiledStateGraph, "ainvoke"),
                (ConcurrentParallelIngestionExecutor, "execute"),
                (InMemoryParallelIngestionWorkflowContext, "record_success"),
                (InMemoryParallelIngestionWorkflowContext, "get_success"),
                (walkthrough, "_forecasting_plan"),
                (ParallelForecastingExecutionService, "execute"),
                (RiskAndBidProposalExecutionService, "execute"),
                (walkthrough._FixtureBidPort, "propose_bids"),
            )
        )
        with pytest.raises(InvalidRequestError) as raised:
            walkthrough._main()

    assert raised.value.message == message
    for call in no_execution:
        call.assert_not_called()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("case", ["missing-ingestion", "foreign-handoff"])
def test_decision_aware_cli_rejects_proposal_evidence_and_identity_failures(
    case: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    failure = ResourceNotFoundError("fixture ingestion record missing")
    execute = RiskAndBidProposalExecutionService.execute
    read = InMemoryParallelIngestionWorkflowContext.get_success
    reads: list[str] = []

    async def read_ingestion(
        context: InMemoryParallelIngestionWorkflowContext, *, workflow_id: str
    ) -> ParallelIngestionSuccess:
        reads.append(workflow_id)
        if case == "missing-ingestion" and len(reads) == 2:
            raise failure
        return await read(context, workflow_id=workflow_id)

    async def alter_handoff(
        service: RiskAndBidProposalExecutionService,
        *,
        workflow_id: str,
        portfolio_id: str,
        delivery_date: date,
        generation_availability: tuple[GenerationAvailabilityRecord, ...],
        hydro_resources: tuple[HydroRecord, ...],
        regulatory_constraints: tuple[RegulatoryConstraint, ...],
    ) -> RiskAndBidProposalHandoff:
        handoff = await execute(
            service,
            workflow_id=workflow_id,
            portfolio_id=portfolio_id,
            delivery_date=delivery_date,
            generation_availability=generation_availability,
            hydro_resources=hydro_resources,
            regulatory_constraints=regulatory_constraints,
        )
        return replace(handoff, workflow_id="foreign-workflow")

    with (
        patch("sys.argv", ["run_proposal_walkthrough.py", "--decision-aware", "positive"]),
        patch.object(
            InMemoryParallelIngestionWorkflowContext,
            "get_success",
            autospec=True,
            side_effect=read_ingestion,
        ),
        patch.object(
            InMemoryForecastingReadAfterWriteContext,
            "record_success",
            autospec=True,
            side_effect=InMemoryForecastingReadAfterWriteContext.record_success,
        ) as forecast_write,
        patch.object(
            RiskAndBidProposalExecutionService, "execute", autospec=True, side_effect=alter_handoff
        ) as proposals,
        pytest.raises((ResourceNotFoundError, InvalidRequestError)) as raised,
    ):
        walkthrough._main()

    assert reads == ["fixture-proposal-workflow", "fixture-proposal-workflow"]
    forecast_write.assert_awaited_once()
    if case == "missing-ingestion":
        assert raised.value is failure
        proposals.assert_not_awaited()
    else:
        assert isinstance(raised.value, InvalidRequestError)
        assert raised.value.message == "Proposal handoff identity does not match the workflow."
        proposals.assert_awaited_once()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("forecast", "case", "margin", "cost"),
    [
        pytest.param("42.00", "matching", "+6.00", "88.00 AMD", id="approved-42"),
        pytest.param("49.00", "matching", "-8.00", "88.00 AMD", id="approved-49"),
        pytest.param("42.00", "absent", "+6.00", "undetermined", id="absent-cap"),
        pytest.param("42.00", "mismatched", "+6.00", "undetermined", id="mismatched-cap"),
        pytest.param("42.00", "late", "+6.00", "undetermined", id="late-cap"),
        pytest.param("42.00", "different-cap", "+6.00", "86.00 AMD", id="outside-approved-cap"),
        pytest.param("45.00", "matching", "0.00", "88.00 AMD", id="outside-approved-forecast"),
        pytest.param("42.00", "foreign-position", "+6.00", None, id="nonmatching-position"),
    ],
)
async def test_decision_aware_walkthrough_preserves_commercial_cases(
    forecast: str, case: str, margin: str, cost: str | None, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    position = walkthrough._synthetic_position()
    if case == "foreign-position":
        position = replace(position, workflow_id="foreign-workflow")
    cap = _MATCHING_PURCHASE_CAP
    caps = {
        "absent": None,
        "mismatched": replace(cap, obligation_id="foreign-obligation"),
        "late": replace(cap, first_available_at=cap.first_available_at + timedelta(seconds=1)),
        "different-cap": replace(
            cap, price=EnergyPrice(amount_per_mwh=Decimal("43.00"), currency="AMD")
        ),
    }
    observations: list[walkthrough._PurchaseCoverageFinding | None] = []
    record = _lagged_market_record(forecast)
    with _fixture_market_histories((record,)):
        handoff = await walkthrough._execute_walkthrough(
            decision_outcome="positive",
            strategy_position=position,
            purchase_cap=caps.get(case, cap),
            observe_purchase_coverage=observations.append,
        )

    assert handoff is not None
    assert handoff.risk_assessment.expected_margin == MoneyAmount(
        amount=Decimal(margin), currency="AMD"
    )
    (point,) = handoff.forecasting_success.dam_price_forecast
    assert point.price == record.price
    assert point.target_timestamp == datetime(2026, 10, 1, 16, tzinfo=UTC)
    (finding,) = observations
    if cost is None:
        assert finding is None
    else:
        assert finding is not None
        assert finding.obligation_id == "fixture-sale-obligation"
        assert finding.outstanding_purchase_mwh == Decimal("2")
        assert finding.interval_start == point.target_timestamp
        assert finding.interval_end == datetime(2026, 10, 1, 17, tzinfo=UTC)
        if cost == "undetermined":
            assert finding.purchase_ceiling is None
        else:
            cap_used = caps.get(case, cap)
            assert cap_used is not None
            assert finding.purchase_ceiling is cap_used.price
    walkthrough._print_handoff(handoff)
    walkthrough._print_purchase_coverage(finding)
    lines = capsys.readouterr().out.splitlines()
    assert lines[1:3] == [f"Synthetic position margin: {margin} AMD", _FIXTURE_PROPOSAL_LINE]
    if case == "matching" and forecast in ("42.00", "49.00"):
        sell, buy = handoff.bid_proposals
        assert (sell.side, buy.side) == (BidSide.SELL, BidSide.BUY)
        assert (sell.quantity_mw, buy.quantity_mw) == (5.0, 2.0)
        assert buy.limit_price is cap.price
        assert lines[3:] == [_FIXTURE_BUY_LINE, _FIXTURE_COVERAGE_LINE]
    else:
        (sell,) = handoff.bid_proposals
        assert sell.side is BidSide.SELL
        if cost is None:
            assert lines[3:] == ["Synthetic purchase coverage: unavailable"]
        else:
            assert len(lines) == 4
            assert lines[3].endswith(f" | full coverage cost at hypothetical BUY limit {cost}")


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
        patch.object(ChiefOrchestratorAgent, "run", autospec=True) as chief_run,
    ):
        handoff = await walkthrough.run_proposal_walkthrough()

    chief_run.assert_not_awaited()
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


def _write_consumption_csv(path: Path, rows: str) -> None:
    path.write_text("consumer_id,timestamp,value_mw\n" + rows, encoding="utf-8", newline="\n")


@pytest.mark.parametrize("mode", ["legacy", "positive"])
async def test_walkthrough_forecasts_load_from_the_exact_previous_day_observation(
    tmp_path: Path, mode: Literal["legacy", "positive"], capsys: pytest.CaptureFixture[str]
) -> None:
    assessment_values = []
    real_ingest = ConsumptionCsvAdapter.ingest

    async def acquire(
        source: ConsumptionCsvAdapter,
        *,
        read: AsyncMock,
        batches: list[StructuredIngestionResult[ConsumptionRecord]],
    ) -> StructuredIngestionResult[ConsumptionRecord]:
        read.assert_awaited_once()
        return await _record_async_result(real_ingest, batches)(source)

    def observe(
        finding: walkthrough._DemandReconciliationFinding | None,
        *,
        handoffs: list[RiskAndBidProposalHandoff],
        reconciliations: list[walkthrough._DemandReconciliationFinding | None],
    ) -> None:
        assert len(handoffs) == 1
        reconciliations.append(finding)

    def qualify(
        *,
        evidence: SyntheticSaleEvidence,
        proposal_cutoff: datetime,
        sales: list[PricingAndSalesResult | None],
    ) -> PricingAndSalesResult | None:
        sale = qualify_synthetic_sale(evidence=evidence, proposal_cutoff=proposal_cutoff)
        sales.append(sale)
        return sale

    for value, variance in (("3.0", "1"), ("7.0", "5")):
        path = tmp_path / f"{value}.csv"
        _write_consumption_csv(
            path,
            "fixture-consumer,2026-10-01T08:00:00Z,5.0\n"
            f"fixture-consumer,2026-09-30T16:00:00Z,{value}\n",
        )
        batches: list[StructuredIngestionResult[ConsumptionRecord]] = []
        reads: list[ParallelIngestionSuccess] = []
        coverage: list[walkthrough._PurchaseCoverageFinding | None] = []
        reconciliations: list[walkthrough._DemandReconciliationFinding | None] = []
        handoffs: list[RiskAndBidProposalHandoff] = []
        sales: list[PricingAndSalesResult | None] = []
        with patch.object(walkthrough, "_CONSUMPTION_HISTORY_PATH", path), ExitStack() as spies:
            spies.enter_context(
                patch.object(
                    walkthrough, "qualify_synthetic_sale", side_effect=partial(qualify, sales=sales)
                )
            )
            ingestion = _watch_async(spies, ConcurrentParallelIngestionExecutor, "execute")
            proposal = _watch_async(
                spies,
                RiskAndBidProposalExecutionService,
                "execute",
                forward=_record_async_result(RiskAndBidProposalExecutionService.execute, handoffs),
            )
            read = _watch_async(
                spies,
                InMemoryParallelIngestionWorkflowContext,
                "get_success",
                forward=_record_async_result(
                    InMemoryParallelIngestionWorkflowContext.get_success, reads
                ),
            )
            ingest = _watch_async(
                spies,
                ConsumptionCsvAdapter,
                "ingest",
                forward=partial(acquire, read=read, batches=batches),
            )
            load = _watch_async(spies, PreviousDayPersistenceConsumerLoadForecastModel, "forecast")
            dam = _watch_async(spies, PreviousDayPersistenceDAMPriceForecastModel, "forecast")
            write = _watch_async(spies, InMemoryForecastingReadAfterWriteContext, "record_success")
            forecast_read = _watch_async(
                spies, InMemoryForecastingReadAfterWriteContext, "get_success"
            )
            assess = _watch_async(spies, PortfolioRiskAgent, "run")
            strategy = _watch_async(spies, TradingStrategyAgent, "run")
            handoff = await walkthrough._execute_walkthrough(
                decision_outcome=None if mode == "legacy" else "positive",
                strategy_position=walkthrough._synthetic_position(),
                purchase_cap=_MATCHING_PURCHASE_CAP,
                observe_purchase_coverage=coverage.append,
                relationships=(_MATCHING_RELATIONSHIP,),
                observe_reconciliation=partial(
                    observe, handoffs=handoffs, reconciliations=reconciliations
                ),
            )
        assert handoff is not None
        (original_handoff,) = handoffs
        assert handoff is original_handoff
        ingestion.assert_awaited_once()
        proposal.assert_awaited_once()
        forecast = handoff.forecasting_success
        (point,) = forecast.consumer_load_forecast
        (sale,) = sales
        (reconciled,) = reconciliations
        assert reconciled is not None
        assert reconciled.sale is sale
        assert reconciled.sale.committed_mwh == 2.0
        assert reconciled.forecast is point
        assert reconciled.forecast_energy_mwh == Decimal(value)
        assert reconciled.signed_variance_mwh == Decimal(variance)
        assert point.value_mw == float(value)
        assert point.forecast_run_id == "fixture-load-forecast"
        assert point.consumer_id == "fixture-consumer"
        assert point.generated_at == datetime(2026, 10, 1, 10, tzinfo=UTC)
        assert point.target_timestamp == datetime(2026, 10, 1, 16, tzinfo=UTC)
        ingest.assert_awaited_once()
        (batch,) = batches
        assert [record.value_mw for record in batch.records] == [5.0, float(value)]
        (load_call,) = load.await_args_list
        assert load_call.kwargs["request"].history is batch.records
        first, second = reads
        assert first is second
        (dam_call,) = dam.await_args_list
        assert dam_call.kwargs["request"].history is first.market_monitoring.records
        (dam_point,) = forecast.dam_price_forecast
        assert dam_point.price == EnergyPrice(amount_per_mwh=Decimal("42.00"), currency="AMD")
        (recorded,) = write.await_args_list
        assert recorded.kwargs["success"] is forecast
        forecast_read.assert_awaited_once_with(recorded.args[0], workflow_id=handoff.workflow_id)
        (assess_call,) = assess.await_args_list
        (strategy_call,) = strategy.await_args_list
        assert assess_call.args[1].forecasting_success is forecast
        assert strategy_call.args[1].forecasting_success is forecast
        assert strategy_call.args[1].risk_assessment is handoff.risk_assessment
        assessment_values.append(handoff.risk_assessment)
        (finding,) = coverage
        walkthrough._print_handoff(handoff)
        walkthrough._print_purchase_coverage(finding)
        assert capsys.readouterr().out.splitlines() == [
            "Offline fixture workflow fixture-proposal-workflow: 2 proposal(s)",
            "Synthetic position margin: +6.00 AMD",
            _FIXTURE_PROPOSAL_LINE,
            _FIXTURE_BUY_LINE,
            _FIXTURE_COVERAGE_LINE,
        ]
        walkthrough._print_demand_reconciliation(reconciled)
        assert capsys.readouterr().out == (
            f"{_FIXTURE_RECONCILIATION_LABEL} | forecast {value.removesuffix('.0')} MWh"
            f" | committed 2 MWh | variance +{variance} MWh\n"
        )
    assert assessment_values[0] == assessment_values[1]


async def test_walkthrough_forecasts_dam_price_from_the_exact_previous_day_observation(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_proposal_walkthrough as walkthrough

    target = datetime(2026, 10, 1, 16, tzinfo=UTC)
    recent_observation = MarketPriceRecord(
        market_id="fixture-market",
        timestamp=datetime(2026, 9, 30, 16, 30, tzinfo=UTC),
        price=EnergyPrice(amount_per_mwh=Decimal("55.00"), currency="AMD"),
    )
    amounts = (Decimal("42.00"), Decimal("49.00"))
    histories = tuple(
        (recent_observation, _lagged_market_record(str(amount))) for amount in amounts
    )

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
        _fixture_market_histories(*histories),
        patch.object(
            PreviousDayPersistenceDAMPriceForecastModel,
            "forecast",
            autospec=True,
            side_effect=PreviousDayPersistenceDAMPriceForecastModel.forecast,
        ) as forecast,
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

    for call, history in zip(forecast.await_args_list, histories, strict=True):
        assert call.kwargs["request"].history is history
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

    updated_lag = _lagged_market_record(forecast_amount)
    forecast_price = updated_lag.price
    cap = replace(
        _MATCHING_PURCHASE_CAP,
        price=EnergyPrice(amount_per_mwh=Decimal(cap_amount), currency="AMD"),
    )
    energy = Decimal(energy_mwh)
    position = replace(
        walkthrough._synthetic_position(), committed_mwh=energy, outstanding_purchase_mwh=energy
    )
    observations: list[walkthrough._PurchaseCoverageFinding | None] = []
    with _fixture_market_histories((updated_lag,)):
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

    with _fixture_market_histories((_lagged_market_record("45.00"),)):
        handoff = await walkthrough.run_proposal_walkthrough()

    assert handoff.risk_assessment.expected_margin == MoneyAmount(
        amount=Decimal("0.00"), currency="AMD"
    )
    walkthrough._print_handoff(handoff)
    assert capsys.readouterr().out.splitlines()[1:] == [
        "Synthetic position margin: 0.00 AMD",
        _FIXTURE_PROPOSAL_LINE,
    ]


@pytest.mark.parametrize("mode", ["legacy", "positive"])
async def test_recorded_market_source_drives_dam_forecast(
    mode: Literal["legacy", "positive"], capsys: pytest.CaptureFixture[str]
) -> None:
    for amount, margin in (("42.00", "+6.00"), ("49.00", "-8.00")):
        records = (_lagged_market_record(amount),)
        market_results: list[MarketMonitoringResult] = []
        aggregates: list[ParallelIngestionSuccess] = []
        readbacks: list[ParallelIngestionSuccess] = []
        points: list[tuple[PriceForecastPoint, ...]] = []
        forecasts: list[ForecastingSuccess] = []
        source_records: list[tuple[MarketPriceRecord, ...]] = []
        assessments: list[RiskAssessment] = []
        proposals: list[tuple[MarketBid, ...]] = []
        coverage: list[walkthrough._PurchaseCoverageFinding | None] = []
        reconciliations: list[walkthrough._DemandReconciliationFinding | None] = []
        with _fixture_market_histories(records), ExitStack() as spies:
            source = _watch_async(
                spies,
                walkthrough._FixtureMarketPriceSource,
                "fetch",
                forward=_record_async_result(
                    walkthrough._FixtureMarketPriceSource.fetch, source_records
                ),
            )
            market = _watch_async(
                spies,
                MarketMonitoringAgent,
                "run",
                forward=_record_async_result(MarketMonitoringAgent.run, market_results),
            )
            ingest = _watch_async(
                spies,
                ConcurrentParallelIngestionExecutor,
                "execute",
                forward=_record_async_result(
                    ConcurrentParallelIngestionExecutor.execute, aggregates
                ),
            )
            write = _watch_async(spies, InMemoryParallelIngestionWorkflowContext, "record_success")
            read = _watch_async(
                spies,
                InMemoryParallelIngestionWorkflowContext,
                "get_success",
                forward=_record_async_result(
                    InMemoryParallelIngestionWorkflowContext.get_success, readbacks
                ),
            )
            dam = _watch_async(
                spies,
                PreviousDayPersistenceDAMPriceForecastModel,
                "forecast",
                forward=_record_async_result(
                    PreviousDayPersistenceDAMPriceForecastModel.forecast, points
                ),
            )
            forecast_write = _watch_async(
                spies, InMemoryForecastingReadAfterWriteContext, "record_success"
            )
            forecast_read = _watch_async(
                spies,
                InMemoryForecastingReadAfterWriteContext,
                "get_success",
                forward=_record_async_result(
                    InMemoryForecastingReadAfterWriteContext.get_success, forecasts
                ),
            )
            assess = _watch_async(
                spies,
                PortfolioRiskAgent,
                "run",
                forward=_record_async_result(PortfolioRiskAgent.run, assessments),
            )
            strategy = _watch_async(
                spies,
                TradingStrategyAgent,
                "run",
                forward=_record_async_result(TradingStrategyAgent.run, proposals),
            )
            handoff = await walkthrough._execute_walkthrough(
                decision_outcome="positive" if mode == "positive" else None,
                strategy_position=walkthrough._synthetic_position(),
                purchase_cap=_MATCHING_PURCHASE_CAP,
                observe_purchase_coverage=coverage.append,
                relationships=(_MATCHING_RELATIONSHIP,),
                observe_reconciliation=reconciliations.append,
            )

        assert handoff is not None
        for operation in (
            source,
            market,
            ingest,
            write,
            dam,
            forecast_write,
            forecast_read,
            assess,
            strategy,
        ):
            operation.assert_awaited_once()
        (result,) = market_results
        (supplied,) = source_records
        (aggregate,) = aggregates
        assert aggregate.market_monitoring is result
        assert result.records is supplied is records
        (record_call,) = write.await_args_list
        context, key, recorded = record_call.args
        assert key == handoff.workflow_id == "fixture-proposal-workflow"
        assert recorded is aggregate
        first_read, later_read = read.await_args_list
        assert first_read == later_read
        read.assert_awaited_with(context, workflow_id=key)
        first_result, later_result = readbacks
        assert first_result is later_result is aggregate
        (dam_call,) = dam.await_args_list
        assert dam_call.kwargs["request"].history is records
        (model_output,) = points
        (forecast,) = forecasts
        (forecast_write_call,) = forecast_write.await_args_list
        forecast_read.assert_awaited_once_with(forecast_write_call.args[0], workflow_id=key)
        assert forecast_write_call.kwargs["success"] is forecast is handoff.forecasting_success
        assert forecast.dam_price_forecast is model_output
        (point,) = model_output
        assert point.price == records[0].price
        assert point.generated_at == datetime(2026, 10, 1, 10, tzinfo=UTC)
        assert point.target_timestamp == datetime(2026, 10, 1, 16, tzinfo=UTC)
        (load,) = forecast.consumer_load_forecast
        assert load.value_mw == 3.0
        (reconciled,) = reconciliations
        assert reconciled is not None and reconciled.forecast is load
        assert reconciled.forecast_energy_mwh == Decimal("3")
        assert reconciled.signed_variance_mwh == Decimal("1")
        (assessment,) = assessments
        (assess_call,) = assess.await_args_list
        (strategy_call,) = strategy.await_args_list
        assert assess_call.args[1].forecasting_success is forecast
        assert strategy_call.args[1].forecasting_success is forecast
        assert strategy_call.args[1].risk_assessment is assessment is handoff.risk_assessment
        assert assessment.assessed_at == datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
        assert assessment.expected_margin == MoneyAmount(amount=Decimal(margin), currency="AMD")
        (bids,) = proposals
        assert handoff.bid_proposals is bids
        (finding,) = coverage
        walkthrough._print_handoff(handoff)
        walkthrough._print_purchase_coverage(finding)
        assert capsys.readouterr().out.splitlines() == [
            "Offline fixture workflow fixture-proposal-workflow: 2 proposal(s)",
            f"Synthetic position margin: {margin} AMD",
            _FIXTURE_PROPOSAL_LINE,
            _FIXTURE_BUY_LINE,
            _FIXTURE_COVERAGE_LINE,
        ]
        walkthrough._print_demand_reconciliation(reconciled)
        assert capsys.readouterr().out == f"{_FIXTURE_RECONCILIATION_LINE}\n"


def _watch_blocked_forecasting(spies: ExitStack) -> list[AsyncMock]:
    return [
        spies.enter_context(patch.object(owner, method, autospec=True))
        for owner, method in (
            (PreviousDayPersistenceConsumerLoadForecastModel, "forecast"),
            (PreviousDayPersistenceDAMPriceForecastModel, "forecast"),
            (InMemoryForecastingReadAfterWriteContext, "record_success"),
            (InMemoryForecastingReadAfterWriteContext, "get_success"),
            (RiskAndBidProposalExecutionService, "execute"),
            (PortfolioRiskAgent, "run"),
            (TradingStrategyAgent, "run"),
        )
    ]


async def test_consumption_uses_default_csv_from_unrelated_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = Path(walkthrough.__file__).resolve()
    monkeypatch.chdir(tmp_path)
    run = cast(
        Callable[[], Awaitable[RiskAndBidProposalHandoff]],
        run_path(str(script))["run_proposal_walkthrough"],
    )
    batches: list[StructuredIngestionResult[ConsumptionRecord]] = []
    with ExitStack() as spies:
        ingest = _watch_async(
            spies,
            ConsumptionCsvAdapter,
            "ingest",
            forward=_record_async_result(ConsumptionCsvAdapter.ingest, batches),
        )
        handoff = await run()
    ingest.assert_awaited_once()
    (batch,) = batches
    (record,) = batch.records
    (point,) = handoff.forecasting_success.consumer_load_forecast
    assert record.consumer_id == point.consumer_id == "fixture-consumer"
    assert record.timestamp == datetime(2026, 9, 30, 16, tzinfo=UTC)
    assert record.value_mw == point.value_mw == 3.0
    assert not batch.diagnostics and not batch.dlq_records


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "naive",
        "at-issue",
        "late",
        "foreign-workflow",
        "foreign-source",
        "foreign-scope",
        "unrelated-batch",
        "equivalent-batch",
        "equivalent-empty-batch",
    ],
)
async def test_consumption_requires_matching_timely_snapshot(tmp_path: Path, case: str) -> None:
    path = tmp_path / "synthetic.csv"
    _write_consumption_csv(
        path,
        "" if case == "equivalent-empty-batch" else "fixture-consumer,2026-09-30T16:00:00Z,3.0\n",
    )
    factory = walkthrough._consumption_snapshot
    reconciliations: list[walkthrough._DemandReconciliationFinding | None] = []

    def altered_snapshot(
        *,
        state: WorkflowState,
        source: StructuredIngestionPort[ConsumptionRecord],
        batch: StructuredIngestionResult[ConsumptionRecord],
    ) -> walkthrough._SyntheticConsumptionSnapshot:
        snapshot = factory(state=state, source=source, batch=batch)
        if case == "foreign-workflow":
            return replace(snapshot, state=replace(state, workflow_id="other-workflow"))
        if case == "foreign-source":
            return replace(
                snapshot, source=ConsumptionCsvAdapter(path=path, source_name=source.source_name)
            )
        if case == "foreign-scope":
            return replace(snapshot, consumer_id="other-consumer")
        if case == "unrelated-batch":
            return replace(snapshot, batch=replace(batch, records=()))
        if case in ("equivalent-batch", "equivalent-empty-batch"):
            replacement = replace(batch)
            assert replacement == batch and replacement is not batch
            assert replacement.records is batch.records
            return replace(snapshot, batch=replacement)
        times = {
            "missing": None,
            "naive": datetime(2026, 10, 1, 9),
            "at-issue": datetime(2026, 10, 1, 10, tzinfo=UTC),
            "late": datetime(2026, 10, 1, 10, 15, tzinfo=UTC),
        }
        return replace(snapshot, available_at=times[case])

    with (
        patch.object(walkthrough, "_CONSUMPTION_HISTORY_PATH", path),
        patch.object(walkthrough, "_consumption_snapshot", side_effect=altered_snapshot),
        ExitStack() as spies,
    ):
        ingest = _watch_async(spies, ConsumptionCsvAdapter, "ingest")
        blocked = _watch_blocked_forecasting(spies)
        with pytest.raises(
            InvalidRequestError, match="matching consumption snapshot.*before issue"
        ):
            await walkthrough.run_proposal_walkthrough(
                relationships=(_MATCHING_RELATIONSHIP,),
                observe_reconciliation=reconciliations.append,
            )
    assert reconciliations == []
    ingest.assert_awaited_once()
    for call in blocked:
        call.assert_not_called()


async def test_consumption_rejects_snapshot_from_prior_invocation(tmp_path: Path) -> None:
    path = tmp_path / "synthetic.csv"
    _write_consumption_csv(path, "fixture-consumer,2026-09-30T16:00:00Z,3.0\n")
    snapshots: list[walkthrough._SyntheticConsumptionSnapshot] = []
    factory = walkthrough._consumption_snapshot

    def keep_first(
        *,
        state: WorkflowState,
        source: StructuredIngestionPort[ConsumptionRecord],
        batch: StructuredIngestionResult[ConsumptionRecord],
    ) -> walkthrough._SyntheticConsumptionSnapshot:
        snapshots.append(factory(state=state, source=source, batch=batch))
        return snapshots[0]

    with (
        patch.object(walkthrough, "_CONSUMPTION_HISTORY_PATH", path),
        patch.object(walkthrough, "_consumption_snapshot", side_effect=keep_first),
    ):
        await walkthrough.run_proposal_walkthrough()
        with ExitStack() as spies:
            ingest = _watch_async(spies, ConsumptionCsvAdapter, "ingest")
            blocked = _watch_blocked_forecasting(spies)
            with pytest.raises(InvalidRequestError, match="matching consumption snapshot"):
                await walkthrough.run_proposal_walkthrough()
    ingest.assert_awaited_once()
    first, second = snapshots
    assert first.state == second.state and first.state is not second.state
    assert first.batch == second.batch and first.batch is not second.batch
    for call in blocked:
        call.assert_not_called()


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ("fixture-consumer,2026-10-01T09:00:00Z,5.0\n", None),
        ("fixture-consumer,2026-10-01T09:00:01Z,5.0\n", "outside the snapshot scope"),
        ("fixture-consumer,2026-10-01T11:00:00Z,99.0\n", "outside the snapshot scope"),
        ("foreign-consumer,2026-09-30T16:00:00Z,5.0\n", "outside the snapshot scope"),
        ("fixture-consumer,2026-09-30T16:00:00Z,5.0\n", "rejected source data"),
        ("fixture-consumer,2026-09-30T17:00:00Z,invalid-cell\n", "rejected source data"),
    ],
)
async def test_consumption_checks_observation_scope_and_partial_batch(
    tmp_path: Path, row: str, expected: str | None
) -> None:
    path = tmp_path / "synthetic.csv"
    _write_consumption_csv(path, "fixture-consumer,2026-09-30T16:00:00Z,3.0\n" + row)
    with patch.object(walkthrough, "_CONSUMPTION_HISTORY_PATH", path), ExitStack() as spies:
        ingest = _watch_async(spies, ConsumptionCsvAdapter, "ingest")
        if expected is None:
            handoff = await walkthrough.run_proposal_walkthrough()
            (point,) = handoff.forecasting_success.consumer_load_forecast
            assert point.value_mw == 3.0
        else:
            blocked = _watch_blocked_forecasting(spies)
            with pytest.raises(InvalidRequestError, match=expected) as caught:
                await walkthrough.run_proposal_walkthrough()
            assert "invalid-cell" not in caught.value.message
            assert str(path) not in caught.value.message
            for call in blocked:
                call.assert_not_called()
    ingest.assert_awaited_once()


@pytest.mark.parametrize(
    "case", ["warning", "info", "error-without-dlq", "all-rejected", "missing-file"]
)
async def test_consumption_respects_batch_diagnostics(tmp_path: Path, case: str) -> None:
    path = tmp_path / "synthetic.csv"
    if case == "warning":
        path.write_text(
            "consumer_id,timestamp,value_mw,vendor_note\nfixture-consumer,2026-09-30T16:00:00Z,3.0,extra\n",
            encoding="utf-8",
            newline="\n",
        )
    elif case != "missing-file":
        value = "invalid-cell" if case == "all-rejected" else "3.0"
        _write_consumption_csv(path, f"fixture-consumer,2026-09-30T16:00:00Z,{value}\n")
    real_ingest = ConsumptionCsvAdapter.ingest
    batches: list[StructuredIngestionResult[ConsumptionRecord]] = []

    async def observe(
        source: ConsumptionCsvAdapter,
    ) -> StructuredIngestionResult[ConsumptionRecord]:
        batch = await real_ingest(source)
        if case in ("info", "error-without-dlq"):
            severity = DiagnosticSeverity.INFO if case == "info" else DiagnosticSeverity.ERROR
            batch = replace(batch, diagnostics=(diagnostic(severity=severity),))
        batches.append(batch)
        return batch

    with patch.object(walkthrough, "_CONSUMPTION_HISTORY_PATH", path), ExitStack() as spies:
        ingest = _watch_async(spies, ConsumptionCsvAdapter, "ingest", forward=observe)
        if case in ("warning", "info"):
            handoff = await walkthrough.run_proposal_walkthrough()
            (point,) = handoff.forecasting_success.consumer_load_forecast
            assert point.value_mw == 3.0
        else:
            blocked = _watch_blocked_forecasting(spies)
            if case == "missing-file":
                with pytest.raises(DependencyUnavailableError):
                    await walkthrough.run_proposal_walkthrough()
            else:
                with pytest.raises(InvalidRequestError, match="rejected source data"):
                    await walkthrough.run_proposal_walkthrough()
            for call in blocked:
                call.assert_not_called()
    ingest.assert_awaited_once()
    if case != "missing-file":
        (batch,) = batches
        if case == "all-rejected":
            assert not batch.records and batch.dlq_records
        else:
            (expected_diagnostic,) = batch.diagnostics
            assert expected_diagnostic.severity.value == (
                "error" if case == "error-without-dlq" else case
            )
            assert batch.records and not batch.dlq_records


@pytest.mark.parametrize("rows", ["", "fixture-consumer,2026-09-30T16:30:00Z,3.0\n"])
async def test_consumption_clean_missing_lag_uses_attributed_model_failure(
    tmp_path: Path, rows: str
) -> None:
    path = tmp_path / "synthetic.csv"
    _write_consumption_csv(path, rows)
    batches: list[StructuredIngestionResult[ConsumptionRecord]] = []
    terminal: list[WorkflowState] = []
    reconciliations: list[walkthrough._DemandReconciliationFinding | None] = []
    with patch.object(walkthrough, "_CONSUMPTION_HISTORY_PATH", path), ExitStack() as spies:
        ingest = _watch_async(
            spies,
            ConsumptionCsvAdapter,
            "ingest",
            forward=_record_async_result(ConsumptionCsvAdapter.ingest, batches),
        )
        load = _watch_async(spies, PreviousDayPersistenceConsumerLoadForecastModel, "forecast")
        handle = _watch_async(
            spies,
            ForecastingFailureRuntimeHandlingService,
            "handle",
            forward=_record_async_result(ForecastingFailureRuntimeHandlingService.handle, terminal),
        )
        write = _watch_async(spies, InMemoryForecastingReadAfterWriteContext, "record_success")
        proposals = _watch_async(spies, RiskAndBidProposalExecutionService, "execute")
        with pytest.raises(InvalidRequestError, match="Risk & Bid proposal continuation requires"):
            await walkthrough._execute_walkthrough(
                decision_outcome="positive",
                strategy_position=None,
                purchase_cap=None,
                observe_purchase_coverage=None,
                relationships=(_MATCHING_RELATIONSHIP,),
                observe_reconciliation=reconciliations.append,
            )
    assert reconciliations == []
    ingest.assert_awaited_once()
    (batch,) = batches
    assert not batch.diagnostics and not batch.dlq_records
    (loaded,) = load.await_args_list
    assert loaded.kwargs["request"].history is batch.records
    (handled,) = handle.await_args_list
    (leaf,) = extract_forecasting_agent_failures(handled.kwargs["failure_group"])
    assert leaf.agent_name is AgentName.CONSUMER_LOAD_FORECAST
    assert isinstance(leaf.__cause__, InvalidRequestError)
    assert "exactly one history observation" in leaf.__cause__.message
    (failed,) = terminal
    assert (failed.phase, failed.status) == (WorkflowPhase.FORECASTING, WorkflowStatus.FAILED)
    write.assert_not_called()
    proposals.assert_not_called()


@pytest.mark.parametrize(
    "case", ["negative", "absent", "ingestion-failed", "unexpected-transition", "market-rejected"]
)
async def test_consumption_acquisition_requires_accepted_ingestion_and_market(
    case: Literal[
        "negative", "absent", "ingestion-failed", "unexpected-transition", "market-rejected"
    ],
) -> None:
    factory = walkthrough._market_snapshot
    reconciliations: list[walkthrough._DemandReconciliationFinding | None] = []

    def market_unavailable(
        *, workflow_id: str, request: MarketMonitoringRequest
    ) -> walkthrough._SyntheticMarketSnapshot:
        return replace(factory(workflow_id=workflow_id, request=request), available_at=None)

    with ExitStack() as spies:
        ingest = spies.enter_context(patch.object(ConsumptionCsvAdapter, "ingest", autospec=True))
        blocked = _watch_blocked_forecasting(spies)
        if case == "negative" or case == "absent":
            assert (
                await walkthrough._execute_walkthrough(
                    decision_outcome=case,
                    strategy_position=None,
                    purchase_cap=None,
                    observe_purchase_coverage=None,
                    relationships=(_MATCHING_RELATIONSHIP,),
                    observe_reconciliation=reconciliations.append,
                )
                is None
            )
        else:
            if case == "ingestion-failed":
                spies.enter_context(
                    patch.object(
                        walkthrough._FixtureMarketPriceSource,
                        "fetch",
                        autospec=True,
                        side_effect=InvalidRequestError("Fixture ingestion failed."),
                    )
                )
            elif case == "unexpected-transition":
                spies.enter_context(
                    patch.object(
                        CompiledStateGraph,
                        "ainvoke",
                        autospec=True,
                        return_value=asdict(
                            replace(
                                walkthrough._initial_workflow_state(),
                                phase=WorkflowPhase.INGESTION,
                            )
                        ),
                    )
                )
            else:
                spies.enter_context(
                    patch.object(walkthrough, "_market_snapshot", side_effect=market_unavailable)
                )
            expected = (
                "matching market snapshot"
                if case == "market-rejected"
                else ("Expected ingestion graph result forecasting/running")
            )
            with pytest.raises(InvalidRequestError, match=expected):
                await walkthrough.run_proposal_walkthrough(
                    relationships=(_MATCHING_RELATIONSHIP,),
                    observe_reconciliation=reconciliations.append,
                )
    assert reconciliations == []
    ingest.assert_not_called()
    for call in blocked:
        call.assert_not_called()


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "naive",
        "at-issue",
        "after-issue",
        "foreign-workflow",
        "market",
        "horizon",
        "foreign-empty",
    ],
)
async def test_market_snapshot_availability_rejection_blocks_forecasting(case: str) -> None:
    factory = walkthrough._market_snapshot

    def altered_snapshot(
        *, workflow_id: str, request: MarketMonitoringRequest
    ) -> walkthrough._SyntheticMarketSnapshot:
        snapshot = factory(workflow_id=workflow_id, request=request)
        if case == "foreign-workflow":
            return replace(snapshot, workflow_id="other-workflow")
        if case == "market":
            return replace(snapshot, request=replace(request, market_id="other-market"))
        if case == "horizon":
            return replace(
                snapshot,
                request=replace(request, horizon_end=request.horizon_end + timedelta(hours=1)),
            )
        if case == "foreign-empty":
            foreign_scope = walkthrough._ingestion_plan().market_monitoring
            assert foreign_scope == request and foreign_scope is not request
            return replace(snapshot, request=foreign_scope, records=())
        times = {
            "missing": None,
            "naive": datetime(2026, 10, 1, 9),
            "at-issue": datetime(2026, 10, 1, 10, tzinfo=UTC),
            "after-issue": datetime(2026, 10, 1, 10, 15, tzinfo=UTC),
        }
        return replace(snapshot, available_at=times[case])

    with (
        patch.object(walkthrough, "_market_snapshot", side_effect=altered_snapshot),
        ExitStack() as spies,
    ):
        blocked = _watch_blocked_forecasting(spies)
        record = _watch_async(spies, InMemoryParallelIngestionWorkflowContext, "record_success")
        read = _watch_async(spies, InMemoryParallelIngestionWorkflowContext, "get_success")
        with pytest.raises(InvalidRequestError, match="matching market snapshot.*before issue"):
            await walkthrough.run_proposal_walkthrough()
    record.assert_awaited_once()
    read.assert_awaited_once()
    for call in blocked:
        call.assert_not_called()


@pytest.mark.parametrize("alteration", ["equivalent-records", "equivalent-empty-aggregate"])
async def test_market_snapshot_rejects_unrelated_readback(alteration: str) -> None:
    read = InMemoryParallelIngestionWorkflowContext.get_success

    async def unrelated(
        context: InMemoryParallelIngestionWorkflowContext, *, workflow_id: str
    ) -> ParallelIngestionSuccess:
        success = await read(context, workflow_id=workflow_id)
        records = success.market_monitoring.records
        copied = tuple(record for record in records)
        replacement = replace(
            success, market_monitoring=replace(success.market_monitoring, records=copied)
        )
        assert replacement == success and replacement is not success
        assert (copied is records) == (alteration == "equivalent-empty-aggregate")
        return replacement

    records = (
        () if alteration == "equivalent-empty-aggregate" else (_lagged_market_record("42.00"),)
    )
    with _fixture_market_histories(records), ExitStack() as spies:
        blocked = _watch_blocked_forecasting(spies)
        get_ingestion = _watch_async(
            spies, InMemoryParallelIngestionWorkflowContext, "get_success", forward=unrelated
        )
        with pytest.raises(InvalidRequestError, match="matching market snapshot.*before issue"):
            await walkthrough.run_proposal_walkthrough()
    get_ingestion.assert_awaited_once()
    for call in blocked:
        call.assert_not_called()


@pytest.mark.parametrize("case", ["missing", "foreign-only", "read-error", "resolve-error"])
async def test_forecast_preparation_and_resolution_fail_closed(case: str) -> None:
    record = InMemoryParallelIngestionWorkflowContext.record_success
    failure = ResourceNotFoundError("synthetic ingestion read failure")
    resolution_failure = RuntimeError("synthetic plan resolution failure")

    async def altered_record(
        context: InMemoryParallelIngestionWorkflowContext,
        workflow_id: str,
        success: ParallelIngestionSuccess,
    ) -> None:
        if case == "foreign-only":
            await record(context, "other-workflow", success)
        elif case != "missing":
            await record(context, workflow_id, success)

    with ExitStack() as spies:
        blocked = _watch_blocked_forecasting(spies)
        _watch_async(
            spies,
            InMemoryParallelIngestionWorkflowContext,
            "record_success",
            forward=altered_record,
        )
        if case == "read-error":
            read_call = spies.enter_context(
                patch.object(
                    InMemoryParallelIngestionWorkflowContext,
                    "get_success",
                    autospec=True,
                    side_effect=failure,
                )
            )
        else:
            read_call = _watch_async(spies, InMemoryParallelIngestionWorkflowContext, "get_success")
        if case == "resolve-error":
            resolve = spies.enter_context(
                patch.object(
                    InMemoryForecastingReadAfterWriteContext,
                    "resolve_plan",
                    autospec=True,
                    side_effect=resolution_failure,
                )
            )
            with pytest.raises(RuntimeError) as raised:
                await walkthrough.run_proposal_walkthrough()
            assert raised.value is resolution_failure
            resolve.assert_awaited_once()
        else:
            with pytest.raises(ResourceNotFoundError) as missing:
                await walkthrough.run_proposal_walkthrough()
            if case == "read-error":
                assert missing.value is failure
            else:
                assert missing.value.message == "Parallel-ingestion success was not found."
    (call,) = read_call.await_args_list
    assert call.kwargs == {"workflow_id": "fixture-proposal-workflow"}
    if case == "foreign-only":
        foreign = await call.args[0].get_success(workflow_id="other-workflow")
        assert foreign.market_monitoring.records == (_lagged_market_record("42.00"),)
    for operation in blocked:
        operation.assert_not_called()


@pytest.mark.parametrize("field", ["market_id", "currency"])
async def test_market_history_identity_mismatch_uses_dam_request_validation(field: str) -> None:
    records = (
        _lagged_market_record(
            "42.00",
            market_id="other-market" if field == "market_id" else "fixture-market",
            currency="USD" if field == "currency" else "AMD",
        ),
    )
    with _fixture_market_histories(records), ExitStack() as spies:
        blocked = _watch_blocked_forecasting(spies)
        with pytest.raises(ValueError, match=f"history {field} must match request {field}"):
            await walkthrough.run_proposal_walkthrough()
    for call in blocked:
        call.assert_not_called()


@pytest.mark.parametrize("case", ["empty", "missing-lag", "duplicate-lag", "ordinary-model-error"])
async def test_recorded_market_history_uses_real_forecasting_failure_path(case: str) -> None:
    lag = _lagged_market_record("42.00")
    near = MarketPriceRecord(
        market_id=lag.market_id, timestamp=lag.timestamp + timedelta(minutes=30), price=lag.price
    )
    histories = {
        "empty": (),
        "missing-lag": (near,),
        "duplicate-lag": (lag, lag),
        "ordinary-model-error": (lag,),
    }
    records = histories[case]
    terminal: list[WorkflowState] = []
    injected = RuntimeError("synthetic numerical execution error")
    with _fixture_market_histories(records), ExitStack() as spies:
        read = _watch_async(spies, InMemoryParallelIngestionWorkflowContext, "get_success")
        write = _watch_async(spies, InMemoryForecastingReadAfterWriteContext, "record_success")
        proposal = _watch_async(spies, RiskAndBidProposalExecutionService, "execute")
        handle = _watch_async(
            spies,
            ForecastingFailureRuntimeHandlingService,
            "handle",
            forward=_record_async_result(ForecastingFailureRuntimeHandlingService.handle, terminal),
        )
        if case == "ordinary-model-error":
            forecast = spies.enter_context(
                patch.object(
                    PreviousDayPersistenceDAMPriceForecastModel,
                    "forecast",
                    autospec=True,
                    side_effect=injected,
                )
            )
        else:
            forecast = _watch_async(spies, PreviousDayPersistenceDAMPriceForecastModel, "forecast")
        with pytest.raises(InvalidRequestError, match="Risk & Bid proposal continuation requires"):
            await walkthrough._execute_walkthrough(
                decision_outcome="positive",
                strategy_position=None,
                purchase_cap=None,
                observe_purchase_coverage=None,
            )
    (measure,) = forecast.await_args_list
    assert measure.kwargs["request"].history is records
    (handled,) = handle.await_args_list
    (leaf,) = extract_forecasting_agent_failures(handled.kwargs["failure_group"])
    assert leaf.agent_name is AgentName.DAM_PRICE_FORECAST
    if case == "ordinary-model-error":
        assert leaf.__cause__ is injected
    else:
        assert isinstance(leaf.__cause__, InvalidRequestError)
        expected = (
            "unique 24-hour lag" if case == "duplicate-lag" else "exactly one history observation"
        )
        assert expected in leaf.__cause__.message
    (failed,) = terminal
    assert (failed.phase, failed.status) == (WorkflowPhase.FORECASTING, WorkflowStatus.FAILED)
    read.assert_awaited_once()
    write.assert_not_called()
    proposal.assert_not_called()


async def test_recorded_negative_market_price_reaches_dam_forecast() -> None:
    record = _lagged_market_record("-12.75")
    with _fixture_market_histories((record,)), ExitStack() as spies:
        dam = _watch_async(spies, PreviousDayPersistenceDAMPriceForecastModel, "forecast")
        handoff = await walkthrough.run_proposal_walkthrough()
    (call,) = dam.await_args_list
    assert call.kwargs["request"].history[0] is record
    (point,) = handoff.forecasting_success.dam_price_forecast
    assert point.price == record.price


async def test_walkthrough_forecast_context_requires_fresh_preparation() -> None:
    state = walkthrough._initial_workflow_state()
    context = walkthrough._WalkthroughForecastingContext(workflow_id=state.workflow_id)
    with pytest.raises(ResourceNotFoundError):
        await context.resolve_plan(state=state)
    with pytest.raises(ResourceNotFoundError):
        await context.get_success(workflow_id=state.workflow_id)
    history = (
        ConsumptionRecord(
            consumer_id="fixture-consumer",
            timestamp=datetime(2026, 9, 30, 16, tzinfo=UTC),
            value_mw=3.0,
        ),
    )
    plan = walkthrough._forecasting_plan(
        load_history=history, market_history=(_lagged_market_record("42.00"),)
    )
    context.prepare(plan=plan)
    with pytest.raises(InvalidRequestError, match="already prepared"):
        context.prepare(plan=walkthrough._forecasting_plan(load_history=history, market_history=()))
    with pytest.raises(ResourceNotFoundError):
        await context.resolve_plan(state=replace(state, workflow_id="foreign"))
    assert await context.resolve_plan(state=state) is plan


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
        patch.object(
            ConcurrentParallelIngestionExecutor, "execute", autospec=True, side_effect=group
        ),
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


def test_shared_scenario_preserves_one_chief_handoff_and_forecast_read() -> None:
    results: list[ChiefOrchestratorResult] = []
    with ExitStack() as spies:
        run = _watch_async(
            spies,
            ChiefOrchestratorAgent,
            "run",
            forward=_record_async_result(ChiefOrchestratorAgent.run, results),
        )
        read = _watch_async(spies, InMemoryForecastingReadAfterWriteContext, "get_success")
        qualify = spies.enter_context(
            patch.object(walkthrough, "qualify_synthetic_sale", wraps=qualify_synthetic_sale)
        )
        result = walkthrough._run_scenario(
            decision_outcome="positive", show_coverage=True, print_reconciliation=True
        )
    run.assert_awaited_once()
    read.assert_awaited_once()
    qualify.assert_called_once()
    assert result.handoff is results[0].proposal_handoff
    assert result.handoff is not None and result.reconciliation is not None
    assert (
        result.reconciliation.forecast
        is result.handoff.forecasting_success.consumer_load_forecast[0]
    )
    assert result.coverage is not None


def _declared_csv(tmp_path: Path) -> walkthrough._DeclaredConsumption:
    path = tmp_path / "declared.csv"
    _write_consumption_csv(path, "fixture-consumer,2026-09-30T16:00:00Z,7.0\n")
    return walkthrough._DeclaredConsumption(
        resolve_path=lambda: path, available_at=datetime(2026, 10, 1, 9, tzinfo=UTC)
    )


def test_declared_csv_preserves_workflow_and_batch(tmp_path: Path) -> None:
    declaration = _declared_csv(tmp_path)
    batches: list[StructuredIngestionResult[ConsumptionRecord]] = []
    results: list[ChiefOrchestratorResult] = []
    with ExitStack() as spies:
        chief = _watch_async(
            spies,
            ChiefOrchestratorAgent,
            "run",
            forward=_record_async_result(ChiefOrchestratorAgent.run, results),
        )
        acquire = _watch_async(
            spies,
            ConsumptionCsvAdapter,
            "ingest",
            forward=_record_async_result(ConsumptionCsvAdapter.ingest, batches),
        )
        load = _watch_async(spies, PreviousDayPersistenceConsumerLoadForecastModel, "forecast")
        read = _watch_async(spies, InMemoryForecastingReadAfterWriteContext, "get_success")
        qualify = spies.enter_context(
            patch.object(walkthrough, "qualify_synthetic_sale", wraps=qualify_synthetic_sale)
        )
        result = walkthrough._run_scenario(
            decision_outcome="positive",
            show_coverage=True,
            print_reconciliation=True,
            consumption=declaration,
        )
    for call in (chief, acquire, load, read):
        call.assert_awaited_once()
    qualify.assert_called_once()
    (batch,) = batches
    (loaded,) = load.await_args_list
    assert loaded.kwargs["request"].history is batch.records
    assert result.handoff is results[0].proposal_handoff
    assert result.handoff is not None and result.reconciliation is not None
    assert (
        result.reconciliation.forecast
        is result.handoff.forecasting_success.consumer_load_forecast[0]
    )
    assert result.declared_consumption_available_at == declaration.available_at
    assert result.position.sale_price.amount_per_mwh == Decimal("45.00")
    assert result.position.committed_mwh == result.position.outstanding_purchase_mwh == 2
    assert result.reconciliation.signed_variance_mwh == 5
    stock = walkthrough._run_scenario(
        decision_outcome="positive", show_coverage=True, print_reconciliation=True
    )
    assert stock.declared_consumption_available_at is None
    assert stock.reconciliation is not None and stock.reconciliation.signed_variance_mwh == 1


@pytest.mark.parametrize(
    "fault", ["state", "batch", "source", "consumer", "declaration", "missing", "shifted"]
)
def test_declared_csv_requires_exact_snapshot(tmp_path: Path, fault: str) -> None:
    selected = _declared_csv(tmp_path)
    factory = walkthrough._consumption_snapshot

    def altered(
        *,
        state: WorkflowState,
        source: StructuredIngestionPort[ConsumptionRecord],
        batch: StructuredIngestionResult[ConsumptionRecord],
        declaration: walkthrough._DeclaredConsumption,
    ) -> walkthrough._SyntheticConsumptionSnapshot:
        assert selected is declaration
        snapshot = factory(state=state, source=source, batch=batch, declaration=declaration)
        if fault == "state":
            return replace(snapshot, state=replace(state))
        if fault == "batch":
            return replace(snapshot, batch=replace(batch))
        if fault == "source":
            return replace(
                snapshot,
                source=ConsumptionCsvAdapter(
                    path=selected.resolve_path(), source_name=source.source_name
                ),
            )
        if fault == "consumer":
            return replace(snapshot, consumer_id="other")
        if fault == "declaration":
            return replace(snapshot, declaration=replace(selected))
        return replace(
            snapshot,
            available_at=None
            if fault == "missing"
            else selected.available_at - timedelta(minutes=1),
        )

    with (
        patch.object(walkthrough, "_consumption_snapshot", side_effect=altered),
        patch.object(walkthrough, "run_forecasting_graph") as graph,
        pytest.raises(InvalidRequestError, match="matching consumption snapshot"),
    ):
        walkthrough._run_scenario(
            decision_outcome="positive",
            show_coverage=False,
            print_reconciliation=True,
            consumption=selected,
        )
    graph.assert_not_called()


@pytest.mark.parametrize("gate", ["commercial", "ingestion", "market"])
def test_declared_csv_earlier_gate_failure(gate: str) -> None:
    def forbidden() -> Path:
        pytest.fail("Input accessed before authorization and market checks")

    selected = walkthrough._DeclaredConsumption(
        resolve_path=forbidden, available_at=datetime(2026, 10, 1, 9, tzinfo=UTC)
    )
    with ExitStack() as spies:
        if gate == "commercial":
            spies.enter_context(
                patch.object(walkthrough, "_qualify_fixture_sale", return_value=None)
            )
        elif gate == "ingestion":
            spies.enter_context(
                patch.object(
                    walkthrough._FixtureMarketPriceSource,
                    "fetch",
                    side_effect=InvalidRequestError("failed"),
                )
            )
        else:
            original = walkthrough._market_snapshot

            def late(
                *, workflow_id: str, request: MarketMonitoringRequest
            ) -> walkthrough._SyntheticMarketSnapshot:
                return replace(
                    original(workflow_id=workflow_id, request=request), available_at=None
                )

            spies.enter_context(patch.object(walkthrough, "_market_snapshot", side_effect=late))
        with pytest.raises(InvalidRequestError):
            walkthrough._run_scenario(
                decision_outcome="positive",
                show_coverage=False,
                print_reconciliation=True,
                consumption=selected,
            )
