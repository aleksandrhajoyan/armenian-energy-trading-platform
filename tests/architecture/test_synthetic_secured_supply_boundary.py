"""The synthetic source qualifier stays standalone and dependency-inward."""

import ast
from pathlib import Path

from .import_inspection import SRC_ROOT, imported_modules

_PACKAGE = SRC_ROOT / "energy_trading"
_EVIDENCE = _PACKAGE / "domain/models/synthetic_secured_supply.py"
_QUALIFIER = _PACKAGE / "application/synthetic_secured_supply.py"
_ALLOCATION_EVIDENCE = _PACKAGE / "domain/models/synthetic_supply_allocation.py"
_ALLOCATION_QUALIFIER = _PACKAGE / "application/synthetic_supply_allocation.py"
_SUPPLY_DOMAIN = "energy_trading.domain.models.synthetic_secured_supply"
_SUPPLY_APPLICATION = "energy_trading.application.synthetic_secured_supply"
_ALLOCATION_DOMAIN = "energy_trading.domain.models.synthetic_supply_allocation"
_SALE_DOMAIN = "energy_trading.domain.models.pricing_and_sales"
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


def test_allocation_evidence_imports_only_approved_domain_dependencies() -> None:
    assert imported_modules(_ALLOCATION_EVIDENCE) <= _CANONICAL_IMPORTS | {
        "decimal",
        _SUPPLY_DOMAIN,
        _SALE_DOMAIN,
    }


def test_allocation_qualifier_imports_only_approved_dependencies() -> None:
    assert imported_modules(_ALLOCATION_QUALIFIER) <= _CANONICAL_IMPORTS | {
        "dataclasses",
        "datetime",
        "decimal",
        _SUPPLY_DOMAIN,
        _SUPPLY_APPLICATION,
        _ALLOCATION_DOMAIN,
        _SALE_DOMAIN,
        "energy_trading.application.pricing_and_sales",
    }


def test_qualification_modules_have_no_io_or_runtime_composition() -> None:
    # Import checks cover clients and adapters. Catch direct builtin I/O and runtime imports too.
    forbidden = {"open", "print", "input", "exec", "eval", "__import__"}
    for path in (_EVIDENCE, _QUALIFIER, _ALLOCATION_EVIDENCE, _ALLOCATION_QUALIFIER):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        assert not any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in forbidden
            for node in ast.walk(tree)
        ), path


def test_no_existing_production_module_or_script_imports_qualification() -> None:
    violations = _standalone_import_violations(
        stem=_QUALIFIER.stem,
        allowed={
            _ALLOCATION_EVIDENCE: {_SUPPLY_DOMAIN},
            _ALLOCATION_QUALIFIER: {_SUPPLY_DOMAIN, _SUPPLY_APPLICATION},
        },
        guarded_modules=(_EVIDENCE, _QUALIFIER),
    )
    assert violations == []


def test_no_production_runtime_or_script_imports_allocation() -> None:
    violations = _standalone_import_violations(
        stem=_ALLOCATION_QUALIFIER.stem,
        allowed={_ALLOCATION_QUALIFIER: {_ALLOCATION_DOMAIN}},
    )
    assert violations == []


def _standalone_import_violations(
    *, stem: str, allowed: dict[Path, set[str]], guarded_modules: tuple[Path, ...] = ()
) -> list[Path]:
    roots = (_PACKAGE, SRC_ROOT.parent / "scripts")
    violations = []
    for root in roots:
        for path in root.rglob("*.py"):
            if path in guarded_modules:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Import | ast.ImportFrom):
                    continue
                imports = [alias.name for alias in node.names]
                if isinstance(node, ast.ImportFrom) and node.module:
                    imports.append(node.module)
                matching = {name for name in imports if name.split(".")[-1] == stem}
                if matching and not (
                    isinstance(node, ast.ImportFrom)
                    and node.level == 0
                    and matching <= allowed.get(path, set())
                ):
                    violations.append(path)
    return violations
