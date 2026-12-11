"""Keep recorded Regulatory Intelligence result retrieval an application contract."""

import ast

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

    for path in sorted(_PRODUCTION.rglob("*.py")):
        if path in (_MODULE, continuation):
            continue
        source = path.read_text(encoding="utf-8")
        assert _PORT not in source, path
        assert _MODULE.stem not in source, path
