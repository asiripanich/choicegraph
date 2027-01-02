"""The steps that were taken out of a package.yaml of the project's own, each with the edit that puts it back.

A take out of a step in such a file leaves no line behind. So the app keeps a note, `.choicegraph/taken_out.json` in the
project's folder: each step that it took out, and the file as it was just before. A step that the project never had, such
as another one of a starter that it looks like, is none of these: Add a step has it (add_step.py).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from .._yaml import load_yaml
from ..core.editing.files import plain, read, write
from ..core.editing.step_edits import add_from, add_to_stage, flow, label_of
from ..core.packages.run_order import label_in, name_in_list, package_of
from ..errors import SpecError

if TYPE_CHECKING:
    from ..core.packages.declarations import PackageDecl
    from .project_view import Workspace, _Loaded

PutBack = tuple[Path, Callable[[str], str]]  # the package.yaml, and the edit of its text
NOTE = Path(".choicegraph") / "taken_out.json"  # in the project's folder: {<package>.<step>: the package.yaml's text}


def noted(root: Path) -> dict[str, str]:
    """What the note says, the step that was taken out last at the end; empty when there is none that can be read."""
    try:
        said = json.loads(read(root / NOTE))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in said.items() if isinstance(v, str)} if isinstance(said, dict) else {}


def note(root: Path, step_id: str, before: str) -> None:
    """Keep the package.yaml that a step is about to be taken out of. A step that is in the run after all does no harm here."""
    said = noted(root)
    said.pop(step_id, None)
    (root / NOTE).parent.mkdir(exist_ok=True)
    write(root / NOTE, json.dumps({**said, step_id: before}, indent=1, ensure_ascii=False) + "\n")


def left_out(ws: "Workspace", loaded: "_Loaded") -> dict[str, PutBack]:
    """<package>.<step> -> how it is put back."""
    out: dict[str, PutBack] = {}
    said = noted(ws.root)
    for name, pkg in loaded.declarations.packages.items():
        file = pkg.find("package.yaml")
        if file is None or not ws.owned(file):
            continue
        there = {s.label for s in pkg.steps} | {label_in(k) for k in ws._own_changes(loaded)}
        there = {name_in_list(label) for label in there}  # od_matrices.trips is listed as trips
        for label, edit in _of_package(pkg, file, there, said).items():
            out[f"{name}.{label}"] = (file, edit)
    return out


def _of_package(
    pkg: "PackageDecl", file: Path, there: set[str], said: dict[str, str]
) -> dict[str, Callable[[str], str]]:
    now = _listed(plain(read(file)))
    out: dict[str, Callable[[str], str]] = {}
    for sid, text in reversed(said.items()):
        label, was = name_in_list(sid), _listed(text)
        if package_of(sid) != pkg.name or label in there or type(was) is not type(now):
            continue
        for stage, items in was.items() if isinstance(was, dict) else [("", was)]:
            labels = [label_of(item) for item in items]
            k = labels.index(label) if label in labels else -1
            if k < 0 or isinstance(items[k], str) and not _loads(pkg, label):  # its file is gone since
                continue
            if isinstance(now, list):
                out[label] = partial(add_from, source=text, index=k)
            elif stage in now:
                out[label] = partial(add_to_stage, stage=stage, name=flow(items[k]), before=labels[:k], source=text)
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
