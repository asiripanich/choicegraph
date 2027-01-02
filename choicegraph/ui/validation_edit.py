"""The edits of the validation file that the app writes: validation/validation.yaml and the CSVs of its measures.

    add       a measure put in: {measure: name, summary, columns, rows: [{key, cells}]}, {measure, summary, survey} or
              {measure, text: the CSV of traffic counts, by}, each with its limit and source. The first one makes the file
    take_out  a measure taken out, with its CSV: {measure}. The file goes with the last
    rows      observed values of a measure: {measure, columns, rows}
    set       keys of a measure: {measure, values: {tolerance, rmse, at_least, source, used}}; null takes one out
    area      the shares told apart another way: {measure, summary, columns, rows}
    counts    what a CSV of traffic counts holds, before it is added: {text}. Nothing is written
    aside     the homes that a measure's survey keeps aside, in that survey's project.yaml: {survey, value}

A file of a project this one extends is copied here first. Nothing is written that `check --validation` has something
against: it is put back, with the reason.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from .._yaml import load_yaml
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import Change, EditError
from ..core.editing.step_edits import set_value
from ..core.settings import validation
from ..core.tables import road_counts
from ..errors import ChoicegraphError, SpecError
from . import target_rows
from .calibration_edit import _keys, _unused, _with_target
from .calibration_setup import from_page
from .settings_folders import Texts, way

if TYPE_CHECKING:
    from ..core.compare_results.results_screen import Board
    from .project_view import Workspace, _Loaded

_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
LIMITS = ("tolerance", "rmse", "at_least", "source", "used")  # in the order they are written


def edit(ws: "Workspace", body: Mapping[str, Any], board: "Board") -> dict:
    """Make one edit, write it, and answer with every change the project makes so far."""
    body = from_page(dict(body))
    op = str(body.get("op") or "")
    with ws._at_once():
        loaded = ws._loaded()
        if op == "counts":
            return _counts(loaded, board, str(body.get("text") or ""))
        if op == "aside":
            return _aside(ws, loaded, body)
        if op not in OPS:
            raise EditError(f"no edit {op!r} of the validation")
        texts = Texts()
        folder = _own(ws, loaded, texts)
        before = _against(ws)
        OPS[op](texts, folder, body)

        def write(changes: list[Change]) -> None:
            ws.session.write(changes)
            why = [text for text in _against(ws) if text not in before]
            if why:
                said = re.sub(r"^\S*?validation\.yaml(:\d+)?: ", "", why[0])
                raise SpecError(said.replace("target shares", "shares"))

        ws._write_if_it_loads(texts.changes, write)
        return {"changes": ws.changes(), "signature": ws.as_read()}


def _aside(ws: "Workspace", loaded: "_Loaded", body: Mapping[str, Any]) -> dict:
    """keep_aside: in the project.yaml of a survey that a measure is worked out from: {survey, value}."""
    here = Path(ws.root).resolve() / validation.FOLDER
    measures = validation.read(loaded.decl.chain).measures
    # the folder comes from the measures: what the page sends only picks one, and never makes a path
    known = {way(folder, here): folder for folder in (m.survey.project.resolve() for m in measures if m.survey)}
    survey = known.get(str(body.get("survey") or ""))
    if survey is None:
        raise EditError("that is no survey of a measure here")
    texts = Texts()
    value = str(body.get("value") or "").strip() or None
    texts.edit(survey / "project.yaml", partial(set_value, path=("keep_aside",), value=value))
    ws._write_if_it_loads(texts.changes, ws.session.write)
    return {"changes": ws.changes(), "signature": ws.as_read()}


def _against(ws: "Workspace") -> list[str]:
    """What `check --validation` has against the files as they are; none where there is no file."""
    from ..core import validate
    from ..core.settings.project_settings import ProjectDecl

    try:
        decl = ProjectDecl.load(ws.root)
        if validation.find(decl.chain) is None:
            return []
        return validate.problems(decl)[0]
    except (ChoicegraphError, OSError, KeyError, ValueError) as exc:
        return [str(exc)]


def _main(folder: Path) -> Path:
    return folder / validation.FILE


def _raw(texts: Texts, folder: Path) -> dict:
    return load_yaml(plain(texts.at(_main(folder)) or "")) or {}


def _own(ws: "Workspace", loaded: "_Loaded", texts: Texts) -> Path:
    """The validation folder of this project. That of a project it extends is copied here by the same edit."""
    folder = Path(ws.root).resolve() / validation.FOLDER
    found = validation.find(loaded.decl.chain)
    if found is None or found.resolve().parent == folder:
        return folder
    was = found.resolve().parent
    texts.put(_main(folder), read(found))
    measures = _raw(texts, folder).get("measures") or {}
    for name, said in measures.items():
        said = said or {}
        for key in ("file", "counts"):
            if isinstance(file := said.get(key), str) and (was / file).is_file():
                texts.put(folder / file, read(was / file))
        survey = said.get("survey")
        at, path = (("survey", "project"), survey.get("project")) if isinstance(survey, dict) else (("survey",), survey)
        if isinstance(path, str) and not Path(path).expanduser().is_absolute():
            there = way((was / path).resolve(), folder)
            texts.edit(_main(folder), partial(set_value, path=("measures", name, *at), value=there))
    return folder


# ---------------------------------------------------------------------------- one more
def _add(texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    name = str(body.get("measure") or "").strip()
    if not _NAME.fullmatch(name):
        raise EditError("a measure's name is made of letters, digits, '-', '_' and '.'")
    held = _raw(texts, folder).get("measures") or {}
    if name in held:
        raise EditError(f"there is a measure {name} already")
    goal: dict[str, Any] = {}
    if body.get("text") is not None:
        file = _unused(texts, folder, name)
        texts.put(file, str(body["text"]).replace("\r\n", "\n"))
        goal["counts"] = file.name
        if body.get("by"):
            goal["by"] = list(body["by"])
    elif body.get("survey"):
        goal |= _of(body) | {"survey": str(body["survey"])}
    else:
        file = _unused(texts, folder, name)
        texts.put(file, _csv(name, body))
        goal |= _of(body) | {"file": file.name}
    goal |= {k: body[k] for k in LIMITS if body.get(k) not in (None, "", False)}
    if texts.at(_main(folder)) is None:
        texts.put(_main(folder), "measures:\n" + "".join(f"  {line}\n" for line in _keys(name, goal)))
    else:
        texts.edit(_main(folder), lambda text: _with_target(text, name, goal, "measures"))


def _of(body: Mapping[str, Any]) -> dict[str, Any]:
    """The summary written with the measure; none where the measure has the name of one of the project's."""
    return {"summary": body["summary"]} if body.get("summary") else {}


