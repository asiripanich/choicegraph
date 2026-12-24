"""The folders of choicegraph/core are layers: a module imports from its own folder and those above it in the list of
choicegraph/core/__init__.py, so that a folder can be read, tested and changed without the ones below it."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "choicegraph"
CORE = ROOT / "core"
FRONT = {"__init__", "__main__", "cli", "extend", "testing"}  # of the package's own folder: these may use all of core
# imports inside a function that go to a later layer: (module, folder) -> why
LATER = {
    ("core.packages.decl", "steps"): "a declared step is an object of its type's class, which is in steps/steps.py",
}


def _listed() -> list[str]:
    """The layers, first to last, as the docstring of core says."""
    return [m.rstrip("/").removesuffix(".py") for m in re.findall(r"^    (\w+(?:/|\.py)) ", _doc(CORE), re.M)]


def _doc(folder: Path) -> str:
    return ast.get_docstring(ast.parse((folder / "__init__.py").read_text()), clean=False) or ""


def _imports(path: Path) -> list[tuple[str, bool]]:
    """(a module of choicegraph that the file at `path` imports, whether at its top), but not for type checkers only."""
    package = path.relative_to(ROOT).parts[:-1]
    tree = ast.parse(path.read_text())
    typing = {
        id(node)
        for block in ast.walk(tree)
        if isinstance(block, ast.If) and ast.unparse(block.test) == "TYPE_CHECKING"
        for node in ast.walk(block)
    }
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level and id(node) not in typing:
            base = [*package[: len(package) - node.level + 1], *(node.module or "").split(".")]
            base = [part for part in base if part]
            for name in node.names:
                here = ROOT.joinpath(*base, name.name)
                is_module = here.with_suffix(".py").is_file() or here.is_dir()
                out.append((".".join([*base, name.name] if is_module else base), node in tree.body))
    return out


def _place(module: str) -> str:
    """The layer a module is in: a folder of core, project, or commands (the other modules of core's own folder)."""
    parts = module.split(".")
    if len(parts) > 2 or (CORE / parts[1]).is_dir():
        return parts[1]
    return parts[1] if parts[1] == "project" else "commands"


def test_the_docstring_of_core_lists_every_folder():
    folders = {p.parent.name for p in CORE.glob("*/__init__.py")}
    assert {*_listed(), "reporting"} == {*folders, "project"}


def test_a_folder_of_core_imports_only_from_those_before_it():
    rank = {"reporting": -1} | {layer: i for i, layer in enumerate(_listed())} | {"commands": 99}
    wrong, used = [], set()
    for path in CORE.rglob("*.py"):
        me = ".".join(path.relative_to(ROOT).with_suffix("").parts)
        if path.name == "__init__.py":
            continue
        for module, at_top in _imports(path):
            if module.startswith("core.") and rank[_place(module)] > rank[_place(me)]:
                if not at_top and (me, _place(module)) in LATER:
                    used.add((me, _place(module)))
                else:
                    wrong.append(f"{me} imports {module}")
    assert not wrong
    assert used == set(LATER), "an exception that nothing needs any more"


def test_the_library_of_choice_models_does_not_need_core():
    """The engine, the specs, the skim store and the kernels work without a project. A spec's own blocks that core reads
    (reasons:, shadow_pricing:, prepare:) are read by core's parsers, imported when a spec has them."""
    files = [p for p in ROOT.glob("*.py") if p.stem not in FRONT]
    files += [p for folder in ("kernels", "machine") for p in (ROOT / folder).glob("*.py")]
    assert not [f"{p.name} imports {m}" for p in files for m, at_top in _imports(p) if at_top and m.startswith("core")]
