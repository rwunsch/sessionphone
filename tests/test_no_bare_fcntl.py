"""No module imports fcntl directly: locks go through sessionplatform.locks.

fcntl does not exist on Windows, so one direct import keeps the whole package
from importing there. Modules that need more than flock (terminal ioctl) are
listed in ALLOWED and must guard the import themselves.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
ALLOWED = ()


def _imports_fcntl(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name == "fcntl" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and node.module == "fcntl":
            return True
    return False


def test_no_module_imports_fcntl_directly():
    offenders = sorted(
        path.relative_to(SRC).as_posix()
        for path in SRC.rglob("*.py")
        if _imports_fcntl(ast.parse(path.read_text(encoding="utf-8")))
        and path.relative_to(SRC).as_posix() not in ALLOWED
    )
    assert offenders == []
