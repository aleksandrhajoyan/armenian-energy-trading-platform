"""Run one offline proposal walkthrough with deterministic fixture ports."""

import argparse
import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Literal

from energy_trading.api.composition.forecasting_failure_runtime import (
    build_forecasting_failure_runtime_handler,
)
from energy_trading.api.composition.forecasting_stack import (
    build_forecasting_workflow_step_from_model_ports,
)
from energy_trading.api.composition.portfolio_risk_stack import (
    build_portfolio_risk_execution_service,
)
from energy_trading.api.composition.regulatory_intelligence import (
    build_regulatory_intelligence_query_execution,
)
from energy_trading.api.composition.trading_strategy_proposal_handoff_stack import (
    build_trading_strategy_proposal_handoff_service,
)
from energy_trading.application.agents.chief_orchestrator import (
    ChiefOrchestratorAgent,
    ChiefOrchestratorRequest,
)
from energy_trading.application.agents.generation_availability import (
    GenerationAvailabilityAgent,
    GenerationAvailabilityRequest,
)
from energy_trading.application.agents.hydro_resources import (
    HydroResourcesAgent,
    HydroResourcesRequest,
)
from energy_trading.application.agents.market_monitoring import (
    MarketMonitoringAgent,
    MarketMonitoringRequest,
)
from energy_trading.application.agents.news_intelligence import (
    NewsIntelligenceAgent,
    NewsIntelligenceRequest,
)
from energy_trading.application.agents.weather_and_renewable_forecast import (
    WeatherAndRenewableForecastAgent,
    WeatherAndRenewableForecastRequest,
)
from energy_trading.application.errors import InvalidRequestError, ResourceNotFoundError
from energy_trading.application.orchestration import (
    ForecastingPlan,
    ForecastingSuccess,
    InitialParallelIngestionAttemptNumberSource,
    InitialParallelIngestionFailurePolicy,
    ParallelIngestionFailureContextPreparationService,
    ParallelIngestionFailureContextResolutionService,
    ParallelIngestionFailureDecisionService,
    ParallelIngestionFailureHandlingService,
    ParallelIngestionFailureRuntimeHandlingService,
    ParallelIngestionPlan,
    ParallelIngestionSuccess,
    ParallelIngestionWorkflowStep,
    RegulatoryIntelligenceWorkflowNodeAdapter,
    RegulatoryIntelligenceWorkflowRequest,
    RegulatoryIntelligenceWorkflowStep,
    StrictSingleForecastingFailureSelector,
    StrictSingleParallelIngestionFailureSelector,
    WorkflowPhase,
    WorkflowState,
    WorkflowStatus,
    build_workflow_graph,
)
from energy_trading.application.orchestration.contract_completion import (
    ContractCompletionDecision,
)
from energy_trading.application.orchestration.forecasting_initial_attempt_number_source import (
    InitialForecastingAttemptNumberSource,
)
from energy_trading.application.orchestration.forecasting_initial_failure_policy import (
    InitialForecastingFailurePolicy,
)
from energy_trading.application.orchestration.forecasting_success_read import (
    ForecastingSuccessReadPort,
)
from energy_trading.application.orchestration.graph import (
    run_forecasting_graph,
    run_ingestion_graph,
)
from energy_trading.application.orchestration.parallel_ingestion_executor import (
    ConcurrentParallelIngestionExecutor,
)
from energy_trading.application.orchestration.parallel_ingestion_success_read import (
    ParallelIngestionSuccessReadPort,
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
from energy_trading.application.ports.consumer_load_forecast_model import (
    ConsumerLoadForecastModelRequest,
)
from energy_trading.application.ports.dam_price_forecast_model import DAMPriceForecastModelRequest
from energy_trading.application.ports.document_extraction import ExtractedDocumentChunk
from energy_trading.application.ports.document_query_embedding import DocumentQueryEmbedding
from energy_trading.application.ports.document_vector_search import DocumentVectorSearchQuery
from energy_trading.application.ports.portfolio_risk_assessment import (
    PortfolioRiskAssessmentRequest,
)
from energy_trading.application.ports.structured_ingestion import (
    StructuredIngestionPort,
    StructuredIngestionResult,
)
from energy_trading.application.ports.trading_strategy_bid import TradingStrategyBidRequest
from energy_trading.application.pricing_and_sales import qualify_synthetic_sale
from energy_trading.domain.models import (
    BidSide,
    ConsumptionRecord,
    GenerationAvailabilityRecord,
    GenerationStatus,
    HydroRecord,
    MarketBid,
    MarketPriceRecord,
    NewsEvent,
    PriceForecastPoint,
    RegulatoryConstraint,
    RiskAssessment,
    WeatherRecord,
)
from energy_trading.domain.models.ingestion import DiagnosticSeverity
from energy_trading.domain.models.pricing_and_sales import SyntheticSaleEvidence
from energy_trading.domain.value_objects import EnergyPrice, MoneyAmount
from energy_trading.domain.value_objects.quantities import EntityId
from energy_trading.domain.value_objects.time import UtcDateTime
from energy_trading.infrastructure.adapters.structured.csv.consumption import ConsumptionCsvAdapter
from energy_trading.infrastructure.orchestration.forecasting_context import (
    InMemoryForecastingWorkflowContext,
)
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

_OBSERVED_AT = datetime(2026, 10, 1, 9, tzinfo=UTC)
_CONSUMER_ID = "fixture-consumer"
_CONSUMPTION_HISTORY_PATH = Path(__file__).resolve().with_name("fixtures") / (
    "proposal_consumption_history.csv"
)
_DAM_PRICE_OBSERVED_AT = datetime(2026, 9, 30, 16, tzinfo=UTC)
_MARKET_HORIZON_START = datetime(2026, 9, 30, 15, tzinfo=UTC)
_MARKET_HORIZON_END = datetime(2026, 9, 30, 17, tzinfo=UTC)
_GENERATED_AT = datetime(2026, 10, 1, 10, tzinfo=UTC)
_PROPOSAL_CUTOFF = datetime(2026, 10, 1, 10, 30, tzinfo=UTC)
_DELIVERY_AT = datetime(2026, 10, 1, 16, tzinfo=UTC)
_HORIZON_END = datetime(2026, 10, 2, tzinfo=UTC)


class _FixtureWeatherSource:
    async def fetch(
        self, *, location_id: EntityId, horizon_start: UtcDateTime, horizon_end: UtcDateTime
    ) -> tuple[WeatherRecord, ...]:
        return ()


class _FixtureHydroSource:
    async def fetch(
        self, *, resource_id: EntityId, horizon_start: UtcDateTime, horizon_end: UtcDateTime
    ) -> tuple[HydroRecord, ...]:
        return (
            HydroRecord(
                resource_id=resource_id,
                timestamp=_OBSERVED_AT,
                available_generation_mw=4.0,
            ),
        )


class _FixtureGenerationAvailabilitySource:
    async def fetch(
        self, *, asset_id: EntityId, horizon_start: UtcDateTime, horizon_end: UtcDateTime
    ) -> tuple[GenerationAvailabilityRecord, ...]:
        return (
            GenerationAvailabilityRecord(
                asset_id=asset_id,
                timestamp=_OBSERVED_AT,
                status=GenerationStatus.AVAILABLE,
                available_capacity_mw=10.0,
            ),
        )


class _FixtureNewsSource:
    async def fetch(
        self, *, horizon_start: UtcDateTime, horizon_end: UtcDateTime
    ) -> tuple[NewsEvent, ...]:
        return ()


@dataclass(frozen=True, slots=True, kw_only=True)
class _SyntheticMarketSnapshot:
    workflow_id: str
    request: MarketMonitoringRequest
    records: tuple[MarketPriceRecord, ...]
    available_at: datetime | None


@dataclass(frozen=True, slots=True, kw_only=True)
class _SyntheticConsumptionSnapshot:
    state: WorkflowState
    consumer_id: str
    source: StructuredIngestionPort[ConsumptionRecord]
    batch: StructuredIngestionResult[ConsumptionRecord]
    available_at: datetime | None


def _consumption_snapshot(
    *,
    state: WorkflowState,
    source: StructuredIngestionPort[ConsumptionRecord],
    batch: StructuredIngestionResult[ConsumptionRecord],
) -> _SyntheticConsumptionSnapshot:
    return _SyntheticConsumptionSnapshot(
        state=state,
        consumer_id=_CONSUMER_ID,
        source=source,
        batch=batch,
        available_at=datetime(2026, 10, 1, 9, tzinfo=UTC),
    )


def _market_snapshot(
    *, workflow_id: str, request: MarketMonitoringRequest
) -> _SyntheticMarketSnapshot:
    return _SyntheticMarketSnapshot(
        workflow_id=workflow_id,
        request=request,
        records=(
            MarketPriceRecord(
                market_id="fixture-market",
                timestamp=_DAM_PRICE_OBSERVED_AT,
                price=EnergyPrice(amount_per_mwh=Decimal("42.00"), currency="AMD"),
            ),
        ),
        available_at=datetime(2026, 10, 1, 9, tzinfo=UTC),
    )


class _FixtureMarketPriceSource:
    def __init__(
        self, *, request: MarketMonitoringRequest, snapshot: _SyntheticMarketSnapshot
    ) -> None:
        self._request = request
        self._snapshot = snapshot

    async def fetch(
        self, *, market_id: EntityId, horizon_start: UtcDateTime, horizon_end: UtcDateTime
    ) -> tuple[MarketPriceRecord, ...]:
        if (market_id, horizon_start, horizon_end) != (
            self._request.market_id,
            self._request.horizon_start,
            self._request.horizon_end,
        ) or any(
            not horizon_start <= record.timestamp < horizon_end for record in self._snapshot.records
        ):
            raise InvalidRequestError("Market fixture source request is outside its scope.")
        return self._snapshot.records


class _WalkthroughIngestionContext(InMemoryParallelIngestionWorkflowContext):
    def __init__(self, *, workflow_id: str, plan: ParallelIngestionPlan) -> None:
        super().__init__({workflow_id: plan})
        self._workflow_id = workflow_id
        self._recorded_success: ParallelIngestionSuccess | None = None

    async def record_success(self, workflow_id: str, success: ParallelIngestionSuccess) -> None:
        await super().record_success(workflow_id, success)
        if workflow_id == self._workflow_id and self._recorded_success is None:
            self._recorded_success = success

    def recorded_here(self, *, workflow_id: str, success: ParallelIngestionSuccess) -> bool:
        return workflow_id == self._workflow_id and success is self._recorded_success


class _WalkthroughForecastingContext:
    def __init__(self, *, workflow_id: str) -> None:
        self._workflow_id = workflow_id
        self._delegate: InMemoryForecastingReadAfterWriteContext | None = None

    def prepare(self, *, plan: ForecastingPlan) -> None:
        if self._delegate is not None:
            raise InvalidRequestError("Forecasting plan is already prepared for this invocation.")
        self._delegate = InMemoryForecastingReadAfterWriteContext(
            context=InMemoryForecastingWorkflowContext({self._workflow_id: plan})
        )

    def _prepared_context(self, workflow_id: str) -> InMemoryForecastingReadAfterWriteContext:
        if workflow_id != self._workflow_id or self._delegate is None:
            raise ResourceNotFoundError("Forecasting context was not prepared for this workflow.")
        return self._delegate

    async def resolve_plan(self, *, state: WorkflowState) -> ForecastingPlan:
        return await self._prepared_context(state.workflow_id).resolve_plan(state=state)

    async def record_success(self, *, state: WorkflowState, success: ForecastingSuccess) -> None:
        await self._prepared_context(state.workflow_id).record_success(state=state, success=success)

    async def get_success(self, *, workflow_id: str) -> ForecastingSuccess:
        return await self._prepared_context(workflow_id).get_success(workflow_id=workflow_id)


class _FixtureRegulatorySources:
    async def embed_query(self, query_text: str) -> DocumentQueryEmbedding:
        return DocumentQueryEmbedding(vector=(1.0,))

    async def search(self, query: DocumentVectorSearchQuery) -> tuple[ExtractedDocumentChunk, ...]:
        return (
            ExtractedDocumentChunk(
                document_id="fixture-regulatory-document",
                chunk_id="fixture-capacity-rule",
                ordinal=0,
                text="Fixture rule: maximum proposed capacity is 8 MW.",
            ),
        )

    async def infer(
        self, *, chunks: tuple[ExtractedDocumentChunk, ...]
    ) -> tuple[RegulatoryConstraint, ...]:
        return (
            RegulatoryConstraint(
                constraint_id="fixture-capacity-rule",
                constraint_type="capacity_limit",
                description="Fixture maximum proposed capacity",
                effective_from=_DELIVERY_AT.date(),
                maximum_value=8.0,
                unit="MW",
            ),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class _SyntheticPosition:
    obligation_id: str
    workflow_id: str
    seller_id: str
    seller_portfolio_id: str
    market_id: str
    interval_start: datetime
    interval_end: datetime
    first_available_at: datetime
    sale_price: EnergyPrice
    committed_mwh: Decimal
    outstanding_purchase_mwh: Decimal


def _synthetic_position() -> _SyntheticPosition:
    return _SyntheticPosition(
        obligation_id="fixture-sale-obligation",
        workflow_id="fixture-proposal-workflow",
        seller_id="fixture-seller",
        seller_portfolio_id="fixture-portfolio",
        market_id="fixture-market",
        interval_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
        interval_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
        first_available_at=datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
        sale_price=EnergyPrice(amount_per_mwh=Decimal("45.00"), currency="AMD"),
        committed_mwh=Decimal("2"),
        outstanding_purchase_mwh=Decimal("2"),
    )


def _matching_dam_point(
    *,
    position: _SyntheticPosition,
    proposal_cutoff: datetime,
    request: PortfolioRiskAssessmentRequest | TradingStrategyBidRequest,
) -> PriceForecastPoint | None:
    if (
        position.workflow_id != request.workflow_id
        or position.seller_portfolio_id != request.portfolio_id
        or position.first_available_at > proposal_cutoff
        or position.outstanding_purchase_mwh != position.committed_mwh
    ):
        return None

    matches = [
        point
        for point in request.forecasting_success.dam_price_forecast
        if point.target_timestamp == position.interval_start
        and point.market_id == position.market_id
        and point.price.currency == position.sale_price.currency
    ]
    return matches[0] if len(matches) == 1 else None


class _FixtureAssessmentPort:
    def __init__(self, *, position: _SyntheticPosition, proposal_cutoff: datetime) -> None:
        self._position = position
        self._proposal_cutoff = proposal_cutoff

    def _expected_margin(self, request: PortfolioRiskAssessmentRequest) -> MoneyAmount | None:
        position = self._position
        point = _matching_dam_point(
            position=position, proposal_cutoff=self._proposal_cutoff, request=request
        )
        if point is None:
            return None

        revenue = position.committed_mwh * position.sale_price.amount_per_mwh
        purchase_cost = position.outstanding_purchase_mwh * point.price.amount_per_mwh
        return MoneyAmount(amount=revenue - purchase_cost, currency=point.price.currency)

    async def assess(self, *, request: PortfolioRiskAssessmentRequest) -> RiskAssessment:
        return RiskAssessment(
            assessment_id="fixture-risk-assessment",
            assessed_at=self._proposal_cutoff,
            delivery_timestamp=_DELIVERY_AT,
            risk_score=0.4,
            expected_margin=self._expected_margin(request),
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class _SyntheticPurchaseCap:
    obligation_id: str
    interval_start: datetime
    interval_end: datetime
    first_available_at: datetime
    price: EnergyPrice


@dataclass(frozen=True, slots=True, kw_only=True)
class _PurchaseCoverageFinding:
    obligation_id: str
    outstanding_purchase_mwh: Decimal
    interval_start: datetime
    interval_end: datetime
    purchase_ceiling: EnergyPrice | None = None


def _delivery_interval_hours(start: datetime, end: datetime) -> Decimal:
    elapsed = end.astimezone(UTC) - start.astimezone(UTC)
    return Decimal(elapsed // timedelta(microseconds=1)) / Decimal(3_600_000_000)


def _is_approved_coverage_buy(
    position: _SyntheticPosition, point: PriceForecastPoint, ceiling: EnergyPrice
) -> bool:
    return (
        position.obligation_id == "fixture-sale-obligation"
        and position.workflow_id == "fixture-proposal-workflow"
        and position.seller_id == "fixture-seller"
        and position.seller_portfolio_id == "fixture-portfolio"
        and position.market_id == "fixture-market"
        and position.interval_start == _DELIVERY_AT
        and position.interval_end == _DELIVERY_AT + timedelta(hours=1)
        and position.sale_price.currency == "AMD"
        and position.sale_price.amount_per_mwh == Decimal("45.00")
        and position.committed_mwh == position.outstanding_purchase_mwh == Decimal("2")
        and ceiling.amount_per_mwh == Decimal("44.00")
        and point.price.amount_per_mwh in (Decimal("42.00"), Decimal("49.00"))
    )


class _FixtureBidPort:
    def __init__(
        self,
        *,
        strategy_position: _SyntheticPosition | None,
        purchase_cap: _SyntheticPurchaseCap | None,
        proposal_cutoff: datetime,
        observe_purchase_coverage: Callable[[_PurchaseCoverageFinding | None], None] | None,
    ) -> None:
        self._strategy_position = strategy_position
        self._purchase_cap = purchase_cap
        self._proposal_cutoff = proposal_cutoff
        self._observe_purchase_coverage = observe_purchase_coverage

    async def propose_bids(self, *, request: TradingStrategyBidRequest) -> tuple[MarketBid, ...]:
        position = self._strategy_position
        point = (
            _matching_dam_point(
                position=position, proposal_cutoff=self._proposal_cutoff, request=request
            )
            if position is not None
            else None
        )
        finding = None
        purchase_ceiling = None
        if position is not None and point is not None:
            cap = self._purchase_cap
            if (
                cap is not None
                and cap.obligation_id == position.obligation_id
                and cap.interval_start == position.interval_start
                and cap.interval_end == position.interval_end
                and cap.price.currency == position.sale_price.currency
                and cap.first_available_at <= self._proposal_cutoff
            ):
                purchase_ceiling = cap.price
            finding = _PurchaseCoverageFinding(
                obligation_id=position.obligation_id,
                outstanding_purchase_mwh=position.outstanding_purchase_mwh,
                interval_start=position.interval_start,
                interval_end=position.interval_end,
                purchase_ceiling=purchase_ceiling,
            )
        if self._observe_purchase_coverage is not None:
            self._observe_purchase_coverage(finding)

        sell = MarketBid(
            bid_id="fixture-bid-proposal",
            created_at=self._proposal_cutoff,
            delivery_timestamp=_DELIVERY_AT,
            side=BidSide.SELL,
            quantity_mw=5.0,
            limit_price=EnergyPrice(amount_per_mwh=Decimal("46.00"), currency="AMD"),
        )
        if (
            position is None
            or point is None
            or purchase_ceiling is None
            or not _is_approved_coverage_buy(position, point, purchase_ceiling)
        ):
            return (sell,)

        hours = _delivery_interval_hours(position.interval_start, position.interval_end)
        buy = MarketBid(
            bid_id="fixture-coverage-buy-proposal",
            created_at=self._proposal_cutoff,
            delivery_timestamp=point.target_timestamp,
            side=BidSide.BUY,
            quantity_mw=float(position.outstanding_purchase_mwh / hours),
            limit_price=purchase_ceiling,
        )
        return (sell, buy)


def _ingestion_plan() -> ParallelIngestionPlan:
    return ParallelIngestionPlan(
        weather_and_renewable_forecast=WeatherAndRenewableForecastRequest(
            location_id="fixture-location", horizon_start=_OBSERVED_AT, horizon_end=_HORIZON_END
        ),
        hydro_resources=HydroResourcesRequest(
            resource_id="fixture-hydro", horizon_start=_OBSERVED_AT, horizon_end=_HORIZON_END
        ),
        generation_availability=GenerationAvailabilityRequest(
            asset_id="fixture-asset", horizon_start=_OBSERVED_AT, horizon_end=_HORIZON_END
        ),
        news_intelligence=NewsIntelligenceRequest(
            horizon_start=_OBSERVED_AT, horizon_end=_HORIZON_END
        ),
        market_monitoring=MarketMonitoringRequest(
            market_id="fixture-market",
            horizon_start=_MARKET_HORIZON_START,
            horizon_end=_MARKET_HORIZON_END,
        ),
    )


def _forecasting_plan(
    *,
    load_history: tuple[ConsumptionRecord, ...],
    market_history: tuple[MarketPriceRecord, ...],
) -> ForecastingPlan:
    return ForecastingPlan(
        consumer_load_request=ConsumerLoadForecastModelRequest(
            forecast_run_id="fixture-load-forecast",
            generated_at=_GENERATED_AT,
            consumer_id=_CONSUMER_ID,
            history=load_history,
            target_timestamps=(_DELIVERY_AT,),
        ),
        dam_price_request=DAMPriceForecastModelRequest(
            forecast_run_id="fixture-price-forecast",
            generated_at=_GENERATED_AT,
            market_id="fixture-market",
            currency="AMD",
            history=market_history,
            target_timestamps=(_DELIVERY_AT,),
        ),
    )


def _ingestion_failure_handler() -> ParallelIngestionFailureRuntimeHandlingService:
    resolution = ParallelIngestionFailureContextResolutionService(
        StrictSingleParallelIngestionFailureSelector(),
        InitialParallelIngestionAttemptNumberSource(),
    )
    decision = ParallelIngestionFailureDecisionService(InitialParallelIngestionFailurePolicy())
    return ParallelIngestionFailureRuntimeHandlingService(
        ParallelIngestionFailureContextPreparationService(resolution),
        ParallelIngestionFailureHandlingService(decision),
    )


def _initial_workflow_state() -> WorkflowState:
    return WorkflowState(
        workflow_id="fixture-proposal-workflow",
        portfolio_id="fixture-portfolio",
        delivery_date=_DELIVERY_AT.date(),
        correlation_id="fixture-proposal-walkthrough",
        phase=WorkflowPhase.CONTRACT,
        status=WorkflowStatus.RUNNING,
    )


async def run_proposal_walkthrough(
    *,
    strategy_position: _SyntheticPosition | None = None,
    purchase_cap: _SyntheticPurchaseCap | None = None,
    observe_purchase_coverage: Callable[[_PurchaseCoverageFinding | None], None] | None = None,
) -> RiskAndBidProposalHandoff:
    """Return the fixture handoff and optionally report the strategy's coverage finding."""
    handoff = await _execute_walkthrough(
        decision_outcome=None,
        strategy_position=strategy_position,
        purchase_cap=purchase_cap,
        observe_purchase_coverage=observe_purchase_coverage,
    )
    assert handoff is not None  # The explicit ADR-230 route cannot return a decision stop.
    return handoff


def _build_proposal_execution(
    *,
    forecast_context: ForecastingSuccessReadPort,
    position: _SyntheticPosition,
    strategy_position: _SyntheticPosition | None,
    purchase_cap: _SyntheticPurchaseCap | None,
    observe_purchase_coverage: Callable[[_PurchaseCoverageFinding | None], None] | None,
) -> RiskAndBidProposalExecutionService:
    assessment_port = _FixtureAssessmentPort(position=position, proposal_cutoff=_PROPOSAL_CUTOFF)
    bid_port = _FixtureBidPort(
        strategy_position=strategy_position,
        purchase_cap=purchase_cap,
        proposal_cutoff=_PROPOSAL_CUTOFF,
        observe_purchase_coverage=observe_purchase_coverage,
    )
    risk_service = build_portfolio_risk_execution_service(
        forecast_reader=forecast_context, assessment_port=assessment_port
    )
    handoff_service = build_trading_strategy_proposal_handoff_service(bid_port=bid_port)
    return RiskAndBidProposalExecutionService(
        forecast_reader=forecast_context, risk_service=risk_service, handoff_service=handoff_service
    )


async def _execute_walkthrough(
    *,
    decision_outcome: Literal["positive", "negative", "absent"] | None,
    strategy_position: _SyntheticPosition | None,
    purchase_cap: _SyntheticPurchaseCap | None,
    observe_purchase_coverage: Callable[[_PurchaseCoverageFinding | None], None] | None,
) -> RiskAndBidProposalHandoff | None:
    state = _initial_workflow_state()
    workflow_id = state.workflow_id
    position = _synthetic_position()
    ingestion_plan = _ingestion_plan()
    market_request = ingestion_plan.market_monitoring
    market_snapshot = _market_snapshot(workflow_id=workflow_id, request=market_request)
    ingestion_context = _WalkthroughIngestionContext(workflow_id=workflow_id, plan=ingestion_plan)
    ingestion_reader: ParallelIngestionSuccessReadPort = ingestion_context
    regulatory_context = InMemoryRegulatoryIntelligenceWorkflowContext(
        {workflow_id: RegulatoryIntelligenceWorkflowRequest(query_text="Fixture capacity", limit=1)}
    )
    forecast_context = _WalkthroughForecastingContext(workflow_id=workflow_id)

    ingestion_step = ParallelIngestionWorkflowStep(
        context=ingestion_context,
        executor=ConcurrentParallelIngestionExecutor(
            weather_and_renewable_forecast=WeatherAndRenewableForecastAgent(
                _FixtureWeatherSource()
            ),
            hydro_resources=HydroResourcesAgent(_FixtureHydroSource()),
            generation_availability=GenerationAvailabilityAgent(
                _FixtureGenerationAvailabilitySource()
            ),
            news_intelligence=NewsIntelligenceAgent(_FixtureNewsSource()),
            market_monitoring=MarketMonitoringAgent(
                _FixtureMarketPriceSource(request=market_request, snapshot=market_snapshot)
            ),
        ),
    )
    regulatory_sources = _FixtureRegulatorySources()
    query_execution = build_regulatory_intelligence_query_execution(
        document_query_embedding_port=regulatory_sources,
        document_vector_search_port=regulatory_sources,
        regulatory_constraint_inference_port=regulatory_sources,
    )
    regulatory_node = RegulatoryIntelligenceWorkflowNodeAdapter(
        context=regulatory_context,
        workflow_step=RegulatoryIntelligenceWorkflowStep(query_execution),
    )
    graph = build_workflow_graph(
        regulatory_intelligence_node=regulatory_node,
        parallel_ingestion_step=ingestion_step,
        parallel_ingestion_failure_runtime_handler=_ingestion_failure_handler(),
        forecasting_step=build_forecasting_workflow_step_from_model_ports(
            consumer_load_model=PreviousDayPersistenceConsumerLoadForecastModel(),
            dam_price_model=PreviousDayPersistenceDAMPriceForecastModel(),
            context=forecast_context,
        ),
        forecasting_failure_runtime_handler=build_forecasting_failure_runtime_handler(
            selector=StrictSingleForecastingFailureSelector(),
            attempt_number_source=InitialForecastingAttemptNumberSource(),
            policy=InitialForecastingFailurePolicy(),
        ),
    )

    async def prepare_and_run_forecasting(forecasting_state: WorkflowState) -> WorkflowState:
        key = forecasting_state.workflow_id
        ingestion = await ingestion_reader.get_success(workflow_id=key)
        history = ingestion.market_monitoring.records
        available_at = market_snapshot.available_at
        # The exact request and recorded aggregate distinguish invocations even for ().
        if (
            market_snapshot.workflow_id != key
            or market_snapshot.request is not market_request
            or not ingestion_context.recorded_here(workflow_id=key, success=ingestion)
            or history is not market_snapshot.records
            or available_at is None
            or available_at.utcoffset() is None
            or available_at >= _GENERATED_AT
        ):
            raise InvalidRequestError("A matching market snapshot must be available before issue.")

        source: StructuredIngestionPort[ConsumptionRecord] = ConsumptionCsvAdapter(
            path=_CONSUMPTION_HISTORY_PATH, source_name="fixture-consumption"
        )
        batch = await source.ingest()
        if batch.dlq_records or any(
            diagnostic.severity is DiagnosticSeverity.ERROR for diagnostic in batch.diagnostics
        ):
            raise InvalidRequestError("The consumption snapshot contains rejected source data.")

        snapshot = _consumption_snapshot(state=forecasting_state, source=source, batch=batch)
        consumption_available_at = snapshot.available_at
        # Object associations also distinguish repeated workflow keys and empty batches.
        if (
            snapshot.state is not forecasting_state
            or snapshot.consumer_id != _CONSUMER_ID
            or snapshot.source is not source
            or snapshot.batch is not batch
            or consumption_available_at is None
            or consumption_available_at.utcoffset() is None
            or consumption_available_at >= _GENERATED_AT
        ):
            raise InvalidRequestError(
                "A matching consumption snapshot must be available before issue."
            )
        if any(
            record.consumer_id != _CONSUMER_ID or record.timestamp > consumption_available_at
            for record in batch.records
        ):
            raise InvalidRequestError(
                "The consumption observations are outside the snapshot scope."
            )

        forecast_context.prepare(
            plan=_forecasting_plan(load_history=batch.records, market_history=history)
        )
        return await run_forecasting_graph(graph, forecasting_state)

    await regulatory_node.run(state)
    if decision_outcome is not None:
        commercial_result = qualify_synthetic_sale(
            evidence=SyntheticSaleEvidence(
                workflow_id=position.workflow_id,
                seller_id=position.seller_id,
                direction="SELL",
                committed_mwh=float(position.committed_mwh),
                delivery_start=position.interval_start,
                delivery_end=position.interval_end,
                source_reference=position.obligation_id,
                first_available_at=position.first_available_at,
                source_kind="prior_confirmation",
            ),
            proposal_cutoff=_PROPOSAL_CUTOFF,
        )
        decision = (
            None
            if decision_outcome == "absent"
            else ContractCompletionDecision(workflow_id=workflow_id, outcome=decision_outcome)
        )
        chief = ChiefOrchestratorAgent(
            regulatory_reader=regulatory_context,
            ingestion_reader=ingestion_context,
            run_ingestion=partial(run_ingestion_graph, graph),
            run_forecasting=prepare_and_run_forecasting,
            proposal_execution=_build_proposal_execution(
                forecast_context=forecast_context,
                position=position,
                strategy_position=strategy_position,
                purchase_cap=purchase_cap,
                observe_purchase_coverage=observe_purchase_coverage,
            ),
        )
        result = await chief.run(
            ChiefOrchestratorRequest(
                state=state, commercial_result=commercial_result, decision=decision
            )
        )
        final = result.state
        if result.proposal_handoff is not None:
            if (final.phase, final.status) == (WorkflowPhase.RISK_AND_BID, WorkflowStatus.RUNNING):
                return result.proposal_handoff
            raise InvalidRequestError("Unexpected Chief Orchestrator result.")
        if final is state:
            # Diagnose the gate's stop before printing an operator explanation.
            regulatory_result = await regulatory_context.get_result(workflow_id=workflow_id)
            if (
                commercial_result is None
                or commercial_result.workflow_id != workflow_id
                or not regulatory_result.constraints
            ):
                raise InvalidRequestError("CONTRACT stopped: fixture evidence is incomplete.")
            if decision_outcome == "positive":
                raise InvalidRequestError("CONTRACT stopped despite a positive operator decision.")
            return None
        if (final.phase, final.status) == (WorkflowPhase.INGESTION, WorkflowStatus.FAILED):
            raise InvalidRequestError(
                "Expected ingestion graph result forecasting/running, got ingestion/failed."
            )
        if (final.phase, final.status) == (WorkflowPhase.FORECASTING, WorkflowStatus.FAILED):
            raise InvalidRequestError(
                "Risk & Bid proposal continuation requires risk_and_bid phase and running status."
            )
        raise InvalidRequestError("Unexpected Chief Orchestrator result.")

    ingestion_payload = await graph.ainvoke(replace(state, phase=WorkflowPhase.INGESTION))
    forecasting_state = WorkflowState(**ingestion_payload)
    if (
        forecasting_state.phase is not WorkflowPhase.FORECASTING
        or forecasting_state.status is not WorkflowStatus.RUNNING
    ):
        message = (
            "Expected ingestion graph result forecasting/running, got "
            f"{forecasting_state.phase.value}/{forecasting_state.status.value}."
        )
        raise InvalidRequestError(message)

    returned_state = await prepare_and_run_forecasting(forecasting_state)
    coordinator = _build_proposal_execution(
        forecast_context=forecast_context,
        position=position,
        strategy_position=strategy_position,
        purchase_cap=purchase_cap,
        observe_purchase_coverage=observe_purchase_coverage,
    )
    return await continue_to_proposals(
        returned_state,
        ingestion_reader=ingestion_context,
        regulatory_reader=regulatory_context,
        coordinator=coordinator,
    )


def _print_handoff(handoff: RiskAndBidProposalHandoff) -> None:
    print(
        f"Offline fixture workflow {handoff.workflow_id}: {len(handoff.bid_proposals)} proposal(s)"
    )
    margin = handoff.risk_assessment.expected_margin
    if margin is None:
        margin_text = "unavailable"
    else:
        amount = format(margin.amount, "+.2f") if margin.amount else "0.00"
        margin_text = f"{amount} {margin.currency}"
    print(f"Synthetic position margin: {margin_text}")

    for proposal in handoff.bid_proposals:
        delivery = proposal.delivery_timestamp.astimezone(UTC)
        limit = proposal.limit_price
        print(
            f"Fixture proposal: {proposal.side.value.upper()} {proposal.quantity_mw} MW"
            f" | delivery {delivery:%Y-%m-%d %H:%M} UTC"
            f" | limit {limit.amount_per_mwh:.2f} {limit.currency}/MWh"
        )


def _print_purchase_coverage(finding: _PurchaseCoverageFinding | None) -> None:
    if finding is None:
        print("Synthetic purchase coverage: unavailable")
        return

    start = finding.interval_start.astimezone(UTC)
    end = finding.interval_end.astimezone(UTC)
    hours = _delivery_interval_hours(start, end)
    energy = finding.outstanding_purchase_mwh
    average_mw = energy / hours
    ceiling = finding.purchase_ceiling
    if ceiling is None:
        ceiling_text = "undetermined"
        coverage_cost_text = "undetermined"
    else:
        ceiling_text = f"{ceiling.amount_per_mwh:.2f} {ceiling.currency}/MWh"
        coverage_cost = energy * ceiling.amount_per_mwh
        coverage_cost_text = f"{coverage_cost:.2f} {ceiling.currency}"
    print(
        f"Synthetic purchase coverage: {finding.obligation_id} | "
        f"{energy:f} MWh over {hours:f} h | {average_mw:f} MW | "
        f"{start:%Y-%m-%d %H:%M}–{end:%H:%M} UTC"
        f" | purchase ceiling {ceiling_text}"
        f" | full coverage cost at hypothetical BUY limit {coverage_cost_text}"
    )


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--show-coverage", action="store_true")
    parser.add_argument(
        "--decision-aware", nargs="?", choices=("positive", "negative"), default=argparse.SUPPRESS
    )
    args = parser.parse_args()
    decision_outcome: Literal["positive", "negative", "absent"] | None = None
    if hasattr(args, "decision_aware"):
        parsed_decision: Literal["positive", "negative"] | None = args.decision_aware
        decision_outcome = parsed_decision or "absent"

    purchase_cap = None
    if args.show_coverage:
        purchase_cap = _SyntheticPurchaseCap(
            obligation_id="fixture-sale-obligation",
            interval_start=datetime(2026, 10, 1, 16, tzinfo=UTC),
            interval_end=datetime(2026, 10, 1, 17, tzinfo=UTC),
            first_available_at=datetime(2026, 10, 1, 10, 30, tzinfo=UTC),
            price=EnergyPrice(amount_per_mwh=Decimal("44.00"), currency="AMD"),
        )

    observations: list[_PurchaseCoverageFinding | None] = []
    handoff = asyncio.run(
        _execute_walkthrough(
            decision_outcome=decision_outcome,
            strategy_position=_synthetic_position() if args.show_coverage else None,
            purchase_cap=purchase_cap,
            observe_purchase_coverage=observations.append if args.show_coverage else None,
        )
    )
    if handoff is None:
        if decision_outcome == "negative":
            print("CONTRACT stopped: the operator declined ingestion.")
        else:
            print("CONTRACT stopped: the operator decision is missing.")
        return
    if decision_outcome is not None:
        print("CONTRACT decision: operator authorized ingestion.")
    _print_handoff(handoff)
    if args.show_coverage:
        if len(observations) != 1:
            raise RuntimeError("Expected exactly one purchase coverage observation")
        _print_purchase_coverage(observations[0])


if __name__ == "__main__":
    _main()
