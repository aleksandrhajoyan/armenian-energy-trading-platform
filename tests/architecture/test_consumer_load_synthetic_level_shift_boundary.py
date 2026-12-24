"""ADR-280 permits one additional offline caller of the rolling experiment."""

import ast
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.architecture import test_consumer_load_synthetic_walk_forward_boundary as rolling

SCRIPT = rolling.SCRIPTS / "run_synthetic_consumer_load_level_shift.py"
MODULE = rolling.PREFIX + "synthetic_walk_forward"
RUN = rolling.RUN
RESULT = rolling.RESULT
APPROVED = f"from {MODULE} import {RUN}, {RESULT}"


def _enforce(path: Path, source: str) -> None:
    # Keep the original runner's contract checks active even with a one-file scan.
    original = rolling._tree

    def read(candidate: Path) -> ast.Module:
        return ast.parse(source) if candidate == path else original(candidate)

    with patch.object(Path, "rglob", return_value=[path]), patch.object(rolling, "_tree", read):
        rolling.test_runner_and_reverse_isolation()


@pytest.mark.parametrize(
    "statement", [f"from {MODULE} import {RUN}", f"from {MODULE} import {RESULT}", APPROVED]
)
def test_exact_additional_permission(statement: str) -> None:
    _enforce(SCRIPT, statement)


def test_historical_runner_retains_permission() -> None:
    _enforce(rolling.RUNNER, rolling.RUNNER.read_text(encoding="utf-8"))


def test_real_production_scan() -> None:
    rolling.test_runner_and_reverse_isolation()


@pytest.mark.parametrize(
    "caller",
    [
        rolling.SCRIPTS / "another.py",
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
        _enforce(caller, APPROVED)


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
        _enforce(SCRIPT, statement)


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


def _imports(tree: ast.Module) -> set[tuple[str, str]]:
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module
            for alias in node.names:
                assert alias.asname is None
                imports.add((node.module, alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.asname is None
                imports.add((alias.name, ""))
    return imports


def test_only_fixed_inputs_and_delegated_scoring() -> None:
    tree = rolling._tree(SCRIPT)
    assert _imports(tree) == {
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
    calls = rolling._calls(SCRIPT)
    assert calls.count(RUN) == 2
    assert calls.count("ConsumptionRecord") == calls.count("SyntheticConsumerLoadObservation") == 2
    assert not any(
        n.startswith(("fit_", "predict_", "qualify_", "split_", "evaluate_")) for n in calls
    )
    assert not set(calls) & {
        "sorted",
        "sort",
        "open",
        "exec",
        "input",
        "eval",
        "compile",
        "__import__",
        "getattr",
        "setattr",
        "globals",
        "locals",
        "vars",
        "now",
        "utcnow",
        "today",
        "model_copy",
        "model_construct",
        "sum",
        "mean",
        "fsum",
        "print",
        "read",
    }
    for node in ast.walk(tree):
        assert not isinstance(node, (ast.AugAssign, ast.AsyncFunctionDef))
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv)):
            assert isinstance(node.right, ast.Constant) and node.right.value in (7, 8, 16)
        if isinstance(node, ast.Attribute):
            assert not node.attr.startswith("__")
            if isinstance(node.value, ast.Name) and node.value.id == "sys":
                assert node.attr in ("stdout", "stderr")
        if isinstance(node, ast.Call) and ast.unparse(node.func) == RUN:
            assert not node.args
            assert {k.arg for k in node.keywords} == {
                "consumer_id",
                "observations",
                "first_evaluation_start",
            }


def test_no_reverse_imports() -> None:
    for root in (rolling.PACKAGE, rolling.SCRIPTS):
        for path in root.rglob("*.py"):
            for node in ast.walk(rolling._tree(path)):
                if isinstance(node, ast.Import | ast.ImportFrom):
                    names = [a.name for a in node.names]
                    if isinstance(node, ast.ImportFrom) and node.module:
                        names.append(node.module)
                    assert all(SCRIPT.stem not in name.split(".") for name in names), path


def test_no_fit_prediction_or_score_arithmetic_in_report() -> None:
    for fn in rolling._tree(SCRIPT).body:
        if not isinstance(fn, ast.FunctionDef) or fn.name == "_control":
            continue
        for node in ast.walk(fn):
            if isinstance(node, ast.BinOp):
                assert isinstance(node.op, (ast.Add, ast.Sub, ast.Mult))
                if isinstance(node.op, ast.Mult):
                    # Only calendar offsets, roster indices and counts use multiplication.
                    assert any(
                        isinstance(child, ast.Constant)
                        and type(child.value) is int
                        or isinstance(child, ast.Name)
                        and child.id in {"_DAY", "_HOUR"}
                        for child in (node.left, node.right)
                    )
                assert not any(
                    isinstance(attr, ast.Attribute)
                    and attr.attr
                    in {"intercept_mw", "lag_24h_coefficient", "lag_168h_coefficient", "mae_mw"}
                    for attr in ast.walk(node)
                )
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr in {
                    "append",
                    "date",
                    "isoformat",
                    "dumps",
                    "write",
                    "items",
                    "hex",
                    "encode",
                    "hexdigest",
                    "replace",
                    "fromkeys",
                }
