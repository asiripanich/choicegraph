"""The line beside Gumbel, the mascot, in the app: what the AI assistant waits for, in choicegraph's own words (static/chat-doing.js).

A run that goes, how far it is and about how long it still takes; how the last one ended; that the person has something to save first; or
what the AI looks up, once that takes longer than a moment. The person is on a call with the AI and looks at the app, so a silence
has to be told of there. Nothing of the AI's own is in it.
"""

from __future__ import annotations

import math
import statistics
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.saved import runs, seeds
from .run_queue import _meta, _seconds

if TYPE_CHECKING:
    from .run_queue import Runner

LOOKS = 2.0  # seconds between two looks at the runs
ENDED = 30.0  # seconds that the end of a run is told
STARTS = 15.0  # seconds that the next of several runs has to begin
ENDS = {"finished": "finished", "failed": "failed", "stopped": "was stopped"}
LIKE = ("flow", "options")  # what two runs have in common that take about as long
BATCHES = {"split": "Working out which change did what", "find": "Looking for the value that meets the goal"}
# a tool of the AI chat -> what it does, for those that can take longer than a moment
TOOLS = {
    "about_project": "Reading the project",
    "calibrate": "Starting a calibration",
    "change_log": "Reading the change log",
    "coefficients": "Reading the coefficients",
    "compare_tries": "Comparing the tries",
    "estimate": "Estimating",
    "household_in_app": "Looking for a household",
    "look": "Looking at the data",
    "network_map": "Drawing the network",
    "results": "Reading the results",
    "run_scenario": "Starting a run",
    "what_did_what": "Working out which change did what",
    "what_may_move": "Looking at what may move",
    "who_gains": "Working out who gains",
    "write_scenario": "Writing a scenario",
}


