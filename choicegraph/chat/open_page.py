"""The page of the app that the person looks at, for an AI chat that guides them: what it is, what is picked on it, what choicegraph
found wrong there, and what the app's Help says of it.

The tab says its address to the app's server, which is on the same computer (ui/open_tabs.py). `told` turns that into words, and says
nothing that the limits of a chat hold back: a household, a zone or a place on a map is open, never which. The one household on the
screen is another matter where the person shares it (household_in_words.py).
"""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, unquote

from .. import ui
from ..core.settings import scenarios, segments
from ..core.settings.ai_chat import SHARED
from ..errors import ChoicegraphError
from . import app_pages, privacy_limits, project_summary, validation_in_words

if TYPE_CHECKING:
    from ..ui.households import Households

TOPICS = Path(ui.__file__).parent / "static" / "help-topics.js"
NOTHING = (
    "The person has no page of this project open in the app. open_app opens one: offer it, or ask what they look at. "
    "An app that runs an older version, or another project, does not say."
)
ANSWER, QUESTION = 1500, 200  # characters of a note in the corner of the app, and of the question over it
NOTE = 160  # characters of a note beside what the chat points at
PROBLEMS = 5  # of one page that are told
# the screens that open_app has no name for -> what the app calls them
SCREENS = {
    "models/loop": "Models › a loop of the run",
    "results/map": "Results › Map, where the runs differ by where people live",
    "results/roads": "Results › the map of the roads, or of the transit lines",
    "estimation/terms": "the terms of a model as a specification of an estimation has them",
    "against": "the comparison with an ActivitySim run",
}
# the screens whose numbers the chat can have -> how
ASK = {
    "results": "results, with the run and the table that is open",
    "results/gains": "who_gains, with the run",
    "results/parts": "what_did_what, with the run",
    "results/roads": "network_map, with the run",
    "results/map": "results, which has the totals and not the areas",
    "scenarios": "about_project for what a scenario can change",
    "run": "run_status, with a run",
    "run/calibrate": "what_may_move and calibrate, with the calibration",
    "calibration": "what_may_move, with the calibration",
    "estimation": "estimate and compare_tries, with the estimation",
    "run/validate": "validation",
    "validation": "validation. Of limits that are not set yet, ask the person before you tell how near the model is",
    "results/validation": "validation, with the measure that they ask about, or for all",
    "results/calibration": "calibrate, with the calibration",
}


@functools.cache
def topics() -> tuple[dict, ...]:
    """What the app's Help has (scripts/update_help.py writes one topic on a line)."""
    lines = (line.strip().rstrip(",") for line in TOPICS.read_text(encoding="utf-8").splitlines())
    return tuple(json.loads(line) for line in lines if line.startswith("{"))


def told(households: "Households", page: dict, home: str = "", why_not: str = "") -> str:
    """page: as OpenTabs.front has it. home: the household on the screen in words, where the person shares it; why_not: what keeps a
    permission of project.yaml from counting."""
    at = page["at"]
    head, _, query = page["place"].partition("?")
    picks = _Picks(households, [unquote(part) for part in head.split("/")], dict(parse_qsl(query)))
    out = [f"The person has this page of the app open: {picks.screen(at)}"]
    if not page["shown"]:
        out[0] += " (behind another window now)"
    if page["writes"]:
        out.append("Something that they write there is not saved yet.")
    out += picks.picked(at)
    if home:
        out += ["", home]
    elif at == "explain":
        out.append(
            "One household is open there, or a list of them. Which one, and what it did, is not shown, to protect privacy. "
            + (
                why_not
                or "Tell the person: where the households are simulated and may be told of, they can write "
                f"{SHARED} in project.yaml. That is theirs to decide: never write it for them unasked."
            )
        )
    of_app = [t for t in topics() if not t["docs"].startswith("ai-chat")]
    if helps := [t for t in of_app if at in t["at"]] or [t for t in of_app if at.partition("/")[0] in t["at"]]:
        out += ["", "What the app's Help says of this page, which is what the person can do there:"]
        out += [f"- {t['name']}: {' '.join(t['says'])}" for t in helps]
    if ask := ASK.get(at) or (picks.model and f"coefficients, with the model {picks.model}"):
        out += ["", f"For the numbers behind it: {ask}."]
    return "\n".join(out)


def of_few(page: dict, simulated: bool) -> bool:
    """Whether the page shows single households, zones or roads by name, so that even what is on it is not told."""
    return page["at"] in ("results/map", "results/roads") or page["at"] == "explain" and not simulated


def run_of(page: dict) -> str:
    """The run that the page is of, "" where it is of none: of several the one that stands beside the base."""
    head, _, rest = page["place"].partition("?")
    first, run, *_ = [*(unquote(part) for part in head.split("/")), "", ""]
    if first == "explain":
        return "" if run == "-" else run
    query = dict(parse_qsl(rest))
    beside = [name for name in query.get("runs", "").split(",") if name]
    return (
        (beside or [query.get("base", "")])[0] if first == "results" else query.get("of", "") if first == "run" else ""
    )


def person(page: dict) -> int:
    """Whose day is open of the household, by the number of the person; 0: everyone's."""
    parts = [*page["place"].partition("?")[0].split("/"), "", "", ""]
    return int(parts[3]) if parts[0] == "explain" and parts[3].isdecimal() else 0


