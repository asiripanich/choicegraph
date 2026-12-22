"""Which options a project takes: `--option name=value`, `choicegraph.open(name=value)` and a scenario's `options:`.

An option nothing reads is an error that names the closest one, never ignored: `household=1000` for
`households=1000` would run every household and replace the run it was meant to try. A project takes

    the names under options: in project.yaml (and the projects it extends)
    the names in braces in inputs: and skims:, such as {data_dir}
    the arguments of its data: function
    RUN_OPTIONS, which every project has

so an option only a step's own Python reads is listed under options:, with its usual value.
"""

from __future__ import annotations

import ast
import difflib
import string
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..spec import SpecError
from .skip import OPTION as SKIP_OPTION

if TYPE_CHECKING:
    from .project_decl import ProjectDecl

KERNELS_OPTION = "kernels"  # kernels=require: a model with no kernel is an error, not NumPy
REASONS_OPTION = "log.reasons"  # log: reasons: for one run
SAVED_RUN_OPTION = "outputs.saved_run"  # outputs: saved_run: for one run
SHADOW_PRICES_OPTION = "shadow_prices"  # the run whose shadow prices this one starts from
RUN_OPTIONS = (KERNELS_OPTION, REASONS_OPTION, SAVED_RUN_OPTION, SHADOW_PRICES_OPTION, SKIP_OPTION)

# what is set another way: name -> how
ELSEWHERE = {
    "blocks": "--blocks",
    "chunk_mb": "chunk_mb: in project.yaml",
    "cores": "--cores, or cores: in project.yaml",
    "flow": "--flow, or open(flow=...)",
    "memory": "--memory, or memory: in project.yaml",
    "method": "method: in project.yaml",
    "mode": "--mode, or simulate(mode)",
    "packages": "--packages, or open(packages=...)",
    "scenario": "--scenario, or open(scenario=...)",
    "seed": "seed: in project.yaml",
    "workers": "--workers",
}


def named(value: Any) -> set[str]:
    """The names in braces in a text, a list or a mapping: {"data_dir"} of "{data_dir}/skims.omx"."""
    if isinstance(value, str):
        return {n for _, n, _, _ in string.Formatter().parse(value) if n}
    if isinstance(value, dict):
        value = list(value.values())
    return set().union(*(named(v) for v in value)) if isinstance(value, (list, tuple)) else set()


def _arguments(path: Path, function: str) -> set[str] | None:
    """The options a data: function reads: its arguments after the world. None when that cannot be told, because it
    uses its **options. A **_ it never uses reads nothing. The file is parsed, not run."""
    try:
        tree = ast.parse(path.read_text())
    except (OSError, SyntaxError):
        return None  # loading the function says what is wrong
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == function:
            rest = node.args.kwarg
            if rest is not None and any(isinstance(n, ast.Name) and n.id == rest.arg for n in ast.walk(node)):
                return None
            return {a.arg for a in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs][1:]} - {"packages"}
    return None  # imported, or made some other way


def taken(decl: "ProjectDecl") -> set[str] | None:
    """The names of the options the project takes; None when its data: function may read any."""
    names = {*map(str, decl.options), *RUN_OPTIONS, *named(decl.skims)}
    for entry in decl.inputs.values():
        names |= named([entry.file, entry.sample, entry.args])
    if decl.data:
        file, _, function = decl.data.partition(":")
        read = _arguments(decl.adapter_root(decl.data) / file, function)
        if read is None:
            return None
        names |= read
    return names


def problems(names: Iterable[str], decl: "ProjectDecl", where: str = "option") -> list[str]:
    """A line for each of `names` that the project does not take, with the closest name it does take."""
    names = list(names)
    known = taken(decl) if names else None
    if known is None:
        return []
    out = []
    for name in names:
        if name in known:
            continue
        line = f"{where} {name!r}: the project has no such option"
        close = difflib.get_close_matches(str(name), [*known, *(set(ELSEWHERE) - known)], n=1)
        if close and close[0] not in known:
            out.append(f"{line}; {close[0]} is set with {ELSEWHERE[close[0]]}")
        elif close:
            out.append(f"{line}; did you mean {close[0]!r}?")
        else:
            own = sorted(known - set(RUN_OPTIONS))
            out.append(line + (f"; it has {', '.join(own)}" if own else "") + " (options: in project.yaml lists them)")
    return out


def check(names: Iterable[str], decl: "ProjectDecl", where: str = "option") -> None:
    """Stop at a name the project does not take."""
    found = problems(names, decl, where)
    if found:
        raise SpecError("\n  ".join(found))
