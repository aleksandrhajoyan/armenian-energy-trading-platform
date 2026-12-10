"""Portfolio & Risk explicit-forecast execution path contract (Chunk 211).

These tests verify that a caller-supplied ``ForecastingSuccess`` reaches the
assessment request by identity without any forecast read, that the legacy
reader-based ``execute`` reads once and forwards to the explicit path, and
that failures propagate unchanged. They do not prove any risk methodology,
do not establish that the supplied inputs are sufficient for a complete or
acceptable risk assessment, and do not test durable snapshot consistency.
Assessments are explicit test doubles, not results of a risk engine.
"""

from __future__ import annotations

import asyncio
import inspect
from datetime import date

import pytest

from energy_trading.application.agents.base import AgentName, AgentPort
from energy_trading.application.errors import (
    DependencyUnavailableError,
    ResourceNotFoundError,
)
from energy_trading.application.orchestration.forecasting_success import ForecastingSuccess
from energy_trading.application.orchestration.forecasting_success_read import (
    ForecastingSuccessReadPort,
)
from energy_trading.application.orchestration.portfolio_risk_execution import (
    PortfolioRiskExecutionService,
)
from energy_trading.application.ports.portfolio_risk_assessment import (
    PortfolioRiskAssessmentRequest,
)
from energy_trading.domain.models.forecasting import LoadForecastPoint, PriceForecastPoint
from energy_trading.domain.models.observations import GenerationAvailabilityRecord, HydroRecord
from energy_trading.domain.models.regulatory import RegulatoryConstraint
from energy_trading.domain.models.trading import RiskAssessment
from tests.unit.domain._factories import amd_money, amd_price, availability, constraint, utc

_WORKFLOW_ID = "workflow-risk-explicit-1"
_OTHER_WORKFLOW_ID = "workflow-risk-explicit-2"
_MSG_SUCCESS_NOT_FOUND = "Forecasting success was not found."


