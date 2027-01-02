"""What the app shows of a calibration that is being set up: its targets beside the model's own values, what may move, and how.

    start      what a new one can be calibrated to: every decision and summary of a saved run, and which models move it
    target     one of them, or any other summary: a row for each of its values with the model's own, and the numbers
               that most often move for it, the constants of the model that makes it
    numbers    the coefficients of a model that an entry of `parameters:` can pick, by name
    picked     what entries pick: the groups that move together, with their numbers
    setup      a calibration of the project, whole

The model's own values are those of a saved run, counted from its tables as the Results screen counts them. What is written
is calibration_edit.py's.
"""

from __future__ import annotations

import ast
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from .._yaml import load_yaml
from ..core.editing.files import plain, read
from ..core.tables.road_counts import VALUE
from ..data import key_text
from ..errors import ChoicegraphError, SpecError
from .calibration_results import _bins_of, _cell_said, _key_said, _shift_said
from .plain_names import Words, plain_name

if TYPE_CHECKING:
    from ..core.compare_results.results_screen import Board
    from ..core.project import Project
    from ..core.settings.calibration import Calibration, Goal
    from ..core.tables.summaries import Summary
    from .project_view import Workspace, _Loaded

MOST = 200  # the rows of a target that the page shows
_ASC = re.compile(r"(^|_)asc(_|$)", re.IGNORECASE)  # a coefficient that its name calls a constant


# ---------------------------------------------------------------------------- the project and the run
def light(ws: "Workspace", loaded: "_Loaded") -> "Project":
    """The project with no data read, by itself: a calibration that is looked at gives it summaries of its own."""
    from ..core.project import Project
    from ..core.settings.project_settings import ProjectDecl

    project = Project(ProjectDecl.load(ws.root, flow=loaded.graph.flow), None, build=False)
    project.graph = loaded.graph
    return project


def runs(board: "Board", calibrations: Sequence[str]) -> list[dict]:
    """The saved runs whose tables can be counted, the one that says most of the project as it is first: the newest with no
    scenario, then the newest that is no calibration's."""
    there = board.singles()
    order = sorted(there, key=lambda r: (r["scenario"] is not None, r["scenario"] in calibrations))
    return [{k: r[k] for k in ("name", "scenario", "about")} for r in order]


def _run(board: "Board", calibrations: Sequence[str], asked: str) -> tuple[list[dict], str]:
    found = runs(board, calibrations)
    names = [r["name"] for r in found]
    return found, asked if asked in names else names[0] if names else ""


# ---------------------------------------------------------------------------- what a target counts
def as_written(s: "Summary") -> dict:
    """A summary as summaries.yaml writes one."""
    if s.kind == "python":
        out: dict[str, Any] = {"python": s.function, "reads": [*s.reads], "summaries": [*s.summaries]}
        return {k: v for k, v in out.items() if v}
    if s.counts is not None:
        return {"counts": s.counts.name, "by": [*s.by]}
    by = "within" if s.kind == "share_of" else "by"
    edges = [int(x) if math.isfinite(x) and x == int(x) else x for x in s.bins]
    bins = {"start": edges[0], "width": edges[1]} if s.width else edges
    out = {"from": s.table, "where": s.where, "share_of": s.share_of, "value": s.value, "stat": s.stat}
    return {k: v for k, v in {**out, "bins": bins, by: [*s.by]}.items() if v}


def _value_of(s: "Summary", asked: str | None = None) -> str:
    if s.counts is not None:
        return VALUE
    return asked or ("share" if s.kind in ("share_of", "bins") else str(s.stat or ""))


def _groups(s: "Summary") -> list[str]:
    return [*s.by, *([s.share_of] if s.share_of else ["lo", "hi"] if s.kind == "bins" else [])]


def key_of(values: Sequence[object]) -> list[str]:
    """What names a row, as a target's CSV has it."""
    return [f"{v:g}" if isinstance(v, float) else key_text(v) for v in values]


