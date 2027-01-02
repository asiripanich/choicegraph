"""What the app shows of `choicegraph find`: what a search can change and watch, a search and its runs so far, and keeping its
answer as a scenario.

    start    the numbers that can change, and every table of the project's own run with its rows, for the form
    search   one search: what was asked, its points, how it ended, and the scenarios that keep its answer
    keep_found (project_view.OPS)   write the answer as an ordinary scenario

A search is started as a run is (commands.py), so it is the command that a person could type. What it found is in batch.json of its
folder in runs/ (core.find), and nowhere else.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from ..core import find
from ..core.compare_results.rows import keys_for
from ..core.editing.spec_edits import EditError
from ..core.saved import extra_run_files, runs
from ..core.settings.fitted_values import written_by
from ..data import key_text
from ..errors import ChoicegraphError, SpecError
from . import scenario_sheet
from .plain_names import plain_name
from .settings import change_of

if TYPE_CHECKING:
    from ..core.compare_results.results_screen import Board
    from ..core.result_tables.tables_shown import Panel
    from .plain_names import Words
    from .project_view import Workspace

MOST = 1000  # the rows of a table that the form offers
VALUES = ("count", "share", "sum", "mean", "min", "max")


def ask(ws: "Workspace", board: "Board", route: str, query: Mapping[str, str]) -> object:
    match route:
        case "start":
            return start(ws, board)
        case "search":
            return search(ws, query.get("name", ""))
    return None


# ---------------------------------------------------------------------------- the form
def start(ws: "Workspace", board: "Board") -> dict:
    """{numbers, tables, base: the run that a search starts from, why: there is none to start from, searches}."""
    loaded = ws._loaded()
    offers = scenario_sheet.Project(ws, loaded).offers()
    base, why = runs.default_name(loaded.decl), ""
    tables: list[dict] = []
    try:
        found = board.everyone(base)
        tables = [
            _table(loaded.words, panel, t.frame, keys_for(panel, [t]))
            for panel, t in found
            if 0 < t.frame.height <= MOST
        ]
    except (ChoicegraphError, OSError, ValueError) as exc:
        why = str(exc)
    return {
        "numbers": [
            {k: row[k] for k in ("id", "name", "base", "says")}
            for row in offers["constants"]
            if row["control"]["kind"] == "number"
        ],
        "skims": offers["skims"],
        "times": dict(loaded.decl.scaling.factors) if loaded.decl.scaling is not None else {},
        "scales": offers["scales"],
        "tables": [t for t in tables if t["values"]],
        "base": base,
        "why": why,
        "searches": searches(ws.root),
    }


def _table(words: "Words", panel: "Panel", frame, keys: Sequence[str]) -> dict:
    """A table with the parts of its rows' names, each with the values that it takes: {name, said, says, model, values, parts:
    [{said, choices: [{key, said, nest}]}], rows: [{at: which choice of each part, of: {a value: the number}}]}. The two ends of a bin are
    one part, as the lower one names it."""
    from .compare_results import plain_value

    s, step = panel.summary, panel.step or ""
    bins = s.kind == "bins"
    named = list(keys[:-1]) if bins else list(keys)
    values = [c for c in VALUES if c in frame.columns and c not in keys and frame[c].dtype.is_numeric()]
    usual = find.find_ask.usual_value(panel, values) if values else ""
    parts: list[dict] = [{"said": plain_name(k.rpartition(".")[2]), "choices": []} for k in named]
    if bins:
        parts[-1]["said"] = plain_name(str(s.value or "").partition("(")[0] or "Value")
    places: list[dict[str, int]] = [{} for _ in named]
    rows = []
    for row in frame.select([*keys, *values]).iter_rows(named=True):
        at = []
        for k, column in enumerate(named):
            text = key_text(row[column])
            if text not in places[k]:
                places[k][text] = len(places[k])
                last = k == len(named) - 1
                if bins and last:
                    said = _bin(row["lo"], row["hi"])
                else:
                    said = plain_value(
                        words,
                        row[column],
                        str(panel.text.get(row[column], row[column])) if last else str(row[column]),
                        column,
                        step,
                    )
                nest = str(panel.groups.get(row[column], "")) if last and not bins else ""
                parts[k]["choices"].append(
                    {"key": text, "said": said, "nest": nest, "nest_said": words.name(nest, step) if nest else ""}
                )
            at.append(places[k][text])
        rows.append({"at": at, "of": {v: row[v] for v in values}})
    return {
        "name": panel.name,
        "said": plain_name(panel.name),
        "says": words.steps.get(step) or words.tables.get(panel.name, ""),
        "model": panel.step is not None,
        "bins": bins,
        "values": sorted(values, key=lambda v: v != usual) if values else [],
        "parts": parts,
        "rows": rows,
    }


def _bin(low: float, high: float) -> str:
    return f"{low:g} and over" if high == float("inf") else f"{low:g} to {high:g}"


# ---------------------------------------------------------------------------- a search
def searches(root: str | Path) -> list[dict]:
    """The project's searches, the newest first."""
    out = []
    for folder in runs.run_folder(root, None).parent.glob("*"):
        if extra_run_files.is_batch(folder) and find.FIND in (about := (said := extra_run_files.read(folder))["about"]):
            out.append((str(said.get("started")), {"name": folder.name, **about[find.FIND]}))
    return [it for _, it in sorted(out, key=lambda o: o[0], reverse=True)]


def search(ws: "Workspace", name: str) -> dict:
    """A search as its file says it now, with going (whether it still runs), why it stopped without an end, the command, and kept: the
    scenarios that hold its answer. One that has just been started has no points yet."""
    folder = runs.run_folder(ws.root, name)
    mine = any(name in job.command.makes for job in ws.runner.jobs)  # the app started it last
    told = ws.runner.of(name) if mine else {}
    said = extra_run_files.read(folder) if name and extra_run_files.is_batch(folder) else {}
    asked = (said.get("about") or {}).get(find.FIND)
    if not told and asked is None:
        raise SpecError(f"there is no search {name}")
    status = told["status"] if told else runs.status(said)
    return {
        "name": name,
        "status": status,
        "going": bool(told["running"] if told else runs.going(said)),
        "why": (told.get("message") or said.get("message")) if status == "failed" else None,
        **(asked or {"points": [], "end": None}),
        "kept": [c.stem for c in sorted((ws.root / scenario_sheet.FOLDER).glob("*.yaml")) if find.kept_from(c) == name],
    }


def keep_found(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """The answer of a search as a scenario: {name: the search, scenario: what it is called}."""
    name = scenario_sheet._free(ws, args.get("scenario"))
    with ws._at_once():
        it = search(ws, str(args.get("name") or ""))
        best = (it["end"] or {}).get("best")
        if best is None:
            raise EditError("the search has no answer to keep")
        knob = find.find_ask.knob(ws._loaded().decl, it["knob"], find.skims_of(ws._loaded().decl))
        text = find.kept_text(knob, best["x"], it["until"], it["is"], it["name"])
        rel = f"{scenario_sheet.FOLDER}/{name}.yaml"
        return scenario_sheet._done(ws, [change_of(ws, rel, lambda _: text)], name=name)


def made_by(path: Path) -> dict | None:
    """The search that left a scenario, as its column on the sheet says it."""
    return {"kind": "search", "name": find.kept_from(path), "run": None} if written_by(path, find.MARK) else None
