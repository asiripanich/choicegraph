"""What the app shows of an estimation, from setting it up to the numbers it found.

    start      what a new one can be fitted to and of: the survey projects near this one, and the models with coefficients
    survey     one survey project: whether it can be used, and the columns of its tables
    numbers    the coefficients of a model that an entry of `parameters:` can pick, by name (calibration_setup.py)
    picked     what entries pick (calibration_setup.py)
    setup      an estimation of the project, as its file says it
    plan       whether it can start, from the files alone, and what it would do: as `choicegraph lint --estimation`
    report     what its last fit found, from the files in runs/NAME/estimation/
    specifications, pair, ahead    its specifications, two of them, and what writing one would do (specifications.py)
    terms      a model as a specification has it (specification_terms.py)

What is written is estimation_edit.py's, and what starts one is estimating.py.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from .._yaml import load_yaml
from ..errors import ChoicegraphError, SpecError
from . import beside_model, specification_terms, specifications
from .calibration import _cell_said, _number, _rows, _shift_said
from .calibration_setup import for_page, from_page, light, numbers, picked
from .files import plain, read
from .own_folders import way
from .words import Words, plain_name

if TYPE_CHECKING:
    from ..core.project import Project
    from .workspace import Workspace, _Loaded

HIDDEN = {"runs", "packages", "inputs", "scenarios", "estimations", "calibrations", "docs"}  # they hold no project


# ---------------------------------------------------------------------------- the survey projects
def _near(root: Path) -> Iterator[Path]:
    """The project folders in the project's own folder and beside it."""
    for at in (root, root.parent):
        try:
            inside = sorted(at.iterdir())
        except OSError:  # a folder that this person may not list
            continue
        for folder in inside:
            if folder.name not in HIDDEN and not folder.name.startswith(".") and (folder / "project.yaml").is_file():
                yield folder


def _why_not(root: Path, folder: Path) -> str | None:
    """Why a folder is no survey project of this one, None for one that extends it."""
    from ..core.settings import extends

    try:
        chain, _ = extends.chain_of(folder)
    except (ChoicegraphError, OSError) as exc:
        return str(exc)
    if root in (layer.folder.resolve() for layer in chain):
        return None
    return f"{folder} does not extend this project, so its models may not be this project's; its project.yaml says extends:"


def surveys(ws: "Workspace", loaded: "_Loaded") -> list[dict]:
    """The projects that extend this one and may hold a survey's tables, those that an estimation uses already first."""
    from ..core.estimation import estimation

    root = Path(ws.root).resolve()
    used: list[Path] = []
    for name in estimation.names(loaded.decl.chain):
        try:
            used.append(estimation.read(loaded.decl.chain, name).survey)
        except (ChoicegraphError, OSError):
            continue  # its page says what is wrong with it
    found = dict.fromkeys([*used, *sorted(_near(root), key=lambda p: "survey" not in p.name.lower())])
    return [
        {"path": way(f, root), "name": f.name, "used": f in used}
        for f in found
        if f.resolve() != root and _why_not(root, f) is None
    ]


def survey(ws: "Workspace", path: str) -> dict:
    """A survey project by its way from the project's folder: the tables it holds and the columns of
    each that a file tells, or why it can't be used."""
    from ..core.lint.surveys import columns
    from ..core.settings.project_decl import ProjectDecl

    root = Path(ws.root).resolve()
    folder = (root / Path(path).expanduser()).resolve()
    out: dict = {"path": path, "name": folder.name, "error": None, "holds": [], "tables": {}}
    if not (folder / "project.yaml").is_file():
        return {**out, "error": f"{path} is no project folder: it has no project.yaml"}
    if why := _why_not(root, folder):
        return {**out, "error": why}
    try:
        decl = ProjectDecl.load(folder)
    except (ChoicegraphError, OSError) as exc:
        return {**out, "error": str(exc)}
    chain = decl.chain
    tables = {table: columns(decl, table) for table in decl.inputs}
    own = {layer.label for layer in chain[: [layer.folder.resolve() for layer in chain].index(root)]}
    holds = [t for t in decl.inputs if decl.origins.get(f"inputs.{t}") in own]
    return {
        **out,
        "holds": holds or [*decl.inputs],
        "tables": {t: sorted(c) for t, c in tables.items() if c is not None},
    }