def _csv(name: str, body: Mapping[str, Any]) -> str:
    rows = [
        (r["key"], r["cells"]) for r in body.get("rows") or () if str(r["cells"].get(target_rows.TARGET, "")).strip()
    ]
    if not rows:
        raise EditError(f"{name} has no observed value yet: type at least one")
    return target_rows.new(body["columns"], rows)


def _measure(texts: Texts, folder: Path, body: Mapping[str, Any]) -> tuple[str, dict, dict]:
    held = _raw(texts, folder).get("measures") or {}
    name = str(body.get("measure") or "")
    if name not in held:
        raise EditError(f"there is no measure {name}")
    return name, held[name] or {}, held


def _take_out(texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    name, said, held = _measure(texts, folder, body)
    file = said.get("file") or said.get("counts")
    others = {(v or {}).get(k) for n, v in held.items() if n != name for k in ("file", "counts")}
    if len(held) == 1:
        texts.put(_main(folder), None)
    else:
        texts.edit(_main(folder), lambda text: set_value(text, ("measures", name), None))
    if isinstance(file, str) and file not in others and (folder / file).resolve().is_relative_to(folder):
        texts.put(folder / file, None)


def _rows(texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    name, said, _ = _measure(texts, folder, body)
    file = said.get("file")
    if not isinstance(file, str):
        raise EditError(f"{name} has no file of observed values that is typed here")
    for row in body.get("rows") or ():
        cells = {k: str(v).strip() for k, v in row["cells"].items()}
        texts.edit(folder / file, partial(target_rows.changed, groups=body["columns"], key=row["key"], cells=cells))


def _set(texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    name, _, _ = _measure(texts, folder, body)
    values = body.get("values") or {}
    if unknown := set(values) - set(LIMITS):
        raise EditError(f"a measure's {', '.join(sorted(unknown))} is not changed here")
    for key, value in values.items():
        value = None if value in ("", False) else value
        texts.edit(_main(folder), partial(set_value, path=("measures", name, key), value=value))


def _area(texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    name, said, held = _measure(texts, folder, body)
    file = said.get("file")
    if not isinstance(file, str):
        raise EditError(f"{name} has no file of observed values that is typed here")
    if file in {(v or {}).get("file") for n, v in held.items() if n != name}:
        file = _unused(texts, folder, name).name
        texts.edit(_main(folder), lambda text: set_value(text, ("measures", name, "file"), file))
    texts.edit(_main(folder), lambda text: set_value(text, ("measures", name, "summary"), body["summary"]))
    texts.put(folder / file, _csv(name, body))


OPS = {"add": _add, "take_out": _take_out, "rows": _rows, "set": _set, "area": _area}


# ---------------------------------------------------------------------------- a file of counts, before it is added
def _counts(loaded: "_Loaded", board: "Board", text: str) -> dict:
    """What the CSV holds: how many counts, what they can be added up by, and how many are on no road of the base run."""
    from .validation_setup import _file, _links

    if not text.strip():
        raise EditError("the file is empty")
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "counts.csv"
        file.write_text(text, encoding="utf-8")
        counts = road_counts.read(file, "counts.csv")
        columns = pl.read_csv(file, comment_prefix="#", infer_schema=False, n_rows=0).columns
    own = [c.strip() for c in columns]
    own = [
        c for c in own if c not in (road_counts.LINK, road_counts.COUNTED, road_counts.PERIOD, *road_counts.OPTIONAL)
    ]
    _, val, _ = _file(loaded)
    unmatched = None
    links = _links(loaded, board, val.run if val else validation.BASE)
    if links is not None:
        unmatched = counts.filter(~pl.col(road_counts.LINK).is_in(links.implode())).height
    return {
        "n": counts.height,
        "periods": counts[road_counts.PERIOD].drop_nulls().unique(maintain_order=True).to_list(),
        "columns": own,
        "unmatched": unmatched,
    }
