"""What a project is, for an AI chat: what a scenario can change, by the ids that write_scenario takes, and what is there."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .._closest_name import closest
from ..core.choices.models import specs_of
from ..core.packages.declarations import HOUSEHOLDS, PERSONS
from ..core.saved import runs, seeds
from ..core.settings import segments
from ..core.steps.step_checks import BAD_SPEC
from ..core.world.inputs import SAMPLE_OPTION
from ..errors import SpecError
from ..ui import proposed_edits, scenario_sheet
from ..ui.plain_names import plain_name
from ..ui.scenario_sheet import COEFFICIENTS, CONSTANTS, SKIMS, STEPS
from . import privacy_limits

if TYPE_CHECKING:
    from ..ui.project_view import Workspace

MOST = 200  # names of one list: a long one costs the chat more than it tells
CANNOT = [
    "- The people, homes, jobs or prices of a zone (parking prices often stand there), or a single road or transit line: say so when the question needs one",
    "- The project itself: a scenario stands beside it. To change the project, the person uses `choicegraph ui` or edits its files. A term of a utility can be proposed there with propose_edit, and the person decides",
]
NO_WHO_GAINS = "- Who gains in money or minutes (who_gains): it needs method: eet in project.yaml and both runs made again, and this project's method is {}"
NO_SEGMENTS = "none (name_group makes one). A table of results may still be by income or age"
CODES = 12  # of a column, the codes that are told with their meaning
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
        changed = [s for s in has.skims if s not in made(ws)]
        out += _some(_by_ending(changed))
        if called := _called(ws, changed):
            out += ["", "What the models' specs call some of them, by the id that changes all of them", *_some(called)]
    out += ["", "Models with coefficients, which a scenario can change (ask `coefficients` for the values of one)"]
    out += _some([f"- {m}{_says(loaded.words.steps.get(m, ''))}" for m in has.models])
    out += ["", "Scenarios", *(_scenarios(ws) or ["none yet"])]
    out += ["", "Not to be changed here", *CANNOT]
    if loaded.decl.method != "eet":
        out.append(NO_WHO_GAINS.format(loaded.decl.method))
    out += ["", "Segments, a part of the people that results can be of, and that a change can be for alone (its group)"]
    out += _some([_segment(ws, name, s) for name, s in _segments(ws).items()]) or [NO_SEGMENTS]
    out += ["", "What is known of people before a run, for name_group"]
    out += [f"- {table}: {', '.join(its)}" for table in (PERSONS, HOUSEHOLDS) if (its := _known(ws, table))]
    out += ["", "Runs", *([_run(name, meta) for name, meta in saved(ws).items()] or ["none yet"])]
    return "\n".join(out)


def _called(ws: "Workspace", skims: list[str]) -> list[str]:
    """The skims that a spec's `labels:` name, whole or by their end: `fare: [FAR]` says that *_FAR are fares."""
    found: dict[str, dict[str, None]] = {}  # label -> the patterns of its skims, in the specs' order
    for package in ws._loaded().declarations.packages.values():
        for step in package.models:
            try:
                specs = specs_of(step.load())
            except BAD_SPEC:  # it is being edited
                continue
            for label, names in (item for spec in specs for item in getattr(spec, "labels", {}).items()):
                for name in names:
                    if name in skims:
                        found.setdefault(label, {})[name] = None
                    if any(s.endswith(f"_{name}") for s in skims):
                        found.setdefault(label, {})[f"*_{name}"] = None
    return [f"- {label}: {SKIMS}/{'|'.join(its)}" for label, its in found.items()]


def _segment(ws: "Workspace", name: str, segment: segments.Segment) -> str:
    what = " and ".join(segment.filters.values())
    try:
        privacy_limits.columns(ws._loaded().declarations, name, segment)
        cannot = ""
    except privacy_limits.Withheld:
        cannot = ": not for this chat, as it goes by an id or a zone"
    except SpecError:  # it is being edited
        cannot = ""
    return f"- {name}{_says(segment.description)} ({what}){cannot}"


def _known(ws: "Workspace", table: str) -> list[str]:
    """The columns of the inputs of a table, each with its unit or its codes."""
    loaded = ws._loaded()
    entity = loaded.declarations.entities.get(table)
    if entity is None:
        return []
    chosen = {name for step in loaded.graph.touched for where, name in step.writes if where in (table, "*")}
    out = []
    typed = any(
        column.type for column in entity.attrs.values()
    )  # the inputs' columns are, where a project says types at all
    for name, column in entity.attrs.items():
        if name in chosen or column.draw is not None or typed and not column.type:
            continue
        if (
            name == entity.key
            or privacy_limits.PLACES.search(name)
            or loaded.declarations.link(table, name) is not None
        ):
            continue  # an id or a zone, which no group of the chat goes by
        codes = [f"{code} {means}".strip() for code, means in column.codes.items()]
        more = [f"and {len(codes) - CODES} more"] if len(codes) > CODES else []
        says = "; ".join([*codes[:CODES], *more]) or column.unit or loaded.words.columns.get(f"{table}.{name}", "")
        out.append(name + (f" ({says})" if says else ""))
    return out[:MOST]


