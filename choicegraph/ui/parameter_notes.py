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
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import EditError, own_copy
from ..core.editing.step_edits import set_value
from ..errors import SpecError
from .calibration_setup import tables_of
from .list_entries import with_entries, with_entry
from .settings_folders import Texts, main_file, raw

if TYPE_CHECKING:
    from ..core.project import Project
    from ..core.settings.parameters import Cells
    from .project_view import Workspace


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
def free(ws: "Workspace", project: "Project", texts: Texts, model: str, patterns: list) -> None:
    """Numbers that stay are fitted from now on, in every estimation that reads this file: one number where the cells of a
    pattern have one value, and else each by itself. The file of a package that is not the project's is copied here."""
    found = find(project, model)
    if found is None:
        raise EditError(f"{model} has no parameters file beside it")
    pkg, path = found
    root = Path(ws.root).resolve()
    own = path.resolve() if path.resolve().is_relative_to(root) else own_copy(path, pkg, root)
    if own != path.resolve():
        texts.put(own, read(path))
    fixed = _read(plain(texts.at(own) or ""), path).get("fixed") or {}
    if any(p not in _fixed({"fixed": fixed}) for p in patterns):
        raise EditError(f"{path.name} does not hold {', '.join(map(str, patterns))}")
    cells = _cells(project, model)
    ones: dict[str, list] = {}  # what the file calls the model -> its patterns whose cells go as one, or each alone
    each: dict[str, list] = {}
    for name, its in fixed.items():
        for p in (p for p in items(its) if p in patterns):
            its_cells = _picked(cells, model, p, path)
            tied = len(its_cells) > 1 and len({c.value for c in its_cells}) == 1
            (ones if tied else each).setdefault(str(name), []).append(p)
    left = {str(name): [p for p in items(its) if p not in patterns] for name, its in fixed.items()}
    for name, its in left.items():
        if its != items(fixed.get(name)):
            at = ("fixed", name) if its or sum(map(bool, left.values())) else ("fixed",)
            texts.edit(own, lambda text, at=at, its=its: set_value(text, at, its or None))  # type: ignore[misc]
    new = [{"rows": {name: p}, "group": "one"} for name, its in ones.items() for p in its]
    new += [{"rows": {name: its[0] if len(its) == 1 else its}, "group": "each"} for name, its in each.items()]
    for entry in new:
        texts.edit(own, lambda text, e=entry: with_entry(text, ("parameters",), e))  # type: ignore[misc]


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
