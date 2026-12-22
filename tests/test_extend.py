"""`choicegraph.extend` is the one module an extension imports: the shipped ones and the example keep to it."""

import ast
from pathlib import Path

import pytest

from choicegraph import extend

ROOT = Path(__file__).resolve().parents[1]
OWN = "choicegraph.extensions"


def _files():
    """The code of the example and of the shipped extensions (the importer is a command, not part of a run)."""
    shipped = (ROOT / "choicegraph" / "extensions").rglob("*.py")
    return [
        ROOT / "examples" / "own_code" / "cg_av" / "cg_av" / "__init__.py",
        *(p for p in shipped if not {"importer", "projects"} & set(p.relative_to(ROOT).parts)),
    ]


def _imports(path):
    """The choicegraph modules a file imports from, relative ones written out."""
    package = path.relative_to(ROOT).parent.parts
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            yield from ((a.name, a.name) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else ()
            module = ".".join([*base, *([node.module] if node.module else [])])
            yield from ((module, a.name) for a in node.names)


@pytest.mark.parametrize("path", _files(), ids=lambda p: "/".join(p.parts[-2:]))
def test_an_extension_imports_from_extend_alone(path):
    outside = [
        f"{module}: {name}"
        for module, name in _imports(path)
        if module.split(".")[0] == "choicegraph" and module != "choicegraph.extend" and not module.startswith(OWN)
    ]
    assert not outside, f"import these from choicegraph.extend (add them there if they are missing): {outside}"


def test_every_name_is_public_and_described():
    assert not [n for n in extend.__all__ if n.startswith("_") or not hasattr(extend, n)]
    assert not [n for n in extend.__all__ if f"`{n}`" not in extend.__doc__]
