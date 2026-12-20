"""Keep Chief Orchestrator delegation within the approved application boundaries."""

import ast
import inspect
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import get_type_hints

from energy_trading.application.agents.base import AgentName
from energy_trading.application.agents.chief_orchestrator import (
    ChiefOrchestratorAgent,
    ChiefOrchestratorRequest,
    ChiefOrchestratorResult,
)
from energy_trading.application.orchestration.parallel_ingestion_success_read import (
    ParallelIngestionSuccessReadPort,
)
from energy_trading.application.orchestration.regulatory_intelligence_result_read import (
    RegulatoryIntelligenceResultReadPort,
)
from energy_trading.application.orchestration.risk_and_bid_proposal_execution import (
    RiskAndBidProposalExecutionService,
)
from energy_trading.application.orchestration.state import WorkflowState
from tests.architecture.import_inspection import SRC_ROOT, imported_modules

CHIEF_MODULE = SRC_ROOT / "energy_trading" / "application" / "agents" / "chief_orchestrator.py"
CONCRETE_AGENT_MODULES = [
    "chief_orchestrator.py",
    "consumer_load_forecast.py",
    "dam_price_forecast.py",
    "generation_availability.py",
    "hydro_resources.py",
    "market_monitoring.py",
    "news_intelligence.py",
    "portfolio_risk.py",
    "regulatory_intelligence.py",
    "trading_strategy.py",
    "weather_and_renewable_forecast.py",
]


def assert_chief_dependency_forwarding(
    path: Path, module: str, dependency: str, parameter: str, forwards: dict[str, str]
) -> None:
    """Allow a typed dependency to be stored and forwarded at the named boundaries."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    assert f"from {module} import {dependency}" in [ast.unparse(node) for node in tree.body]
    (agent,) = [
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "ChiefOrchestratorAgent"
    ]
    (init,) = [
        node for node in agent.body if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    ]
    (typed_parameter,) = [arg for arg in init.args.kwonlyargs if arg.arg == parameter]
    annotation = typed_parameter.annotation
    assert isinstance(annotation, ast.Name) and annotation.id == dependency
    assert [
        node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == dependency
    ] == [annotation]

    field = f"_{parameter}"
    (assignment,) = [
        node
        for node in init.body
        if isinstance(node, ast.Assign) and ast.unparse(node) == f"self.{field} = {parameter}"
    ]
    (target,) = assignment.targets
    assert [
        node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == parameter
    ] == [assignment.value]
    (run,) = [
        node for node in agent.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "run"
    ]
    permitted = {target}
    for continuation, keyword in forwards.items():
        (call,) = [
            node.value
            for node in ast.walk(run)
            if isinstance(node, ast.Await)
            and isinstance(node.value, ast.Call)
            and ast.unparse(node.value.func) == continuation
        ]
        (forwarded,) = [item.value for item in call.keywords if item.arg == keyword]
        assert ast.unparse(forwarded) == f"self.{field}"
        permitted.add(forwarded)
    assert {
        node for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr == field
    } == permitted


def test_chief_uses_only_published_application_and_domain_dependencies() -> None:
    assert imported_modules(CHIEF_MODULE) == {
        "collections.abc",
        "dataclasses",
        "energy_trading.application.agents.base",
        "energy_trading.application.errors",
        "energy_trading.application.orchestration.contract_completion",
        "energy_trading.application.orchestration.parallel_ingestion_success_read",
        "energy_trading.application.orchestration.regulatory_intelligence_result_read",
        "energy_trading.application.orchestration.risk_and_bid_proposal_continuation",
        "energy_trading.application.orchestration.risk_and_bid_proposal_execution",
        "energy_trading.application.orchestration.risk_and_bid_proposal_handoff",
        "energy_trading.application.orchestration.state",
        "energy_trading.domain.models.pricing_and_sales",
    }


def test_chief_exposes_the_typed_agent_interface() -> None:
    agent = ChiefOrchestratorAgent
    assert agent.__bases__ == (object,)
    name_property = inspect.getattr_static(agent, "name")
    assert isinstance(name_property, property)
    assert name_property.fget is not None
    assert get_type_hints(name_property.fget) == {"return": AgentName}
    assert inspect.iscoroutinefunction(agent.run)
    assert tuple(inspect.signature(agent.run).parameters) == ("self", "request")
    assert get_type_hints(agent.run) == {
        "request": ChiefOrchestratorRequest,
        "return": ChiefOrchestratorResult,
    }
    dependencies = get_type_hints(agent.__init__)
    assert dependencies == {
        "regulatory_reader": RegulatoryIntelligenceResultReadPort,
        "ingestion_reader": ParallelIngestionSuccessReadPort,
        "run_ingestion": Callable[[WorkflowState], Awaitable[WorkflowState]],
        "run_forecasting": Callable[[WorkflowState], Awaitable[WorkflowState]],
        "proposal_execution": RiskAndBidProposalExecutionService,
        "return": type(None),
    }
    assert all(
        parameter.kind is inspect.Parameter.KEYWORD_ONLY
        and parameter.default is inspect.Parameter.empty
        for name, parameter in inspect.signature(agent).parameters.items()
    )
    assert {name for name in vars(agent) if not name.startswith("_")} == {"name", "run"}


def test_chief_delegates_execution_and_leaves_authority_at_existing_boundaries() -> None:
    tree = ast.parse(CHIEF_MODULE.read_text(encoding="utf-8"))
    calls = [ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)]
    assert calls.count("continue_to_ingestion") == calls.count("continue_to_proposals") == 1
    assert calls.count("self._run_ingestion") == calls.count("self._run_forecasting") == 1
    forbidden = {
        "ContractCompletionDecision",
        "WorkflowState",
        "RiskAndBidProposalHandoff",
        "RiskAndBidProposalExecutionService",
        "replace",
        "get_result",
        "get_success",
        "qualify_synthetic_sale",
        "ainvoke",
        "execute",
        "assess",
        "propose_bids",
        "advance_after_parallel_ingestion",
        "advance_after_forecasting",
    }
    assert forbidden.isdisjoint(call.rsplit(".", 1)[-1] for call in calls)
    assert not any(isinstance(node, (ast.Try, ast.TryStar)) for node in ast.walk(tree))