def _same(value: str, number: bool) -> str:
    """The text that two ways to write one value have in common: 0.5 and 0.50 of a column of numbers."""
    try:
        return f"{float(value):g}" if number else key_text(value)
    except ValueError:
        return value


@dataclass(frozen=True)
class Own:
    """The model's own values of a summary, in a saved run."""

    groups: list[str]
    keys: list[list[str]]
    values: list[float | None]
    numbers: list[bool]  # of each group, whether its values are numbers

    def at(self, key: Sequence[str]) -> str:
        return "\0".join(_same(v, n) for v, n in zip(key, self.numbers, strict=True))


def own(board: "Board", run: str, s: "Summary", value: str = "", groups: Sequence[str] | None = None) -> Own:
    """What the run makes of a summary. A count or a sum of a run of some households is told for all of them, as a target
    is. groups: those of a Python summary, which its target's CSV says."""
    from ..core.saved import runs as saved

    if s.kind == "python":
        found = {p.summary.name: t.frame for p, t in board.everyone(run) if p.step is None and p.summary == s}
        if s.name not in found:
            raise SpecError(f"the run {run} has no {s.name}")
        frame = found[s.name]
    else:
        frame = board.worked_out(run, s)
    of = [g for g in (_groups(s) if groups is None else groups) if g in frame.columns]
    shown = _value_of(s, value)
    if shown not in frame.columns:
        raise SpecError(f"the summary has no column {shown!r}; it has {', '.join(frame.columns)}")
    frame = frame.filter(pl.all_horizontal(pl.col(of).is_not_null())) if of else frame
    rate = float((saved.read(board.folder(run)).get("sample_rates") or {}).get(s.table, 1)) or 1.0
    scale = 1 / rate if shown in ("count", "sum") else 1.0
    values = [None if v is None or not math.isfinite(v) else float(v) * scale for v in frame[shown].cast(pl.Float64)]
    return Own(
        of,
        [key_of(r) for r in frame.select(of).iter_rows()] if of else [[] for _ in values],
        values,
        [frame.schema[g].is_numeric() for g in of],
    )


def _said_rows(s: "Summary", keys: Sequence[Sequence[str]], words: Words, loaded: "_Loaded") -> list[list[str]]:
    about = {"from": s.table, "by": _groups(s), "bins": s.value if s.kind == "bins" else None}
    return [_key_said([*key], about, words, loaded) for key in keys]


def what_it_is(s: "Summary", words: Words, value: str = "") -> dict:
    """A summary in words and as it is written, and how its values read."""
    shown = _value_of(s, value)
    of = words.columns.get(f"{s.table}.{s.share_of}") or plain_name(s.share_of) if s.share_of else ""
    bins = _bins_of({"bins": s.value if s.kind == "bins" else None, "from": s.table}, words)
    return {
        "summary": as_written(s),
        "kind": s.kind,
        "table": s.table,
        "of": of or bins,
        "groups": [words.columns.get(f"{s.table}.{g}") or plain_name(g) for g in s.by],
        "value": shown,
        "share": shown == "share",
    }


# ---------------------------------------------------------------------------- a new one
def start(ws: "Workspace", loaded: "_Loaded", board: "Board", run: str) -> dict:
    """What a new calibration can meet: each decision and each summary of a saved run, with the models that move it."""
    from ..core.calibration import calibrate
    from ..core.settings import calibration

    names = calibration.names(loaded.decl.chain)
    found, run = _run(board, names, run)
    if not run:
        return {"runs": [], "run": "", "offers": [], "taken": names}
    words, project = loaded.words, light(ws, loaded)
    own_ones = _summaries(project)
    panels = [(p, t) for p, t in board.everyone(run) if p.summary.kind != "python" or own_ones.get(p.name, False)]
    moved, _ = calibrate.drivers(project, {p.name: p.summary for p, _ in panels})
    steps = {step.label for _, _, step in calibrate._model_steps(project)}
    offers = []
    for panel, table in panels:
        if panel.step is not None and panel.step not in steps:  # of a run made when the project had that model
            continue
        s, by = panel.summary, [d.name for d in moved.get(panel.name, [])]
        if s.kind == "stat" and not s.by and not by:
            continue
        offers.append(
            {
                "name": panel.name,
                "said": plain_name(panel.name),
                "says": words.steps.get(panel.step or "") or words.tables.get(panel.name, ""),
                "step": panel.step,
                "stage": panel.stage,
                "rows": table.frame.height,
                "moved_by": by,
                "own": panel.step is None and panel.name in own_ones,  # models/summaries.yaml has it
                "given": panel.step is None and own_ones.get(panel.name, False),  # and its target too
                **what_it_is(s, words),
            }
        )
    return {"runs": found, "run": run, "offers": offers, "taken": names}


