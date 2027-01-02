"""The folders of choicegraph/core are layers: a module imports from its own folder and those above it in the list of
choicegraph/core/__init__.py, so that a folder can be read, tested and changed without the ones below it. The tests have
one such rule: a test module imports from no other test module."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "choicegraph"
CORE = ROOT / "core"
FRONT = {
    "__init__",
    "__main__",
    "cli",
    "example_data",
    "extend",
    "fitting",
    "testing",
}  # of the package's own folder: these may use all of core


def _listed() -> list[str]:
    """The layers, first to last, as the docstring of core says."""
    return [m.rstrip("/").removesuffix(".py") for m in re.findall(r"^    (\w+(?:/|\.py)) ", _doc(CORE), re.M)]


def _doc(folder: Path) -> str:
    return ast.get_docstring(ast.parse((folder / "__init__.py").read_text(encoding="utf-8")), clean=False) or ""


def _statements(body):
    """These statements and those under them. ast.walk goes through the expressions too, which are 14 times as many nodes."""
    for node in body:
        yield node
        for part in ("body", "orelse", "finalbody", "handlers", "cases"):
            yield from _statements(getattr(node, part, ()))


def _imports(path: Path) -> list[tuple[str, bool]]:
    """(a module of choicegraph that the file at `path` imports, whether at its top), but not for type checkers only."""
    package = path.relative_to(ROOT).parts[:-1]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    typing = {
        id(node)
        for block in _statements(tree.body)
        if isinstance(block, ast.If) and isinstance(block.test, ast.Name) and block.test.id == "TYPE_CHECKING"
        for node in _statements([block])
    }
    out = []
    for node in _statements(tree.body):
        if id(node) in typing or not isinstance(node, ast.Import | ast.ImportFrom):
            continue
        if isinstance(node, ast.Import):  # import choicegraph.core.world.run_tables
            names = [name.name.split(".") for name in node.names]
        else:  # from ..world.store import World, or the same with choicegraph.core in place of the dots
            above = ["choicegraph", *package[: len(package) - node.level + 1]] if node.level else []
            names = [[*above, *(node.module or "").split("."), name.name] for name in node.names]
        for parts in names:
            top, *rest = [part for part in parts if part]
            here = ROOT.joinpath(*rest)
            if isinstance(node, ast.ImportFrom) and not (here.with_suffix(".py").is_file() or here.is_dir()):
                rest = rest[:-1]  # a name of the module, not a module
            if top == "choicegraph":
                out.append((".".join(rest), node in tree.body))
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


def test_the_docstring_of_core_names_every_command():
    doc = _doc(CORE)
    beside = {p.name for p in CORE.glob("*.py")} - {"__init__.py"}
    assert {name for name in re.findall(r"\b\w+\.py\b", doc) if not name.startswith("test_")} == beside


def test_only_the_skim_store_knows_its_manifest():
    """The others ask skimstore.is_store whether a folder holds a store."""
    own = {"skimstore.py", "two_zone_skims.py", "omx.py"}
    files = [p for p in ROOT.rglob("*.py") if p.name not in own]
    assert not [p.name for p in files if '"manifest.json"' in p.read_text(encoding="utf-8")]


def test_a_folder_of_core_imports_only_from_those_before_it():
    rank = {"reporting": -1} | {layer: i for i, layer in enumerate(_listed())} | {"commands": 99}
    wrong = []
    for path in CORE.rglob("*.py"):
        me = ".".join(path.relative_to(ROOT).with_suffix("").parts)
        if path.name == "__init__.py":
            continue
        for module, _ in _imports(path):
            if module.startswith("core.") and rank[_place(module)] > rank[_place(me)]:
                wrong.append(f"{me} imports {module}")
    assert not wrong


def test_no_test_module_imports_another():
    """What two of them share is in a helper module (citydata.py, projects.py) or a fixture of conftest.py."""
    tests = {p.name: p.read_text(encoding="utf-8") for p in Path(__file__).parent.glob("*.py")}
    found = {name: re.findall(r"^ *(?:from|import) (test_\w+)", text, re.M) for name, text in tests.items()}
    assert not {name: modules for name, modules in found.items() if modules}


def test_the_library_of_choice_models_does_not_need_core():
    """The engine, the specs, the skim store and the kernels work without a project. A spec's own blocks that core reads
    (reasons:, shadow_pricing:, prepare:) are read by core's parsers, imported when a spec has them."""
    files = [p for p in ROOT.glob("*.py") if p.stem not in FRONT]
    files += [p for folder in ("kernels", "machine") for p in (ROOT / folder).glob("*.py")]
    assert not [f"{p.name} imports {m}" for p in files for m, at_top in _imports(p) if at_top and m.startswith("core")]
