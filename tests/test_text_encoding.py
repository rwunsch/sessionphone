"""Text files are UTF-8, said at every opening. Windows' own default is its old code page
(cp1252 here), so a file one program wrote with an umlaut came back garbled in the next."""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILES = sorted(p for d in ("src",) for p in (ROOT / d).rglob("*.py")
               if not p.name.startswith(("test-", "eval")) and "__pycache__" not in p.parts)


def _unsaid(tree):
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call) or {None, "encoding"} & {k.arg for k in n.keywords}:
            continue
        name = getattr(n.func, "attr", getattr(n.func, "id", ""))
        if name == "read_text" and not n.args or name == "write_text" and len(n.args) == 1:
            yield n.lineno
        elif isinstance(n.func, ast.Name) and name == "open":
            mode = n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "mode"), None)
            if mode is None or isinstance(mode, ast.Constant) and "b" not in mode.value:
                yield n.lineno


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_text_file_is_opened_as_utf8(path):
    lines = list(_unsaid(ast.parse(path.read_text(encoding="utf-8"))))
    assert not lines, f"{path.relative_to(ROOT)}: no encoding= at line {lines}"
