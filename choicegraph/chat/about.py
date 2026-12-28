"""What a project is, for an AI chat: what a scenario can change, by the ids that write_scenario takes, and what is there."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from ..core.saved import runs
from ..core.settings import segments
from ..core.world.inputs import SAMPLE_OPTION
from ..errors import SpecError
from ..ui import scenario_sheet
from ..ui.scenario_sheet import COEFFICIENTS, CONSTANTS, SKIMS
from ..ui.words import plain_name

if TYPE_CHECKING:
    from ..ui.workspace import Workspace

MOST = 200  # names of one list: a long one costs the chat more than it tells
CANNOT = [
    "- The people, homes, jobs or prices of a zone (parking prices often stand there), a single road or transit line, or a formula: say so when the question needs one",
    "- The project itself: a scenario stands beside it. To change the project, the person uses `choicegraph ui` or edits its files",
]
NO_SEGMENTS = "none (the person can name some in segments.yaml). A table of results may still be by income or age"
EACH = 12  # the numbers of one coefficient that are listed one by one; of more, the range


def project(ws: "Workspace") -> str:
    """The constants, skims and models of the project, its scenarios, its segments and its runs."""
    loaded = ws._loaded()
    has = scenario_sheet.Project(ws, loaded)
    out = [f"A travel demand model of {len(loaded.ids)} steps, on this computer.", ""]
    out += ["Constants, which a scenario can change (id = value now: unit or meaning)"]
    out += _some([_constant(name, row) for name, row in has.constants.items()])
    if has.skims:
        out += [
            "",
            f"Skims, the times, distances and costs between places, which a scenario can read times a number ({SKIMS}/NAME; * is any text, | is or: {SKIMS}/A_*|B_X)",
            "A name is a start and an ending: A_, B_ + X, Y stands for A_X, A_Y, B_X and B_Y",
        ]
        out += _some(_by_ending([s for s in has.skims if s not in made(ws)]))
    out += ["", "Models with coefficients, which a scenario can change (ask `coefficients` for the numbers of one)"]
    out += _some([f"- {m}{_says(loaded.words.steps.get(m, ''))}" for m in has.models])
    out += ["", "Scenarios", *(_scenarios(ws) or ["none yet"])]
    out += ["", "Not to be changed here", *CANNOT]
    out += ["", "Segments, a part of the people that results can be of"]
    out += _some([f"- {name}{_says(s.description)}" for name, s in _segments(ws).items()]) or [NO_SEGMENTS]
    out += ["", "Runs", *([_run(r["name"], r["meta"]) for r in runs.list_runs(ws.root)] or ["none yet"])]
    return "\n".join(out)


def coefficients(ws: "Workspace", model: str) -> str:
    """The numbers of a model, each with the id that write_scenario takes."""
    loaded = ws._loaded()
    models = scenario_sheet.Project(ws, loaded).models
    if model not in models:
        raise SpecError(f"no model {model!r} with coefficients: about_project lists them")
    words = loaded.words
    out = [
        f"{model}{_says(words.steps.get(model, ''))}",
        f"A term adds its number, times what it is of, to the utility of an option. The ids start with {COEFFICIENTS}/{model}/",
        "",
    ]
    for one in scenario_sheet.numbers(ws, model)["coefficients"]:
        name, rows = one["name"], one["rows"]
        said = words.terms.get(f"{model}.{name}") or words.terms.get(name) or plain_name(name)
        whole = rows[0]
        line = f"- {whole['name']} = {whole['base']}: {said}"
        if len(rows) > 1 and len(rows) - 1 <= EACH:
            line += f" ({', '.join(r['name'][len(name) :] + ' ' + r['base'] for r in rows[1:])})"
        elif whole["n"] > 1:
            line += f" ({whole['n']} numbers)"
        out.append(line)
    return "\n".join([*out[:3], *_some(out[3:])])


def made(ws: "Workspace") -> set[str]:
    """The skims that a step of the run writes, which no scenario can change."""
    return {name for step in ws._loaded().graph.touched for where, name in step.writes if where == SKIMS}


def _segments(ws: "Workspace") -> dict[str, segments.Segment]:
    try:
        return segments.read(ws._loaded().decl.chain)
    except SpecError:  # it is being edited: the results say so once a segment is asked for
        return {}


# ---------------------------------------------------------------------- the runs
def run_of(ws: "Workspace", name: str) -> dict | None:
    """What a run's folder says of it, with its status; None where there is none."""
    folder = runs.run_folder(ws.root, name)
    return next((r["meta"] for r in runs.list_runs(ws.root) if r["name"] == name), None) if folder.is_dir() else None


def sample_of(meta: dict) -> str:
    """The households of a run as `--sample` takes them; "" for those that the project says."""
    given = (meta.get("options") or {}).get(SAMPLE_OPTION)
    return "" if given is None else str(given)


def households_of(meta: dict) -> str:
    rate = (meta.get("sample_rates") or {}).get("households", 1)
    return "all households" if rate == 1 else f"a sample of {100 * rate:.3g}% of the households"


def _run(name: str, meta: dict) -> str:
    of = f"the scenario {Path(str(meta['scenario'])).stem}" if meta.get("scenario") else "the project as it is"
    took = f", took {meta['seconds']:.0f} s" if meta.get("seconds") is not None else ""
    return f"- {name}: {of}, {meta['status']}, {households_of(meta)}, {str(meta.get('started') or '')[:10]}{took}"


# ---------------------------------------------------------------------- lines
def _constant(name: str, row: dict) -> str:
    return f"- {CONSTANTS}/{name} = {row['text']}{_says(row['note'] or row['about'] or plain_name(name))}"


def _scenarios(ws: "Workspace") -> list[str]:
    found = scenario_sheet.sheet(ws)
    out = []
    for column in found["columns"]:
        if column["kind"] != "scenario":
            continue
        cells = [(row, row["cells"][column["id"]]) for row in found["rows"] if column["id"] in row["cells"]]
        said = "; ".join(f"{row['id']} {_was(row)}now {cell['text']}" for row, cell in cells if _tells(row))
        others = sorted({row["part"] for row, _ in cells if not _tells(row)})
        start = f" It starts from {column['extends']}." if column["extends"] else ""
        also = f" It also changes: {', '.join(others)}." if others else ""
        out.append(f"- {column['name']}{_says(column['says'])}.{start} Changes: {said or 'no number'}.{also}")
    return _some(out)


def _tells(row: dict) -> bool:
    """Whether a row of the sheet is a number, and not a file of this computer."""
    return row["part"] in (CONSTANTS, COEFFICIENTS, SKIMS)


def _was(row: dict) -> str:
    return f"was {row['base']}, " if row["base"] else ""


def _says(words: str) -> str:
    words = " ".join(str(words or "").split())
    return f": {words.rstrip('.')}" if words else ""


def _some(lines: list[str]) -> list[str]:
    left = len(lines) - MOST
    return [*lines[:MOST], f"- and {left} more"] if left > 0 else lines


def _by_ending(names: list[str]) -> list[str]:
    """The names of skims in short: the starts that have the same endings share a line, as `WLK_LOC_WLK_, WLK_EXP_WLK_ + FAR, WAIT`."""
    ends: dict[str, list[str]] = {}
    for name in names:
        start, line, end = name.rpartition("_")
        ends.setdefault(start + line, []).append(end)
    starts: dict[tuple[str, ...], list[str]] = {}
    for start, its in ends.items():
        starts.setdefault(tuple(its), []).append(start)
    return [f"- {', '.join(s)} + {', '.join(e)}" if s != [""] else f"- {', '.join(e)}" for e, s in starts.items()]
