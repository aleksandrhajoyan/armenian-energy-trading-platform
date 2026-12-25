"""ADR-282 permits one standalone load-only caller and no additional workflow surface."""

import ast
from pathlib import Path

from tests.architecture.import_inspection import SRC_ROOT

PACKAGE = SRC_ROOT / "energy_trading"
DAY = PACKAGE / "application/orchestration/consumer_load_day.py"
OPERATOR = SRC_ROOT.parent / "scripts/run_consumer_load_forecast.py"
LOCAL = OPERATOR.with_name("_local_operator_files.py")


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _imports(tree: ast.Module) -> set[str]:
    names = set[str]()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(item.name for item in node.names)
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module
            names.add(node.module)
    return names


def _calls(tree: ast.Module) -> list[str]:
    return [ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)]


def test_application_uses_canonical_evidence_and_agent_only() -> None:
    tree = _tree(DAY)
    assert _imports(tree) == {
        "datetime",
        "math",
        "energy_trading.application.agents.base",
        "energy_trading.application.errors",
        "energy_trading.application.ports.consumer_load_forecast_model",
        "energy_trading.application.ports.structured_ingestion",
        "energy_trading.domain.models",
    }
    assert not any(isinstance(n, ast.ClassDef) for n in ast.walk(tree))
    assert [n.name for n in tree.body if isinstance(n, ast.AsyncFunctionDef)] == [
        "forecast_consumer_load_day"
    ]
    calls = _calls(tree)
    assert calls.count("agent.run") == calls.count("ConsumerLoadForecastModelRequest") == 1
    assert not {"LoadForecastPoint", "ConsumptionRecord", "open", "__import__"} & set(calls)
    assert not any(c.endswith((".forecast", ".ingest", ".execute")) for c in calls)


def test_operator_composes_only_the_existing_load_stack() -> None:
    tree = _tree(OPERATOR)
    assert _imports(tree) == {
        "argparse",
        "asyncio",
        "importlib.util",
        "re",
        "stat",
        "sys",
        "datetime",
        "pathlib",
        "typing",
        "scripts",
        "energy_trading.application.agents.consumer_load_forecast",
        "energy_trading.application.errors",
        "energy_trading.application.orchestration.consumer_load_day",
        "energy_trading.application.ports.structured_ingestion",
        "energy_trading.domain.models",
        "energy_trading.infrastructure.adapters.structured.csv.consumption",
        "energy_trading.infrastructure.adapters.structured.normalization",
        "energy_trading.infrastructure.adapters.structured.time_series",
        "energy_trading.ml.consumer_load.previous_day_persistence",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "scripts":
            assert [a.name for a in node.names] == ["_local_operator_files"]
        if isinstance(node, ast.Attribute):
            assert node.attr not in {"forecast", "fit", "predict", "execute", "sys_path", "path"}
    calls = _calls(tree)
    for name in (
        "ConsumptionCsvAdapter",
        "ConsumerLoadForecastAgent",
        "PreviousDayPersistenceConsumerLoadForecastModel",
        "source.ingest",
        "forecast_consumer_load_day",
    ):
        assert calls.count(name) == 1
    assert not {"open", "LoadForecastPoint", "eval", "exec", "__import__"} & set(calls)
    assert _imports(_tree(LOCAL)) == {"ctypes", "os", "re", "stat", "sys", "pathlib"}


def test_no_reverse_wiring() -> None:
    for root in (PACKAGE, OPERATOR.parent):
        for path in root.rglob("*.py"):
            for node in ast.walk(_tree(path)):
                if not isinstance(node, ast.Import | ast.ImportFrom):
                    continue
                names = [a.name for a in node.names]
                if isinstance(node, ast.ImportFrom) and node.module:
                    names.append(node.module)
                parts = {p for name in names for p in name.split(".")}
                assert OPERATOR.stem not in parts, path
                if path != OPERATOR:
                    assert not {DAY.stem, "forecast_consumer_load_day"} & parts, path
