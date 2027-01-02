"""What is behind the tools of `choicegraph mcp`, one method each. Every answer is a text for a language model to read."""

from __future__ import annotations

import re
import time
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePath
from urllib.parse import quote

from .._closest_name import closest
from ..core.change_by_part import Split
from ..core.editing import change_log
from ..core.saved import runs, seeds
from ..core.saved.seeds import FEWEST
from ..core.settings import scenarios
from ..core.settings.ai_chat import SHARED
from ..core.settings.project_settings import ProjectDecl
from ..errors import ChoicegraphError, SpecError
from ..ui import proposed_edits, scenario_sheet
from ..ui.commands import BASE, free_name
from ..ui.compare_results import Dashboard
from ..ui.households import Households
from ..ui.network import Roads
from ..ui.project_view import Workspace, shorter
from . import (
    app_pages,
    before_fitting,
    calibrate_and_estimate,
    change_by_part,
    change_log_in_words,
    household_in_words,
    maps,
    network,
    new_scenario,
    note_figure,
    open_app,
    open_page,
    privacy_limits,
    project_summary,
    proposal_in_words,
    results,
    shared_surveys,
    since_asked,
    validation_in_words,
    who_gains,
    who_is_shown,
)
from .results import Told

WAIT = 25.0  # seconds that run_scenario and run_status wait for a run to end: a chat gives a tool about a minute
LOOK = 0.25  # seconds between two looks at a run
MOST_SEEDS = 20  # of a chat's run: one more run of the model for each, of each side


def _without(folder: PurePath, called: str, message: str) -> str:
    """A message that calls a folder by another name. Windows writes a path with either slash, and a quoted one with two."""
    if len(folder.parts) < 2:  # the root of a disk is in every path
        return message
    path = r"[\\/]+".join(re.escape(part.strip("\\/")) for part in folder.parts)
    return re.sub(rf"{path}(?![\w-])", called, message, flags=re.IGNORECASE)


UNSAVED = "the page that is open has something that is not saved yet, so it stays as it is. Ask the person to save or close it, then ask again"
ON_THE_PAGE = "The person looks at the app, not at this chat: say the answer in one or two sentences, and let the page show the numbers."
BACK = ("back", "go back")  # what switch_view takes for the page before (static/chat-moves.js)
# what a map can do that is no place -> what it shows then
WHOLE_MAP = {"all": "all of it", "in": "a part of it from nearer", "out": "more of it"}


