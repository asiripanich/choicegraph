"""Which options a project takes: `--option name=value`, `choicegraph.open(options={name: value})` and a scenario's `options:`.

An option nothing reads is an error that names the closest one, never ignored: `samples=1000` for
`sample=1000` would run every household and replace the run it was meant to try. A project takes

    the names under options: in project.yaml (and the projects it extends)
    the names in braces in inputs:, such as {workplaces}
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

from ...errors import SpecError
from ..choices.skip_households import OPTION as SKIP_OPTION
from ..world.inputs import SAMPLE_OPTION
from ..world.skim_catalog import INPUTS_OPTION, SKIMS_OPTION

if TYPE_CHECKING:
    from .project_settings import ProjectDecl

KERNELS_OPTION = "kernels"  # kernels=require: a model with no kernel is an error, not NumPy
REASONS_OPTION = "save.reasons"  # save: reasons: for one run
STATE_OPTION = "save.state"  # save: state: for one run
MARGIN_OPTION = "save.margin"  # save: margin: for one run
PASSES_OPTION = "save.passes"  # save: passes: for one run
SHADOW_PRICES_OPTION = "shadow_prices"  # the run whose shadow prices this one starts from
KEEP_PRICES_OPTION = "keep_shadow_prices"  # a scenario keeps the shadow prices of its base run
# settings of project.yaml and local.yaml that a run takes as options, each with a flag of its own (--sample 1000)
FLAGS = (SAMPLE_OPTION, INPUTS_OPTION, SKIMS_OPTION)
RUN_OPTIONS = (
    *FLAGS,
    KERNELS_OPTION,
    REASONS_OPTION,
    STATE_OPTION,
    MARGIN_OPTION,
    PASSES_OPTION,
    SHADOW_PRICES_OPTION,
    KEEP_PRICES_OPTION,
    SKIP_OPTION,
)

# those of RUN_OPTIONS that a run takes from its command alone, not from options: in a file -> what a file says instead
FROM_COMMAND = {
    REASONS_OPTION: "write save: {reasons: ...} in project.yaml",
    STATE_OPTION: "write save: {state: ...} in project.yaml",
    MARGIN_OPTION: "write save: {margin: ...} in project.yaml",
    PASSES_OPTION: "write save: {passes: ...} in project.yaml",
    SKIP_OPTION: f"write {SKIP_OPTION}: at the top of project.yaml",
    KERNELS_OPTION: "",  # only the command says it
}

# what is set another way: name -> how
ELSEWHERE = {
    "blocks": "--blocks",
    "checkpoint": "--checkpoint, or save: {checkpoints: ...} in project.yaml",
    "chunk_mb": "chunk_mb: in local.yaml",
    "data_dir": "--inputs-dir, or inputs_dir: in local.yaml",
    "households": "--sample, or sample: in project.yaml",
    "skim_store": "--skims-dir, or skims_dir: in local.yaml",
    "cores": "--cores, or cores: in local.yaml",
    "max_workers": "choicegraph tune, or max_workers: in local.yaml",
    "flow": "--flow, or open(flow=...)",
    "heartbeat": "--heartbeat, or heartbeat: in local.yaml",
    "log.reasons": "--option save.reasons=...",
    "memory": "--memory, or memory: in local.yaml",
    "method": "method: in project.yaml",
    "mode": "--mode, or simulate(mode)",
    "outputs.saved_run": "--option save.state=...",
    "packages": "--packages, or open(packages=...)",
    "scenario": "--scenario, or open(scenario=...)",
    "seed": "--seed, run(seed=...), or seed: in project.yaml",
    "workers": "--workers",
}


def given(
    options: dict[str, Any] | None, sample: Any = None, inputs_dir: Any = None, skims_dir: Any = None
) -> dict[str, Any]:
    """The options that choicegraph.run and choicegraph.open were given: the project's own, and those with an argument
    of their own. A folder, or a file of household ids, is found from the current folder, as the command finds it."""
    out = dict(options or {})
    for name, value in ((SAMPLE_OPTION, sample), (INPUTS_OPTION, inputs_dir), (SKIMS_OPTION, skims_dir)):
        if value is None:
            continue
        if name in out:
            raise SpecError(f"{name} is given twice, as {name}= and in options=")
        out[name] = value
    ids = out.get(SAMPLE_OPTION)
    is_file = isinstance(ids, Path) or (isinstance(ids, str) and ids.endswith((".csv", ".parquet")))
    for name in (INPUTS_OPTION, SKIMS_OPTION, *((SAMPLE_OPTION,) if is_file else ())):
        if name in out:
            out[name] = str(Path(out[name]).expanduser().absolute())
    return out


def refuse_settings(options: Iterable[str], where: str) -> None:
    """options: holds a project's own options, not the settings that have a key of their own."""
    for name in options:
        if name in FLAGS:
            file = "project.yaml or local.yaml" if name == SAMPLE_OPTION else "local.yaml"
            raise SpecError(f"{where}: {name}: is a setting of its own; write {name}: at the top of {file}")
        if name in FROM_COMMAND:
            instead = f", or {FROM_COMMAND[name]} for every run" if FROM_COMMAND[name] else ""
            raise SpecError(
                f"{where}: {name}: is a setting of the run, not an option of the project, and would do nothing here; "
                f"give the run --option {name}=...{instead}"
            )


def named(value: Any) -> set[str]:
    """The names in braces in a text, a list or a mapping: {"data_dir"} of "{data_dir}/zones"."""
    if isinstance(value, str):
        return {n for _, n, _, _ in string.Formatter().parse(value) if n}
    if isinstance(value, dict):
        value = list(value.values())
    return set().union(*(named(v) for v in value)) if isinstance(value, (list, tuple)) else set()


def _arguments(path: Path, function: str) -> set[str] | None:
    """The options a data: function reads: its arguments after the world. None when that cannot be told, because it
    uses its **options. A **_ it never uses reads nothing. The file is parsed, not run."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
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
    names = {*map(str, decl.options), *RUN_OPTIONS}
    for entry in decl.inputs.values():
        names |= named([entry.file, entry.args])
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
