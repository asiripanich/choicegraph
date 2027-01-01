"""What is behind the tools of `choicegraph mcp`, one method each. Every answer is a text for a language model to read."""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from pathlib import Path, PurePath

from ..core.saved import runs
from ..core.settings import scenarios
from ..core.split import Split
from ..errors import SpecError
from ..ui.commands import BASE
from ..ui.dashboard import Dashboard
from ..ui.households import Households
from ..ui.network import Roads
from ..ui.workspace import Workspace, shorter
from . import about, app, change, explore, fits, gains, maps, network, results, shares
from .results import Told

WAIT = 25.0  # seconds that run_scenario and run_status wait for a run to end: a chat gives a tool about a minute
LOOK = 0.25  # seconds between two looks at a run


def _without(folder: PurePath, called: str, message: str) -> str:
    """A message that calls a folder by another name. Windows writes a path with either slash, and a quoted one with two."""
    if len(folder.parts) < 2:  # the root of a disk is in every path
        return message
    path = r"[\\/]+".join(re.escape(part.strip("\\/")) for part in folder.parts)
    return re.sub(rf"{path}(?![\w-])", called, message, flags=re.IGNORECASE)


class Chat:
    """A project, as an AI chat asks about it. Several threads may ask at once."""

    def __init__(self, project: str | Path, flow: str | None = None, wait: float = WAIT) -> None:
        self.workspace = Workspace(Path(project).resolve(), flow=flow)
        self.dashboard = Dashboard(self.workspace)
        self.roads = Roads(self.dashboard, Households(self.dashboard))
        self.wait = wait
        self.app = app.Opened(self.workspace)
        self.gains = gains.Gains(self.dashboard, wait)
        self.fits = fits.Fits(self.workspace, wait)
        self.explore = explore.Explore(self.workspace)
        self._failed: set[int] = set()  # the jobs of what did what whose failure the chat has heard of

    def clean(self, message: str) -> str:
        """An error without the paths of this computer in it."""
        root = self.workspace.root
        return _without(Path.home(), "~", _without(root, "the project", shorter(message, root)))

    # ---------------------------------------------------------------- reading
    def about_project(self) -> str:
        return "\n".join([about.project(self.workspace), "", *self.fits.listed()])

    def coefficients(self, model: str) -> str:
        return about.coefficients(self.workspace, model)

    def network(self, run: str, against: str, asked: maps.Asked) -> network.Drawn:
        """The roads or the transit lines of a run beside another, or beside the one that it is read against."""
        return network.drawn(self.roads, run, against or results.base_of(self.dashboard, run), asked)

    def lines_here(self, run: str, against: str, time: str, piece: int) -> dict:
        """The transit lines on one piece of the map, which somebody clicked."""
        return network.lines_at(self.roads, run, against or results.base_of(self.dashboard, run), piece, time)

    def results(self, run: str, against: str = "", table: str = "", segment: str = "") -> results.Told:
        return results.told(self.dashboard, run, against, table, segment)

    def who_gains(self, run: str, against: str = "", by: str = "", segment: str = "") -> Told | str:
        return self.gains.of(run, against, by, segment)

    def what_did_what(self, run: str, table: str = "", segment: str = "") -> Told | str:
        """How much of what a scenario changes each part of it did. The runs that tell the parts apart are started where they are not
        there; a text alone while they go."""
        results._finished(self.dashboard, run)
        base = results.base_of(self.dashboard, run)
        if base == run:
            raise SpecError(f"{run} stands beside no other run: give the run of a scenario that changes several things")
        filters = results._filters(self.dashboard, segment) if segment else {}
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
        return shares.told(answer, table)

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
    def write_scenario(self, name: str, description: str, changes: Sequence[change.Asked]) -> str:
        said = change.write(self.workspace, name, description, changes)
        return "\n".join([f"Wrote the scenario {name}. It changes, and nothing else:", *said, "It has not run yet."])

    def name_group(self, name: str, description: str, persons: str = "", households: str = "") -> str:
        return change.name_group(self.dashboard, name, description, persons, households)

    def run_scenario(self, scenario: str = "", sample: str = "") -> str:
        """Run a scenario, or the project as it is, with the households and the seed of the run that it is read against."""
        ws, runner = self.workspace, self.workspace.runner
        self.fits.refuse_beside()
        have = scenarios.names(ws._loaded().decl.chain)
        if scenario and scenario not in have:
            raise SpecError(
                f"no scenario {scenario!r}: {', '.join(have) or 'there is none yet, write_scenario makes one'}"
            )
        thing = f"scenario/{scenario}" if scenario else BASE
        plan = runner.plan(
            {"things": [thing], "name": "", "sample": sample}
        )  # what it would be read against, and its name
        name = plan["saves"][thing]
        own = runs.default_name(ws._loaded().decl)
        there = about.run_of(ws, own)
        args: dict = {"things": [thing]}
        if there is not None and there["status"] == "finished":
            if not scenario:
                raise SpecError(f"the project as it is has a finished run, {own}: read it with results")
            if sample and sample != about.sample_of(there):
                raise SpecError(
                    f"the run {own}, which it is read against, holds {about.households_of(there)}: leave sample out, so that "
                    "both are of the same households"
                )
            args |= {"sample": about.sample_of(there), "seed": str(there.get("seed") or 0)}
        else:  # one that failed or was stopped holds no results, so it makes way
            args |= {"things": [BASE, thing] if scenario else [BASE], "sample": sample}
            args["replace"] = [own] if there is not None else []
            if scenario:
                name = runner.plan(args)["saves"][thing]
        runner.start(args)
        return self.run_status(name)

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
        return f"Asked {run} to stop. It keeps nothing that results can read."

    # ---------------------------------------------------------------- the app
    def open_app(self, run: str = "", show: str = "", named: str = "", time: str = "", change: bool = False) -> str:
        """Open the app on this computer, on a run's results, or on its progress while it has none. show and the rest: on one of
        the maps of its results (maps.Asked)."""
        place = where = ""
        if (named or time or change) and not show:
            raise SpecError("named, time and change are for a map: say in show which one")
        if show and not run:
            raise SpecError("a map is of a run: say which one")
        if run:
            meta = about.run_of(self.workspace, run)
            if meta is None:
                have = ", ".join(r["name"] for r in runs.list_runs(self.workspace.root))
                raise SpecError(f"no run {run!r}: {have or 'there is none yet'}")
            if meta["status"] == "finished":
                base = results.base_of(self.dashboard, run)
                where = f", on the results of {run}" + (f" beside {base}" if base != run else "")
                place = app.results_page(run, base)
                if show:
                    place, what = maps.page(
                        self.dashboard, self.roads, run, base, maps.Asked(show, named, time, change)
                    )
                    where += f": {what}"
            elif show:
                raise SpecError(f"{run} has no results yet, so it has no map: ask run_status")
            else:
                where, place = f", on the Run screen of {run}, which has no results", app.run_page(run)
        address, own = self.app.address()
        if not app.in_browser(address + place):
            raise SpecError(f"no browser could be opened from here. {app.BY_HAND}")
        ends = " It runs until this AI assistant is closed." if own else ""
        return f"Opened the choicegraph app in the person's browser{where}.{ends} You can't see what they do there."

    # ---------------------------------------------------------------- how a run goes
    def _row(self, run: str) -> dict | None:
        """The run as one of those that this server started last."""
        runner = self.workspace.runner
        return next((runner._row(job, run) for job in reversed(runner.jobs) if run in job.command.makes), None)

    def _goes(self, run: str) -> bool:
        row = self._row(run)
        return row["state"] in ("running", "waiting") if row else bool(self.workspace.runner.of(run)["running"])

    def _how(self, run: str) -> str:
        ws, row, it = self.workspace, self._row(run), self.workspace.runner.of(run)
        state = str(row["state"] if row else "running" if it["running"] else it["status"])
        seconds = f"{it['seconds']:.0f} s" if it["seconds"] is not None else ""
        if state == "finished":
            return f"{run} finished in {seconds}. Read it with results."
        if state == "waiting":
            first = next((j for j in ws.runner.jobs if j.going()), None)
            goes = f": {ws.runner._front(first)} goes first" if first else ""
            return f"{run} waits for its turn{goes}. Ask run_status again."
        if state == "left":
            return f"{run} never started, as the run before it did not finish. Ask run_status about {self._own()}."
        steps = it["progress"]["steps"]
        words = ws._loaded().words
        if state == "running":
            done = sum(s["status"] == "done" for s in steps)
            at = next((str(s["name"]) for s in reversed(steps) if s["status"] == "running"), "")
            now = f", now at {at}{': ' + words.steps[at] if at in words.steps else ''}" if at else ""
            of = about.run_of(ws, self._own())
            whole = of.get("seconds") if of is not None and run != self._own() and of["status"] == "finished" else None
            took = f" {self._own()} took {whole:.0f} s." if whole else ""
            return f"{run} is running: {done} steps done{now}. {seconds or '0 s'} so far.{took} Ask run_status again."
        if state == "stopped":
            return f"{run} was stopped after {seconds or 'no time'}."
        # The message of a failure can quote a row of a table, so the chat gets the step, and the person reads the rest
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

    def _own(self) -> str:
        """The name of the run of the project as it is."""
        return runs.default_name(self.workspace._loaded().decl)
