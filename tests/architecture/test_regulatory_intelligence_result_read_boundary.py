"""Keep recorded Regulatory Intelligence result retrieval an application contract."""

import ast
from pathlib import Path

from tests.architecture.test_chief_orchestrator_boundary import (
    CHIEF_MODULE,
    assert_chief_dependency_forwarding,
)

from .import_inspection import SRC_ROOT, imported_modules, imported_names, module_from_file

_PRODUCTION = SRC_ROOT / "energy_trading"
_MODULE = _PRODUCTION / "application" / "orchestration" / "regulatory_intelligence_result_read.py"
_PORT = "RegulatoryIntelligenceResultReadPort"
_RESULT = "RegulatoryIntelligenceResult"


def test_read_module_depends_only_on_protocol_and_the_canonical_result() -> None:
    modules = {"typing", "energy_trading.application.agents.regulatory_intelligence"}
    assert imported_modules(_MODULE) == modules
    assert imported_names(_MODULE) == modules | {"Protocol", _RESULT}


def test_read_port_is_a_nongeneric_protocol_with_one_typed_async_stub() -> None:
    tree = ast.parse(_MODULE.read_text(encoding="utf-8"), filename=str(_MODULE))
    docstring, protocol_import, result_import, port = tree.body
    assert isinstance(docstring, ast.Expr)
    assert isinstance(protocol_import, ast.ImportFrom)
    assert isinstance(result_import, ast.ImportFrom)
    assert isinstance(port, ast.ClassDef)
    assert port.name == _PORT
    assert [ast.unparse(base) for base in port.bases] == ["Protocol"]
    assert not (port.type_params or port.decorator_list or port.keywords)

    docstring, operation = port.body
    assert isinstance(docstring, ast.Expr)
    assert isinstance(operation, ast.AsyncFunctionDef)
    assert operation.name == "get_result"
    assert not (operation.type_params or operation.decorator_list)
    assert ast.unparse(operation.args) == "self, *, workflow_id: str"
    assert isinstance(operation.returns, ast.Name)
    assert operation.returns.id == _RESULT

    docstring, stub = operation.body
    assert isinstance(docstring, ast.Expr)
    assert isinstance(stub, ast.Expr)
    assert isinstance(stub.value, ast.Constant) and stub.value.value is Ellipsis


def test_read_port_has_no_production_wiring() -> None:
    module_name = module_from_file(_MODULE)
    continuation = _MODULE.with_name("risk_and_bid_proposal_continuation.py")
    tree = ast.parse(continuation.read_text(encoding="utf-8"), filename=str(continuation))
    assert f"from {module_name} import {_PORT}" in [ast.unparse(node) for node in tree.body]
    (entry,) = [node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)]
    assert entry.name == "continue_to_proposals"
    (dependency,) = [arg for arg in entry.args.kwonlyargs if arg.arg == "regulatory_reader"]
    assert isinstance(dependency.annotation, ast.Name)
    assert dependency.annotation.id == _PORT
    assert [node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == _PORT] == [
        dependency.annotation
    ]
    (call,) = [
        node.value
        for node in ast.walk(entry)
        if isinstance(node, ast.Await)
        and isinstance(node.value, ast.Call)
        and ast.unparse(node.value.func) == "regulatory_reader.get_result"
    ]
    assert isinstance(call.func, ast.Attribute)
    assert [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and node.id == "regulatory_reader"
    ] == [call.func.value]

    contract_completion = _MODULE.with_name("contract_completion.py")
    _check_contract_completion_reader(contract_completion, module_name)
    assert_chief_dependency_forwarding(
        CHIEF_MODULE,
        module_name,
        _PORT,
        "regulatory_reader",
        {
            "continue_to_ingestion": "regulatory_reader",
            "continue_to_proposals": "regulatory_reader",
        },
    )

    for path in sorted(_PRODUCTION.rglob("*.py")):
        if path in (_MODULE, continuation, contract_completion, CHIEF_MODULE):
            continue
        source = path.read_text(encoding="utf-8")
        assert _PORT not in source, path
        assert _MODULE.stem not in source, path


