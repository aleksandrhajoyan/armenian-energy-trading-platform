"""ADR-279 import permissions and ownership of the rolling experiment."""

import ast
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.architecture import test_consumer_load_synthetic_weekly_experiment_boundary as weekly
from tests.architecture.import_inspection import SRC_ROOT, imported_modules

PACKAGE = SRC_ROOT / "energy_trading"
ML = PACKAGE / "ml" / "consumer_load"
SCRIPTS = SRC_ROOT.parent / "scripts"
COORDINATOR = ML / "synthetic_walk_forward.py"
RUNNER = SCRIPTS / "run_synthetic_consumer_load_walk_forward.py"
RUN = "run_synthetic_consumer_load_walk_forward"
RESULT = "SyntheticConsumerLoadWalkForwardResult"
PREFIX = "energy_trading.ml.consumer_load."
WEEK = PREFIX + "synthetic_weekly_experiment"
CALL = "run_synthetic_consumer_load_weekly_experiment"
CASE = "PreviousWeekPersistenceBacktestCase"
PAIR = PREFIX + "previous_week_persistence_backtest"
SCORE = PREFIX + "previous_week_persistence_evaluation"


def _enforce(path: Path, statement: str) -> None:
    # Substitute a single file for discovery and parsing, retaining the real policy.
    with (
        patch.object(Path, "rglob", return_value=[path]),
        patch.object(weekly, "_tree", return_value=ast.parse(statement)),
    ):
        weekly.test_no_unapproved_production_imports_in_either_direction()


@pytest.mark.parametrize(
    "statement",
    [
        f"from {WEEK} import {CALL}, SyntheticConsumerLoadWeeklyExperimentResult",
        f"from {PAIR} import {CASE}",
        f"from {SCORE} import PreviousWeekPersistenceMAEResult, "
        "evaluate_previous_week_persistence_mae",
    ],
)
def test_exact_weekly_permission(statement: str) -> None:
    _enforce(COORDINATOR, statement)


@pytest.mark.parametrize(
    "path",
    [
        RUNNER,
        ML / "another.py",
        PACKAGE / "domain" / COORDINATOR.name,
        PACKAGE / "application" / "agents" / "consumer_load_forecast.py",
        PACKAGE / "application" / "orchestration" / "graph.py",
        PACKAGE / "api" / "app.py",
        PACKAGE / "infrastructure" / COORDINATOR.name,
        SCRIPTS / "run_proposal_walkthrough.py",
        SCRIPTS / "run_full_day_forecast.py",
        SCRIPTS / "run_offline_demo_report.py",
    ],
)
def test_wrong_caller(path: Path) -> None:
    with pytest.raises(AssertionError):
        _enforce(path, f"from {WEEK} import {CALL}")


@pytest.mark.parametrize(
    "statement",
    [
        f"from other.synthetic_weekly_experiment import {CALL}",
        f"from {WEEK} import {CASE}",
        f"from {PAIR} import build_previous_week_persistence_case",
        f"from {PAIR} import {CASE} as Case",
        f"from {SCORE} import *",
        f"from .synthetic_weekly_experiment import {CALL}",
        f"from {WEEK} import {CALL}, unexpected",
        f"from {PAIR} import {CASE}, build_previous_week_persistence_case",
        f"import {WEEK}",
        f"import {SCORE} as score",
        "from energy_trading.ml.consumer_load import synthetic_weekly_experiment",
        f"from scripts.{CALL} import build_observations",
        f"from {PAIR} import {CASE}\nimport {WEEK}",
    ],
)
def test_prohibited_weekly_imports(statement: str) -> None:
    with pytest.raises(AssertionError):
        _enforce(COORDINATOR, statement)


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _calls(path: Path) -> list[str]:
    return [
        ast.unparse(n.func).split(".")[-1] for n in ast.walk(_tree(path)) if isinstance(n, ast.Call)
    ]