# ---------------------------------------------------------------------------- the models
def models(project: "Project", words: Words) -> list[dict]:
    """The models that a survey can fit: what the survey must hold for each, and where its choice is read by itself."""
    from ..core.estimation import estimation
    from ..core.packages.extensions import find_kind
    from ..core.settings import fitted

    out, seen = [], set()
    for package in project.packages:
        pkg = project.declarations.packages[package]
        for step in pkg.models:
            if step.label in seen or ("kind" in step.options and not find_kind(step.options["kind"]).chooses):
                continue
            spec, compiled = project._compiled(step)
            if fitted.table_of(project, compiled) is None:
                continue
            seen.add(step.label)
            one: dict = {"name": step.label, "said": plain_name(step.label), "observed": None, "needs": None}
            try:
                listed = estimation._listed(project, estimation.Wanted(step.label), package, step.label)
            except SpecError as exc:  # it writes no column of its own, so the file must name one
                one |= {"needs": str(exc), "choosers": str(getattr(spec, "choosers", "") or "")}
            else:
                one |= {"observed": listed.where, "choosers": listed.members or listed.choosers}
                one["fixed"] = listed.several or bool(
                    listed.members and not listed.observed
                )  # no other column may hold it
            beside = beside_model.find(project, step.label)
            one["zones"] = getattr(spec, "sample", None) is not None
            one["beside"] = None if beside is None else beside[1].name
            out.append(one)
    return out


def start(ws: "Workspace", loaded: "_Loaded") -> dict:
    """What a new estimation can be of."""
    from ..core.estimation import estimate, estimation

    return {
        "surveys": surveys(ws, loaded),
        "models": models(light(ws, loaded), loaded.words),
        "taken": estimation.names(loaded.decl.chain),
        "standard": {"min_choosers": estimate.MIN_CHOOSERS, "hold_size_unit": True},
    }


def listed(ws: "Workspace", loaded: "_Loaded") -> list[dict]:
    """The estimations of the project, for the Run screen: what each fits, and what came of its last fit."""
    from ..core.estimation import estimation

    out = []
    for name in estimation.names(loaded.decl.chain):
        one: dict = {"name": name, "description": "", "models": [], "error": None, "fit": None}
        try:
            est = estimation.read(loaded.decl.chain, name)
            one |= {"description": est.description or "", "models": [w.model for w in est.models]}
        except (ChoicegraphError, OSError) as exc:
            one["error"] = str(exc)
        about = _fit(ws, name)
        if about is not None:
            one["fit"] = {"fitted": sum(f["fitted"] for f in about["fits"]), "settled": about["settled"]}
        out.append(one)
    return out


# ---------------------------------------------------------------------------- one of the project's
def setup(ws: "Workspace", loaded: "_Loaded", name: str) -> dict:
    """An estimation of the project as its file says it. A file that does not read is `error`."""
    from ..core.estimation import estimation

    path = estimation.extends.find(loaded.decl.chain, f"{estimation.FOLDER}/{name}/{estimation.FILE}")
    if path is None:
        raise SpecError(f"the project has no estimation {name}")
    root = Path(ws.root).resolve()
    out: dict = {"name": name, "file": ws._shown(path), "owned": ws.owned(path), "error": None}
    try:
        est = estimation.read(loaded.decl.chain, name)
        raw = load_yaml(plain(read(path))) or {}
    except (ChoicegraphError, OSError, ValueError) as exc:
        return {**out, "error": str(exc)}
    given = raw.get("parameters")
    entries = beside_model.items(given)
    labels, project = [w.model.rpartition(".")[2] for w in est.models], light(ws, loaded)
    by_file = [m for m in labels if m not in beside_model.told(given)]  # their numbers are said beside the model
    return {
        **out,
        "description": est.description or "",
        "survey": way(est.survey, root),
        "models": [{"name": w.model, "written": raw["models"][w.model] or {}} for w in est.models],
        "parameters": [
            {**p, "entry": e} for p, e in zip(picked(ws, loaded, entries, estimates=True) if entries else [], entries)
        ],
        "fixed": raw.get("fixed") or {},
        "beside": [b for m in by_file if (b := beside_model.said(ws, project, loaded.words, m)) is not None],
        "min_choosers": est.min_choosers,
        "hold_size_unit": est.hold_size_unit,
        "raw": raw,
    }


def plan(ws: "Workspace", name: str) -> dict:
    """What `choicegraph estimate NAME` would do, or what stops it. Two projects are read, so it may take some seconds."""
    from ..core.estimation import estimate, estimation

    out: dict = {"problems": [], "models": [], "fits": [], "notes": [], "runs": [], "draws": []}
    try:
        found = estimation.survey(ws.root, name)
        out["problems"] = [str(p) for p in found.problems]
        if not found.problems:
            estimate.need_parameters(found)
            estimate.scenario(ws.root, name).free()
    except (ChoicegraphError, OSError) as exc:
        return {**out, "problems": [*out["problems"], str(exc).replace(NO_BUNDLE, "")]}
    lots = [] if found.plan is None else found.plan.together()
    gone = [
        m for m in found.missing if m.startswith("missing:")
    ]  # a file that nobody made; a store is made as it starts
    others = [m for m in found.missing if m not in gone]
    return {
        **out,
        "problems": [*out["problems"], *gone],
        "models": [{"name": m.model, "observed": m.where, "sample": m.sample} for m in found.models],
        "fits": [{"models": names, "numbers": len(groups)} for names, groups in lots],
        "notes": [*others, *([] if found.plan is None else found.plan.notes), *found.notes],
        "runs": found.runs,
        "draws": found.draws,
    }