class Chat:
    """A project, as an AI chat asks about it. Several threads may ask at once."""

    def __init__(
        self,
        project: str | Path,
        flow: str | None = None,
        wait: float = WAIT,
    ) -> None:
        self.workspace = Workspace(Path(project).resolve(), flow=flow)
        self.dashboard = Dashboard(self.workspace)
        self.households = Households(self.dashboard)
        self.roads = Roads(self.dashboard, self.households)
        self.wait = wait
        self.app = open_app.Opened(self.workspace)
        self.workspace.runner.began = lambda names: self.app.at_work("runs", runs=names)
        self.gains = who_gains.Gains(self.dashboard, wait)
        self.shares = shared_surveys.Shares(Path(self.workspace.root))  # the surveys that are shared record by record
        self.fits = calibrate_and_estimate.Fits(
            self.workspace, wait, self.shares, lambda word, **more: self.app.at_work(word, **more)
        )
        self.explore = before_fitting.Explore(self.workspace, self.shares)
        self._listed: dict[str, list[str]] = {}  # the terms of a model as the chat was told of them
        self._chart: dict | None = None  # of the last answer that has one, for a note in the app
        self.since = since_asked.Since(
            self.workspace, self.app.proposal, lambda: {n for j in self.workspace.runner.jobs for n in j.command.makes}
        )
        self._over: set[str] = set()  # the runs of this chat whose end the app was told
        self._failed: set[int] = set()  # the jobs of what did what whose failure the chat has heard of

    def clean(self, message: str) -> str:
        """An error without the paths of this computer in it."""
        root = self.workspace.root
        return privacy_limits.no_paths(
            _without(Path.home(), "~", _without(root, "the project", shorter(message, root)))
        )

    # ---------------------------------------------------------------- reading
    def about_project(self) -> str:
        yes, why_not = self._household_shared()
        shared = (
            "The person shares the simulated household that they have open in Explain: current_page tells of it"
            if yes
            else f"No single household, simulated or not, is told of. {why_not}".strip()
        )
        fits = [*self.fits.listed(), *validation_in_words.listed(self.dashboard)]
        said = [project_summary.project(self.workspace), *self.out_of_date(), "", *fits, "", shared]
        return "\n".join(said)

    def out_of_date(self, *names: str) -> list[str]:
        """Which of these runs, or of all, an edit put out of date since. What is not known in a moment is left out, and told later."""
        its = self.since.dates.of(names or self.since.finished(), since_asked.WAITS)
        old = {name: why for name, why in its.items() if why}
        self.since.heard(old)
        if not old:
            return []
        said = "; ".join(f"{name} ({change_log_in_words._short(why)})" for name, why in old.items())
        apart = (
            len(names) > 1 and its.get(names[0]) == "" and bool(its.get(names[1]))
        )  # only the one it stands beside is old
        return [
            f"OUT OF DATE, as the project changed after the run: {said}. Such a run tells of the settings before. The person makes one again on "
            "the app's page run."
            + (
                " So these two runs differ by more than the scenario: say so with any change between them."
                if apart
                else ""
            )
        ]

    def dated(self, run: str, against: str = "") -> str:
        """Whether an answer about a run, beside the one that it is read against, is of settings that changed since."""
        return "".join(self.out_of_date(*dict.fromkeys((run, results.base_of(self.dashboard, run, against)))))

    def validation(self, measure: str = "") -> str:
        """How near the base run is to data that nothing was fitted to."""
        return validation_in_words.told(self.dashboard, self.households, self.shares, measure)

    def look(
        self, model: str, by: str = "", survey: str = "", where: str = "", observed: str = "", run: str = ""
    ) -> str:
        """A survey beside the model, with a chart for a note in the app, as no page of it shows the two."""
        text, chart = self.explore.look(model, by, survey, where, observed, run)
        self._chart = chart or self._chart
        return text

    def change_log(self, about: str = "", days: int = 0) -> str:
        return change_log_in_words.told(self.workspace, about, days)

    def coefficients(self, model: str) -> str:
        said = project_summary.coefficients(self.workspace, model)
        self._listed[model] = self._terms(model)
        return said

    def _terms(self, model: str) -> list[str]:
        its = scenario_sheet.Project(self.workspace, self.workspace._loaded())
        found = its.models.get(model)
        if found is None:
            raise SpecError(
                f"no model {model!r} with coefficients{closest(model, its.models)}: about_project lists them"
            )
        return [text for _, text, _, _ in proposed_edits.terms_of(self.workspace, found[1])[0]]

    def network(self, run: str, against: str, asked: maps.Asked) -> network.Drawn:
        """The roads or the transit lines of a run beside another, or beside the one that it is read against."""
        have = results._finished(self.dashboard, run, against)
        against = against or results.base_of(self.dashboard, run)
        privacy_limits.answer(self.dashboard, have, (run, against))
        return network.drawn(self.roads, run, against, asked)

    def lines_here(self, run: str, against: str, time: str, piece: int) -> dict:
        """The transit lines on one piece of the map, which somebody clicked."""
        return network.lines_at(self.roads, run, against or results.base_of(self.dashboard, run), piece, time)

    def results(self, run: str, against: str = "", table: str = "", segment: str = "") -> results.Told:
        return self._drawn(results.told(self.dashboard, run, against, table, segment))

    @property
    def chart(self) -> Mapping | None:
        """The last one that choicegraph made for an answer."""
        return self._chart

    def _drawn(self, told: Told) -> Told:
        self._chart = told.chart
        return told

    def who_gains(self, run: str, against: str = "", by: str = "", segment: str = "") -> Told | str:
        told = self.gains.of(run, against, by, segment)
        return told if isinstance(told, str) else self._drawn(told)

    def what_did_what(self, run: str, table: str = "", segment: str = "") -> Told | str:
        """How much of what a scenario changes each part of it did. The runs that tell the parts apart are started where they are not
        there; a text alone while they go."""
        have = results._finished(self.dashboard, run)
        if self._seeds(run):
            raise SpecError(
                f"the effect of each change is worked out from a run with one seed, and {run} has several: ask it of a run "
                "of the scenario with one seed"
            )
        base = results.base_of(self.dashboard, run)
        if base == run:
            raise SpecError(f"{run} stands beside no other run: give the run of a scenario that changes several things")
        filters = results._filters(self.dashboard, segment) if segment else {}
        privacy_limits.answer(self.dashboard, have, (run, base), segment)
        answer = self.dashboard.parts(base, run, filters)
        for why in (answer["why"], answer["refused"], answer["cannot"]):
            if why:
                raise SpecError(str(why))
        if answer["view"] is None:
            waiting = self._make_parts(run, base, answer)
            if waiting:
                return waiting
            answer = self.dashboard.parts(base, run, filters)
            if answer["view"] is None:
                raise SpecError(str(answer["why"] or answer["refused"] or answer["cannot"] or "the runs are not there"))
        return self._drawn(change_by_part.told(answer, table))

    def _make_parts(self, run: str, base: str, answer: dict) -> str:
        """Start the runs that tell the parts apart, unless they go, and wait a little for them. What to say while they are not all
        there; "" once they are."""
        runner = self.workspace.runner
        meta = runs.read(runs.run_folder(self.workspace.root, run))
        name = Split.of(self.workspace.root, meta["scenario"], meta.get("flow")).name
        job = next((j for j in reversed(runner.jobs) if name in j.command.makes), None)
        row = self._row(name)
        if (
            job is None
            or row is None
            or row["state"] != "running"
            and (row["state"] == "finished" or id(job) in self._failed)
        ):
            self.fits.refuse_beside()
            runner.start({"split": {"run": run, "base": base}})
        until = time.monotonic() + self.wait
        while self._goes(name) and time.monotonic() < until:
            time.sleep(LOOK)
        row = self._row(name)
        assert row is not None
        if row["state"] == "finished":
            return ""
        if row["state"] == "running":
            done = f", and {row['done']} of the {row['whole']} to be made are there" if row["whole"] else ""
            return (
                f"Making the runs that tell the {len(answer['parts'])} parts of {run} apart: {answer['needs']} runs in all{done}. "
                f"Ask what_did_what again, with the same run. stop_run with {name} stops them."
            )
        self._failed.add(id(runner.jobs[-1]))
        raise SpecError(
            f"the runs that tell the parts apart {'were stopped' if row['state'] == 'stopped' else 'failed'}. The reason is not sent "
            f"here, as it can quote the data: the person can run `choicegraph compare {run} --parts` in the project's folder to read it"
        )

    # ---------------------------------------------------------------- writing and running
    def write_scenario(self, name: str, description: str, changes: Sequence[new_scenario.Asked]) -> str:
        with change_log.written(self.workspace.root, change_log.CHAT):
            said = new_scenario.write(self.dashboard, name, description, changes)
        return "\n".join([f"Wrote the scenario {name}. It changes, and nothing else:", *said, "It has not run yet."])

    def propose_edit(self, model: str, assistant: str = "", **edit: object) -> str:
        """Put one change of a model's utility in front of the person, in the app. It is checked first, and nothing is written."""
        now = self._terms(model)
        step = scenario_sheet.Project(self.workspace, self.workspace._loaded()).models[model][1]
        self.app.address()  # the app holds what waits, so it runs first
        said = self.app.propose({**edit, "step": step, "listed": self._listed.get(model, now), "assistant": assistant})
        if said.get("refused"):
            raise SpecError(f"Nothing was proposed, and what waited before is as it was. {said['refused']}")
        self.since.proposed()
        try:
            self.open_app(page=app_pages.MODEL, named=model, part="table")
            where = f"It is on the page of {model} in the app, under Utility"
        except ChoicegraphError as exc:
            where = (
                f"It waits in the app, on the page of {model} under Utility, but that page could not be opened: {exc}"
            )
        return "\n".join([proposal_in_words.told(said), where + ".", proposal_in_words.NEXT])

    def name_group(self, name: str, description: str, persons: str = "", households: str = "") -> str:
        with change_log.written(self.workspace.root, change_log.CHAT):
            return new_scenario.name_group(self.dashboard, name, description, persons, households)

    def run_scenario(self, scenario: str = "", sample: str = "", seeds: int = 0) -> str:
        """Run a scenario, or the project as it is, with the households and the seed of the run that it is read against.
        seeds: how many runs of each side, with other random numbers; 0 or 1: as many as the project's own run has."""
        ws, runner = self.workspace, self.workspace.runner
        self.fits.refuse_beside()
        have = scenarios.names(ws._loaded().decl.chain)
        if scenario and scenario not in have:
            raise SpecError(
                f"no scenario {scenario!r}: {', '.join(have) or 'there is none yet, write_scenario makes one'}"
            )
        if seeds not in (0, 1) and not FEWEST <= seeds <= MOST_SEEDS:
            raise SpecError(
                f"seeds: {FEWEST} to {MOST_SEEDS} for a range from them, or leave it out for one run, not {seeds}"
            )
        own = self._own()
        there = project_summary.run_of(ws, own)
        if seeds <= 1 and there is not None and project_summary.has_results(there):
            seeds = len(there.get("seeds", ()))  # the scenario gets those of the run that it is read against
        if seeds > 1:
            return self._run_seeds(scenario, sample, seeds)
        thing = f"scenario/{scenario}" if scenario else BASE
        plan = runner.plan(
            {"things": [thing], "name": "", "sample": sample}
        )  # what it would be read against, and its name
        name = plan["saves"][thing]
        args: dict = {"things": [thing]}
        if there is not None and project_summary.has_results(there):
            if not scenario:
                raise SpecError(f"the project as it is has a finished run, {own}: read it with results")
            args |= {"sample": self._same_sample(sample, own, there), "seed": str(there.get("seed") or 0)}
        else:  # one that failed or was stopped holds no results, so it makes way
            args |= {"things": [BASE, thing] if scenario else [BASE], "sample": sample}
            args["replace"] = [own] if there is not None else []
            if scenario:
                name = runner.plan(args)["saves"][thing]
        runner.start(args)
        return self.run_status(name)

    def _run_seeds(self, scenario: str, sample: str, many: int) -> str:
        """`run_scenario` with several seeds. The runs of the seeds go into folders of their own, so that a run with one seed
        stays, and those of the project as it is are made once for all scenarios that are run with as many."""
        ws, runner = self.workspace, self.workspace.runner
        root, decl = ws.root, ws._loaded().decl
        have = project_summary.saved(ws)
        own = self._own()
        sets = {  # the newest first
            n: m
            for n, m in sorted(have.items(), key=lambda it: str(it[1].get("started")), reverse=True)
            if "seeds" in m and m.get("flow") in (None, decl.flow) and m["done"]
        }
        of = {n: runs.scenario_name(m) for n, m in sets.items()}  # "": the project as it is

        # The households and the first seed are those of a run of the project as it is, where there is one
        plain = [own, *(n for n in sets if of[n] == "")]
        first = decl.seed
        if like := next((n for n in plain if n in have and project_summary.has_results(have[n])), None):
            first, sample = int(have[like].get("seed") or 0), self._same_sample(sample, like, have[like])
        wanted = list(range(first, first + many))

        def there(which: str) -> str:
            """A run of the scenario with these very seeds and households, or ""."""
            fits = (
                n
                for n, m in sets.items()
                if of[n] == which and m["done"] == wanted == m["seeds"] and project_summary.sample_of(m) == sample
            )
            return next(fits, "")

        if name := there(scenario):
            raise SpecError(
                f"{name} already holds {scenario or 'the project as it is'} with {many} seeds: read it with results"
            )
        things, names, base = [], {}, ""
        if scenario:
            below = ProjectDecl.load(root, flow=decl.flow, scenario=scenario)
            starts = below.scenario.below if below.scenario is not None else []
            base = next(filter(None, map(there, (*starts, ""))), "")
        if not base:
            base = names[BASE] = free_name(root, f"{own}_seeds")
            things.append(BASE)
        if scenario:
            thing = f"scenario/{scenario}"
            name = names[thing] = free_name(root, f"{scenario}_seeds")
            things.append(thing)
        else:
            name = base
        asked = {"things": things, "names": names, "seeds": many, "seed": str(first), "sample": sample}
        runner.start({**asked, "start": base if scenario else ""})
        made = " and ".join(names.values())
        beside = f" beside {base}, which is there already" if BASE not in names else ""
        head = f"Running {made} with {many} seeds{' each' if len(names) > 1 else ''}{beside}. Read {name} with results once it is finished."
        return f"{head}\n{self.run_status(name)}"

    def _same_sample(self, sample: str, run: str, meta: dict) -> str:
        """The households of a run, as `--sample` takes them, once `sample` asks for no others."""
        if sample and sample != project_summary.sample_of(meta):
            raise SpecError(
                f"the run {run}, which it is read against, holds {project_summary.households_of(meta)}: leave sample out, so that "
                "both are of the same households"
            )
        return project_summary.sample_of(meta)

    def run_status(self, run: str) -> str:
        """How a run goes, a calibration or an estimation. It waits a little for one that goes, so that a chat need not ask again
        and again."""
        if fit := self.fits.status(run):
            return fit
        until = time.monotonic() + self.wait
        while self._goes(run) and time.monotonic() < until:
            time.sleep(LOOK)
        return self._how(run)

    def calibrate(self, calibration: str, sample: str = "", again: bool = False) -> str:
        return self.fits.calibrate(calibration, sample, again)

    def estimate(self, estimation: str, specification: str = "", again: bool = False) -> str:
        return self.fits.estimate(estimation, specification, again)

    def stop_run(self, run: str) -> str:
        """Stop a run that this server started: not one that a person started in the app or in a shell."""
        if self.fits.stop(run):
            return f"Asked the estimation {run} to stop. What it found before is there as it was."
        if not any(run in job.command.makes and (job.going() or job.waits()) for job in self.workspace.runner.jobs):
            if self.fits.known(run):
                raise SpecError(f"{run} is over already: run_status says how it ended")
            raise SpecError(f"no run {run} that this chat started is going")
        self.workspace.runner.stop()
        if self.fits.calibrates(run):
            return f"Asked the calibration {run} to stop. What it found before is there as it was."
        kept = "It keeps nothing that results can read."
        if self._seeds(run):
            kept = "The seeds that had finished stay, and results reads them."
        return f"Asked {run} to stop. {kept}"

    # ---------------------------------------------------------------- the app
    def open_app(
        self,
        run: str = "",
        show: str = "",
        named: str = "",
        time: str = "",
        change: bool = False,
        page: str = "",
        part: str = "",
        segment: str = "",
        against: str = "",
    ) -> str:
        """Open the app on this computer: on a page (app_pages), or with a run alone on its results, or on its progress while it has
        none. show, time and change: on one of the maps of its results (maps.Asked). segment: whom its results count (who_is_shown); against: the run that they stand beside."""
        place = where = ""
        if (time or change or named and not (page or part)) and not show:
            raise SpecError(
                "named is for a page or a map, and time and change are for a map: say in page or show which one"
            )
        if page and show:
            raise SpecError("page and show are two places: give one of them")
        page, there = app_pages.plain(page), self.app.front()
        if part and not page:  # the table of a model, or of the results that are open now
            of_results = (
                app_pages.part_of(part) in app_pages.LOOKS and there and there["at"].partition("/")[0] == "results"
            )
            page = app_pages.RESULTS if of_results else app_pages.MODEL
        run = run or app_pages.run_of(self.dashboard, page, named)
        run = run or (self._run_meant(there) if show or page in app_pages.VIEWS else "")
        if page and not (
            page == app_pages.RESULTS and run and not named and not part
        ):  # which is also the page of a run that has none yet
            place, where = app_pages.find(self.dashboard, page, named, run, part, against)
        elif run:
            meta = project_summary.run_of(self.workspace, run)
            if meta is None:
                have = ", ".join(r["name"] for r in runs.list_runs(self.workspace.root))
                raise SpecError(f"no run {run!r}: {have or 'there is none yet'}")
            if project_summary.has_results(meta) and not self._goes(run):
                base = results.base_of(self.dashboard, run, against)
                where = f", on the results of {run}" + (f" beside {base}" if base != run else "")
                place = open_app.results_page(run, base)
                if show:
                    place, what = maps.page(
                        self.dashboard, self.roads, run, base, maps.Asked(show, named, time, change)
                    )
                    where += f": {what}"
            elif show:
                raise SpecError(f"{run} has no results yet, so it has no map: ask run_status")
            else:
                where, place = f", on the Run screen of {run}, which has no results", open_app.run_page(run)
        if segment and not place:
            raise SpecError("segment is for a page of results: say in page which one")
        place, whom = who_is_shown.narrowed(self.workspace, place, segment, there["place"] if there else "")
        where += whom
        if there and there["shown"]:
            why = self.app.move(place) if place else ""
            if why == "writes":
                raise SpecError(UNSAVED)
            if why in ("", "loading"):
                went = f"Took the app's open tab there{where}" if place else "The app is open already, in front of them"
                return f"{went}." + (" It is still loading: wait a moment before you speak of it." if why else "")
        address, own = self.app.address()
        if not open_app.in_browser(address + place):
            raise SpecError(f"no browser could be opened from here. {open_app.BY_HAND}")
        ends = " It runs until this AI assistant is closed." if own else ""
        return f"Opened the choicegraph app in the person's browser{where}.{ends} current_page says which page they are on."

    def _run_meant(self, page: dict | None) -> str:
        """The run of a page that needs one, where the chat names none: that of the page that is open, else the newest with results."""
        have = [
            name for name, meta in project_summary.saved(self.workspace).items() if project_summary.has_results(meta)
        ]
        seen = open_page.run_of(page) if page else ""
        if seen.partition("/")[0] in have:
            return seen
        if not have:
            raise SpecError("that is of a run, and the project has no finished run yet: run_scenario makes one")
        return have[0]

    def zoom_map(self, place: str = "") -> str:
        """Take the map of the page that is open to a place by its name."""
        page, place = self.app.front(), place.strip() or "all"
        if page is None:
            raise SpecError(f"{open_page.NOTHING} A map is opened first, with show")
        why, name = self.app.zoom(place.casefold() if place.casefold() in WHOLE_MAP else place)
        if why == "none":
            raise SpecError("the app is behind another window: ask the person to bring it to the front, then ask again")
        if why == "no map":
            raise SpecError(
                "the page that is open has no map, or it is still being drawn. open_app opens one, with show: roads, transit, or a "
                "table that results lists. Then ask again"
            )
        if why == "several":
            raise SpecError(f"{place!r} could be: {name}. Ask the person which, or ask again with one of them")
        if why == "missing":
            raise SpecError(
                f"the map has no place called {place!r}. "
                + (f"Names like it: {name}. " if name else "")
                + "It knows its zones, the suburbs and towns that are written on it, and roads that have a name. A transit line: open_app, "
                "with show transit and its name in named. Say so to the person if none of these is it"
            )
        if why:
            raise SpecError("the app did not say that its map moved: ask the person what they see")
        return f"The map shows {WHOLE_MAP.get(name, name)} now."

    def switch_view(self, button: str) -> str:
        """Press a button of the open page that only changes what is shown."""
        if not button.strip():
            raise SpecError("say which button or tab, by the name that the page has for it")
        page = self.app.front()
        if page is None:
            raise SpecError(f"{open_page.NOTHING} Nothing was switched.")
        why, name = self.app.press(button)
        if why == "none":
            raise SpecError("the app is behind another window: ask the person to bring it to the front, then ask again")
        if why == "writes":
            raise SpecError(UNSAVED)
        if why == "edits":
            raise SpecError(
                f"{button!r} does more than show something, so the person presses it: point_at it, and say what it does"
            )
        if button.strip().casefold() in BACK:
            if why:
                raise SpecError("there is nothing to go back to: the app shows the first page that it opened")
            return f"The app went back to {name}. current_page says which page that is."
        if page["at"] == "explain" and not self._household_shared()[0] and (why == "missing" or not (why or name)):
            return f"The app has switched to {button!r} if the page has it. Whether it does is not told, to protect privacy."
        if why == "already":
            return f"{name!r} is open or picked already, so nothing was pressed. To close a part that is open: close {name}."
        if why:
            raise SpecError(
                f"the page that is open has no tab or view called {button!r}. Names are as the page writes them, and current_page tells of "
                "the page. open_app goes to another one"
            )
        return f"Done: pressed {name or button!r}."

    def best_shown(
        self, drawn: bool, page_of: str = "", run: str = "", table: str = "", segment: str = "", against: str = ""
    ) -> str:
        """Where the person sees numbers best: for the AI, with each answer that could be drawn. drawn: the chat draws it itself. page_of:
        the page that shows these, by its name in open_app; run, table, segment, against: what the answer is of."""
        page = self.app.front()
        if page and page["shown"]:
            if page_of:
                asks = {
                    "page": page_of,
                    "run": run,
                    "against": against,
                    "named": table,
                    "segment": segment or who_is_shown.EVERYONE,
                }
                call = f"open_app with {', '.join(f'{k} {v}' for k, v in asks.items() if v)}, then point_at the rows that you speak of"
                if not page["place"].startswith("results"):
                    return f"WHERE TO SHOW: {ON_THE_PAGE} First {call}."
                base = results.base_of(self.dashboard, run, against)
                if other := who_is_shown.other(self.workspace, page["place"], page_of, run, base, table, segment):
                    return f"THE OPEN PAGE SHOWS SOMETHING ELSE than this answer: {other}. To speak of it, first {call}. {ON_THE_PAGE}"
                return f"WHERE TO SHOW: {ON_THE_PAGE} It is open on them: point_at the rows that you speak of."
            return (
                "WHERE TO SHOW: the person looks at the app, not at this chat. Say the answer in one or two sentences. More than a few "
                "numbers, a chart or a map: open_app at that page first."
            )
        if drawn:
            return "WHERE TO SHOW: the chat shows it already. Do not open the same in the app, unless they ask."
        return "WHERE TO SHOW: here, as no page of the app is open. Offer to open it there, and do so when they ask."

    def household_in_app(self, random: bool = False, choice: str = "") -> str:
        """Open another household in the app, one at random, or a choice of the one that is open. Which one it is, is told where the person
        shares it alone."""
        page = self.app.front()
        opened = open_page.household(page) if page else None
        run = (open_page.run_of(page) if page else "") or self.households.newest
        yes, why_not = self._household_shared()
        if random:
            key: int = self.households.any_of(run, opened[1] if opened else None)["id"]
            person = 0
        elif opened is None:
            raise SpecError(
                "no household is open in Explain: ask with random for one, or open_app opens the page explain_household"
            )
        else:
            key, person = opened[1], open_page.person(page or {})
        home = self.households.household(run, key)
        found = household_in_words.meant(home, choice, person) if choice.strip() else []
        place = f"#explain/{quote(run, safe='')}/{key}"
        if found:
            its = found[0]
            place += f"/{its['who'][0] if len(its['who']) == 1 else person if person in its['who'] else 0}/{quote(its['id'], safe='')}"
        elif choice.strip() and yes:
            raise SpecError(
                f"this household made no choice like {choice!r}. Its choices: "
                + "; ".join(dict.fromkeys(f"{c['model']}: {c['took']}" for c in home["choices"]))
            )
        if found or random:
            self._take(place)
        if not yes:
            said = ["The app shows another household, picked at random." if random else ""]
            if choice.strip():
                said.append(
                    "If the household on the screen made a choice like that, the app has it open now: each alternative with what adds to its "
                    "utility. If not, the person clicks the choice in the list."
                )
            said.append(
                "What this household is and did is not told here, to protect privacy. "
                + (
                    why_not
                    or f"The person can share simulated households with {SHARED} in project.yaml, or on the page connect_to_ai. That is theirs to decide."
                )
            )
            return " ".join(filter(None, said))
        told = household_in_words.told(self.households, run, home, found[0]["id"] if found else "", 0, brief=True)
        others = [f"{c['model']}: {c['took']}" for c in found[1:]]
        more = f"\n\nThe words also fit {'; '.join(others)}." if others else ""
        return f"The app shows it now.\n\n{told}{more}"

    def _take(self, place: str) -> None:
        """Take the open tab to a place, or open the app there where none is in front."""
        there = self.app.front()
        why = self.app.move(place) if there and there["shown"] else "none"
        if why == "writes":
            raise SpecError(UNSAVED)
        if why not in ("", "loading"):
            address, _ = self.app.address()
            if not open_app.in_browser(address + place):
                raise SpecError(f"no browser could be opened from here. {open_app.BY_HAND}")

    def point_at(self, what: str, note: str = "") -> str:
        """Put rings around buttons, cells or rows of the page that is open, with a note of the AI beside them."""
        asked = [name.strip().removeprefix("column ") for name in what.split(";") if name.strip()]
        if not asked:
            raise SpecError("say what to point at, by the name that the page has for it")
        if len(asked) > open_page.RINGS:
            raise SpecError(f"at most {open_page.RINGS} things at once: point at those that you speak of now")
        if len(note) > open_page.NOTE:
            raise SpecError(f"the note is longer than {open_page.NOTE} characters: say the rest here in the chat")
        page = self.app.front()
        if page is None:
            raise SpecError(f"{open_page.NOTHING} Nothing was pointed at.")
        why, found = self.app.point("; ".join(asked), note)
        if why == "none":
            raise SpecError("the app is behind another window: ask the person to bring it to the front, then ask again")
        if why in ("", "missing") and open_page.of_few(page, self._household_shared()[0]):
            return f"The app puts a ring around {what!r} if the page has it. Whether it does is not told, to protect privacy."
        if why not in ("", "missing"):
            raise SpecError("the app did not say that it points there: ask the person what they see")
        pairs = list(zip(asked, found, strict=False))
        gone = [
            f"{name!r}" + (f" (names like it there: {'; '.join(its['near'])})" if its.get("near") else "")
            for name, its in pairs
            if not its["name"]
        ]
        if why:
            raise SpecError(
                f"the page that is open has nothing called {' or '.join(gone) or repr(what)} that can be seen. Names are as the page writes "
                "them: the Help lines of current_page name its buttons, about_project the constants and scenarios, coefficients those of a model"
            )
        ringed = " and ".join(repr(its["name"]) for _, its in pairs if its["name"])
        out = [repr(its["name"]) for _, its in pairs if its.get("out")]
        said = (
            f"The app shows a ring around {ringed}.",
            f"{' and '.join(out)} can't be seen without scrolling: point at fewer at a time." if out else "",
            f"The page has nothing called {' or '.join(gone)}." if gone else "",
            "If that is not what you meant, ask again with more of its name. It goes away when the person clicks or presses Esc.",
        )
        return " ".join(filter(None, said))

    def note_in_app(
        self, text: str, question: str = "", bars: Mapping[str, float] | None = None, chart: bool = False
    ) -> str:
        """Add something to the open page of the app, beside what the chat answers. bars: numbers of the AI; chart: the last one that
        choicegraph has for what it told."""
        text, question = text.strip(), question.strip()
        for its, most, what in ((text, open_page.ANSWER, "note"), (question, open_page.QUESTION, "question")):
            if len(its) > most:
                raise SpecError(
                    f"the {what} is longer than {most} characters: shorten it, and say the rest here in the chat"
                )
        if chart and self._chart is None:
            raise SpecError(
                "choicegraph has no chart yet: ask results, who_gains, what_did_what, look, or current_page with a choice, first"
            )
        figure = self._chart if chart else note_figure.bars(bars) if bars else None
        if not text and not figure:
            raise SpecError("say what the note says")
        if why := self.app.note(question, text, figure):
            raise SpecError(
                "the app shows no note, as no page of this project is open in front. Say it here in the chat"
                if why == "none"
                else "the app did not say that it shows the note. Say it here in the chat"
            )
        has = f", with the chart {figure['title']!r}" if chart and figure else ""
        return f"The app shows the note{has}. Answer in a sentence or two, without what the note has."

    def current_page(self, choice: int = 0) -> str:
        """The page of the app that the person looks at. choice: of the household that is open and shared, one by its number."""
        waits = proposal_in_words.told(self.app.proposal())
        page = self.app.front()
        if page is None:
            return "\n\n".join(filter(None, (open_page.NOTHING, waits)))
        return "\n\n".join(filter(None, (self._page(page, choice), waits)))

    def _page(self, page: dict, choice: int) -> str:
        opened = open_page.household(page)
        yes, why_not = self._household_shared() if opened else (False, "")
        opened = opened if yes else None
        if opened is None:
            if choice:
                raise SpecError("choice is of a household that is open in Explain and that the person shares: none is")
            return open_page.told(self.households, page, why_not=why_not)
        run, key, picked = opened
        run = run or self.households.newest
        try:
            home = self.households.household(run, key)
        except ChoicegraphError as exc:  # the page shows the same in place of the household
            return open_page.told(self.households, page, f"There is no household on the screen: {exc}")
        home_in_words = household_in_words.told(self.households, run, home, picked, choice)
        if (its := household_in_words.picked_of(home, picked, choice)) is not None:
            self._chart = note_figure.parts_of_utility(its, self.households.choice(run, key, its["id"])) or self._chart
        return open_page.told(self.households, page, home_in_words)

    def _household_shared(self) -> tuple[bool, str]:
        """Asked each time, so that a change of project.yaml counts at once."""
        return household_in_words.shared(Path(self.workspace.root))

    # ---------------------------------------------------------------- how a run goes
    def _row(self, run: str) -> dict | None:
        """The run as one of those that this server started last."""
        runner = self.workspace.runner
        return next((runner._row(job, run) for job in reversed(runner.jobs) if run in job.command.makes), None)

    def _goes(self, run: str) -> bool:
        row = self._row(run)
        return row["state"] in ("running", "waiting") if row else bool(self.workspace.runner.of(run)["running"])

    def _seeds(self, run: str) -> dict:
        """What seeds.json of a run with several seeds says; {} of another run, and before the first seed starts."""
        folder = runs.run_folder(self.workspace.root, run)
        return seeds.read(folder) if seeds.is_seeds(folder) else {}

    def _how(self, run: str) -> str:
        ws, row, it = self.workspace, self._row(run), self.workspace.runner.of(run)
        state = str(row["state"] if row else "running" if it["running"] else it["status"])
        seconds = f"{it['seconds']:.0f} s" if it["seconds"] is not None else ""
        if row is not None:  # one that this chat started: its end is news once
            if state in ("finished", "failed") and run not in self._over:
                self.app.at_work("done" if state == "finished" else "failed")
            (self._over.add if state in ("finished", "failed") else self._over.discard)(run)
        if state == "finished":
            return f"{run} finished in {seconds}. Read it with results."
        if state == "waiting":
            first = next((j for j in ws.runner.jobs if j.going()), None)
            goes = f": {ws.runner._front(first)} goes first" if first else ""
            return f"{run} waits for its turn{goes}. Ask run_status again."
        if state == "left":
            base = row["bases"][0] if row and row["bases"] else self._own()
            return f"{run} never started, as the run before it did not finish. Ask run_status about {base}."
        if state == "running":
            return f"{run} is running: {self._far(run, row, it)} Ask run_status again."
        if state == "stopped":
            return f"{run} was stopped after {seconds or 'no time'}."
        # The message of a failure can quote a row of a table, so the chat gets the step, and the person reads the rest
        if several := self._seeds(run):
            lost = [k for k, status in several["runs"].items() if status != "finished"]
            read = " Those that finished can be read with results." if len(lost) < len(several["seeds"]) else ""
            if lost:
                return (
                    f"{run} failed: {len(lost)} of its {len(several['seeds'])} seeds did not finish. The reason is not sent "
                    f"here, as it can quote the data: it is at the end of runs/{run}/seed_{lost[0]}/run.log, for the "
                    f"person to read.{read}"
                )
        steps = it["progress"]["steps"]
        failed = next((str(s["name"]) for s in steps if s["status"] == "failed"), "")
        if it["shown"]:
            where = f" at the step {failed}" if failed else ""
            return (
                f"{run} failed{where}. The reason is not sent here, as it can quote the data: it is at the end of "
                f"runs/{run}/run.log, for the person to read."
            )
        found = [self.clean(str(p)) for p in ws._loaded().graph.problems[:3]]
        scenario = str(row["of"]).partition("/")[2] if row else ""
        command = "choicegraph run ." + (f" --scenario {scenario}" if scenario else "")
        why = f" The project has mistakes: {'; '.join(found)}." if found else ""
        return f"{run} did not start.{why} The person can type `{command}` in the project's folder to read why."

    def _far(self, run: str, row: dict | None, it: dict) -> str:
        """How far a run that goes is, as words that stand after "NAME is running: "."""
        seconds = f"{it['seconds'] or 0:.0f} s so far."
        base = row["bases"][0] if row and row["bases"] else self._own()
        of = project_summary.run_of(self.workspace, base)
        whole = of.get("seconds") if of is not None and run != base and project_summary.has_results(of) else None
        took = f" {base} took {whole:.0f} s." if whole else ""
        if several := self._seeds(run):
            over = len(several["runs"])
            return f"{over} of {len(several['seeds'])} seeds done. {seconds}{took}"
        steps, words = it["progress"]["steps"], self.workspace._loaded().words
        done = sum(s["status"] == "done" for s in steps)
        at = next((str(s["name"]) for s in reversed(steps) if s["status"] == "running"), "")
        now = f", now at {at}{': ' + words.steps[at] if at in words.steps else ''}" if at else ""
        return f"{done} steps done{now}. {seconds}{took}"

    def _own(self) -> str:
        """The name of the run of the project as it is."""
        return runs.default_name(self.workspace._loaded().decl)
