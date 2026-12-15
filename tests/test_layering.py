"""The domain layers import only what docs/architecture.md §1 permits."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "src" / "switchyard"

# Switchyard packages each package may import (besides itself). Every
# package under src/switchyard must have an entry.
ALLOWED_INTERNAL: dict[str, set[str]] = {
    "model": set(),
    "engine": {"model"},
    "synth": {"model", "engine"},
    # The reference checker is an independent implementation of the rules.
    "verify": {"model"},
    "edit": {"model", "engine"},
    "compare": {"model", "engine"},
    "exchange": {"model", "engine", "compare"},
    "store": {"model", "engine", "edit"},
    "api": {"model", "engine", "edit", "compare", "exchange", "store", "synth"},
}
# Third-party distributions each package may import.
ALLOWED_EXTERNAL: dict[str, set[str]] = {
    "model": {"pydantic"},
    "engine": {"pydantic"},
    "synth": set(),
    "verify": set(),
    "edit": {"pydantic"},
    "compare": set(),
    "exchange": set(),
    "store": set(),
    "api": {"fastapi", "pydantic", "starlette", "uvicorn"},
}
PACKAGES = sorted(p.name for p in SRC.iterdir() if (p / "__init__.py").exists())


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def test_every_package_has_a_layering_rule() -> None:
    assert set(PACKAGES) == set(ALLOWED_INTERNAL) == set(ALLOWED_EXTERNAL)


@pytest.mark.parametrize("package", PACKAGES)
def test_package_imports(package: str) -> None:
    root = SRC / package
    violations = []
    for path in sorted(root.rglob("*.py")):
        for name in sorted(_imports(path)):
            top = name.split(".")[0]
            if top == "switchyard":
                if name == "switchyard":
                    continue
                inner = name.split(".")[1]
                if inner != package and inner not in ALLOWED_INTERNAL[package]:
                    violations.append(f"{path.relative_to(SRC)} imports {name}")
            elif top not in sys.stdlib_module_names and top not in ALLOWED_EXTERNAL[package]:
                violations.append(f"{path.relative_to(SRC)} imports {name}")
    assert not violations


def test_no_network_during_tests() -> None:
    import socket

    with socket.socket() as sock, pytest.raises(RuntimeError, match="network access"):
        sock.connect(("192.0.2.1", 80))
