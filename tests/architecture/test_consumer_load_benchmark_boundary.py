"""Only the historical command composes this offline benchmark."""

import ast
from pathlib import Path

from tests.architecture.import_inspection import SRC_ROOT, imported_modules

PACKAGE = SRC_ROOT / "energy_trading"
APP = PACKAGE / "application/orchestration/consumer_load_history.py"
ML = PACKAGE / "ml/consumer_load/historical_persistence.py"
CLI = SRC_ROOT.parent / "scripts/run_consumer_load_benchmark.py"


def tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def calls(path: Path) -> list[str]:
    return [ast.unparse(n.func) for n in ast.walk(tree(path)) if isinstance(n, ast.Call)]


def test_application_only_validates_canonical_batches_and_calls_agent() -> None:
    assert imported_modules(APP) <= {
        "datetime",
        "math",
        "energy_trading.application.errors",
        "energy_trading.application.agents.base",
        "energy_trading.application.ports.structured_ingestion",
        "energy_trading.application.ports.consumer_load_forecast_model",
        "energy_trading.domain.models",
    }
    names = calls(APP)
    assert sum(name.endswith(".run") for name in names) == 1
    assert names.count("ConsumerLoadForecastModelRequest") == 1
    assert not any(n.endswith((".forecast", ".ingest", ".execute")) for n in names)
    assert not {"ConsumptionRecord", "LoadForecastPoint", "open", "__import__"} & set(names)


def test_numerical_ownership_and_no_pair_reconstruction() -> None:
    assert imported_modules(ML) <= {
        "dataclasses",
        "collections",
        "datetime",
        "math",
        "energy_trading.application.errors",
        "energy_trading.domain.models",
        "energy_trading.ml.consumer_load.previous_day_persistence_backtest",
        "energy_trading.ml.consumer_load.previous_day_persistence_evaluation",
    }
    names = set(calls(ML))
    assert {"PreviousDayPersistenceBacktestCase", "evaluate_previous_day_persistence_mae"} <= names
    assert not names & {
        "open",
        "print",
        "__import__",
        "LoadForecastPoint",
        "ConsumptionRecord",
        "build_previous_day_persistence_backtest_cases",
    }
    assert not any(n.endswith((".run", ".forecast", ".ingest", ".now", ".today")) for n in names)


def test_only_operator_composes_strict_csv_and_existing_baseline() -> None:
    allowed = {
        "argparse",
        "asyncio",
        "datetime",
        "stat",
        "re",
        "sys",
        "typing",
        "pathlib",
        "importlib.util",
        "scripts",
        "energy_trading.application.errors",
        "energy_trading.application.agents.consumer_load_forecast",
        "energy_trading.application.orchestration.consumer_load_history",
        "energy_trading.infrastructure.adapters.structured.csv.consumption",
        "energy_trading.infrastructure.adapters.structured.normalization",
        "energy_trading.infrastructure.adapters.structured.time_series",
        "energy_trading.ml.consumer_load.previous_day_persistence",
        "energy_trading.ml.consumer_load.historical_persistence",
    }
    for node in ast.walk(tree(CLI)):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module in allowed
            if node.module == "scripts":
                assert [n.name for n in node.names] == ["_local_operator_files"]
        if isinstance(node, ast.Import):
            assert all(alias.name in allowed for alias in node.names)
    names = calls(CLI)
    for call in (
        "ConsumptionCsvAdapter",
        "ConsumerLoadForecastAgent",
        "PreviousDayPersistenceConsumerLoadForecastModel",
        "qualify_consumer_load_history_batch",
        "qualify_historical_persistence",
        "forecast_consumer_load_history_day",
        "evaluate_historical_persistence",
    ):
        assert names.count(call) == 1
    assert sum(name.endswith(".ingest") for name in names) == 1
    assert not set(names) & {
        "open",
        "exec",
        "eval",
        "__import__",
        "abs",
        "sum",
        "fsum",
        "max",
        "LoadForecastPoint",
        "ConsumptionRecord",
    }
    assert not any(
        n.endswith((".forecast", ".fit", ".predict", ".open", ".read_bytes")) for n in names
    )


def test_no_reverse_wiring_or_historical_runner_dependencies() -> None:
    for root in (PACKAGE, CLI.parent):
        for path in root.rglob("*.py"):
            for node in ast.walk(tree(path)):
                if not isinstance(node, ast.Import | ast.ImportFrom):
                    continue
                names = [a.name for a in node.names]
                if isinstance(node, ast.ImportFrom) and node.module:
                    names.append(node.module)
                parts = {part for name in names for part in name.split(".")}
                assert CLI.stem not in parts, path
                if path != CLI:
                    assert not {APP.stem, ML.stem} & parts, path
