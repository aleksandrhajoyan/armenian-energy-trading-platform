"""ADR-277 remains an offline caller of the published numerical transformations."""

import ast
from pathlib import Path

from tests.architecture.import_inspection import SRC_ROOT, imported_modules

PACKAGE = SRC_ROOT / "energy_trading"
ML = PACKAGE / "ml" / "consumer_load" / "synthetic_experiment.py"
SCRIPTS = SRC_ROOT.parent / "scripts"
RUNNER = SCRIPTS / "run_synthetic_consumer_load_experiment.py"


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def test_experiment_depends_only_on_offline_contracts() -> None:
    allowed = {
        "dataclasses",
        "math",
        "energy_trading.application.errors",
        "energy_trading.domain.models.observations",
        "energy_trading.domain.value_objects.quantities",
        "energy_trading.domain.value_objects.time",
    }
    allowed.update(
        "energy_trading.ml.consumer_load." + module
        for module in (
            "synthetic_holdout",
            "previous_day_persistence_backtest",
            "lag_24h_features",
            "lag_24h_168h_features",
            "chronological_feature_split",
            "lag_24h_168h_chronological_split",
            "lag_24h_linear_regression",
            "lag_24h_168h_linear_regression",
            "lag_24h_linear_regression_prediction",
            "lag_24h_168h_linear_regression_prediction",
            "persistence_vs_lag_24h_vs_lag_24h_168h_ols_comparison",
        )
    )
    assert imported_modules(ML) <= allowed
    tree = _tree(ML)
    public = [n for n in tree.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")]
    assert [n.name for n in public] == ["run_synthetic_consumer_load_experiment"]
    args = public[0].args
    assert not (args.args or args.posonlyargs or args.vararg or args.kwarg)
    assert [arg.arg for arg in args.kwonlyargs] == [
        "consumer_id",
        "observations",
        "training_start",
        "evaluation_start",
        "fit_at",
        "truth_as_of",
    ]
    assert [n.name for n in tree.body if isinstance(n, ast.ClassDef)] == [
        "SyntheticConsumerLoadExperimentResult"
    ]
    calls = {ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert not calls & {"open", "print", "input", "eval", "exec", "abs", "sorted", "__import__"}
    assert not any(name.startswith("evaluate_") for name in calls)


def test_runner_uses_canonical_observations_and_one_offline_operation() -> None:
    allowed = {
        "collections",
        "dataclasses",
        "datetime",
        "hashlib",
        "json",
        "math",
        "sys",
        "energy_trading.domain.models.observations",
        "energy_trading.ml.consumer_load.synthetic_holdout",
        "energy_trading.ml.consumer_load.synthetic_experiment",
    }
    imports = {
        module
        for node in ast.walk(_tree(RUNNER))
        if isinstance(node, ast.Import | ast.ImportFrom)
        for module in (
            [node.module] if isinstance(node, ast.ImportFrom) else [n.name for n in node.names]
        )
    }
    assert imports <= allowed
    assert "energy_trading.ml.consumer_load.synthetic_experiment" in imports
    calls = [ast.unparse(n.func) for n in ast.walk(_tree(RUNNER)) if isinstance(n, ast.Call)]
    assert calls.count("run_synthetic_consumer_load_experiment") == 1
    assert not set(calls) & {"open", "eval", "exec", "datetime.now", "__import__"}


def test_no_other_runtime_or_demonstration_imports_experiment() -> None:
    for root in (PACKAGE, SCRIPTS):
        for path in root.rglob("*.py"):
            if path in {ML, RUNNER}:
                continue
            for node in ast.walk(_tree(path)):
                if isinstance(node, ast.Import | ast.ImportFrom):
                    names = [alias.name for alias in node.names]
                    if isinstance(node, ast.ImportFrom) and node.module:
                        names.append(node.module)
                    assert not {name.split(".")[-1] for name in names} & {
                        ML.stem,
                        RUNNER.stem,
                        "run_synthetic_consumer_load_experiment",
                        "SyntheticConsumerLoadExperimentResult",
                    }, path
