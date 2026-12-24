"""ADR-281 permits the fixed paired weekly lag arrival runner only."""

import ast
from pathlib import Path

import pytest

from tests.architecture import test_consumer_load_synthetic_level_shift_boundary as shift
from tests.architecture import test_consumer_load_synthetic_walk_forward_boundary as rolling

SCRIPT = rolling.SCRIPTS / "run_synthetic_consumer_load_weekly_lag_arrival.py"
MODULE = rolling.PREFIX + "synthetic_walk_forward"
RUN = rolling.RUN
RESULT = rolling.RESULT
APPROVED = f"from {MODULE} import {RUN}, {RESULT}"


@pytest.mark.parametrize(
    "statement", [f"from {MODULE} import {RUN}", f"from {MODULE} import {RESULT}", APPROVED]
)
def test_exact_additional_permission(statement: str) -> None:
    shift._enforce(SCRIPT, statement)


def test_historical_runner_retains_permission() -> None:
    shift._enforce(shift.SCRIPT, shift.SCRIPT.read_text(encoding="utf-8"))
    shift._enforce(rolling.RUNNER, rolling.RUNNER.read_text(encoding="utf-8"))


def test_real_production_scan() -> None:
    rolling.test_runner_and_reverse_isolation()


@pytest.mark.parametrize(
    "caller",
    [
        rolling.SCRIPTS / "another.py",
        rolling.SCRIPTS / "run_synthetic_consumer_load_weekly_experiment.py",
        rolling.SCRIPTS / "other" / SCRIPT.name,
        rolling.ML / SCRIPT.name,
        rolling.PACKAGE / "domain" / SCRIPT.name,
        rolling.PACKAGE / "application" / SCRIPT.name,
        rolling.PACKAGE / "application/agents/consumer_load_forecast.py",
        rolling.PACKAGE / "application/orchestration/graph.py",
        rolling.PACKAGE / "api/app.py",
        rolling.PACKAGE / "infrastructure" / SCRIPT.name,
        rolling.SCRIPTS / "run_proposal_walkthrough.py",
        rolling.SCRIPTS / "run_full_day_forecast.py",
        rolling.SCRIPTS / "run_offline_demo_report.py",
        rolling.SCRIPTS / "launch_offline_demo.py",
    ],
)
def test_other_callers_remain_forbidden(caller: Path) -> None:
    with pytest.raises(AssertionError):
        shift._enforce(caller, APPROVED)


@pytest.mark.parametrize(
    "statement",
    [
        f"from other.synthetic_walk_forward import {RUN}",
        f"from {MODULE} import _roll",
        f"from {MODULE} import wrong",
        f"from {MODULE} import {RUN} as execute",
        f"from {MODULE} import {RESULT} as Result",
        f"from {MODULE} import *",
        f"from .{MODULE} import {RUN}",
        f"from .synthetic_walk_forward import {RUN}",
        f"import {MODULE}",
        f"import {MODULE} as workflow",
        "from energy_trading.ml.consumer_load import synthetic_walk_forward",
        APPROVED + ", other",
        APPROVED + "\n" + f"from {MODULE} import _roll",
        APPROVED + "\n" + f"import {MODULE}",
        f"from scripts.{rolling.RUNNER.stem} import _observations",
        f"from scripts import {rolling.RUNNER.stem}",
    ],
)
def test_other_imports_remain_forbidden(statement: str) -> None:
    with pytest.raises(AssertionError):
        shift._enforce(SCRIPT, statement)


@pytest.mark.parametrize(
    "statement",
    [
        f"from {rolling.WEEK} import {rolling.CALL}",
        f"from {rolling.SCORE} import evaluate_previous_week_persistence_mae",
        f"from {rolling.PAIR} import build_previous_week_persistence_case",
    ],
)
def test_weekly_boundary_still_rejects_direct_access(statement: str) -> None:
    with pytest.raises(AssertionError):
        rolling._enforce(SCRIPT, statement)