def _summaries(project: "Project") -> dict[str, bool]:
    """The summaries of models/summaries.yaml, and whether each has its target there."""
    its = [project.declarations.packages[p] for p in project.packages]
    return {name: name in p.targets for p in its for name in p.summaries}


def given(ws: "Workspace", loaded: "_Loaded", board: "Board", run: str, name: str) -> dict:
    """A summary of models/summaries.yaml that has its target there, as a new calibration would have it."""
    from ..core.settings import calibration

    run, project = _run(board, calibration.names(loaded.decl.chain), run)[1], light(ws, loaded)
    file = Path(ws.root) / calibration.FOLDER / name / calibration.FILE
    goal = calibration.Goal(name, where=name)
    cal = calibration.Calibration(name, file, None, (goal,), ())
    out = _target(ws, project, loaded, board, run, cal, goal, {})
    if out["error"] is None and out["kind"] != "python":
        s = of_goal(project, cal, goal)[0]
        out |= _suggested(project, s, own(board, run, s), "")
    return out


def _with_all(project: "Project", has: "Own", s: "Summary", step: str) -> "Own":
    """The rows with one of 0 for each alternative of the model that nobody in the run chose: it may have a target too."""
    from ..core.calibration import calibrate

    if s.kind != "share_of":
        return has
    models = [step] if step else [d.name for d in calibrate.drivers(project, {s.name: s})[0].get(s.name, [])]
    keys, values = [*has.keys], [*has.values]
    for model in models:
        spec = _models(project).get(model, (None,))[0]
        every = [a.name for a in getattr(spec, "alternatives", ()) or ()]
        if len(every) <= MOST and {k[-1] for k in has.keys} <= set(every):
            for by in dict.fromkeys(tuple(k[:-1]) for k in has.keys):
                there = {k[-1] for k in has.keys if tuple(k[:-1]) == by}
                last = max(n for n, k in enumerate(keys) if tuple(k[:-1]) == by) + 1
                more = [[*by, a] for a in every if a not in there]
                keys[last:last], values[last:last] = more, [0.0] * len(more)
            break
    return replace(has, keys=keys, values=values)


def _suggested(project: "Project", s: "Summary", has: "Own", step: str) -> dict:
    from ..core.calibration import calibrate

    moved = calibrate.drivers(project, {s.name: s})[0].get(s.name, [])
    models = [step] if step else [d.name for d in moved if d.column in (s.share_of, s.value) or d.link]
    entries = [e for m in dict.fromkeys(models) if (e := constants_entry(project, m, s, has)) is not None]
    return {"moved_by": [d.name for d in moved], "suggest": entries}


def target(ws: "Workspace", loaded: "_Loaded", board: "Board", run: str, raw: Mapping, step: str = "") -> dict:
    """A summary (as summaries.yaml writes one) with a row for each of its values in the run. suggest: entries of
    `parameters:` that move the constants of the model that makes it; step: that model, where it is known."""
    from ..core.settings import calibration
    from ..core.tables import summaries

    found, run = _run(board, calibration.names(loaded.decl.chain), run)
    if not run:
        raise SpecError("no saved run has the model's own values; run the model first")
    s = summaries._parse("target", dict(raw), "the target")
    if s.kind == "python":
        raise SpecError("a Python summary goes in models/summaries.yaml, beside its code")
    project = light(ws, loaded)
    has, words = _with_all(project, own(board, run, s), s, step), loaded.words
    said = _said_rows(s, has.keys[:MOST], words, loaded)
    return {
        "run": run,
        **what_it_is(s, words),
        "columns": has.groups,
        "rows": [
            {"key": key, "said": text, "model": value}
            for key, text, value in zip(has.keys, said, has.values, strict=False)
        ],
        "more": max(0, len(has.keys) - MOST),
        **_suggested(project, s, has, step),
    }