NO_BUNDLE = " --bundle-only writes the bundles without it"  # an answer for the shell alone


# ---------------------------------------------------------------------------- what its last fit found
def folder_of(ws: "Workspace", name: str) -> Path:
    from ..core.estimation import estimation
    from ..core.saved import runs

    return runs.run_folder(ws.root, name) / estimation.OUT


def _fit(ws: "Workspace", name: str) -> dict | None:
    from ..core.estimation import estimate

    try:
        return json.loads((folder_of(ws, name) / estimate.FIT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def report(ws: "Workspace", loaded: "_Loaded", name: str) -> dict:
    """What the last fit of an estimation found; `fit` is None when there was none."""
    from ..core.estimation import estimate, estimation
    from ..core.settings.project_decl import ProjectDecl

    folder, about, words = folder_of(ws, name), _fit(ws, name), loaded.words
    if about is None:
        return {"fit": None}
    rows = []
    for r in _rows(folder / "estimates.csv"):
        name_, one = r["coefficient"], int(r["cells"]) == 1
        rows.append(
            {
                "name": name_,
                "said": _said(name_, r["model"], words) if one else _shift_said(name_, words),
                "model": r["model"],
                "cells": int(r["cells"]),
                "fitted": r["status"] == "fitted",
                "before": [_number(r["before_lowest"]), _number(r["before_highest"])],
                "value": _number(r["value"]),
                "error": _number(r["standard_error"]),
                "t": _number(r["t"]),
                "why": r["why"] or None,
            }
        )
    shares: dict[str, list[dict]] = {}
    for r in _rows(folder / "shares.csv"):
        said = words.name(r["alternative"], r["model"])
        numbers_ = {k: _number(r[k]) for k in ("chosen", "observed", "now", "fitted")}
        shares.setdefault(r["model"], []).append({"name": r["alternative"], "said": said, **numbers_})
    decl = ProjectDecl.load(ws.root)
    file = estimation.extends.find(loaded.decl.chain, f"{estimation.FOLDER}/{name}/{estimation.FILE}")
    return {
        "fit": about,
        "when": (folder / estimate.FIT).stat().st_mtime,
        "changed": file is not None and file.stat().st_mtime > (folder / estimate.FIT).stat().st_mtime,
        "standing": estimate.standing(decl, name, folder),
        "scenario": estimate.scenario(ws.root, name).path.stem,
        "rows": rows,
        "shares": [{"model": m, "said": plain_name(m), "rows": those} for m, those in shares.items()],
        "file": (folder / "report.md").relative_to(Path(ws.root)).as_posix(),
    }


def _said(name: str, model: str, words: Words) -> str:
    """A coefficient in words, by its name as the file has it: asc[low/bus]."""
    at, _, keys = name.removesuffix("]").partition("[")
    return _cell_said({"model": model, "name": at, "index": ",".join(keys.split("/")), "alt": ""}, words)


# ---------------------------------------------------------------------------- what the page asks
def ask(ws: "Workspace", route: str, query: Mapping[str, str]) -> object:
    """The answer to GET estimation/`route`."""
    return for_page(_asked(ws, route, query))


def _asked(ws: "Workspace", route: str, query: Mapping[str, str]) -> object:
    loaded = ws.state().loaded
    if loaded is None:
        raise SpecError(ws.state().error or "the project could not be read")
    name = query.get("name", "")
    match route:
        case "start":
            return start(ws, loaded)
        case "survey":
            return survey(ws, query.get("path", ""))
        case "numbers":
            return numbers(ws, loaded, query.get("model", ""))
        case "picked":
            return {"picked": picked(ws, loaded, from_page(json.loads(query["parameters"])), estimates=True)}
        case "setup":
            return setup(ws, loaded, name)
        case "plan":
            return plan(ws, name)
        case "report":
            return report(ws, loaded, name)
        case "listed":
            return {"estimations": listed(ws, loaded)}
        case "going":
            return ws.estimating.status()
        case "specifications":
            return specifications.listed(ws, loaded, name, query.get("with", ""))
        case "pair":
            return specifications.pair(ws, loaded, name, query.get("first", ""), query.get("second", ""))
        case "ahead":
            return specifications.ahead(ws, loaded, name, query.get("specification", ""))
        case "terms":
            of = specification_terms.of(ws, name, query.get("specification", ""))
            return of.shown(query.get("id", ""), query.get("file") or None)
    return None
