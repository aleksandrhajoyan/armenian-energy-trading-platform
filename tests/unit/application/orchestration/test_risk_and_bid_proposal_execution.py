"""Exercise the proposal sequence through its public application entry point."""

from datetime import date
from unittest.mock import Mock, create_autospec

import pytest

from energy_trading.application.errors import DependencyUnavailableError
from energy_trading.application.orchestration.forecasting_success import ForecastingSuccess
from energy_trading.application.orchestration.forecasting_success_read import (
    ForecastingSuccessReadPort,
)
from energy_trading.application.orchestration.portfolio_risk_execution import (
    PortfolioRiskExecutionService,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_execution import (
    RiskAndBidProposalExecutionService,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_handoff import (
    RiskAndBidProposalHandoff,
)
from energy_trading.application.orchestration.trading_strategy_proposal_handoff import (
    TradingStrategyProposalHandoffService,
)
from energy_trading.domain.models.observations import HydroRecord
from energy_trading.domain.models.trading import RiskAssessment
from tests.unit.domain._factories import amd_money, availability, bid, constraint, utc

_WORKFLOW_ID = "workflow-213"
_PORTFOLIO_ID = "portfolio-213"
_DELIVERY_DATE = date(2026, 10, 1)
_GENERATION = (availability(),)
_HYDRO = (
    HydroRecord(
        resource_id="hydro-1",
        timestamp=utc(),
        reservoir_level_m=12.5,
        available_generation_mw=4.0,
    ),
)
_REGULATORY = (constraint(),)
_FORECAST = ForecastingSuccess(consumer_load_forecast=(), dam_price_forecast=())
_ASSESSMENT = RiskAssessment(
    assessment_id="assessment-213",
    assessed_at=utc(hour=9),
    delivery_timestamp=utc(hour=16),
    risk_score=0.4,
    expected_margin=amd_money("1500.00"),
    value_at_risk=amd_money("250.00"),
    notes="Fixture assessment",
)
_HANDOFF = RiskAndBidProposalHandoff(
    workflow_id=_WORKFLOW_ID,
    portfolio_id=_PORTFOLIO_ID,
    delivery_date=_DELIVERY_DATE,
    forecasting_success=_FORECAST,
    risk_assessment=_ASSESSMENT,
    bid_proposals=(bid(),),
)
_STEPS = ("reader.get_success", "risk.execute_with_forecast", "handoff.execute")


@pytest.fixture
def stack() -> tuple[RiskAndBidProposalExecutionService, Mock]:
    calls = Mock()
    reader = create_autospec(ForecastingSuccessReadPort, instance=True, spec_set=True)
    risk = create_autospec(PortfolioRiskExecutionService, instance=True, spec_set=True)
    handoff = create_autospec(TradingStrategyProposalHandoffService, instance=True, spec_set=True)
    reader.get_success.return_value = _FORECAST
    risk.execute_with_forecast.return_value = _ASSESSMENT
    handoff.execute.return_value = _HANDOFF
    calls.attach_mock(reader, "reader")
    calls.attach_mock(risk, "risk")
    calls.attach_mock(handoff, "handoff")
    return RiskAndBidProposalExecutionService(
        forecast_reader=reader, risk_service=risk, handoff_service=handoff
    ), calls


async def _execute(service: RiskAndBidProposalExecutionService) -> RiskAndBidProposalHandoff:
    return await service.execute(
        workflow_id=_WORKFLOW_ID,
        portfolio_id=_PORTFOLIO_ID,
        delivery_date=_DELIVERY_DATE,
        generation_availability=_GENERATION,
        hydro_resources=_HYDRO,
        regulatory_constraints=_REGULATORY,
    )


async def test_execute_reads_once_and_reuses_results_by_identity(
    stack: tuple[RiskAndBidProposalExecutionService, Mock],
) -> None:
    service, calls = stack

    result = await _execute(service)

    assert result is _HANDOFF
    assert [entry[0] for entry in calls.mock_calls] == list(_STEPS)
    calls.reader.get_success.assert_awaited_once_with(workflow_id=_WORKFLOW_ID)
    risk = calls.risk.execute_with_forecast
    handoff = calls.handoff.execute
    common = {
        "workflow_id": _WORKFLOW_ID,
        "portfolio_id": _PORTFOLIO_ID,
        "delivery_date": _DELIVERY_DATE,
        "forecasting_success": _FORECAST,
        "generation_availability": _GENERATION,
        "regulatory_constraints": _REGULATORY,
    }
    risk.assert_awaited_once_with(**common, hydro_resources=_HYDRO)
    handoff.assert_awaited_once_with(**common, risk_assessment=_ASSESSMENT)
    assert risk.await_args.kwargs["forecasting_success"] is _FORECAST
    assert handoff.await_args.kwargs["forecasting_success"] is _FORECAST
    assert handoff.await_args.kwargs["risk_assessment"] is _ASSESSMENT


@pytest.mark.parametrize("failing_step", range(len(_STEPS)), ids=_STEPS)
async def test_execute_propagates_the_original_failure_and_stops(
    stack: tuple[RiskAndBidProposalExecutionService, Mock],
    failing_step: int,
) -> None:
    service, calls = stack
    awaits = (calls.reader.get_success, calls.risk.execute_with_forecast, calls.handoff.execute)
    error = DependencyUnavailableError("Injected dependency failure.")
    awaits[failing_step].side_effect = error

    with pytest.raises(DependencyUnavailableError) as raised:
        await _execute(service)

    assert raised.value is error
    assert [entry[0] for entry in calls.mock_calls] == list(_STEPS[: failing_step + 1])
    assert [step.await_count for step in awaits] == [
        int(index <= failing_step) for index in range(len(_STEPS))
    ]
