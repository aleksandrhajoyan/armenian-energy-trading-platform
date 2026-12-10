"""Contract evidence using a test-only reader over prepared results."""

import pytest

from energy_trading.application.agents.generation_availability import GenerationAvailabilityResult
from energy_trading.application.agents.hydro_resources import HydroResourcesResult
from energy_trading.application.agents.market_monitoring import MarketMonitoringResult
from energy_trading.application.agents.news_intelligence import NewsIntelligenceResult
from energy_trading.application.agents.weather_and_renewable_forecast import (
    WeatherAndRenewableForecastResult,
)
from energy_trading.application.errors import ResourceNotFoundError
from energy_trading.application.orchestration.parallel_ingestion import ParallelIngestionSuccess
from energy_trading.application.orchestration.parallel_ingestion_success_read import (
    ParallelIngestionSuccessReadPort,
)
from energy_trading.domain.models.observations import HydroRecord
from tests.unit.domain._factories import availability, utc

_MISSING_SUCCESS = "Parallel ingestion success was not found."


class _RecordedSuccessReaderFake:
    def __init__(self, successes: dict[str, ParallelIngestionSuccess]) -> None:
        self._successes = successes.copy()

    async def get_success(self, *, workflow_id: str) -> ParallelIngestionSuccess:
        try:
            return self._successes[workflow_id]
        except KeyError:
            raise ResourceNotFoundError(_MISSING_SUCCESS) from None


def _success(*, asset_id: str, resource_id: str) -> ParallelIngestionSuccess:
    return ParallelIngestionSuccess(
        weather_and_renewable_forecast=WeatherAndRenewableForecastResult(records=()),
        hydro_resources=HydroResourcesResult(
            records=(HydroRecord(resource_id=resource_id, timestamp=utc()),),
        ),
        generation_availability=GenerationAvailabilityResult(
            records=(availability(asset_id=asset_id),),
        ),
        news_intelligence=NewsIntelligenceResult(records=()),
        market_monitoring=MarketMonitoringResult(records=()),
    )


async def test_workflow_lookup_preserves_each_recorded_success_and_its_records() -> None:
    successes = {
        "workflow-a": _success(asset_id="asset-a", resource_id="hydro-a"),
        "workflow-b": _success(asset_id="asset-b", resource_id="hydro-b"),
    }
    reader: ParallelIngestionSuccessReadPort = _RecordedSuccessReaderFake(successes)

    for workflow_id, expected in successes.items():
        resolved = await reader.get_success(workflow_id=workflow_id)

        assert resolved is expected
        assert resolved.generation_availability.records is expected.generation_availability.records
        assert resolved.hydro_resources.records is expected.hydro_resources.records


async def test_missing_workflow_fails_closed_before_and_after_another_lookup() -> None:
    success = _success(asset_id="asset-a", resource_id="hydro-a")
    reader: ParallelIngestionSuccessReadPort = _RecordedSuccessReaderFake({"workflow-a": success})

    with pytest.raises(ResourceNotFoundError, match=_MISSING_SUCCESS):
        await reader.get_success(workflow_id="workflow-missing")

    assert await reader.get_success(workflow_id="workflow-a") is success

    with pytest.raises(ResourceNotFoundError, match=_MISSING_SUCCESS):
        await reader.get_success(workflow_id="workflow-missing")
