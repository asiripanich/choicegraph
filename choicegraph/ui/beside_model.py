"""What the `MODEL.parameters.yaml` beside a model says of its numbers: which are fitted together, and which stay. An import from
ActivitySim writes one, whose `fixed:` has the coefficients that ActivitySim holds (constrain T).

It counts in an estimation until the estimation's own `parameters:` names the model, and is then not read at all. So the
page shows what it holds, a number that is let go is changed in this file (`free`), and what it says is copied before the
estimation says something of the model itself (`here`).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .._yaml import load_yaml
from ..errors import SpecError
from .calibration import _cell_said
from .calibration_setup import tables_of
from .edits import EditError, own_copy
from .entries import with_entries, with_entry, without_entry
from .files import plain, read
from .own_folders import Texts, main_file, raw
from .step_edits import set_value

if TYPE_CHECKING:
    from ..core.project import Project
    from ..core.settings.parameters import Cells
    from .words import Words
    from .workspace import Workspace


def items(value: Any) -> list:
    """The entries of a key that takes one by itself too."""
    return value if isinstance(value, list) else [] if value is None else [value]


def every(model: str) -> dict:
    """The entry that fits all of a model that the survey can tell, and holds the rest."""
    return {"rows": {model: "*"}, "group": "each"}


def find(project: "Project", model: str) -> tuple[Any, Path] | None:
    """The package of a model and the parameters file beside its spec; None without one."""
    from ..core.estimation.estimate import SIDECAR

    for package in project.packages:
        pkg = project.declarations.packages[package]
        for step in pkg.models:
            if step.label == model:
                file = pkg.relative(step.target)
                path = pkg.find(file.with_name(file.stem + SIDECAR))
                return None if path is None else (pkg, path)
    return None


def told(entries: Any) -> set[str]:
    """The models that `parameters:` of an estimation names."""
    return {str(m) for e in items(entries) if isinstance(e, Mapping) for m in e.get("rows") or ()}


def said(ws: "Workspace", project: "Project", words: "Words", model: str) -> dict | None:
    """What the file says, for the page: how many entries are fitted, and each pattern that stays with the values it has."""
    found = find(project, model)
    if found is None:
        return None
    _, path = found
    out: dict = {"model": model, "file": ws._shown(path), "entries": 0, "stay": [], "error": None}
    try:
        held = _read(plain(read(path)), path)
        cells = _cells(project, model)
        out["entries"] = len(items(held.get("parameters")))
        for pattern in _fixed(held):
            picked = _picked(cells, model, pattern, path)
            one = picked[0]
            name = {"model": model, "name": one.name, "index": one.index, "alt": one.alt}
            out["stay"].append(
                {
                    "pattern": pattern,
                    "said": _cell_said(name, words) if len(picked) == 1 else None,
                    "cells": len(picked),
                    "values": sorted({c.value for c in picked}),
                }
            )
    except (SpecError, KeyError, ValueError) as exc:
        out["error"] = str(exc.args[0] if exc.args else exc)
    return out


def _read(text: str, path: Path) -> dict:
    held = load_yaml(text) or {}
    if not isinstance(held, dict):
        raise SpecError(f"{path.name}: holds parameters: and fixed:, as an estimation does")
    return held


def _fixed(held: Mapping[str, Any]) -> list:
    """The patterns that stay, whether the file calls the model by its name or by its spec's."""
    return [p for its in (held.get("fixed") or {}).values() for p in items(its)]


def _cells(project: "Project", model: str) -> "Cells":
    from ..core.settings.parameters import Cells

    return Cells(model, tables_of(project, [model])[model])


def _picked(cells: "Cells", model: str, pattern: Any, path: Path) -> list:
    from ..core.settings import parameters

    (one,) = parameters.row_patterns({model: pattern}, f"{path.name}: fixed")[model]
    return cells.pick(one, f"{path.name}: fixed.{model}")


# ---------------------------------------------------------------------------- the edits
def free(ws: "Workspace", project: "Project", texts: Texts, model: str, pattern: Any) -> None:
    """A number that stays is fitted from now on, in every estimation that reads this file: one number where its cells have
    one value, and else each by itself. The file of a package that is not the project's is copied here."""
    found = find(project, model)
    if found is None:
        raise EditError(f"{model} has no parameters file beside it")
    pkg, path = found
    root = Path(ws.root).resolve()
    own = path.resolve() if path.resolve().is_relative_to(root) else own_copy(path, pkg, root)
    if own != path.resolve():
        texts.put(own, read(path))
    held = _read(plain(read(path)), path)
    for name, its in (held.get("fixed") or {}).items():
        if pattern in items(its):
            at = items(its).index(pattern)
            break
    else:
        raise EditError(f"{path.name} does not hold {pattern}")
    picked = _picked(_cells(project, model), model, pattern, path)
    group = "one" if len({c.value for c in picked}) == 1 else "each"
    texts.edit(own, lambda text: _without(text, str(name), at))
    texts.edit(own, lambda text: with_entry(text, ("parameters",), {"rows": {name: pattern}, "group": group}))


def _without(text: str, name: str, at: int) -> str:
    fixed = _read(text, Path())["fixed"]
    if len(fixed) == 1 and len(items(fixed[name])) == 1:
        return set_value(text, ("fixed",), None)
    return without_entry(text, ("fixed", name), at)


def here(project: "Project", texts: Texts, folder: Path, models: Any) -> None:
    """What the files beside these models say is copied into the estimation, but for the models that it says something of
    already."""
    for model in models:
        now, found = raw(texts, folder), find(project, model)
        if found is None or model in told(now.get("parameters")):
            continue
        held, file = _read(plain(read(found[1])), found[1]), main_file(folder)
        its = []
        for entry in items(held.get("parameters")):
            rows = [p for patterns in entry["rows"].values() for p in items(patterns)]
            its.append({**entry, "rows": {model: rows[0] if len(rows) == 1 else rows}})
        texts.edit(file, lambda text, e=its: with_entries(text, "parameters", e))  # type: ignore[misc]
        stay = items((now.get("fixed") or {}).get(model))
        stay = [*stay, *(p for p in _fixed(held) if p not in stay)]
        if stay:
            texts.edit(file, lambda text, m=model, s=stay: set_value(text, ("fixed", m), s))  # type: ignore[misc]
