"""The edits of an estimation that the app writes: its estimation.yaml, in estimations/NAME/.

    new          an estimation: {survey, models: {name: {observed, weight, sample}}, parameters: [entry], description}
    survey       the survey project: {path}, from the project's folder
    model        a model put in after the others, or its keys changed: {model, written: {observed, weight, sample}}
    no_model     a model taken out, with what `parameters:` and `fixed:` say of it alone
    order        the models in the order they are fitted: {models: [names]}
    parameter    an entry of `parameters:`, in place of entry `index`, or put in after the last (settings_folders.py)
    here         a model said in the estimation itself: what its `.parameters.yaml` says is copied (parameter_notes.py)
    fit          numbers of a model that are fitted, or keep their value: {model, cells: [as the files write them], fit}
                 (number_table.py)
    no_parameter entry `index` taken out
    key          any other key: {path, value}; null takes it out
    delete       the estimation: its files
    specify      one more specification: {specification, like: another, models, description} (core.estimation.specifications)
    describe     what a specification is, in a line: {specification, description}
    unspecify    a specification taken away
    replace, keep, undo    a specification written to the project, and that taken back (specifications.py)
    accept       the values that its last fit found, made the project's own, as `choicegraph estimate --accept` does

A model that has no `.parameters.yaml` beside its spec gets an entry that fits every number of it that the survey can tell,
and one that has it is read from there until the page says more, which begins with a copy of it. An estimation of a project this one extends is copied here
first. Nothing is written that does not load.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.editing import change_log
from ..core.editing.spec_edits import Change, EditError
from ..core.editing.step_edits import _block, _children, _join, _lines, flow, set_value
from ..core.estimation import estimate, estimation_file, specifications as core
from ..errors import ChoicegraphError, SpecError
from . import number_table, specifications
from .calibration_setup import from_page, tables_of
from .estimation_setup import folder_of, models as offered
from .list_entries import with_entry, without_entry
from .parameter_notes import every, here, items, told
from .settings_folders import OPS as OF_ANY, Kind, Op, Texts, main_file, raw, way

if TYPE_CHECKING:
    from .project_view import Workspace, _Loaded


def edit(ws: "Workspace", body: Mapping[str, Any]) -> dict:
    """Make one edit, write it, and answer with every change the project makes so far."""
    body = from_page(dict(body))
    with ws._at_once():
        if body.get("op") == "accept":
            return accept(ws, str(body.get("name") or "").strip())
        if body.get("op") in ("replace", "keep", "undo"):
            return _written(ws, body)
        return KIND.edit(ws, body)


def _written(ws: "Workspace", body: Mapping[str, Any]) -> dict:
    name, one = (str(body.get(key) or "").strip() for key in ("name", "specification"))
    match body["op"]:
        case "replace":
            return specifications.replace(ws, name, one)
        case "keep":
            scenario, said = (str(body.get(key) or "").strip() for key in ("scenario", "description"))
            return specifications.keep(ws, name, one, scenario, said)
        case _:
            return specifications.undo(ws, name)


def _reads(ws: "Workspace", loaded: "_Loaded", name: str) -> str | None:
    """Why an estimation does not load, None for one that does. Whether its survey can fit it is `plan`'s to say."""
    from ..core.settings import parameters

    try:
        est = estimation_file.read(loaded.decl.chain, name)
        project = loaded.project()
        parameters.groups(est.parameters, tables_of(project, {m for e in est.parameters for m in e.rows}))
    except (ChoicegraphError, OSError, KeyError, ValueError) as exc:
        return str(exc.args[0] if exc.args else exc)
    return None


# ---------------------------------------------------------------------------- one more
def _said(written: Mapping[str, Any] | None) -> dict:
    return {k: v for k in estimation_file.MODEL_KEYS if (v := (written or {}).get(k)) not in (None, "")}


def _survey_of(ws: "Workspace", folder: Path, path: object) -> str:
    """The survey as the file in `folder` writes it, of its way from the project's folder."""
    if not str(path or "").strip():
        raise EditError("say which project holds the survey")
    return way((Path(ws.root).resolve() / Path(str(path).strip()).expanduser()).resolve(), folder)


