"""The synthetic source qualifier stays standalone and dependency-inward."""

import ast

from .import_inspection import SRC_ROOT, imported_modules

_PACKAGE = SRC_ROOT / "energy_trading"
_EVIDENCE = _PACKAGE / "domain/models/synthetic_secured_supply.py"
_QUALIFIER = _PACKAGE / "application/synthetic_secured_supply.py"
_CANONICAL_IMPORTS = {
    "energy_trading.domain.models.base",
    "energy_trading.domain.value_objects.quantities",
    "energy_trading.domain.value_objects.time",
    "pydantic",
    "typing",
}


def test_evidence_dependencies_are_canonical() -> None:
    assert imported_modules(_EVIDENCE) <= _CANONICAL_IMPORTS | {"decimal"}


def test_qualifier_has_only_canonical_and_local_contract_dependencies() -> None:
    assert imported_modules(_QUALIFIER) <= _CANONICAL_IMPORTS | {
        "dataclasses",
        "energy_trading.domain.models.synthetic_secured_supply",
    }


def test_qualification_modules_have_no_io_or_runtime_composition() -> None:
    # Import checks cover clients and adapters. Catch direct builtin I/O and runtime imports too.
    forbidden = {"open", "print", "input", "exec", "eval", "__import__"}
    for path in (_EVIDENCE, _QUALIFIER):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        assert not any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in forbidden
            for node in ast.walk(tree)
        ), path


def test_no_existing_production_module_or_script_imports_qualification() -> None:
    roots = (_PACKAGE, SRC_ROOT.parent / "scripts")
    violations = []
    for root in roots:
        for path in root.rglob("*.py"):
            if path in (_EVIDENCE, _QUALIFIER):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Import | ast.ImportFrom):
                    continue
                imports = [alias.name for alias in node.names]
                if isinstance(node, ast.ImportFrom) and node.module:
                    imports.append(node.module)
                if any(name.split(".")[-1] == _QUALIFIER.stem for name in imports):
                    violations.append(path)
    assert violations == []
