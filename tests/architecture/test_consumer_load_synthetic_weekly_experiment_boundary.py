"""ADR-278 has a dedicated offline path with no runtime consumers."""

import ast
from pathlib import Path

from tests.architecture.import_inspection import SRC_ROOT, imported_modules

ML = SRC_ROOT / "energy_trading/ml/consumer_load"
SCRIPTS = SRC_ROOT.parent / "scripts"
PAIR = ML / "previous_week_persistence_backtest.py"
SCORE = ML / "previous_week_persistence_evaluation.py"
EXPERIMENT = ML / "synthetic_weekly_experiment.py"
RUNNER = SCRIPTS / "run_synthetic_consumer_load_weekly_experiment.py"
PREFIX = "energy_trading.ml.consumer_load."
RUN = "run_synthetic_consumer_load_weekly_experiment"
CASE = "PreviousWeekPersistenceBacktestCase"
MAE = "PreviousWeekPersistenceMAEResult"
RESULT = "SyntheticConsumerLoadWeeklyExperimentResult"
OLS = "ConsumerLoadLag24h168hLinearRegression"


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _calls(path: Path) -> list[str]:
    return [ast.unparse(n.func) for n in ast.walk(_tree(path)) if isinstance(n, ast.Call)]


def test_exact_immutable_artifacts_and_operations() -> None:
    boundaries = dict.fromkeys(
        ("training_start", "evaluation_start", "fit_at", "truth_as_of"), "UtcDateTime"
    )
    fields = {
        PAIR: (
            CASE,
            dict(
                consumer_id="EntityId",
                target_timestamp="UtcDateTime",
                predicted_value_mw="NonNegativeMW",
                actual_value_mw="NonNegativeMW",
            ),
        ),
        SCORE: (MAE, dict(case_count="int", mae_mw="NonNegativeMW")),
        EXPERIMENT: (
            RESULT,
            dict(
                **boundaries,
                evidence="tuple[SyntheticConsumerLoadTargetEvidence, ...]",
                ols_training_count="int",
                ols_fit=OLS + "Fit",
                weekly_cases=f"tuple[{CASE}, ...]",
                ols_predictions=f"tuple[{OLS}Prediction, ...]",
                common_targets="tuple[UtcDateTime, ...]",
                weekly_common_mae=MAE,
                ols_common_mae=OLS + "MAEResult",
            ),
        ),
    }
    operations = {
        PAIR: (
            "build_previous_week_persistence_case",
            dict(lag_168h="ConsumptionRecord", actual="ConsumptionRecord"),
        ),
        SCORE: (
            "evaluate_previous_week_persistence_mae",
            dict(cases=f"tuple[backtest.{CASE}, ...]"),
        ),
        EXPERIMENT: (
            RUN,
            dict(
                consumer_id="EntityId",
                observations="tuple[SyntheticConsumerLoadObservation, ...]",
                **boundaries,
            ),
        ),
    }
    for path, (result, expected) in fields.items():
        module = _tree(path)
        (cls,) = [n for n in module.body if isinstance(n, ast.ClassDef)]
        assert cls.name == result and not cls.bases
        assert [ast.unparse(d) for d in cls.decorator_list] == [
            "dataclass(frozen=True, slots=True)"
        ]
        actual = [
            (ast.unparse(n.target), ast.unparse(n.annotation))
            for n in cls.body
            if isinstance(n, ast.AnnAssign)
        ]
        assert actual == list(expected.items())
        assert not any(isinstance(n, ast.AsyncFunctionDef) for n in ast.walk(module))
        (fn,) = [
            n for n in module.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")
        ]
        name, signature = operations[path]
        assert fn.name == name and fn.returns and ast.unparse(fn.returns) == result
        args = fn.args
        assert not (args.args or args.posonlyargs or args.vararg or args.kwarg)
        assert all(v is None for v in args.kw_defaults)
        assert [
            (a.arg, ast.unparse(a.annotation)) for a in args.kwonlyargs if a.annotation
        ] == list(signature.items())