class WorkLine:
    """Of one project."""

    def __init__(self, runner: "Runner", clock: Callable[[], float] = time.monotonic) -> None:
        self._runner, self._clock, self._lock = runner, clock, threading.Lock()
        self._looked = float("-inf")
        self._run: dict = {}  # what the last look at the runs saw
        self._goes = ""  # the run that goes
        self._end: tuple[dict, float] = ({}, float("-inf"))  # the last that ended, and until when it is told
        self._first: dict[
            str, float
        ] = {}  # of it, or of each of its runs, when it began: a run that is being saved says a later time
        self._most = 1  # how many of its runs went at once
        self._takes: tuple[str, float | None] = ("", None)  # the run that goes, and the seconds that one like it took

    def status(self) -> dict:
        """How the runs go (run_queue.Runner.status), at most LOOKS seconds old."""
        with self._lock:
            now = self._clock()
            if now - self._looked >= LOOKS:
                self._run, self._looked = self._runner.status(), now
                self._follow(now)
            return self._run

    def _follow(self, now: float) -> None:
        run = self._run
        if run.get("running"):
            if self._goes != run["name"]:
                self._first, self._most = {}, 1
            self._goes, self._end = str(run["name"]), ({}, now)
        elif self._goes and not run.get("going"):
            how, after = run.get("status") if run.get("name") == self._goes else "", self._after(self._goes)
            if how == "finished" and after:
                self._end = ({"name": after[0], "status": "starts"}, now + STARTS)
            elif how in ENDS:
                self._end = (run, now + ENDED)
            self._goes = ""

    def now(self, does: str, tool: str = "") -> dict | None:
        """{says, more, run: what its button is of, stop: whether it stops it, see: finished or failed, where it opens it,
        base: the run to read it beside}, or None for no line. does: the word of
        ai_at_work.py, "" for no AI at work; tool: what the AI has asked for longer than a moment."""
        if not does:
            return None
        run = self.status()
        if does == "waits":
            return _line("Waiting for you", "Finish what you are writing first. Enter or Save keeps it, Esc leaves it")
        if run.get("running"):
            says, more = self._how(run)
            more = ", then ".join([more, *self._after(str(run["name"]))])
            return _line(says, more, run=str(run["name"]), stop=True)
        ended, until = self._end
        if self._clock() < until:
            name, how = str(ended["name"]), ended["status"]
            if how == "starts":
                return _line(f"Starting {name}", "")
            folder = runs.run_folder(self._runner.root, name)
            took = None if seeds.is_seeds(folder) else ended.get("seconds")  # of several runs the page adds them up
            more = f"It took {span(took)}" if took and how == "finished" else ""
            see = how if how != "stopped" else ""
            return _line(f"{name} {ENDS[how]}", more, run=name, see=see, base=self._base(name) if see else "")
        return _line(TOOLS[tool], "") if tool in TOOLS else None

    def _after(self, name: str) -> list[str]:
        """The runs that the AI chat asked for with this one, and that wait for it."""
        asked = self._runner.of_chat
        return asked[asked.index(name) + 1 :] if name in asked else []

    def _how(self, run: Mapping[str, Any]) -> tuple[str, str]:
        """What goes, and how far it is."""
        name, batch, study, fits = str(run["name"]), run.get("batch"), run.get("study"), run.get("calibration")
        so_far = f"{span(run['seconds'])} so far" if run.get("seconds") else "starting"
        if batch:
            return BATCHES.get(batch.get("kind"), "Making small test runs"), so_far
        if study:
            return f"Running {name}", _far(study["done"], study["of"], study["left"], so_far)
        folder = runs.run_folder(self._runner.root, name)
        if fits:
            passes, limit = len(fits["passes"]), fits.get("limit")
            at = f"pass {passes + 1} of at most {limit}" if limit else f"pass {passes + 1}"
            return f"Calibrating {name}", f"{at}, {so_far}"
        meta = _meta(folder)
        if "seeds" in meta and "options" not in meta:
            there = seeds.run_metas(folder)
            done = [m for m in there.values() if m.get("status") == "finished"]
            return f"Running {name}", _far(
                len(done), len(meta["seeds"]), self._left(name, there, len(meta["seeds"])), so_far
            )
        like, gone = self._like(name, meta), self._gone(name, meta)
        left = like - gone if like else 0
        return f"Running {name}", f"about {span(left)} left" if left >= 1 else f"{span(gone)} so far"

    def _gone(self, name: str, meta: Mapping[str, Any]) -> float:
        """The seconds since a run that goes began."""
        now, said = self._clock(), _seconds(dict(meta), True) or 0.0
        return now - self._first.setdefault(name, now - said)

    def _left(self, name: str, there: Mapping[int, dict], of: int) -> float | None:
        """The seconds that the others of several runs still take, as those that are over took; None before one is."""
        go = {k: m for k, m in there.items() if runs.going(m)}
        gone = [self._gone(f"{name}/{k}", m) for k, m in go.items()]
        self._most = max(self._most, len(go))
        done = [m["seconds"] for m in there.values() if m.get("status") == "finished" and m.get("seconds")]
        if not done:
            return None
        took = statistics.median(done)
        waiting, free = of - len(there), self._most - len(go)
        now = took if waiting and free else max((took - s for s in gone), default=0.0)
        return now + took * math.ceil(max(0, waiting - free) / self._most)

    def _like(self, name: str, meta: Mapping[str, Any]) -> float | None:
        """The seconds that the newest finished run took that is like this one: the same steps of the same households."""
        if self._takes[0] != (key := f"{name} {meta.get('key')}"):
            there = [_seconds(was, False) for was in self._others(name, meta).values() if "carried_on" not in was]
            self._takes = (key, there[0] if there and "carried_on" not in meta else None)
        return self._takes[1]

    def _base(self, name: str) -> str:
        """What a run of a scenario is read beside: the run that it was given, else the newest of the project as it is with the same
        households; "" for none."""
        folder = runs.run_folder(self._runner.root, name)
        meta = next(iter(seeds.run_metas(folder).values()), {}) if seeds.is_seeds(folder) else _meta(folder)
        given = Path(str(meta.get("base_run") or "")).name
        if given and (folder.parent / given).is_dir():
            return given
        others = self._others(name, meta) if meta.get("scenario") else {}
        return next((n for n, was in others.items() if not was.get("scenario")), "")

    def _others(self, name: str, meta: Mapping[str, Any]) -> dict[str, dict]:
        """The finished runs of the same flow and options, the newest first."""
        there = {f.name: _meta(f) for f in runs.run_folder(self._runner.root, name).parent.glob("*") if f.name != name}
        like = {
            n: was
            for n, was in there.items()
            if was.get("status") == "finished" and all(k in meta and was.get(k) == meta[k] for k in LIKE)
        }
        return dict(sorted(like.items(), key=lambda it: str(it[1].get("ended")), reverse=True))


def _line(says: str, more: str, run: str = "", stop: bool = False, see: str = "", base: str = "") -> dict:
    return {"says": says, "more": more, "run": run, "stop": stop, "see": see, "base": base}


def _far(done: int, of: int, left: float | None, so_far: str) -> str:
    time = so_far if left is None else f"about {span(left)} left" if left >= 1 else "nearly finished"
    return f"{done} of {of} runs done, {time}"


def span(seconds: float) -> str:
    """40 s, 8 min, 1 h 20 min: rounded, so that it does not change each second."""
    if seconds < 57:
        return f"{max(5, 5 * round(seconds / 5)) if seconds >= 10 else max(1, round(seconds))} s"
    minutes = max(1, round(seconds / 60))
    return f"{minutes} min" if minutes < 90 else f"{minutes // 60} h {minutes % 60} min"
