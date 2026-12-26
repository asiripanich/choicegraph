"""The steps that a package.yaml of the project's own does not name and could, each with the edit that puts it back.

A take out of a step in such a file leaves no line behind, so what was there is found elsewhere: in the file as it was
just before the app took the step out; after a restart, in the package.yaml of the starter that the project is a copy of; and in the
models/<step>.yaml files that no step of the package reads. A model that the starter ships and does not list itself is
no step taken out, and is left alone.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache, partial
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from .._yaml import load_yaml, with_names
from ..errors import SpecError
from .files import plain, read
from .step_edits import add_from, add_to_stage, flow, label_of

if TYPE_CHECKING:
    from ..core.packages.decl import PackageDecl
    from .workspace import Workspace, _Loaded

PutBack = tuple[Path, Callable[[str], str]]  # the package.yaml, and the edit of its text


def left_out(ws: "Workspace", loaded: "_Loaded") -> dict[str, PutBack]:
    """<package>.<step> -> how it is put back."""
    out: dict[str, PutBack] = {}
    for name, pkg in loaded.declarations.packages.items():
        file = pkg.find("package.yaml")
        if file is None or not ws.owned(file):
            continue
        there = {s.label for s in pkg.steps} | {k.partition(".")[2] for k in ws._own_changes(loaded)}
        there = {label.rpartition(".")[2] for label in there}  # od_matrices.trips is listed as trips
        for label, edit in _of_package(ws, loaded, pkg, file, there).items():
            out[f"{name}.{label}"] = (file, edit)
    return out


def _of_package(
    ws: "Workspace", loaded: "_Loaded", pkg: "PackageDecl", file: Path, there: set[str]
) -> dict[str, Callable[[str], str]]:
    now = _listed(plain(read(file)))
    before = [text for sid, text in ws.session.taken_out.items() if sid.partition(".")[0] == pkg.name]
    out: dict[str, Callable[[str], str]] = {}
    if isinstance(now, list):
        for sid, text in ws.session.taken_out.items():
            label, was = sid.rpartition(".")[2], _listed(text)
            at = [k for k, item in enumerate(was) if label_of(item) == label] if isinstance(was, list) else []
            if sid.partition(".")[0] == pkg.name and label not in there and at:
                out[label] = partial(add_from, source=text, index=at[0])
        return out
    starter, spares = _starter_list(pkg.name, frozenset(there))
    known = loaded.files(ws)
    mine = [
        p.stem
        for p in sorted((file.parent / "models").glob("*.yaml"))
        if p.stem not in spares and p.resolve() not in known and _says_step(p)
    ]
    last = list(now)[-1] if now else ""
    spare = {last: [*(now[last] if now else []), *mine]}
    for steps, source in (*((_listed(t), t) for t in reversed(before)), (starter, None), (spare, None)):
        for stage, items in steps.items() if isinstance(steps, dict) else ():
            labels = [label_of(item) for item in items]
            for k, item in enumerate(items):
                if labels[k] not in there and labels[k] not in out and stage in now and _loads(pkg, labels[k]):
                    out[labels[k]] = partial(
                        add_to_stage, stage=stage, name=flow(item), before=labels[:k], source=source
                    )
    return out


def _listed(text: str) -> dict | list:
    return (load_yaml(text) or {}).get("steps") or []


def _loads(pkg: "PackageDecl", label: str) -> bool:
    """Whether the package has such a step: it is an extension's, or its file is there and says what it is."""
    from ..core.steps.package_files import _named_step

    try:
        _named_step(label, pkg.name, label, pkg.find)
    except SpecError:
        return False
    return True


def _says_step(path: Path) -> bool:
    """Whether a file of models/ holds a step: a model's spec, or what the step runs."""
    try:
        raw = load_yaml(plain(read(path)))
    except (yaml.YAMLError, OSError, ValueError):
        return False
    return isinstance(raw, dict) and any(k in with_names(raw, path) for k in ("model", "use", "python", "od_matrices"))


def _starter_list(package: str, labels: frozenset[str]) -> tuple[dict, set[str]]:
    """The steps of the starter that a package.yaml was copied from, by stage, and the names of the starter's models:
    of the starters with such a package, the one whose steps are the most like these. Empty when none is like them."""
    best: tuple[dict, set[str]] = ({}, set())
    most = 0.5
    for steps, models in _shipped(package):
        theirs = {label_of(item) for items in steps.values() for item in items}
        alike = len(theirs & labels) / len(theirs | labels)
        if alike > most:
            best, most = (steps, models), alike
    return best


@lru_cache(maxsize=8)
def _shipped(package: str) -> list[tuple[dict, set[str]]]:
    """(steps: by stage, the names of its models) of the package in each starter that has it."""
    from ..core.packages.extensions import starters

    out = []
    for folder in starters().values():
        file = folder / "packages" / package / "package.yaml"
        steps = _listed(plain(read(file))) if file.exists() else None
        if isinstance(steps, dict):
            out.append((steps, {p.stem for p in (file.parent / "models").glob("*.yaml")}))
    return out
