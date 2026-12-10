"""Keep the parallel ingestion success reader as an unwired application contract."""

import ast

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
    for path in sorted(_PRODUCTION.rglob("*.py")):
        if path == _MODULE:
            continue
        source = path.read_text(encoding="utf-8")
        assert _PORT not in source, path
        assert _MODULE.stem not in source, path
        assert module_name not in imported_modules(path), path
