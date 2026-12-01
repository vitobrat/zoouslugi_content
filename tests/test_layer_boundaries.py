"""Protect the import direction of the creation model as the product grows."""

import ast
from importlib.util import resolve_name
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("context", ["creation", "workbench"])
@pytest.mark.parametrize("layer,allowed", [
    ("domain", {"domain"}),
    ("application", {"domain", "application"}),
])
def test_inner_layers_do_not_import_web_persistence_or_author_runtime(context, layer, allowed):
    for path in (ROOT / context / layer).rglob("*.py"):
        package = ".".join(path.parent.relative_to(ROOT).parts)
        modules = []
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            if isinstance(node, ast.ImportFrom):
                prefix = resolve_name("." * node.level + (node.module or ""), package)
                modules.extend(f"{prefix}.{alias.name}" for alias in node.names)
        for module in modules:
            parts = module.split(".")
            assert parts[0] not in {"fastapi", "starlette", "pydantic", "sqlalchemy", "alembic",
                                    "sqlite3", "pi_runtime", "minio"}, (path, module)
            if parts[0] in {"creation", "workbench"}:
                assert parts[1] in allowed, (path, module)