# ---------------------------------------------------------------------------- what may move
def _models(project: "Project") -> dict[str, tuple[Any, Any]]:
    """Each model of the run that a calibration can move, by name: its spec and what it compiles to."""
    from ..core.calibration import calibrate
    from ..core.settings import fitted_values

    out: dict[str, tuple[Any, Any]] = {}
    for _, _, step in calibrate._model_steps(project):
        spec, compiled = project._compiled(step)
        if fitted_values.table_of(project, compiled) is not None:
            out.setdefault(step.label, (spec, compiled))
    return out


def tables_of(project: "Project", names: Iterable[str]) -> dict[str, pl.DataFrame]:
    """The coefficient tables of these models, of those that the run has."""
    from ..core.settings import fitted_values

    models, out = _models(project), {}
    for name in names:
        if name in models:
            out[name] = fitted_values.table_of(project, models[name][1])[0]  # type: ignore[index]  # _models has only these
    return out


def _cells(project: "Project", model: str) -> list[Any]:
    from ..core.settings import fitted_values, parameters

    models = _models(project)
    if model not in models:
        raise SpecError(f"the run has no model {model} with a coefficients file")
    found = fitted_values.table_of(project, models[model][1])
    assert found is not None
    return [c for c in parameters.cells(model, found[0]) if abs(c.value) < parameters.UNAVAILABLE]


def constants(spec: Any, cells: Sequence[Any]) -> list[str]:
    """The coefficients of a model that are the constants of its alternatives: those multiplied by nothing, and, where these
    leave an alternative or two without one, those that their names call constants (ASC_no_auto)."""
    alone: dict[str, None] = {}
    called: dict[str, None] = {}
    for alternative in getattr(spec, "alternatives", ()) or ():
        for term in alternative.terms:
            name = str(term.coef).partition("[")[0].partition(" ")[0]
            if isinstance(term.expr.tree, ast.Constant):
                alone.setdefault(name)
            elif _ASC.search(name):
                called.setdefault(name)
    has: dict[str, set[str]] = {}
    for cell in cells:
        if cell.alt:
            has.setdefault(cell.name, set()).add(cell.alt)

    def reach(names: Mapping[str, None]) -> int:
        return len(set().union(*(has.get(n, set()) for n in names)))

    names = alone if reach(alone) >= reach({**alone, **called}) - 1 else {**alone, **called}
    return [n for n in names if n in has]


def _named(tree: ast.AST) -> dict[str, set[str]]:
    """The values that a condition asks a column to have: tour_type == 'work', purpose in ['work', 'school']."""
    out: dict[str, set[str]] = {}
    for part in tree.values if isinstance(tree, ast.BoolOp) and isinstance(tree.op, ast.And) else [tree]:
        if isinstance(part, ast.BoolOp):
            for path, values in _named(part).items():
                out.setdefault(path, set()).update(values)
        elif isinstance(part, ast.Compare) and len(part.ops) == 1 and isinstance(part.ops[0], (ast.Eq, ast.In)):
            held = part.comparators[0]
            these = held.elts if isinstance(held, (ast.List, ast.Tuple)) else [held]
            texts = {key_text(v.value) for v in these if isinstance(v, ast.Constant)}
            if texts:
                out.setdefault(ast.unparse(part.left), set()).update(texts)
    return out


