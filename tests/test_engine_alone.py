"""The engine is published without the rest of the trainer: it may not import it."""

import ast
from pathlib import Path

import mjtrainer.engine

FILES = sorted(Path(mjtrainer.engine.__file__).parent.glob("*.py"))


def imports(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom):
            found.append("." * node.level + (node.module or ""))
        elif isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
    return found


def test_the_engine_imports_nothing_from_the_app():
    assert FILES
    for path in FILES:
        for name in imports(path):
            assert not name.startswith(".."), f"{path.name} imports {name}"
            assert not name.startswith("mjtrainer") or name.startswith("mjtrainer.engine"), \
                f"{path.name} imports {name}"