def _check_runner(tree: ast.Module) -> None:
    assert shift._imports(tree) == {
        ("json", ""),
        ("sys", ""),
        ("dataclasses", "asdict"),
        ("hashlib", "sha256"),
        ("datetime", "UTC"),
        ("datetime", "datetime"),
        ("datetime", "timedelta"),
        ("math", "isfinite"),
        ("energy_trading.domain.models.observations", "ConsumptionRecord"),
        (rolling.PREFIX + "synthetic_holdout", "SyntheticConsumerLoadObservation"),
        (rolling.PREFIX + "synthetic_holdout", "SyntheticConsumerLoadTargetEvidence"),
        (MODULE, RESULT),
        (MODULE, RUN),
    }
    functions = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert not any(
        n.startswith(("fit_", "predict_", "qualify_", "split_", "evaluate_")) for n in functions
    )
    builtins = {
        "abs",
        "all",
        "any",
        "dict",
        "divmod",
        "enumerate",
        "isinstance",
        "len",
        "range",
        "tuple",
        "type",
        "zip",
        "ValueError",
        "SystemExit",
        "datetime",
        "timedelta",
        "isfinite",
        "sha256",
        "asdict",
        "ConsumptionRecord",
        "SyntheticConsumerLoadObservation",
    }
    methods = {
        "append",
        "date",
        "isoformat",
        "items",
        "hex",
        "encode",
        "hexdigest",
        "replace",
        "fromkeys",
        "json.dumps",
        "sys.stdout.write",
        "sys.stderr.write",
    }
    calls = []
    for node in ast.walk(tree):
        assert not isinstance(node, (ast.AugAssign, ast.AsyncFunctionDef, ast.Lambda))
        if isinstance(node, ast.Name):
            assert node.id not in {
                "exec",
                "eval",
                "open",
                "__import__",
                "getattr",
                "setattr",
                "compile",
                "globals",
                "locals",
                "vars",
                "input",
                "sorted",
                "sum",
                "breakpoint",
            }
        if isinstance(node, ast.Attribute):
            assert not node.attr.startswith("__")
            if isinstance(node.value, ast.Name) and node.value.id == "sys":
                assert node.attr in ("stdout", "stderr")
        if isinstance(node, ast.Call):
            name = ast.unparse(node.func)
            if name == RUN:
                assert not node.args
                args = {k.arg: ast.unparse(k.value) for k in node.keywords}
                assert set(args) == {"consumer_id", "observations", "first_evaluation_start"}
                assert args["consumer_id"] == "_CONSUMER"
                assert args["first_evaluation_start"] == "_FIRST"
                calls.append(args["observations"])
            elif isinstance(node.func, ast.Attribute):
                assert name in methods or node.func.attr in methods
            else:
                assert name in builtins | functions
    assert calls == ["original", "shifted"]
    assert len([n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == RUN]) == 2
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        for op in ast.walk(fn):
            if not isinstance(op, ast.BinOp):
                continue
            if fn.name == "_control_value":
                continue
            if isinstance(op.op, ast.FloorDiv):
                assert ast.unparse(op) == "(day - _START) // _HOUR"
                continue
            assert isinstance(op.op, (ast.Add, ast.Sub, ast.Mult))
            if isinstance(op.op, ast.Mult):
                assert any(
                    isinstance(child, ast.Constant)
                    and type(child.value) is int
                    or isinstance(child, ast.Name)
                    and child.id in {"_DAY", "_HOUR"}
                    for child in (op.left, op.right)
                )
            assert not any(
                isinstance(attr, ast.Attribute)
                and attr.attr
                in {"intercept_mw", "lag_24h_coefficient", "lag_168h_coefficient", "mae_mw"}
                for attr in ast.walk(op)
            )


def test_real_runner_and_historical_call_ownership() -> None:
    _check_runner(rolling._tree(SCRIPT))
    assert rolling._calls(rolling.RUNNER).count(RUN) == 1
    assert rolling._calls(shift.SCRIPT).count(RUN) == 2


@pytest.mark.parametrize(
    "bypass",
    [
        f"__import__('{MODULE}')",
        "exec('pass')",
        "getattr(sys, 'modules')",
        "globals()",
        "import importlib",
        "dynamic = __import__",
        "from importlib import import_module",
        "import runpy",
        "x = sys.modules",
        "open('input')",
        "sorted(rows)",
        "rows.sort()",
        "from scripts import run_synthetic_consumer_load_level_shift",
        "from scripts import run_synthetic_consumer_load_experiment",
        "from scripts import run_synthetic_consumer_load_walk_forward",
        "from scripts import run_synthetic_consumer_load_weekly_experiment",
        "from energy_trading.ml.consumer_load.synthetic_holdout import "
        "qualify_synthetic_consumer_load_holdout",
        "from energy_trading.ml.consumer_load.lag_24h_168h_linear_regression import "
        "fit_consumer_load_lag_24h_168h_linear_regression",
        "evaluate_previous_week_persistence_mae(cases=())",
        "def score(): return sum(errors) / len(errors)",
        "def predict(): return a.lag_168h_coefficient * b",
        "def score(): return total / n",
        f"alias = {RUN}",
    ],
)
def test_reject_runner_bypasses(bypass: str) -> None:
    with pytest.raises(AssertionError):
        _check_runner(ast.parse(SCRIPT.read_text(encoding="utf-8") + "\n" + bypass))


def _reverse(tree: ast.Module, path: Path) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            names = [a.name for a in node.names]
            if isinstance(node, ast.ImportFrom) and node.module:
                names.append(node.module)
            assert all(SCRIPT.stem not in name.split(".") for name in names), path
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert SCRIPT.stem not in node.value, path


def test_no_reverse_imports() -> None:
    for root in (rolling.PACKAGE, rolling.SCRIPTS):
        for path in root.rglob("*.py"):
            _reverse(rolling._tree(path), path)


@pytest.mark.parametrize(
    "source",
    [
        f"from scripts import {SCRIPT.stem} as experiment",
        f"import scripts.{SCRIPT.stem}",
        f"from scripts.{SCRIPT.stem} import main",
        f"importlib.import_module('scripts.{SCRIPT.stem}')",
        f"__import__('{SCRIPT.stem}')",
    ],
)
def test_no_reverse_access(source: str) -> None:
    with pytest.raises(AssertionError):
        _reverse(ast.parse(source), rolling.PACKAGE / "api/app.py")