def _of_rows(cells: list[Any], named: set[str]) -> list[Any]:
    """The cells for rows with these values: with `work`, those of work where they stand by purpose. The row `*` is for
    every other purpose, so it stays as it is."""
    keys = [[{v.strip() for v in k.split("|")} for k in c.index.split(",") if k] for c in cells]
    told = {at for key in keys for at, values in enumerate(key) if values & named}
    return [
        c
        for c, key in zip(cells, keys, strict=True)
        if all(at not in told or values & named for at, values in enumerate(key))
    ]


def constants_entry(project: "Project", model: str, s: "Summary", has: Own) -> dict | None:
    """An entry of `parameters:` for the constants of the model that decides what a summary counts, for the rows it counts:
    of the work tours alone, those for work, where the model has them by purpose. None for a model without constants."""
    from ..core.tables import table_formulas as cexpr

    models = _models(project)
    if model not in models:
        return None
    named = set().union(*_named(cexpr.parse(s.where)).values()) if s.where else set()
    cells = _of_rows(_cells(project, model), named)
    names = constants(models[model][0], cells)
    if not names:
        return None
    each = [{key[k] for key in has.keys} for k in range(len(s.by))]
    patterns, split = [], False
    for name in names:
        keys = [[k for k in c.index.split(",") if k] for c in cells if c.name == name]
        parts = []
        for at in range(max(map(len, keys))):
            there = {v.strip() for key in keys if at < len(key) for v in key[at].split("|")} - {"*"}
            parts.append("|".join(sorted(there & named)) or "*")
            split = split or any(len(there & values) > 1 for values in each)
        patterns.append(f"{name}[{'/'.join([*parts, '*'])}]" if any(p != "*" for p in parts) else name)
    return {
        "rows": {model: patterns[0] if len(patterns) == 1 else patterns},
        "group": ["index", "alt"] if split else "alt",
        "name": f"{model} constant",
    }


def numbers(ws: "Workspace", loaded: "_Loaded", model: str = "") -> dict:
    """The models whose numbers may move and, of one of them, its coefficients: how many cells each name has, what its keys
    can be, and whether it is a constant."""
    project, words = loaded.project(), loaded.words
    models = _models(project)
    out: dict = {"models": [{"name": m, "said": plain_name(m)} for m in models]}
    if not model:
        return out
    cells = _cells(project, model)
    fixed = constants(models[model][0], cells)
    names: dict[str, dict] = {}
    for c in cells:
        at = names.setdefault(c.name, {"keys": [], "alts": {}, "cells": 0, "values": []})
        at["cells"] += 1
        at["values"].append(c.value)
        for k, key in enumerate(k for k in c.index.split(",") if k):
            if k == len(at["keys"]):
                at["keys"].append({})
            at["keys"][k].update(dict.fromkeys(v.strip() for v in key.split("|") if v.strip() != "*"))
        if c.alt:
            at["alts"][c.alt] = None
    said = [
        {
            "name": name,
            "said": _cell_said({"model": model, "name": name, "index": "", "alt": ""}, words),
            "constant": name in fixed,
            "cells": at["cells"],
            "keys": [[{"value": v, "said": words.name(v, model)} for v in key] for key in at["keys"]],
            "alts": [{"value": v, "said": words.name(v, model)} for v in at["alts"]],
            "lowest": min(at["values"]),
            "highest": max(at["values"]),
        }
        for name, at in names.items()
    ]
    return {**out, "model": model, "names": sorted(said, key=lambda n: not n["constant"])}


def picked(ws: "Workspace", loaded: "_Loaded", raw: Any, estimates: bool = False) -> list[dict]:
    """What each entry of `parameters:` picks (`_entry`), or why it cannot be. estimates: as an estimation reads them, whose
    numbers may go anywhere where a calibration's have a limit by themselves."""
    from ..core.estimation.estimate import NO_LIMIT
    from ..core.settings import parameters

    how: dict[str, Any] = {"move": NO_LIMIT} if estimates else {"extra_keys": ("link",)}
    project = loaded.project()
    out: list[dict] = []
    for entry in raw if isinstance(raw, list) else [raw]:
        try:
            parsed = parameters.parse([entry], "it", **how)
            out.append(_entry(ws, loaded, project, parsed[0]))
        except (ChoicegraphError, ValueError) as exc:
            out.append({"error": _plain(str(exc)), "groups": [], "cells": 0})
    return out


