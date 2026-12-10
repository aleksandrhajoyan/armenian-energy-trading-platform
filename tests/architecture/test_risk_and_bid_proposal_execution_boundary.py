"""Architecture boundaries for the application-owned proposal sequence."""

import ast

from .import_inspection import SRC_ROOT, imported_modules, module_from_file

_PACKAGE = SRC_ROOT / "energy_trading"
_MODULE = _PACKAGE / "application" / "orchestration" / "risk_and_bid_proposal_execution.py"
_SERVICE = "RiskAndBidProposalExecutionService"


def test_proposal_execution_defines_one_application_service() -> None:
    tree = ast.parse(_MODULE.read_text(encoding="utf-8"), filename=str(_MODULE))
    assert all(isinstance(node, (ast.Expr, ast.ImportFrom, ast.ClassDef)) for node in tree.body)
    (service,) = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    assert service.name == _SERVICE
    assert not service.bases and not service.decorator_list
    assert [node.name for node in service.body if isinstance(node, ast.FunctionDef)] == ["__init__"]
    assert [node.name for node in service.body if isinstance(node, ast.AsyncFunctionDef)] == [
        "execute"
    ]


def test_proposal_execution_depends_only_on_published_application_and_domain_contracts() -> None:
    assert imported_modules(_MODULE) == {
        "datetime",
        "energy_trading.application.orchestration.forecasting_success_read",
        "energy_trading.application.orchestration.portfolio_risk_execution",
        "energy_trading.application.orchestration.risk_and_bid_proposal_handoff",
        "energy_trading.application.orchestration.trading_strategy_proposal_handoff",
        "energy_trading.domain.models.observations",
        "energy_trading.domain.models.regulatory",
        "energy_trading.domain.value_objects.quantities",
    }


def test_proposal_execution_has_no_production_import_or_runtime_wiring() -> None:
    module_name = module_from_file(_MODULE)
    for path in sorted(_PACKAGE.rglob("*.py")):
        if path == _MODULE:
            continue
        source = path.read_text(encoding="utf-8")
        assert _SERVICE not in source, path
        assert _MODULE.stem not in source, path
        assert module_name not in imported_modules(path), path
