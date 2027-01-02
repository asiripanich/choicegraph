"""The edits of a calibration that the app writes: its calibration.yaml and the CSVs of its targets, in calibrations/NAME/.

    new          a calibration: {description, targets: [target], parameters: [entry], and keys of calibration.yaml}
    target       a target put in: {target: name, summary, rows: [{key, cells}], and its keys}; its rows make its CSV
    no_target    a target taken out, with its CSV
    rows         cells of rows of a target: {target, rows: [{key, cells}]} (target_rows.py)
    parameter    an entry of `parameters:`, in place of entry `index`, or put in after the last
    no_parameter entry `index` taken out
    survey       {survey, targets}: the survey project, null for none, and the names of the targets worked out from it
    key          any other key of calibration.yaml: {path, value}; null takes it out
    delete       the calibration: its YAML and CSV files
    accept       the numbers that a run of it found, made the project's own, as `choicegraph calibrate --accept` does

A calibration of a project this one extends is copied here first. Nothing is written that does not load: a file that read
before an edit and does not after it is put back, with the loader's own reason.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .._yaml import load_yaml
from ..core.editing import change_log
from ..core.editing.spec_edits import Change, EditError
from ..core.editing.step_edits import _block, flow, set_value
from ..core.settings.calibration import FILE, FOLDER, names
from ..errors import ChoicegraphError
from . import target_rows
from .calibration_setup import from_page, light, of_goal, tables_of
from .list_entries import with_entry, without_entry
from .settings_folders import Kind, Op, Texts, main_file, raw as raw_of

if TYPE_CHECKING:
    from ..core.project import Project
    from ..core.settings.calibration import Calibration
    from .project_view import Workspace, _Loaded

TARGET_KEYS = ("tolerance", "value", "source", "widen", "warn", "loss", "objective", "weight")
FILE_KEYS = ("survey", "watch", "passes", "method", "run")


def edit(ws: "Workspace", body: Mapping[str, Any]) -> dict:
    """Make one edit, write it, and answer with every change the project makes so far."""
    body = from_page(dict(body))
    with ws._at_once():
        if body.get("op") == "accept":
            name = str(body.get("name") or "").strip()
            return accept(ws, ws._loaded(), name, str(body.get("run") or name))
        return KIND.edit(ws, body)


# ---------------------------------------------------------------------------- does it load
def _reads(ws: "Workspace", loaded: "_Loaded", name: str) -> str | None:
    """Why a calibration does not load, None for one that does."""
    from ..core.settings import calibration

    try:
        checked(light(ws, loaded), calibration.read(loaded.decl.chain, name))
    except (ChoicegraphError, OSError, KeyError, ValueError) as exc:
        return str(exc.args[0] if exc.args else exc)
    return None


def checked(project: "Project", cal: "Calibration") -> None:
    """Raises for a calibration whose targets or parameters do not read. Whether it can run is check's to say: a target that
    no number moves is one to finish, not a mistake."""
    from ..core.calibration import calibrate
    from ..core.settings import parameters

    given = tuple(g for g in cal.targets if not g.surveyed)
    if given:
        homes = calibrate.declare(project, replace(cal, targets=given))
        for goal in given:
            pkg = project.declarations.packages[homes[goal.name]]
            pkg.targets[goal.name].rows(pkg.summaries[goal.name])
    parameters.groups(cal.parameters, tables_of(project, cal.models))


# ---------------------------------------------------------------------------- one more
def _new(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    raw: dict[str, Any] = {}
    if body.get("description"):
        raw["description"] = str(body["description"])
    raw["targets"] = {str(t["name"]): _goal(texts, folder, t) for t in body.get("targets") or ()}
    out = "".join(f"{line}\n" for line in _block({"description": raw.pop("description")})) if len(raw) > 1 else ""
    out += "targets:\n"
    for target, said in raw["targets"].items():
        out += "".join(f"  {line}\n" for line in _keys(target, said))
    texts.put(main_file(folder), out)
    for entry in body.get("parameters") or ():
        texts.edit(main_file(folder), lambda text, e=entry: with_entry(text, ("parameters",), e))  # type: ignore[misc]
    for key in FILE_KEYS:
        if body.get(key) not in (None, "", [], {}):
            texts.edit(main_file(folder), lambda text, k=key: set_value(text, (k,), body[k]))  # type: ignore[misc]


def _keys(name: str, said: Mapping[str, Any]) -> list[str]:
    """A target as calibration.yaml writes it, one key to a line."""
    return [f"{name}:", *(f"  {k}: {flow(v)}" for k, v in said.items())] if said else [f"{name}: {{}}"]


def _goal(texts: Texts, folder: Path, body: Mapping[str, Any]) -> dict[str, Any]:
    """What calibration.yaml says of a new target; its CSV is made with it. One with no rows and no tolerance has its target in
    models/summaries.yaml; one with no rows is worked out from the survey."""
    name, summary, rows = str(body["name"]), body.get("summary"), body.get("rows")
    out: dict[str, Any] = {"summary": summary} if summary else {}
    if rows is not None:
        given = [(r["key"], r["cells"]) for r in rows if str(r["cells"].get(target_rows.TARGET, "")).strip()]
        if not given:
            raise EditError(f"{name} has no target yet: give at least one of its rows a value")
        file = _unused(texts, folder, name)
        out["file"] = file.name
        texts.put(file, target_rows.new(body["columns"], given))
    return out | {k: body[k] for k in TARGET_KEYS if body.get(k) not in (None, "")}


def _unused(texts: Texts, folder: Path, name: str) -> Path:
    path, k = folder / f"{name}.csv", 2
    while texts.at(path) is not None:
        path, k = folder / f"{name}_{k}.csv", k + 1
    return path


# ---------------------------------------------------------------------------- what is in one
def _target(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    raw, name = raw_of(texts, folder), str(body.get("target") or "")
    held = raw.get("targets")
    if name in (held or ()):
        raise EditError(f"the calibration has a target {name} already")
    goal = _goal(texts, folder, {**body, "name": name})
    if isinstance(held, list):  # names alone: with one that says more, each is a key
        texts.edit(main_file(folder), lambda text: set_value(text, ("targets",), {**dict.fromkeys(held), name: goal}))
    else:
        texts.edit(main_file(folder), lambda text: _with_target(text, name, goal))


def _with_target(text: str, name: str, goal: dict, under: str = "targets") -> str:
    """The text with a target after the others, one key to a line where the others are. under: the key that holds them."""
    from ..core.editing.step_edits import _children, _indent, _join, _lines

    out = set_value(text, (under, name), goal)
    lines, (first, last) = _lines(out), _children(out, (under,)).get(name, (0, 0))
    if last != first or not first or not goal or not lines[first - 1].lstrip().startswith(f"{name}:"):
        return out
    indent = _indent(lines[first - 1])
    lines[first - 1 : last] = [f"{indent}{line}\n" for line in _keys(name, goal)]
    better = _join(lines, out)
    return better if load_yaml(better) == load_yaml(out) else out


def _no_target(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    raw, name = raw_of(texts, folder), str(body.get("target") or "")
    held = raw.get("targets") or {}
    if name not in held:
        raise EditError(f"the calibration has no target {name}")
    if len(held) == 1:
        raise EditError("a calibration needs a target: put another in first, or take the calibration away")
    if isinstance(held, list):
        texts.edit(main_file(folder), lambda text: without_entry(text, ("targets",), held.index(name)))
        return
    texts.edit(main_file(folder), lambda text: set_value(text, ("targets", name), None))
    file = (held[name] or {}).get("file")
    others = {(v or {}).get("file") for k, v in held.items() if k != name}
    if isinstance(file, str) and file not in others and (folder / file).resolve().is_relative_to(folder):
        texts.put(folder / file, None)


def _rows(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    from ..core.settings import calibration

    name = str(body.get("target") or "")
    cal = calibration.read(loaded.decl.chain, str(body.get("name")))
    goal = next((g for g in cal.targets if g.name == name), None)
    if goal is None:
        raise EditError(f"the calibration has no target {name}")
    if goal.counts is not None:
        raise EditError(f"the counts of {name} are in {goal.counts}; they are not typed here")
    _, file, _ = of_goal(light(ws, loaded), cal, goal)
    if file is None:
        raise EditError(f"{name} is worked out from the survey; its rows are not typed")
    if goal.file is not None:
        file = folder / goal.file
    elif not ws.owned(file):
        raise EditError(f"the target of {name} is in {file}, of a project that this one extends")
    for row in body.get("rows") or ():
        cells = {k: str(v).strip() for k, v in row["cells"].items()}
        texts.edit(file, lambda text, r=row, c=cells: target_rows.changed(text, body["columns"], r["key"], c))  # type: ignore[misc]


def _key(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    path, value = tuple(str(k) for k in body.get("path") or ()), body.get("value")
    held = raw_of(texts, folder).get("targets")
    if path[:1] == ("targets",) and isinstance(held, list):
        texts.edit(main_file(folder), lambda text: set_value(text, ("targets",), dict.fromkeys(held)))
    texts.edit(main_file(folder), lambda text: set_value(text, path, value if value not in ("", [], {}) else None))


def _survey(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    """The survey, and which targets follow it in place of a CSV that somebody typed. One that no longer does keeps, as its CSV,
    the rows that the survey gave last."""
    names, held = set(body.get("targets") or ()), raw_of(texts, folder).get("targets")
    for name, said in (held if isinstance(held, dict) else {}).items():
        file, at = (said or {}).get("file"), ("targets", str(name), "file")
        if name in names and file:
            texts.edit(main_file(folder), lambda text, at=at: set_value(text, at, None))  # type: ignore[misc]
            texts.put(folder / file, None)
        elif name not in names and not file and "tolerance" in (said or {}) and "counts" not in said:
            rows = texts.at(folder / "survey" / f"{name}.csv")
            if rows is None:
                raise EditError(f"the survey has not worked out {name} yet, so it has no rows to go on with")
            own = _unused(texts, folder, str(name))
            texts.put(own, rows)
            texts.edit(main_file(folder), lambda text, at=at, own=own: set_value(text, at, own.name))  # type: ignore[misc]
    texts.edit(main_file(folder), lambda text: set_value(text, ("survey",), body.get("survey") or None))


OPS: dict[str, Op] = {
    "target": _target,
    "no_target": _no_target,
    "rows": _rows,
    "key": _key,
    "survey": _survey,
}

KIND = Kind("calibration", FOLDER, FILE, lambda loaded: names(loaded.decl.chain), _new, OPS, _reads)


# ---------------------------------------------------------------------------- its numbers, the project's own
def accept(ws: "Workspace", loaded: "_Loaded", name: str, run: str) -> dict:
    """`choicegraph calibrate NAME --accept` for a run of it, as edits that can be taken back. Answers with what was done,
    a line each."""
    from ..core.calibration import calibrate
    from ..core.settings import calibration
    from ..core.settings.project_settings import ProjectDecl
    from .one_run_results import saved_folder

    cal = calibration.read(loaded.decl.chain, name)
    it = calibrate.accepting(ProjectDecl.load(ws.root, flow=cal.flow), cal, saved_folder(ws.root, run))
    texts = Texts()
    for path, data in it.edits.texts.items():
        texts.put(path, data.decode("utf-8"))
    for path in it.held.made():
        texts.put(path, None)

    def write(changes: list[Change]) -> None:
        ws.session.write(changes)
        it.right()

    with change_log.written(ws.root, change_log.CALIBRATED, name):
        ws._write_if_it_loads(texts.changes, write)
    return {"name": name, "done": it.lines, "changes": ws.changes()}