def _plain(why: str) -> str:
    return re.sub(r"^(it(\[0\])?: )+(rows\.[^:]*: )?", "", why)


def _entry(ws: "Workspace", loaded: "_Loaded", project: "Project", entry: Any) -> dict:
    """The groups that an entry makes, each with its numbers as they are now and how far they may go."""
    from ..core.settings import parameters
    from .number_table import naming

    groups, notes = parameters.groups((entry,), tables_of(project, entry.rows))
    said = {c: naming(ws, loaded, c.model).cell(c) for g in groups for c in g.cells}
    return {
        "error": None,
        "cells": sum(len(g.cells) for g in groups),
        "groups": [
            {
                "said": said[g.cells[0]] if len(g.cells) == 1 else _shift_said(g.name, loaded.words),
                "lowest": g.lo,
                "highest": g.hi,
                "cells": [
                    {
                        "said": said[c],
                        "name": c.shown,
                        "value": c.value,
                    }
                    for c in g.cells
                ],
            }
            for g in groups
        ],
        "notes": [_plain(n) for n in notes],
    }


# ---------------------------------------------------------------------------- one of the project's
def setup(ws: "Workspace", loaded: "_Loaded", board: "Board", name: str, run: str) -> dict:
    """A calibration of the project as its files say it, each target with the model's own values beside it. A file that does
    not read is `error`."""
    from ..core.settings import calibration

    names = calibration.names(loaded.decl.chain)
    found, run = _run(board, names, run)
    out: dict = {"name": name, "runs": found, "run": run, "error": None}
    path = calibration.extends.find(loaded.decl.chain, f"{calibration.FOLDER}/{name}/{calibration.FILE}")
    if path is None:
        raise SpecError(f"the project has no calibration {name}")
    out |= {"file": ws._shown(path), "owned": ws.owned(path)}
    try:
        cal = calibration.read(loaded.decl.chain, name)
        raw = load_yaml(plain(read(path))) or {}
    except (ChoicegraphError, OSError, ValueError) as exc:
        return {**out, "error": str(exc)}
    project = light(ws, loaded)
    from ..core.calibration import calibrate

    steps = [step.label for _, _, step in calibrate._model_steps(project)]
    entries = raw.get("parameters")
    return {
        **out,
        "description": cal.description or "",
        "survey": _survey(raw),
        "targets": [_target(ws, project, loaded, board, run, cal, goal, raw) for goal in cal.targets],
        "parameters": [
            {**p, "entry": e}
            for p, e in zip(picked(ws, loaded, entries), entries if isinstance(entries, list) else [entries])
        ],
        "passes": cal.passes,
        "method": {"use": cal.method.use, "options": _options(raw.get("method")), "standard": calibration.METHODS},
        "through": cal.through or "",
        "flow": cal.flow or "",
        "watch": [*cal.watch],
        "models": steps,
        "flows": [*loaded.decl.flows],
        "summaries": sorted(_summaries(project).keys() - {g.name for g in cal.targets}),
        "raw": raw,
    }


def _options(raw: Any) -> dict:
    """The options of each method that the file gives."""
    return {k: v or {} for k, v in raw.items() if k != "use"} if isinstance(raw, dict) else {}


def _survey(raw: Mapping) -> dict:
    said = raw.get("survey")
    if isinstance(said, dict):
        return {"project": said.get("project", ""), "weights": said.get("weights") or {}}
    return {"project": said or "", "weights": {}}


