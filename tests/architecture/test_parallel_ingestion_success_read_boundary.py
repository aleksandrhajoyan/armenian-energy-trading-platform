"""Keep the parallel ingestion success reader as an unwired application contract."""

import ast

from tests.architecture.test_chief_orchestrator_boundary import (
    CHIEF_MODULE,
    assert_chief_dependency_forwarding,
)

from .import_inspection import SRC_ROOT, imported_modules, imported_names, module_from_file

_PRODUCTION = SRC_ROOT / "energy_trading"
_MODULE = _PRODUCTION / "application" / "orchestration" / "parallel_ingestion_success_read.py"
_PORT = "ParallelIngestionSuccessReadPort"


def test_read_module_depends_only_on_protocol_and_the_canonical_aggregate() -> None:
    modules = {
        "typing",
        "energy_trading.application.orchestration.parallel_ingestion",
    }
    assert imported_modules(_MODULE) == modules
    assert imported_names(_MODULE) == modules | {"Protocol", "ParallelIngestionSuccess"}


def test_read_port_is_a_nongeneric_protocol_with_one_typed_async_operation() -> None:
    tree = ast.parse(_MODULE.read_text(encoding="utf-8"), filename=str(_MODULE))
    assert ast.get_docstring(tree)
    assert len(tree.body) == 4
    docstring, protocol_import, aggregate_import, port = tree.body
    assert isinstance(docstring, ast.Expr)
    assert isinstance(protocol_import, ast.ImportFrom)
    assert isinstance(aggregate_import, ast.ImportFrom)
    assert isinstance(port, ast.ClassDef)
    assert port.name == _PORT
    assert [ast.unparse(base) for base in port.bases] == ["Protocol"]
    assert not (port.type_params or port.decorator_list or port.keywords)

    assert ast.get_docstring(port)
    docstring, operation = port.body
    assert isinstance(docstring, ast.Expr)
    assert isinstance(operation, ast.AsyncFunctionDef)
    assert operation.name == "get_success"
    assert not (operation.type_params or operation.decorator_list)
    assert ast.unparse(operation.args) == "self, *, workflow_id: str"
    assert isinstance(operation.returns, ast.Name)
    assert operation.returns.id == "ParallelIngestionSuccess"

    assert ast.get_docstring(operation)
    docstring, stub = operation.body
    assert isinstance(docstring, ast.Expr)
    assert isinstance(stub, ast.Expr)
    assert isinstance(stub.value, ast.Constant) and stub.value.value is Ellipsis


def test_read_port_stays_unwired_in_production() -> None:
    module_name = module_from_file(_MODULE)
    continuation = _MODULE.with_name("risk_and_bid_proposal_continuation.py")
    tree = ast.parse(continuation.read_text(encoding="utf-8"), filename=str(continuation))
    assert f"from {module_name} import {_PORT}" in [ast.unparse(node) for node in tree.body]
    (entry,) = [node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)]
    assert entry.name == "continue_to_proposals"
    (dependency,) = [arg for arg in entry.args.kwonlyargs if arg.arg == "ingestion_reader"]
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
        and ast.unparse(node.value.func) == "ingestion_reader.get_success"
    ]
    assert isinstance(call.func, ast.Attribute)
    assert [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and node.id == "ingestion_reader"
    ] == [call.func.value]

    assert_chief_dependency_forwarding(
        CHIEF_MODULE,
        module_name,
        _PORT,
        "ingestion_reader",
        {"continue_to_proposals": "ingestion_reader"},
    )
    for path in sorted(_PRODUCTION.rglob("*.py")):
        if path in (_MODULE, continuation, CHIEF_MODULE):
            continue
        source = path.read_text(encoding="utf-8")
        assert _PORT not in source, path
        assert _MODULE.stem not in source, path
        assert module_name not in imported_modules(path), path