def _without_own(ws: "Workspace", loaded: "_Loaded", names: Iterable[str]) -> list[str]:
    """Those of the models that have no parameters file beside their spec, and coefficients to fit."""
    known = {m["name"]: m for m in offered(loaded.project(), loaded.words)}
    return [n for n in names if (m := known.get(n.rpartition(".")[2])) is not None and m["beside"] is None]


def _new(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    models = body.get("models") or {}
    head = {"description": body.get("description"), "survey": _survey_of(ws, folder, body.get("survey"))}
    out = "".join(f"{line}\n" for line in _block({k: v for k, v in head.items() if v})) + "models:\n"
    for model, written in models.items():
        said = _said(written)
        out += f"  {model}: {flow(said)}\n" if said else f"  {model}:\n"
    texts.put(main_file(folder), out)
    entries = list(body.get("parameters") or ())
    told = {m for e in entries for m in e.get("rows") or ()}
    entries += [every(m) for m in _without_own(ws, loaded, models) if m not in told]
    for entry in entries:
        texts.edit(main_file(folder), lambda text, e=entry: with_entry(text, ("parameters",), e))  # type: ignore[misc]


# ---------------------------------------------------------------------------- what is in one
def _survey(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    said = _survey_of(ws, folder, body.get("path"))
    texts.edit(main_file(folder), lambda text: set_value(text, ("survey",), said))


def _model(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    held, model = raw(texts, folder), str(body.get("model") or "")
    said, file = _said(body.get("written")), main_file(folder)
    if model in held["models"]:
        for key in estimation_file.MODEL_KEYS:
            if (held["models"][model] or {}).get(key) != said.get(key):
                texts.edit(file, lambda text, k=key: set_value(text, ("models", model, k), said.get(k)))  # type: ignore[misc]
        return
    texts.edit(file, lambda text: set_value(text, ("models", model), said or {}))
    entries = items(held.get("parameters"))
    if not any(model in (e.get("rows") or ()) for e in entries) and _without_own(ws, loaded, [model]):
        texts.edit(file, lambda text: with_entry(text, ("parameters",), every(model)))


def _no_model(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    held, model, file = raw(texts, folder), str(body.get("model") or ""), main_file(folder)
    if model not in held["models"]:
        raise EditError(f"the estimation has no model {model}")
    if len(held["models"]) == 1:
        raise EditError("an estimation needs a model: put another in first, or take the estimation away")
    texts.edit(file, lambda text: set_value(text, ("models", model), None))
    label, entries = model.rpartition(".")[2], items(held.get("parameters"))
    for i, entry in reversed([*enumerate(entries)]):
        rows = {m: p for m, p in entry["rows"].items() if m != label}
        if len(rows) == len(entry["rows"]):
            continue
        if not isinstance(held["parameters"], list):
            texts.edit(file, lambda text: set_value(text, ("parameters",), None))
        elif rows:
            texts.edit(file, lambda text, i=i, rows=rows: _entry(text, i, {**entries[i], "rows": rows}))  # type: ignore[misc]
        else:
            texts.edit(file, lambda text, i=i: without_entry(text, ("parameters",), i))  # type: ignore[misc]
    if label in (held.get("fixed") or ()):
        alone = len(held["fixed"]) == 1
        texts.edit(file, lambda text: set_value(text, ("fixed",) if alone else ("fixed", label), None))


def _entry(text: str, i: int, entry: dict) -> str:
    return without_entry(with_entry(text, ("parameters",), entry, i), ("parameters",), i + 1)


def _order(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    held, names = raw(texts, folder)["models"], [str(m) for m in body.get("models") or ()]
    if sorted(names) != sorted(held):
        raise EditError("the order names each model of the estimation once")
    texts.edit(main_file(folder), lambda text: _in_order(text, names))


def _in_order(text: str, names: list[str]) -> str:
    """The text with its models in this order, each with the comments above it."""
    lines, at = _lines(text), _children(text, ("models",))
    start = end = min(first for first, _ in at.values()) - 1
    blocks = {}
    for name, (_, last) in sorted(at.items(), key=lambda one: one[1]):
        blocks[name], end = lines[end:last], last
    if end - start < len(names):  # all on one line
        raise EditError("the models stand on one line of the file; put each on its own to change their order")
    return _join([*lines[:start], *(line for name in names for line in blocks[name]), *lines[end:]], text)


def _key(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    path, value = tuple(str(k) for k in body.get("path") or ()), body.get("value")
    texts.edit(main_file(folder), lambda text: set_value(text, path, value if value not in ("", [], {}) else None))


def _here(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    model = str(body.get("model") or "")
    here(loaded.project(), texts, folder, [model])
    if model not in told(raw(texts, folder).get("parameters")):  # the file holds all it names
        texts.edit(main_file(folder), lambda text: with_entry(text, ("parameters",), every(model)))


def _fit(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    number_table.put(ws, loaded.project(), texts, folder, body)


def _parameter(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    here(loaded.project(), texts, folder, sorted(told(body.get("entry"))))
    OF_ANY["parameter"](ws, loaded, texts, folder, body)


# ---------------------------------------------------------------------------- its specifications
def _specify(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    est, one = estimation_file.read(loaded.decl.chain, folder.name), str(body.get("specification") or "").strip()
    like, was = str(body.get("like") or ""), core.folder_of(est)
    for path, text in core.started(
        ws.root, est, one, "" if like == core.PROJECT else like, body.get("models") or ()
    ).items():
        texts.put(folder / core.FOLDER / path.relative_to(was), text)
    _describe(ws, loaded, texts, folder, body)


def _describe(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    file = _of(folder, body) / core.FILE
    said = " ".join(str(body.get("description") or "").split())
    if texts.at(file) is None:
        texts.put(file, "")
    texts.edit(file, lambda text: set_value(text, ("description",), said or None))
    if not (texts.at(file) or "").strip():
        texts.put(file, None)


def _unspecify(ws, loaded, texts: Texts, folder: Path, body: Mapping[str, Any]) -> None:
    for path in sorted(p for p in _of(folder, body).rglob("*") if p.is_file()):
        texts.put(path, None)


def _of(folder: Path, body: Mapping[str, Any]) -> Path:
    """The folder of the specification that an edit is of."""
    one = str(body.get("specification") or "").strip()
    if not core.NAME.match(one):
        raise EditError("say which specification")
    return folder / core.FOLDER / one


OPS: dict[str, Op] = {
    "specify": _specify,
    "describe": _describe,
    "unspecify": _unspecify,
    "here": _here,
    "fit": _fit,
    "parameter": _parameter,
    "survey": _survey,
    "model": _model,
    "no_model": _no_model,
    "order": _order,
    "key": _key,
}

KIND = Kind(
    "estimation",
    estimation_file.FOLDER,
    estimation_file.FILE,
    lambda loaded: estimation_file.names(loaded.decl.chain),
    _new,
    OPS,
    _reads,
)


# ---------------------------------------------------------------------------- its values, the project's own
def accept(ws: "Workspace", name: str) -> dict:
    """`choicegraph estimate NAME --accept`, as edits that can be taken back. Answers with what was done, a line each."""
    from ..core.settings.project_settings import ProjectDecl

    if ws.estimating.running():
        raise SpecError("an estimation is going; accept once it has ended")
    it = estimate.accepting(ProjectDecl.load(ws.root), name, folder_of(ws, name))
    texts = Texts()
    for path, data in {**it.edits.texts, **{p: d for p, d in it.also.items() if d is not None}}.items():
        texts.put(path, data.decode("utf-8"))
    for path in [*it.held.made(), *(p for p, d in it.also.items() if d is None)]:
        texts.put(path, None)

    def write(changes: list[Change]) -> None:
        ws.session.write(changes)
        it.right()

    with change_log.written(ws.root, change_log.ESTIMATED, name):
        ws._write_if_it_loads(texts.changes, write)
    return {"name": name, "done": it.lines, "changes": ws.changes()}