def coefficients(ws: "Workspace", model: str) -> str:
    """The numbers of a model, each with the id that write_scenario takes."""
    loaded = ws._loaded()
    models = scenario_sheet.Project(ws, loaded).models
    if model not in models:
        raise SpecError(f"no model {model!r} with coefficients{closest(model, models)}: about_project lists them")
    words = loaded.words
    out = [
        f"{model}{_says(words.steps.get(model, ''))}",
        f"A term adds its coefficient, times what it is of, to the utility of an alternative. The ids start with {COEFFICIENTS}/{model}/",
        "",
    ]
    head = len(out)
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
    return "\n".join([*out[:head], *_some(out[head:]), *_terms(ws, models[model][1])])


def _terms(ws: "Workspace", step: str) -> list[str]:
    """The terms of the model's utility by number, for propose_edit."""
    terms, alternatives = proposed_edits.terms_of(ws, step)
    if not terms:
        return []
    out = ["", "The terms of the utility, which propose_edit takes by number (p. is a coefficient)"]
    out += _some([f"{n}{'' if on else ' (switched off)'}{_says(called)}: {text}" for n, text, called, on in terms])
    return [*out, *([f"The alternatives: {', '.join(alternatives)}"] if alternatives else [])]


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
    """What a run's folder says of it, as `saved` has it; None where there is none."""
    return saved(ws).get(name) if runs.run_folder(ws.root, name).is_dir() else None


def saved(ws: "Workspace") -> dict[str, dict]:
    """The runs of the project, by name: what each run.json says, with its status. Of a run with several seeds, what its first
    seed says of the households and the flow, with `seeds`: those that were asked for, `done`: those that finished, and
    `seed`: the first of them."""
    out = {}
    for row in runs.list_runs(ws.root):
        meta = row["meta"]
        if "seeds" in meta:
            folder = runs.run_folder(ws.root, row["name"])
            done = list(seeds.finished(folder))
            first = next(iter(seeds.run_metas(folder).values()), {})
            meta = {**first, **{k: meta.get(k) for k in ("scenario", "started", "seconds", "seeds", "status")}}
            meta |= {"done": done, "seed": meta["seeds"][0]}
        out[row["name"]] = meta
    return out


def has_results(meta: dict) -> bool:
    """Whether a run, or a seed of it, finished."""
    return bool(meta["done"]) if "done" in meta else meta["status"] == "finished"


def sample_of(meta: dict) -> str:
    """The households of a run as `--sample` takes them; "" for those that the project says."""
    given = (meta.get("options") or {}).get(SAMPLE_OPTION)
    return "" if given is None else str(given)


def households_of(meta: dict) -> str:
    rate = (meta.get("sample_rates") or {}).get("households", 1)
    return "all households" if rate == 1 else f"a sample of {100 * rate:.3g}% of the households"


def _run(name: str, meta: dict) -> str:
    of = f"the scenario {runs.scenario_name(meta)}" if meta.get("scenario") else "the project as it is"
    took = f", took {meta['seconds']:.0f} s" if meta.get("seconds") is not None else ""
    return f"- {name}: {of}, {meta['status']}, {households_of(meta)}, {str(meta.get('started') or '')[:10]}{took}"


# ---------------------------------------------------------------------- lines
def _constant(name: str, row: dict) -> str:
    listed = " (a list, changed in a scenario's file)" if isinstance(row["value"], list) else ""
    return f"- {CONSTANTS}/{name} = {row['text']}{listed}{_says(row['note'] or row['about'] or plain_name(name))}"


def _scenarios(ws: "Workspace") -> list[str]:
    found = scenario_sheet.sheet(ws)
    out = []
    for column in found["columns"]:
        if column["kind"] != "scenario":
            continue
        cells = [(row, row["cells"][column["id"]]) for row in found["rows"] if column["id"] in row["cells"]]
        said = "; ".join(
            f"{_id(row)} {_was(row)}now {cell['text'] or 'the values of its own file'}"
            for row, cell in cells
            if _tells(row)
        )
        others = sorted(
            {
                f"how the shadow prices of {row['name']} are found ({', '.join(filter(None, (cell['text'], cell['holds'])))})"
                if row["part"] == STEPS
                else row["part"]
                for row, cell in cells
                if not _tells(row)
            }
        )
        start = f" It starts from {column['extends']}." if column["extends"] else ""
        also = f" It also changes: {', '.join(others)}." if others else ""
        out.append(f"- {column['name']}{_says(column['says'])}.{start} Changes: {said or 'no number'}.{also}")
    return _some(out)


def _tells(row: dict) -> bool:
    """Whether a row of the sheet is a number, and not a file of this computer."""
    return row["part"] in (CONSTANTS, COEFFICIENTS, SKIMS)


def _id(row: dict) -> str:
    """What the row is of, and the group that it is for alone."""
    group = row.get("group")
    return f"{row['id'].removesuffix(f'@{group}')} for {group} alone" if group else row["id"]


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
