"""The pages of the app that a chat can open, by the names that the chat uses, and the address of each.

`find` turns what a person asked for, in their words, into an address of the app (placeFromHash in ui/static/app.js lists them). It
refuses what the project does not have, as the chat can't see the page and would say that it is there. The maps of a run are in
maps.py.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import quote, urlencode

from ..core.estimation import estimation_file
from ..core.saved import seeds
from ..core.settings import calibration
from ..errors import SpecError
from ..ui import find as goal_seek
from . import change_log_in_words, project_summary, results, validation_in_words
from .maps import _meant, _none, _some

if TYPE_CHECKING:
    from ..ui.compare_results import Dashboard
    from ..ui.project_view import Workspace

# a part of a model's page -> what the app calls it (the tabs in ui/static/step.js)
PARTS = {
    "table": "Utility",
    "availability": "Availability",
    "prepare": "Prepared columns",
    "attributes": "Attributes",
    "alternatives": "Alternatives",
    "nests": "Nests",
    "settings": "Settings",
}
# the tabs of an estimation (static/estimate.js) -> what the app calls them
FITS = {"setup": "Set-up", "specifications": "Specifications", "result": "Result"}
# how the page of the results shows its numbers -> what the app calls it (VIEWS in ui/static/compare-state.js)
LOOKS = {"change": "Change", "values": "Values", "table": "Table"}
SAME = {
    "utility": "table",
    "utilities": "table",
    "coefficients": "table",
    "terms": "table",
    "set_up": "setup",
    "prepared_columns": "prepare",
}


@dataclass(frozen=True)
class Page:
    """says: where it is in the app, in the app's own words. at: its address, with no #. named: what `named` picks on it; "" where
    it takes none. have: what there is to pick from."""

    says: str
    at: str
    named: str = ""
    have: Callable[["Workspace"], Sequence[str]] | None = None


def _calibrations(ws: "Workspace") -> Sequence[str]:
    return calibration.names(ws._loaded().decl.chain)


def _estimations(ws: "Workspace") -> Sequence[str]:
    return estimation_file.names(ws._loaded().decl.chain)


def _goals(ws: "Workspace") -> Sequence[str]:
    return [one["name"] for one in goal_seek.searches(ws.root)]


def _tables(ws: "Workspace") -> Sequence[str]:
    return list(ws._loaded().declarations.entities)


def _ids(ws: "Workspace") -> Sequence[str]:
    return [step["id"] for step in ws.steps()["steps"]]


LOG = "change_log"
PROJECT = {
    "input_tables": Page("Project › Input tables, the files of households, persons and zones", "project/data"),
    "skims": Page("Project › Skims, their files and factors", "project/skims"),
    "map_layers": Page("Project › Map layers, the shapes of the zones and the network", "project/maps"),
    "constants": Page("Project › Constants and options", "project/constants"),
    "columns": Page("Project › Tables and columns, with types and codes", "project/tables", "table", _tables),
    "choice_simulation": Page("Project › Choice simulation, the method and the seed", "project/simulation"),
    "run_size": Page("Project › Run size and speed: households, memory, cores", "project/size"),
    "saved_outputs": Page("Project › Saved outputs, what a run keeps", "project/keep"),
    "disk_space": Page("Project › Disk space, what runs take", "project/disk"),
    "connect_to_ai": Page("Project › Connect to AI: the setup of an AI assistant, and what it may read", "project/ai"),
    "settings_files": Page("Project › Settings files", "project/files"),
    LOG: Page("Project › Change log: who changed which setting, when, and going back", "project/log"),
}
OTHER = {
    "run_order": Page("Models › Arrange, the order of the run", "run:"),
    "add_step": Page("Models › Add a step", "add:"),
    "scenarios": Page("Scenarios, side by side, and the uncertainty studies", "scenarios"),
    "goal_seek": Page("Scenarios › Goal seek, the value that meets a goal", "scenarios/find", "goal seek", _goals),
    "run": Page("Run › Run the model, which starts runs and shows the steps as a graph", "run", "step", _ids),
    "calibrate": Page("Run › Calibrate it, which starts a calibration", "run/calibrate", "calibration", _calibrations),
    "estimate": Page("Run › Estimate it, the list of estimations", "run/estimate"),
    "validate": Page("Run › Validate it", "run/validate"),
    "set_up_calibration": Page("the page that sets up a calibration", "calibration", "calibration", _calibrations),
    "set_up_estimation": Page("the page that sets up an estimation", "estimation", "estimation", _estimations),
    "set_up_validation": Page("the page that sets up the validation", "validation"),
    "new_summary": Page("the page that adds a summary table of your own", "summary"),
}
NOT_YET = {
    "validated": "it was not compared with observed data yet. The page validate does that",
    "calibration": "it is not the run of a calibration",
}
# of a run beside the one that it is read against -> what it is, and its `show` in the address (ui/static/compare-state.js)
VIEWS = {
    "results": ("the results", ""),
    "alternatives": ("the alternatives that people could choose", "could"),
    "shadow_pricing": ("the shadow pricing: whether it settled, and how near each zone came to its target", "shadow"),
    "validation": ("the validation: the run beside what was observed", "validation"),
    "calibration_report": ("the calibration: how near it came to its targets", "calibration"),
    "who_gains": ("who gains", "gains"),
    "effect_of_each_change": ("the effect of each change", "parts"),
    "run_details": ("the run details: times, memory and settings", "how"),
}
MODEL, RESULTS, HOUSEHOLD, WHOLE = "model", "results", "explain_household", "explain_model"
ESTIMATION = "set_up_estimation"
BESIDES = {
    "the",
    "a",
    "model",
    "models",
    "step",
    "table",
    "view",
    "page",
    "results",
}  # words around a name, and no part of it
NAMES = (MODEL, *PROJECT, *OTHER, *VIEWS, HOUSEHOLD, WHOLE)


def plain(name: str) -> str:
    """A page or a part as a person may say it, by its name here: Shadow pricing is shadow_pricing."""
    return "_".join(name.casefold().replace("-", " ").replace("_", " ").split())


def part_of(name: str) -> str:
    """table view, Utility and the like: table."""
    short = plain(name).removesuffix("_view").removesuffix("_tab")
    return SAME.get(short, short)


def find(
    dashboard: "Dashboard", page: str, named: str = "", run: str = "", part: str = "", against: str = ""
) -> tuple[str, str]:
    """The address of a page after the app's own, and where that is, for the chat. run: of the pages that are of one; the others
    are of the project, whichever run was talked about. against: the run that it stands beside, where one was named."""
    ws, page, part = dashboard.workspace, plain(page), part_of(part)
    if page not in NAMES:
        raise SpecError(f"no page {page!r} in the app; there are {', '.join(NAMES)}")
    if page == "estimate" and named:  # the list has no page of one: that is where it is set up, fitted and read
        page = ESTIMATION
    if part and page not in (MODEL, RESULTS, ESTIMATION):
        raise SpecError(f"part is for the pages {MODEL}, {RESULTS} and {ESTIMATION}: leave it out")
    if part and page == ESTIMATION and not (named and part in FITS):
        raise SpecError(f"say in named which estimation, and in part one of {', '.join(FITS)}")
    if page == MODEL:
        return _model(ws, named, part)
    if page in VIEWS:
        return _view(dashboard, page, named, run, part, against)
    if page in (HOUSEHOLD, WHOLE):
        return _explain(ws, page, named, run)
    its = {**PROJECT, **OTHER}[page]
    if page == LOG and named:
        return (
            f"#{its.at}/{_part(' '.join(change_log_in_words.words_of(named)))}",
            f", on {its.says}, at the changes of {named}",
        )
    if not named:
        return f"#{its.at}", f", on {its.says}"
    if its.have is None:
        raise SpecError(f"the page {page} shows everything of its kind at once: leave named out")
    have = its.have(ws)
    if not have:
        raise SpecError(f"the project has no {its.named} yet: leave named out")
    picked = _one(named, have, its.named)
    tab, called = (f"?tab={part}", f", at its tab {FITS[part]}") if part else ("", "")
    return f"#{its.at}/{_part(picked)}{tab}", f", on {its.says}, at {_short(picked)}{called}"


def run_of(dashboard: "Dashboard", page: str, named: str) -> str:
    """The run of a page that is of one alone, where the chat names none: the one that is validated, or that the calibration in named
    made; "" for other pages."""
    if page == "validation":
        return validation_in_words.run_of(dashboard)
    if page == "calibration_report" and named:
        return _one(named, _calibrations(dashboard.workspace) or [named], "calibration")
    return ""


def _model(ws: "Workspace", named: str, part: str) -> tuple[str, str]:
    """A step of the run, or a loop, with its coefficients, its settings or another part."""
    if part and part not in PARTS:
        raise SpecError(f"no part {part!r} of a model: {', '.join(PARTS)}")
    if not named:
        raise SpecError("say in named which model: about_project lists those with coefficients")
    steps = ws.steps()
    kinds = {step["id"]: step["kind"] for step in steps["steps"]}
    loops = [f"loop:{loop['name']}" for loop in steps["loops"]]
    picked = _one(named, [*kinds, *loops], "model or step")
    if picked in loops:
        return f"#{_part(picked)}", f", on the loop {picked.removeprefix('loop:')} and its limits"
    where = f", on the page of {_short(picked)}"
    if not part:
        return f"#{_part(picked)}", where
    if kinds[picked] != "model":
        raise SpecError(f"{_short(picked)} is no choice model, so it has no parts: leave part out")
    return f"#{_part(picked)}?tab={part}", f"{where}, at its tab {PARTS[part]} where it has one"


def _view(dashboard: "Dashboard", page: str, named: str, run: str, part: str, against: str) -> tuple[str, str]:
    says, show = VIEWS[page]
    if part and part not in LOOKS:
        raise SpecError(f"no part {part!r} of the results: {', '.join(LOOKS)}")
    if not run:
        raise SpecError(f"the page {page} is of a run: say which one")
    base = results.base_of(dashboard, run, against)
    beside = "" if run == base else run
    if page in ("who_gains", "effect_of_each_change") and not beside:
        raise SpecError(f"{run} stands beside no other run, so it has no page {page}: give the run of a scenario")
    # the app shows such a page only where the runs have what it needs, and goes to the results without a word (results.js)
    have = {its["name"]: its for its in dashboard.runs()}
    if page == "who_gains" and not have[base]["benefits"]:
        raise SpecError(
            f"the app has no page {page} for {run}: {base} does not say what a day is worth. who_gains says why"
        )
    its = have[run]
    if page == "effect_of_each_change" and not (its["scenario"] and its["apart"] and its["kind"] == results.RUN):
        raise SpecError(
            f"{run} is no run with one seed of a scenario that changes several things, so it has no page {page}"
        )
    if page in ("validation", "calibration_report"):  # of a run alone
        key = "validated" if page == "validation" else "calibration"
        saved: dict = next((r for r in dashboard.workspace.runs()["runs"] if r["name"] == run), {})
        if not saved.get(key):
            raise SpecError(f"{run} has no page {page}: " + NOT_YET[key])
        base, beside = run, ""
    state = {"base": base, "runs": beside, "show": show, "view": part if part != "change" else ""}
    if show in ("could", "gains", "parts"):
        state["of"] = beside
    where = f", on {says} of {run}" + (f" beside {base}" if beside else "")
    if part:
        where += f", as {LOOKS[part]}"
    if named and page == "validation":
        picked = _one(named, validation_in_words.measures(dashboard), "measure of the validation")
        state["measure"] = picked
        where += f", at {picked}"
    elif named and page == "calibration_report" and _one(named, [run], "calibration"):
        pass  # it is the run itself
    elif named:
        if page not in (RESULTS, "alternatives", "effect_of_each_change", "shadow_pricing"):
            raise SpecError(f"the page {page} is of the whole run: leave named out")
        view = dashboard.view(base, [beside] if beside else [], {})
        state["open"] = _one(named, [p["name"] for p in view["panels"]], "table")
        if show in ("could", "shadow") and (why := view["tabs"].get(state["open"], {}).get(show)):
            raise SpecError(f"{says} of {state['open']} can't be shown: {why}")
        where += f", at {state['open']}"
    return "#results?" + urlencode({k: v for k, v in state.items() if v}), where


def _explain(ws: "Workspace", page: str, named: str, run: str) -> tuple[str, str]:
    """One household by the number that the person gave, or the choices of everybody in one model. Nothing of the household is read
    here: whether the run has it, the app says to the person and not to the chat."""
    meta = project_summary.run_of(ws, run) if run else None
    if run:
        if meta is None or not project_summary.has_results(meta):
            have = [name for name, its in project_summary.saved(ws).items() if project_summary.has_results(its)]
            raise SpecError(f"no finished run {run!r}: {', '.join(have) or 'there is none yet'}")
    of = f" of {run}" if run else " of the newest run"
    if run and meta and "seeds" in meta:
        run = f"{run}/{seeds.PREFIX}{meta['done'][0]}"  # one seed is a run with households of its own
    if page == WHOLE:
        models = [step["label"] for step in ws.steps()["steps"] if step["kind"] == "model"]
        model = _one(named, models, "model") if named else ""
        at = "/".join(filter(None, ("explain", _part(run or "-"), "model", _part(model))))
        return f"#{at}", f", on Explain › A whole model{f', {model},' if model else ''}{of}"
    if not named:
        return "#" + "/".join(filter(None, ("explain", _part(run)))), f", on Explain › One household{of}, the first one"
    if not named.isdecimal():
        raise SpecError("a household goes by its number: ask the person for it, or leave named out for the first one")
    if not run:
        raise SpecError("say of which run the household is")
    return (
        f"#explain/{_part(run)}/{int(named)}",
        f", on Explain › One household{of}, the one with the number that the person gave. The app tells them if the run has none",
    )


def _one(asked: str, have: Sequence[str], what: str) -> str:
    """The one of these names that a person means. A step goes by its name with its package or without."""
    shorts = [_short(name) for name in have]
    for names in (have, shorts):
        if (same := [k for k, name in enumerate(names) if name.casefold() == asked.casefold()]) and len(same) == 1:
            return have[same[0]]
    words = [name.replace("_", " ") for name in shorts]
    said = asked.replace("_", " ")
    less = " ".join(w for w in said.split() if w.casefold() not in BESIDES)  # the tour mode choice model
    near = _meant(said, words) or _meant(less, words) or _none(said, words, what)
    if len(near) > 1:
        raise SpecError(f"{asked!r} could be {len(near)} of them: {_some(have[k] for k in near)}. Ask the person which")
    return have[near[0]]


def _short(name: str) -> str:
    return name.removeprefix("loop:").rpartition(".")[2]


def _part(text: str) -> str:
    return quote(text, safe="")