class _RecordingForecastReader:
    """Test-only reader fake. Not a storage adapter and not a production reader."""

    def __init__(
        self,
        successes: dict[str, ForecastingSuccess] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.successes = successes or {}
        self.error = error
        self.calls: list[str] = []

    async def get_success(self, *, workflow_id: str) -> ForecastingSuccess:
        self.calls.append(workflow_id)
        if self.error is not None:
            raise self.error
        return self.successes[workflow_id]


class _ForbiddenForecastReader:
    """Test-only reader that fails the test if the explicit path reads at all."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def get_success(self, *, workflow_id: str) -> ForecastingSuccess:
        self.calls.append(workflow_id)
        msg = "explicit-forecast execution must not read forecasts"
        raise AssertionError(msg)


class _FakeRiskAgent:
    """Test-only structural agent fake. Not a risk engine."""

    def __init__(
        self,
        results: dict[str, RiskAssessment] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.results = results or {}
        self.error = error
        self.calls: list[PortfolioRiskAssessmentRequest] = []

    @property
    def name(self) -> AgentName:
        return AgentName.PORTFOLIO_AND_RISK

    async def run(self, request: PortfolioRiskAssessmentRequest) -> RiskAssessment:
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        return self.results[request.workflow_id]


class _GatedRiskAgent:
    """Test-only agent that parks each call on a per-workflow event gate."""

    def __init__(self, results: dict[str, RiskAssessment]) -> None:
        self.results = results
        self.entered = {workflow_id: asyncio.Event() for workflow_id in results}
        self.release = {workflow_id: asyncio.Event() for workflow_id in results}
        self.calls: list[PortfolioRiskAssessmentRequest] = []

    @property
    def name(self) -> AgentName:
        return AgentName.PORTFOLIO_AND_RISK

    async def run(self, request: PortfolioRiskAssessmentRequest) -> RiskAssessment:
        self.calls.append(request)
        self.entered[request.workflow_id].set()
        await self.release[request.workflow_id].wait()
        return self.results[request.workflow_id]


def _as_reader(
    reader: _RecordingForecastReader | _ForbiddenForecastReader,
) -> ForecastingSuccessReadPort:
    """Mypy-visible structural assignment to the published read port."""

    return reader


def _as_agent_port(
    agent: _FakeRiskAgent | _GatedRiskAgent,
) -> AgentPort[PortfolioRiskAssessmentRequest, RiskAssessment]:
    """Mypy-visible structural assignment to the shared agent port."""

    return agent


def _service(
    reader: _RecordingForecastReader | _ForbiddenForecastReader,
    agent: _FakeRiskAgent | _GatedRiskAgent,
) -> PortfolioRiskExecutionService:
    return PortfolioRiskExecutionService(
        forecast_reader=_as_reader(reader), risk_agent=_as_agent_port(agent)
    )


def _success(*, value_mw: float = 3.25, price: str = "45.00") -> ForecastingSuccess:
    load_point = LoadForecastPoint.model_validate(
        {
            "forecast_run_id": "run-1",
            "consumer_id": "consumer-1",
            "generated_at": utc(),
            "target_timestamp": utc(hour=16),
            "value_mw": value_mw,
        }
    )
    price_point = PriceForecastPoint.model_validate(
        {
            "forecast_run_id": "run-1",
            "market_id": "market-1",
            "generated_at": utc(),
            "target_timestamp": utc(hour=16),
            "price": amd_price(price),
        }
    )
    return ForecastingSuccess(
        consumer_load_forecast=(load_point,),
        dam_price_forecast=(price_point,),
    )


def _hydro() -> HydroRecord:
    return HydroRecord.model_validate(
        {
            "resource_id": "hydro-1",
            "timestamp": utc(),
            "reservoir_level_m": 12.5,
            "available_generation_mw": 4.0,
        }
    )


def _assessment(**overrides: object) -> RiskAssessment:
    values: dict[str, object] = {
        "assessment_id": "assessment-1",
        "assessed_at": utc(hour=9),
        "delivery_timestamp": utc(day=2, hour=16),
        "risk_score": 0.4,
        "expected_margin": amd_money("1500.00"),
        "value_at_risk": amd_money("250.00"),
        "notes": "caller-prepared assessment",
    }
    values.update(overrides)
    return RiskAssessment.model_validate(values)


def _inputs() -> tuple[
    tuple[GenerationAvailabilityRecord, ...],
    tuple[HydroRecord, ...],
    tuple[RegulatoryConstraint, ...],
]:
    return (availability(),), (_hydro(),), (constraint(),)


def test_fakes_do_not_inherit_published_protocols() -> None:
    for fake in (_RecordingForecastReader, _ForbiddenForecastReader):
        assert ForecastingSuccessReadPort not in fake.__mro__
        assert fake.__bases__ == (object,)
    for agent in (_FakeRiskAgent, _GatedRiskAgent):
        assert AgentPort not in agent.__mro__
        assert agent.__bases__ == (object,)


def test_execute_with_forecast_requires_exact_keyword_only_inputs() -> None:
    assert inspect.iscoroutinefunction(PortfolioRiskExecutionService.execute_with_forecast)
    parameters = inspect.signature(PortfolioRiskExecutionService.execute_with_forecast).parameters
    assert tuple(parameters) == (
        "self",
        "workflow_id",
        "portfolio_id",
        "delivery_date",
        "forecasting_success",
        "generation_availability",
        "hydro_resources",
        "regulatory_constraints",
    )
    for name, parameter in parameters.items():
        if name == "self":
            continue
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
        assert parameter.default is inspect.Parameter.empty


def test_legacy_execute_signature_is_unchanged() -> None:
    parameters = inspect.signature(PortfolioRiskExecutionService.execute).parameters
    assert tuple(parameters) == (
        "self",
        "workflow_id",
        "portfolio_id",
        "delivery_date",
        "generation_availability",
        "hydro_resources",
        "regulatory_constraints",
    )


async def test_explicit_forecast_reaches_request_by_identity_without_reading() -> None:
    success = _success()
    consumer_load_forecast = success.consumer_load_forecast
    dam_price_forecast = success.dam_price_forecast
    generation, hydro, constraints = _inputs()
    assessment = _assessment()
    snapshot = assessment.model_dump()
    reader = _RecordingForecastReader({_WORKFLOW_ID: _success(value_mw=99.0)})
    agent = _FakeRiskAgent({_WORKFLOW_ID: assessment})
    workflow_id = _WORKFLOW_ID
    portfolio_id = "portfolio-1"
    delivery_date = date(2026, 10, 2)

    result = await _service(reader, agent).execute_with_forecast(
        workflow_id=workflow_id,
        portfolio_id=portfolio_id,
        delivery_date=delivery_date,
        forecasting_success=success,
        generation_availability=generation,
        hydro_resources=hydro,
        regulatory_constraints=constraints,
    )

    assert reader.calls == []
    assert len(agent.calls) == 1
    request = agent.calls[0]
    assert type(request) is PortfolioRiskAssessmentRequest
    assert request.workflow_id is workflow_id
    assert request.portfolio_id is portfolio_id
    assert request.delivery_date is delivery_date
    assert request.forecasting_success is success
    assert request.forecasting_success.consumer_load_forecast is consumer_load_forecast
    assert request.forecasting_success.dam_price_forecast is dam_price_forecast
    assert request.generation_availability is generation
    assert request.hydro_resources is hydro
    assert request.regulatory_constraints is constraints
    assert result is assessment
    assert result.model_dump() == snapshot


async def test_explicit_path_succeeds_when_reader_would_fail_if_called() -> None:
    success = _success()
    assessment = _assessment()
    reader = _ForbiddenForecastReader()
    agent = _FakeRiskAgent({_WORKFLOW_ID: assessment})
    generation, hydro, constraints = _inputs()

    result = await _service(reader, agent).execute_with_forecast(
        workflow_id=_WORKFLOW_ID,
        portfolio_id="portfolio-1",
        delivery_date=date(2026, 10, 2),
        forecasting_success=success,
        generation_availability=generation,
        hydro_resources=hydro,
        regulatory_constraints=constraints,
    )

    assert result is assessment
    assert reader.calls == []
    assert len(agent.calls) == 1
    assert agent.calls[0].forecasting_success is success


async def test_legacy_execute_reads_once_and_delegates_to_explicit_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    success = _success()
    generation, hydro, constraints = _inputs()
    assessment = _assessment()
    reader = _RecordingForecastReader({_WORKFLOW_ID: success})
    agent = _FakeRiskAgent({_WORKFLOW_ID: assessment})
    service = _service(reader, agent)
    delivery_date = date(2026, 10, 2)
    forwarded: list[dict[str, object]] = []
    original = service.execute_with_forecast

    async def _recording_execute_with_forecast(
        *,
        workflow_id: str,
        portfolio_id: str,
        delivery_date: date,
        forecasting_success: ForecastingSuccess,
        generation_availability: tuple[GenerationAvailabilityRecord, ...],
        hydro_resources: tuple[HydroRecord, ...],
        regulatory_constraints: tuple[RegulatoryConstraint, ...],
    ) -> RiskAssessment:
        forwarded.append(
            {
                "workflow_id": workflow_id,
                "portfolio_id": portfolio_id,
                "delivery_date": delivery_date,
                "forecasting_success": forecasting_success,
                "generation_availability": generation_availability,
                "hydro_resources": hydro_resources,
                "regulatory_constraints": regulatory_constraints,
            }
        )
        return await original(
            workflow_id=workflow_id,
            portfolio_id=portfolio_id,
            delivery_date=delivery_date,
            forecasting_success=forecasting_success,
            generation_availability=generation_availability,
            hydro_resources=hydro_resources,
            regulatory_constraints=regulatory_constraints,
        )

    monkeypatch.setattr(service, "execute_with_forecast", _recording_execute_with_forecast)

    result = await service.execute(
        workflow_id=_WORKFLOW_ID,
        portfolio_id="portfolio-1",
        delivery_date=delivery_date,
        generation_availability=generation,
        hydro_resources=hydro,
        regulatory_constraints=constraints,
    )

    assert reader.calls == [_WORKFLOW_ID]
    assert len(forwarded) == 1
    call = forwarded[0]
    assert call["workflow_id"] == _WORKFLOW_ID
    assert call["portfolio_id"] == "portfolio-1"
    assert call["delivery_date"] is delivery_date
    assert call["forecasting_success"] is success
    assert call["generation_availability"] is generation
    assert call["hydro_resources"] is hydro
    assert call["regulatory_constraints"] is constraints
    assert len(agent.calls) == 1
    assert agent.calls[0].forecasting_success is success
    assert result is assessment


async def test_legacy_missing_forecast_propagates_before_explicit_path() -> None:
    error = ResourceNotFoundError(_MSG_SUCCESS_NOT_FOUND)
    reader = _RecordingForecastReader(error=error)
    agent = _FakeRiskAgent({_WORKFLOW_ID: _assessment()})
    generation, hydro, constraints = _inputs()

    with pytest.raises(ResourceNotFoundError) as caught:
        await _service(reader, agent).execute(
            workflow_id=_WORKFLOW_ID,
            portfolio_id="portfolio-1",
            delivery_date=date(2026, 10, 2),
            generation_availability=generation,
            hydro_resources=hydro,
            regulatory_constraints=constraints,
        )

    assert caught.value is error
    assert reader.calls == [_WORKFLOW_ID]
    assert agent.calls == []


async def test_invalid_explicit_forecast_fails_request_validation_before_agent() -> None:
    reader = _ForbiddenForecastReader()
    agent = _FakeRiskAgent({_WORKFLOW_ID: _assessment()})
    generation, hydro, constraints = _inputs()

    with pytest.raises(TypeError, match="forecasting_success"):
        await _service(reader, agent).execute_with_forecast(
            workflow_id=_WORKFLOW_ID,
            portfolio_id="portfolio-1",
            delivery_date=date(2026, 10, 2),
            forecasting_success=None,  # type: ignore[arg-type]
            generation_availability=generation,
            hydro_resources=hydro,
            regulatory_constraints=constraints,
        )

    assert reader.calls == []
    assert agent.calls == []


async def test_blank_workflow_id_fails_request_validation_before_agent() -> None:
    reader = _ForbiddenForecastReader()
    agent = _FakeRiskAgent({_WORKFLOW_ID: _assessment()})
    generation, hydro, constraints = _inputs()

    with pytest.raises(ValueError, match="workflow_id must be a non-empty string"):
        await _service(reader, agent).execute_with_forecast(
            workflow_id="   ",
            portfolio_id="portfolio-1",
            delivery_date=date(2026, 10, 2),
            forecasting_success=_success(),
            generation_availability=generation,
            hydro_resources=hydro,
            regulatory_constraints=constraints,
        )

    assert reader.calls == []
    assert agent.calls == []


async def test_assessment_failure_propagates_exact_instance_without_retry() -> None:
    error = DependencyUnavailableError("portfolio risk assessment unavailable")
    reader = _ForbiddenForecastReader()
    agent = _FakeRiskAgent(error=error)
    generation, hydro, constraints = _inputs()

    with pytest.raises(DependencyUnavailableError) as caught:
        await _service(reader, agent).execute_with_forecast(
            workflow_id=_WORKFLOW_ID,
            portfolio_id="portfolio-1",
            delivery_date=date(2026, 10, 2),
            forecasting_success=_success(),
            generation_availability=generation,
            hydro_resources=hydro,
            regulatory_constraints=constraints,
        )

    assert caught.value is error
    assert reader.calls == []
    assert len(agent.calls) == 1


async def test_explicitly_empty_input_tuples_pass_through_unchanged() -> None:
    success = _success()
    assessment = _assessment(notes="delegation only")
    reader = _ForbiddenForecastReader()
    agent = _FakeRiskAgent({_WORKFLOW_ID: assessment})
    empty_generation: tuple[GenerationAvailabilityRecord, ...] = ()
    empty_hydro: tuple[HydroRecord, ...] = ()
    empty_constraints: tuple[RegulatoryConstraint, ...] = ()

    result = await _service(reader, agent).execute_with_forecast(
        workflow_id=_WORKFLOW_ID,
        portfolio_id="portfolio-1",
        delivery_date=date(2026, 10, 2),
        forecasting_success=success,
        generation_availability=empty_generation,
        hydro_resources=empty_hydro,
        regulatory_constraints=empty_constraints,
    )

    assert result is assessment
    request = agent.calls[0]
    assert request.generation_availability is empty_generation
    assert request.hydro_resources is empty_hydro
    assert request.regulatory_constraints is empty_constraints
    assert request.forecasting_success is success


async def test_concurrent_explicit_executions_remain_isolated() -> None:
    first_success = _success(value_mw=3.25, price="45.00")
    second_success = _success(value_mw=7.5, price="80.00")
    first_assessment = _assessment(assessment_id="assessment-1")
    second_assessment = _assessment(assessment_id="assessment-2", risk_score=0.9)
    reader = _ForbiddenForecastReader()
    agent = _GatedRiskAgent({_WORKFLOW_ID: first_assessment, _OTHER_WORKFLOW_ID: second_assessment})
    service = _service(reader, agent)
    attributes_before = dict(vars(service))
    first_generation, first_hydro, first_constraints = _inputs()
    second_generation, second_hydro, second_constraints = _inputs()

    async with asyncio.timeout(30), asyncio.TaskGroup() as tasks:
        first_task = tasks.create_task(
            service.execute_with_forecast(
                workflow_id=_WORKFLOW_ID,
                portfolio_id="portfolio-1",
                delivery_date=date(2026, 10, 2),
                forecasting_success=first_success,
                generation_availability=first_generation,
                hydro_resources=first_hydro,
                regulatory_constraints=first_constraints,
            )
        )
        await agent.entered[_WORKFLOW_ID].wait()
        second_task = tasks.create_task(
            service.execute_with_forecast(
                workflow_id=_OTHER_WORKFLOW_ID,
                portfolio_id="portfolio-2",
                delivery_date=date(2026, 10, 3),
                forecasting_success=second_success,
                generation_availability=second_generation,
                hydro_resources=second_hydro,
                regulatory_constraints=second_constraints,
            )
        )
        await agent.entered[_OTHER_WORKFLOW_ID].wait()

        assert vars(service) == attributes_before
        agent.release[_OTHER_WORKFLOW_ID].set()
        second_result = await second_task
        agent.release[_WORKFLOW_ID].set()
        first_result = await first_task

    assert first_result is first_assessment
    assert second_result is second_assessment
    assert reader.calls == []
    assert len(agent.calls) == 2
    first_request, second_request = agent.calls
    assert first_request.workflow_id == _WORKFLOW_ID
    assert first_request.portfolio_id == "portfolio-1"
    assert first_request.delivery_date == date(2026, 10, 2)
    assert first_request.forecasting_success is first_success
    assert first_request.generation_availability is first_generation
    assert first_request.hydro_resources is first_hydro
    assert first_request.regulatory_constraints is first_constraints
    assert second_request.workflow_id == _OTHER_WORKFLOW_ID
    assert second_request.portfolio_id == "portfolio-2"
    assert second_request.delivery_date == date(2026, 10, 3)
    assert second_request.forecasting_success is second_success
    assert second_request.generation_availability is second_generation
    assert second_request.hydro_resources is second_hydro
    assert second_request.regulatory_constraints is second_constraints
    assert vars(service) == attributes_before