def _check_contract_completion_reader(path: Path, module_name: str) -> None:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    assert f"from {module_name} import {_PORT}" in [ast.unparse(node) for node in tree.body]
    assert source.count(_MODULE.stem) == 1
    assert source.count(_PORT) == 2

    (entry,) = [
        node
        for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "continue_to_ingestion"
    ]
    assert entry.args.args[0].arg == "state"
    (dependency,) = [arg for arg in entry.args.kwonlyargs if arg.arg == "regulatory_reader"]
    assert isinstance(dependency.annotation, ast.Name)
    assert dependency.annotation.id == _PORT

    (call,) = [
        node.value
        for node in ast.walk(entry)
        if isinstance(node, ast.Await)
        and isinstance(node.value, ast.Call)
        and ast.unparse(node.value.func) == "regulatory_reader.get_result"
    ]
    assert isinstance(call.func, ast.Attribute)
    assert [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and node.id == "regulatory_reader"
    ] == [call.func.value]
    assert not call.args
    assert len(call.keywords) == 1
    (lookup,) = call.keywords
    assert lookup.arg == "workflow_id"
    _check_workflow_id_source(entry, call, lookup.value)


def _check_workflow_id_source(entry: ast.AsyncFunctionDef, call: ast.Call, key: ast.expr) -> None:
    nodes_before_call = [
        node
        for node in ast.walk(entry)
        if isinstance(node, (ast.expr, ast.stmt, ast.alias, ast.ExceptHandler, ast.pattern))
        and (node.lineno, node.col_offset) < (call.lineno, call.col_offset)
    ]
    assert all(_bound_name(node) != "state" for node in nodes_before_call)
    if ast.unparse(key) == "state.workflow_id":
        return

    assert isinstance(key, ast.Name), "The lookup key must be the state ID or its local alias"
    assert not any(
        isinstance(node, (ast.Global, ast.Nonlocal)) and key.id in node.names
        for node in ast.walk(entry)
    )
    writes = [node for node in nodes_before_call if _bound_name(node) == key.id]
    assert writes, "The lookup alias must be assigned before the call"
    last_write = max(writes, key=lambda node: (node.lineno, node.col_offset))
    (assignment,) = [
        node
        for node in ast.walk(entry)
        if (isinstance(node, ast.Assign) and last_write in node.targets)
        or (isinstance(node, ast.AnnAssign) and last_write is node.target)
    ]
    assert assignment.value is not None and ast.unparse(assignment.value) == "state.workflow_id", (
        "The lookup alias must take its value from state.workflow_id"
    )
    assert _assignment_precedes_lookup_in_suite(entry, assignment, call), (
        "The lookup alias must be assigned on every path to the call"
    )


def _bound_name(node: ast.AST) -> str | None:
    match node:
        case ast.Name(id=name, ctx=ast.Store() | ast.Del()):
            return name
        case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(name=name):
            return name
        case ast.ExceptHandler(name=name) | ast.MatchAs(name=name) | ast.MatchStar(name=name):
            return name
        case ast.MatchMapping(rest=name):
            return name
        case ast.alias(name=name, asname=alias):
            return alias or name.split(".", 1)[0]
        case _:
            return None


def _assignment_precedes_lookup_in_suite(
    entry: ast.AsyncFunctionDef, assignment: ast.stmt, call: ast.Call
) -> bool:
    # An assignment must reach a later statement in its own suite. A conditional
    # assignment alone cannot establish the alias for a lookup outside the branch.
    for node in ast.walk(entry):
        for _, suite in ast.iter_fields(node):
            if isinstance(suite, list) and assignment in suite:
                following = suite[suite.index(assignment) + 1 :]
                return any(call in ast.walk(statement) for statement in following)
    return False