def of_goal(project: "Project", cal: "Calibration", goal: "Goal") -> tuple["Summary", "Path | None", dict]:
    """(the summary a target is for, its CSV, None for one worked out from the survey, what gives its settings)."""
    from ..core.tables import road_counts, summaries

    if goal.counts is not None:
        file = cal.file.parent / goal.counts
        if not file.is_file():
            raise SpecError(f"{goal.where}: no file {goal.counts} beside {cal.file.name}")
        s = summaries.Summary(
            goal.name, road_counts.KIND, by=road_counts.groups(file, goal.by, goal.where), counts=file
        )
    elif goal.summary is not None:
        s = summaries._parse(goal.name, goal.summary, f"{goal.where}.summary")
    else:
        its = [project.declarations.packages[p] for p in project.packages]
        pkg = next((p for p in its if goal.name in p.summaries), None)
        if pkg is None:
            raise SpecError(f"{goal.where}: the run's packages have no summary of that name (models/summaries.yaml)")
        s = pkg.summaries[goal.name]
        if goal.file is None and not goal.surveyed:
            if goal.name not in pkg.targets:
                raise SpecError(f"{goal.where}: the summary has no target; give it one here")
            t = pkg.targets[goal.name]
            tolerance = f"{100 * t.tolerance:g}%" if t.relative else t.tolerance
            return s, t.file, {"tolerance": tolerance, "source": t.source, "value": t.value, "widen": t.widen}
    said = {"tolerance": goal.tolerance, "source": goal.source, "value": goal.value, "widen": goal.widen}
    return s, None if goal.file is None else cal.file.parent / goal.file, said


def _target(
    ws: "Workspace",
    project: "Project",
    loaded: "_Loaded",
    board: "Board",
    run: str,
    cal: "Calibration",
    goal: "Goal",
    raw: Mapping,
) -> dict:
    """A target of a calibration, with the rows of its CSV, those that only the model has, and why it cannot be read."""
    from .target_rows import Rows

    written = raw["targets"].get(goal.name) if isinstance(raw.get("targets"), dict) else None
    out: dict = {
        "name": goal.name,
        "said": plain_name(goal.name),
        "surveyed": goal.surveyed,
        "written": written or {},  # what calibration.yaml says of it
        "objective": goal.objective,
        "loss": goal.loss,
        "weight": goal.weight,
        "error": None,
        "no_model": None,
        "rows": [],
        "more": 0,
    }
    try:
        s, file, settings = of_goal(project, cal, goal)
    except ChoicegraphError as exc:
        return {**out, "error": str(exc)}
    words = loaded.words
    value = _value_of(s, settings["value"])
    out |= {**what_it_is(s, words, value), "own": goal.summary is not None, "settings": settings}
    out["here"] = goal.file is not None  # its settings are in calibration.yaml, not in summaries.yaml
    out["file"] = None if file is None else ws._shown(file)
    out["locked"] = file is not None and not out["here"] and not ws.owned(file)  # a starter's, for all that extend it
    if s.counts is not None:
        return {**out, **_counted(project, loaded, board, run, s, cal, goal)}
    if file is None:
        file = cal.file.parent / "survey" / f"{goal.name}.csv"
    csv = Rows.read(file) if file.is_file() else Rows.empty(_groups(s))
    groups = _groups(s) if s.kind != "python" else csv.groups
    out["columns"] = groups
    missing = [g for g in groups if g not in csv.header]
    if csv.lines and missing:
        return {**out, "error": f"{file.name} has no column {', '.join(missing)}"}
    has: Own | None = None
    if run:
        try:
            has = own(board, run, s, value, groups)
        except (ChoicegraphError, pl.exceptions.PolarsError) as exc:
            out["no_model"] = str(exc)
    same = has.at if has is not None and len(has.groups) == len(groups) else lambda key: "\0".join(key)
    given = {same(r.key(groups)): r for r in csv.rows}
    model = {} if has is None else {has.at(k): (k, v) for k, v in zip(has.keys, has.values, strict=True)}
    keys = [k for k, _ in model.values()] + [r.key(groups) for at, r in given.items() if at not in model]
    out["more"], keys = max(0, len(keys) - MOST), keys[:MOST]
    said = _said_rows(s, keys, words, loaded)
    for key, text in zip(keys, said, strict=True):
        at = same(key)
        row = given.get(at)
        out["rows"].append(
            {
                "key": row.key(groups) if row else key,
                "said": text,
                "model": model[at][1] if at in model else 0.0 if has is not None and out["share"] else None,
                **{
                    c: (row.cells.get(c, "") if row else "")
                    for c in ("target", "tolerance", "n", "count", "use", "note")
                },
            }
        )
    out["has"] = [c for c in ("tolerance", "n", "count", "use", "note") if c in csv.header]
    return out


