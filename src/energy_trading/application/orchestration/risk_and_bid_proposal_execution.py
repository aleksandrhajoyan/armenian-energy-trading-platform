"""Application-owned sequencing for a single Risk & Bid proposal handoff."""

from datetime import date

from energy_trading.application.orchestration.forecasting_success_read import (
    ForecastingSuccessReadPort,
)
from energy_trading.application.orchestration.portfolio_risk_execution import (
    PortfolioRiskExecutionService,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_handoff import (
    RiskAndBidProposalHandoff,
)
from energy_trading.application.orchestration.trading_strategy_proposal_handoff import (
    TradingStrategyProposalHandoffService,
)
from energy_trading.domain.models.observations import GenerationAvailabilityRecord, HydroRecord
from energy_trading.domain.models.regulatory import RegulatoryConstraint
from energy_trading.domain.value_objects.quantities import EntityId


class RiskAndBidProposalExecutionService:
    """Read one published forecast and reuse it for assessment and proposal."""

    def __init__(
        self,
        *,
        forecast_reader: ForecastingSuccessReadPort,
        risk_service: PortfolioRiskExecutionService,
        handoff_service: TradingStrategyProposalHandoffService,
    ) -> None:
        self._forecast_reader = forecast_reader
        self._risk_service = risk_service
        self._handoff_service = handoff_service

    async def execute(
        self,
        *,
        workflow_id: str,
        portfolio_id: EntityId,
        delivery_date: date,
        generation_availability: tuple[GenerationAvailabilityRecord, ...],
        hydro_resources: tuple[HydroRecord, ...],
        regulatory_constraints: tuple[RegulatoryConstraint, ...],
    ) -> RiskAndBidProposalHandoff:
        """Return the downstream proposal handoff and propagate any failure."""
        forecast = await self._forecast_reader.get_success(workflow_id=workflow_id)
        assessment = await self._risk_service.execute_with_forecast(
            workflow_id=workflow_id,
            portfolio_id=portfolio_id,
            delivery_date=delivery_date,
            forecasting_success=forecast,
            generation_availability=generation_availability,
            hydro_resources=hydro_resources,
            regulatory_constraints=regulatory_constraints,
        )
        return await self._handoff_service.execute(
            workflow_id=workflow_id,
            portfolio_id=portfolio_id,
            delivery_date=delivery_date,
            forecasting_success=forecast,
            risk_assessment=assessment,
            generation_availability=generation_availability,
            regulatory_constraints=regulatory_constraints,
        )