def household(page: dict) -> tuple[str, int, str] | None:
    """The run, the number and the open choice of the household that is on the screen; None on any other page."""
    parts = [*(unquote(part) for part in page["place"].partition("?")[0].split("/")), "", "", "", ""]
    if page["at"] != "explain" or parts[0] != "explain" or not parts[2].isdecimal():
        return None
    return parts[1], int(parts[2]), parts[4]


class _Picks:
    """What an address has picked, each told only where the project has it."""

    def __init__(self, households: "Households", parts: Sequence[str], query: dict[str, str]) -> None:
        self.dashboard = households.dashboard
        self.ws, self.parts, self.query = households.workspace, [*parts, "", "", "", ""], query
        self.model = ""  # a choice model whose page is open
        self.step: dict | None = None
        if parts[0] not in ("results", "explain", "project"):
            name = parts[0].partition("|")[0]
            self.step = next((s for s in self.ws.steps()["steps"] if s["id"] == name), None)
            if self.step and self.step["kind"] == "model":
                self.model = self.step["label"]

    def screen(self, at: str) -> str:
        """The page in the app's words, with the name that open_app has for it."""
        first, _, rest = at.partition("/")
        if self.step and first == "models":
            part = app_pages.PARTS.get(rest, "")
            tab = f", at its tab {part}" if self.model and part else ""
            return f"Models › {self.step['label']}{tab}"
        if at in SCREENS:
            return SCREENS[at]
        for name, its in {**app_pages.PROJECT, **app_pages.OTHER}.items():
            if at == {"run:": "models/arrange", "add:": "models/add"}.get(its.at, its.at):
                return f"{its.says} ({name})"
        for name, (says, show) in app_pages.VIEWS.items():
            if first == "results" and rest == show:
                return f"Results › {says.removeprefix('the ')} ({name})" if show else self._table()
        if first == "explain":
            return "Explain › A whole model (explain_model)" if rest else "Explain › One household (explain_household)"
        return first.capitalize()

    def _table(self) -> str:
        table = self.query.get("open", "")
        look = app_pages.LOOKS.get(self.query.get("view", ""), "")
        its = table if re.fullmatch(r"\w{1,80}", table) else "Overview"
        return f"Results › {its}{f', as {look}' if look else ''} (results)"

    def picked(self, at: str) -> list[str]:
        first, parts, query, out = at.partition("/")[0], self.parts, self.query, []
        if self.step and first == "models":
            out += [says] if (says := self.ws._loaded().words.steps.get(self.step["label"], "")) else []
            its = self.ws.step(self.step["id"], parts[0].partition("|")[2] or None)
            out += _problems([str(p) for p in its.get("problems") or ()])
        elif first == "results":
            out += self._runs(query.get("base", ""), query.get("runs", ""))
            if at == "results/validation" and query.get("measure") in validation_in_words.measures(self.dashboard):
                out.append(f"The measure that was opened last: {query['measure']}")
            out += ["A place, a road or a row is picked there, which the chat is not told."] if "pick" in query else []
        elif first == "explain":
            out += self._runs(parts[1].partition("/")[0], "")
            if at == "explain/model" and parts[3] in {s["label"] for s in self.ws.steps()["steps"]}:
                out.append(f"The model: {parts[3]}")
        elif first in ("calibration", "estimation") or at == "run/calibrate":
            name = parts[2] if at == "run/calibrate" else parts[1]
            have = app_pages._estimations(self.ws) if first == "estimation" else app_pages._calibrations(self.ws)
            out += [f"The {'estimation' if first == 'estimation' else 'calibration'}: {name}"] if name in have else []
            if (tab := app_pages.FITS.get(query.get("tab", ""))) and name in have:
                out.append(f"Its tab: {tab}")
        elif at == "project/tables" and parts[2] in self.ws._loaded().declarations.entities:
            out.append(f"The table: {parts[2]}")
        elif at == "scenarios":
            out.append(f"Scenarios on it: {', '.join(scenarios.names(self.ws._loaded().decl.chain)) or 'none yet'}")
        elif at == "run":
            out += self._runs(query.get("of", ""), "")
        if at in ("scenarios", "run", "project"):
            out += _problems([str(p["text"]) for p in self.ws.project().get("problems") or ()])
        return [*out, *self._filters()]

    def _runs(self, base: str, others: str) -> list[str]:
        have = project_summary.saved(self.ws)
        beside = [run for run in others.split(",") if run.partition("/")[0] in have]
        if base.partition("/")[0] not in have:
            return [f"Runs: {', '.join(beside)}"] if beside else []
        return [f"Run: {base}" + (f", beside it {', '.join(beside)}" if beside else "")]

    def _filters(self) -> list[str]:
        """Of whom alone the page is: in its words where a group of the chat could go by them."""
        filters = {k[2:]: v for k, v in self.query.items() if k.startswith("f.") and v.strip()}
        if not filters:
            return []
        try:
            privacy_limits.columns(self.ws._loaded().declarations, "on the page", segments.Segment("page", filters))
        except ChoicegraphError:
            return ["It is filtered to a group that the chat is not told of, to protect privacy."]
        return [f"It is filtered to {' and '.join(f'{t}: {v}' for t, v in filters.items())}"]


def _problems(found: Sequence[str]) -> list[str]:
    if not found:
        return []
    more = [f"- and {len(found) - PROBLEMS} more, which the app lists"] if len(found) > PROBLEMS else []
    return ["choicegraph found, and the page shows:", *(f"- {text}" for text in found[:PROBLEMS]), *more]