def _counted(
    project: "Project", loaded: "_Loaded", board: "Board", run: str, s: "Summary", cal: "Calibration", goal: "Goal"
) -> dict:
    """The rows of a target of traffic counts, each sum with the vehicles that the run put there. They are not typed here: the
    CSV has the places that make each sum."""
    from ..core.tables import road_counts
    from ..core.tables.targets import one_target
    from ..core.world.run_folder_layout import Layout

    assert s.counts is not None
    keep = {"tolerance": goal.tolerance, "widen": goal.widen}
    out: dict = {"here": True, "locked": False, "counts": True, "file": f"{cal.file.parent.name}/{s.counts.name}"}
    out |= {"columns": [*s.by], "has": []}
    try:
        rows = one_target(goal.name, keep, s.counts, goal.where).rows(s)
    except ChoicegraphError as exc:
        return {**out, "error": str(exc)}
    model: list[float | None] = [None] * rows.height
    roads = project._road_volumes()
    if roads is None:
        out["no_model"] = "no step of the run puts traffic on the roads"
    elif run:
        try:
            made = Layout(board.folder(run)).of_package(project.plan.steps[roads[0]][0]) / roads[1].name
            if not made.is_file():
                raise SpecError("it saved no traffic on the roads")
            model = road_counts.modelled(s.counts, s.by, pl.read_parquet(made), goal.where)[VALUE].to_list()
        except (ChoicegraphError, pl.exceptions.PolarsError, OSError) as exc:
            out["no_model"] = str(exc)
    keys = [key_of(r) for r in rows.select(s.by).iter_rows()] if s.by else [[] for _ in range(rows.height)]
    targets = [f"{v:g}" if v < 1e6 else f"{v:.0f}" for v in rows["target"]]
    said = _said_rows(s, keys[:MOST], loaded.words, loaded)
    blank = dict.fromkeys(("tolerance", "n", "count", "use", "note"), "")
    out["rows"] = [
        {"key": key, "said": text, "model": value, "target": aim, **blank}
        for key, text, value, aim in zip(keys, said, model, targets, strict=False)
    ]
    return {**out, "more": max(0, len(keys) - MOST)}


# ---------------------------------------------------------------------------- what the page asks
def for_page(value: Any) -> Any:
    """The value with an edge of no end (.inf) as YAML writes it: JSON has no such number."""
    if isinstance(value, dict):
        return {k: for_page(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [for_page(v) for v in value]
    return (".inf" if value > 0 else "-.inf") if isinstance(value, float) and math.isinf(value) else value


def from_page(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: from_page(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_page(v) for v in value]
    return {".inf": math.inf, "-.inf": -math.inf}.get(value, value) if isinstance(value, str) else value


def ask(ws: "Workspace", board: "Board", route: str, query: Mapping[str, str]) -> object:
    """The answer to GET calibration/`route`."""
    return for_page(_asked(ws, board, route, query))


def _asked(ws: "Workspace", board: "Board", route: str, query: Mapping[str, str]) -> object:
    loaded = ws.state().loaded
    if loaded is None:
        raise SpecError(ws.state().error or "the project could not be read")
    run = query.get("run", "")
    match route:
        case "start":
            return start(ws, loaded, board, run)
        case "target" if "given" in query:
            return given(ws, loaded, board, run, query["given"])
        case "target":
            return target(ws, loaded, board, run, from_page(json.loads(query["summary"])), query.get("step", ""))
        case "numbers":
            return numbers(ws, loaded, query.get("model", ""))
        case "picked":
            return {"picked": picked(ws, loaded, from_page(json.loads(query["parameters"])))}
        case "setup":
            return setup(ws, loaded, board, query.get("name", ""), run)
    return None
