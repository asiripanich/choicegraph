"""`choicegraph.extend` is the one module an extension imports: the shipped ones and the example keep to it."""

import ast
import re
from dataclasses import fields
from pathlib import Path

import numpy as np
import pytest

from choicegraph import extend
from choicegraph.core.steps.step_context import StepContext

ROOT = Path(__file__).resolve().parents[1]
OWN = "choicegraph.extensions"


def _files():
    """The code of the example and of the shipped extensions. The importer and the comparison with an ActivitySim run are
    commands, not part of a run: the second drives the project's own steps, as `core.steps.call_with_rounds` does."""
    shipped = sorted((ROOT / "choicegraph" / "extensions").rglob("*.py"))  # in one order on every machine of CI
    return [
        ROOT / "examples" / "own_code" / "cg_av" / "cg_av" / "__init__.py",
        *(p for p in shipped if not {"importer", "compare", "projects"} & set(p.relative_to(ROOT).parts)),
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


# what a step says of the run itself, which StepContext has no word of its own for: write_tables is handed the project
OF_THE_PROJECT = {"options", "run_id", "sample_rate"}


@pytest.mark.parametrize("path", _files(), ids=lambda p: "/".join(p.parts[-2:]))
def test_an_extension_uses_the_step_and_no_private_name(path):
    private, past = [], []
    for node in ast.walk(ast.parse(path.read_text())):
        if not isinstance(node, ast.Attribute):
            continue
        own = ast.unparse(node.value) in ("self", "cls", "super()")
        if node.attr.startswith("_") and not node.attr.startswith("__") and not own:
            private.append(f"{node.lineno}: {ast.unparse(node)}")
        reached = isinstance(node.value, ast.Attribute) and node.value.attr == "project"
        if reached and node.attr not in OF_THE_PROJECT:
            past.append(f"{node.lineno}: {ast.unparse(node)}")
    assert not private, f"these are private to the module they are in: {private}"
    assert not past, f"use the step's own members (core/steps/step_context.py): {past}"


def test_every_name_is_public_and_described():
    assert not [n for n in extend.__all__ if n.startswith("_") or not hasattr(extend, n)]
    assert not [n for n in extend.__all__ if f"`{n}`" not in extend.__doc__]


def test_positions_are_the_rows_of_the_keys_and_an_unknown_key_stops():
    assert extend.positions([30, 10, 20], [20, 30, 20]).tolist() == [2, 0, 2]
    assert extend.positions(np.array(["b", "a"]), ["a", "b"]).tolist() == [1, 0]
    assert extend.positions([30, 10], []).tolist() == extend.positions([], []).tolist() == []
    for keys, unknown in (([10, 30], 20), ([10, 30], 40), ([], 1)):  # between two keys, after the last, no keys
        with pytest.raises(extend.DataError, match=f"1 keys have no row, e.g. .{unknown}"):
            extend.positions(keys, [unknown])


def test_the_docs_name_every_field_of_a_kind_and_a_step():
    """The tables of develop/extensions.md have a row for each field of Kind and ExtensionStep, and no other."""
    page = (ROOT / "docs" / "develop" / "extensions.md").read_text()
    for cls, heading in ((extend.Kind, "## A kind: "), (extend.ExtensionStep, "## A step: ")):
        section = page.partition(heading)[2].partition("\n## ")[0]
        assert sorted(re.findall(r"^\| `(\w+)", section, re.M)) == sorted(f.name for f in fields(cls))


def test_the_docs_name_everything_a_step_may_call():
    pages = [ROOT / "docs" / page for page in ("models/steps.md", "develop/extensions.md", "develop/index.md")]
    named = set(re.findall(r"\bstep\.(\w+)", "\n".join(page.read_text() for page in pages)))
    inside = {"package", "step", "contract", "whole", "stream", "mode"}  # what choicegraph sets up, not calls to make
    has = {n for n in [*dir(StepContext), *(f.name for f in fields(StepContext))] if not n.startswith("_")}
    assert has - inside <= named