def test_exact_public_contract() -> None:
    tree = _tree(COORDINATOR)
    (fn,) = [n for n in tree.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")]
    assert fn.name == RUN and fn.returns and ast.unparse(fn.returns) == RESULT
    args = fn.args
    assert not (args.args or args.posonlyargs or args.vararg or args.kwarg)
    assert args.kw_defaults == [None, None, None]
    assert [ast.unparse(a) for a in args.kwonlyargs] == [
        "consumer_id: EntityId",
        "observations: tuple[SyntheticConsumerLoadObservation, ...]",
        "first_evaluation_start: UtcDateTime",
    ]
    (cls,) = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    assert cls.name == RESULT and not cls.bases
    assert [ast.unparse(d) for d in cls.decorator_list] == ["dataclass(frozen=True, slots=True)"]
    assert [ast.unparse(n) for n in cls.body if isinstance(n, ast.AnnAssign)] == [
        "consumer_id: EntityId",
        "folds: tuple[SyntheticConsumerLoadWeeklyExperimentResult, ...]",
        "weekly_pooled_mae: PreviousWeekPersistenceMAEResult",
        "ols_pooled_mae: ConsumerLoadLag24h168hLinearRegressionMAEResult",
    ]


def test_only_daily_delegation_and_pooled_evaluation() -> None:
    allowed = {
        "dataclasses",
        "datetime",
        "math",
        "energy_trading.application.errors",
        "energy_trading.domain.models.observations",
        "energy_trading.domain.value_objects.quantities",
        "energy_trading.domain.value_objects.time",
        WEEK,
        PAIR,
        SCORE,
        PREFIX + "synthetic_holdout",
        PREFIX + "lag_24h_168h_linear_regression",
        PREFIX + "lag_24h_168h_linear_regression_prediction",
        PREFIX + "lag_24h_168h_linear_regression_evaluation",
    }
    assert imported_modules(COORDINATOR) == allowed
    calls = _calls(COORDINATOR)
    for name in (
        CALL,
        "evaluate_previous_week_persistence_mae",
        "evaluate_consumer_load_lag_24h_168h_linear_regression_mae",
    ):
        assert calls.count(name) == 1
    assert not any(
        c.startswith(("fit_", "predict_", "qualify_", "split_", "build_")) for c in calls
    )
    assert not {
        "abs",
        "sorted",
        "sort",
        "open",
        "print",
        "now",
        "utcnow",
        "today",
        "exec",
        "eval",
        "__import__",
    } & set(calls)
    for node in ast.walk(_tree(COORDINATOR)):
        assert not isinstance(node, ast.AsyncFunctionDef)
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and all(a.asname is None and a.name != "*" for a in node.names)


def test_runner_and_reverse_isolation() -> None:
    allowed = {
        "collections",
        "dataclasses",
        "datetime",
        "hashlib",
        "json",
        "sys",
        "energy_trading.domain.models.observations",
        PREFIX + "synthetic_holdout",
        PREFIX + COORDINATOR.stem,
    }
    for node in ast.walk(_tree(RUNNER)):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module in allowed
        if isinstance(node, ast.Import):
            assert all(a.name in allowed for a in node.names)
    assert _calls(RUNNER).count(RUN) == 1
    assert not {"open", "exec", "eval", "__import__", "now", "today"} & set(_calls(RUNNER))
    protected = {COORDINATOR.stem, RUNNER.stem, RUN, RESULT}
    for root in (PACKAGE, SCRIPTS):
        for path in root.rglob("*.py"):
            for node in ast.walk(_tree(path)):
                if isinstance(node, ast.Import | ast.ImportFrom):
                    names = {a.name.split(".")[-1] for a in node.names}
                    if isinstance(node, ast.ImportFrom) and node.module:
                        names.add(node.module.split(".")[-1])
                    if (
                        path == RUNNER
                        and isinstance(node, ast.ImportFrom)
                        and node.module == PREFIX + COORDINATOR.stem
                    ):
                        assert all(a.name in {RUN, RESULT} and a.asname is None for a in node.names)
                    elif (
                        path
                        in {
                            SCRIPTS / "run_synthetic_consumer_load_level_shift.py",
                            SCRIPTS / "run_synthetic_consumer_load_weekly_lag_arrival.py",
                        }
                        and names & protected
                    ):
                        assert isinstance(node, ast.ImportFrom) and node.level == 0, path
                        assert node.module == PREFIX + COORDINATOR.stem, path
                        assert all(a.name in {RUN, RESULT} and a.asname is None for a in node.names)
                    else:
                        assert not names & protected, path