def test_offline_dependencies_and_ownership() -> None:
    common = {
        "dataclasses",
        "datetime",
        "math",
        "energy_trading.application.errors",
        "energy_trading.domain.value_objects.time",
        "energy_trading.domain.value_objects.quantities",
    }
    record = "energy_trading.domain.models.observations"
    assert imported_modules(PAIR) <= common | {record}
    assert imported_modules(SCORE) <= common | {PREFIX + PAIR.stem}
    assert imported_modules(EXPERIMENT) <= common | {record} | {
        PREFIX + m
        for m in (
            PAIR.stem,
            SCORE.stem,
            "synthetic_holdout",
            "lag_24h_168h_features",
            "lag_24h_168h_chronological_split",
            "lag_24h_168h_linear_regression",
            "lag_24h_168h_linear_regression_prediction",
            "lag_24h_168h_linear_regression_evaluation",
        )
    }
    forbidden = {
        "open",
        "print",
        "input",
        "eval",
        "exec",
        "__import__",
        "now",
        "today",
        "utcnow",
        "sort",
        "sorted",
    }
    for path in (EXPERIMENT, SCORE, PAIR):
        calls = {name.split(".")[-1] for name in _calls(path)}
        assert not calls & forbidden
        if path != SCORE:
            assert not calls & {"abs", "sum"}
        if path != EXPERIMENT:
            assert not any(
                n.startswith(("build_", "fit_", "predict_", "evaluate_", "qualify_")) for n in calls
            )
    assert "abs" in _calls(SCORE)
    for name in (
        "build_previous_week_persistence_case",
        "qualify_synthetic_consumer_load_holdout",
        "build_consumer_load_lag_24h_168h_feature_rows",
        "split_consumer_load_lag_24h_168h_feature_rows_chronologically",
        "fit_consumer_load_lag_24h_168h_linear_regression",
        "predict_consumer_load_lag_24h_168h_linear_regression",
        "evaluate_previous_week_persistence_mae",
        "evaluate_consumer_load_lag_24h_168h_linear_regression_mae",
    ):
        assert _calls(EXPERIMENT).count(name) == 1


def test_runner_owns_presentation_and_calls_only_weekly_experiment() -> None:
    allowed = {
        "sys",
        "collections",
        "hashlib",
        "json",
        "dataclasses",
        "datetime",
        "energy_trading.domain.models.observations",
        PREFIX + "synthetic_holdout",
        PREFIX + EXPERIMENT.stem,
    }
    for node in ast.walk(_tree(RUNNER)):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module in allowed
        if isinstance(node, ast.Import):
            assert all(n.name in allowed for n in node.names)
    calls = _calls(RUNNER)
    assert calls.count(RUN) == 1
    assert not set(calls) & {"open", "eval", "exec", "__import__", "datetime.now", "datetime.today"}
    (main,) = [n for n in _tree(RUNNER).body if isinstance(n, ast.FunctionDef) and n.name == "main"]
    assert main.returns and ast.unparse(main.returns) == "int" and not ast.unparse(main.args)


def test_no_unapproved_production_imports_in_either_direction() -> None:
    protected = {
        PAIR.stem,
        SCORE.stem,
        EXPERIMENT.stem,
        RUNNER.stem,
        CASE,
        MAE,
        RESULT,
        "build_previous_week_persistence_case",
        "evaluate_previous_week_persistence_mae",
        RUN,
    }
    historical = {
        "synthetic_experiment",
        "run_synthetic_consumer_load_experiment",
        "SyntheticConsumerLoadExperimentResult",
    }
    for root in (SRC_ROOT / "energy_trading", SCRIPTS):
        for path in root.rglob("*.py"):
            for node in ast.walk(_tree(path)):
                if isinstance(node, ast.Import | ast.ImportFrom):
                    names = {a.name.split(".")[-1] for a in node.names}
                    if isinstance(node, ast.ImportFrom) and node.module:
                        names.add(node.module.split(".")[-1])
                    if path in {PAIR, SCORE, EXPERIMENT, RUNNER}:
                        assert not names & historical, path
                    elif path == ML / "synthetic_walk_forward.py" and names & protected:
                        allowed = {
                            PREFIX + EXPERIMENT.stem: {RUN, RESULT},
                            PREFIX + PAIR.stem: {CASE},
                            PREFIX + SCORE.stem: {MAE, "evaluate_previous_week_persistence_mae"},
                        }
                        assert isinstance(node, ast.ImportFrom) and node.level == 0, path
                        assert node.module is not None and node.module in allowed, path
                        symbols = allowed[node.module]
                        assert all(a.asname is None and a.name in symbols for a in node.names), path
                    else:
                        assert not names & protected, path
