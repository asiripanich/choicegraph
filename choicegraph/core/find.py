"""`choicegraph find`: the value of one number at which a result is what a person wants, by running the model.

    what is asked (core.find_ask) ──> the values to try (core.find_search) ──> a batch of runs (core.extra_runs)
                                            ^                                        │
                                            └──── one number of each run beside the base ┘

Every run is the base with one number changed: the same households, the same draws and, in a loop, the road times that the base
ended on. So the results lie on a curve that is smooth enough to follow. What the search found so far is in the batch's own
file (`FIND` in batch.json) after every run, for the app to draw, and a search that was stopped goes on from its runs.

Those runs serve another question too: with another goal, another result to watch or other limits, the values that are there are
read again and only what lacks is run.

It moves a number of the project, never a coefficient, and runs the whole model. Matching observed targets by moving coefficients is
`choicegraph calibrate`.
"""

from __future__ import annotations

import re
import tempfile
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from ..errors import SpecError
from ..skimstore import is_store
from . import find_ask, find_search
from .check.graph import describe
from .compare_results.rows import keys_for, measured
from .editing import change_log
from .extra_runs import Asked, Batch, asked
from .find_ask import Knob, Wanted, Watched, show, show_change
from .find_search import End, Goal, Point
from .packages.step_dependencies import ALL
from .reporting.colour import mark, show as say
from .reporting.text_format import note
from .saved.extra_run_files import START
from .settings import coefficient_rows, scenarios
from .settings.fitted_values import written_by
from .settings.project_settings import ProjectDecl
from .start_run import NotRun, refuse_unready
from .world.skim_catalog import Scaling, held_skims, store_folders

FIND = "find"  # the search's own part of batch.json, and the kind of its batch
MARK = "# written by choicegraph find"  # the first line of a scenario that keeps an answer
ENDED = "the base as it ended"  # on the batch's board: START may be the base once more, from where it ended
SAID = {
    find_search.SHORT: "not reached",
    find_search.SEVERAL: "more than one value gives it",
    find_search.JUMPS: "the result jumps over it",
    find_search.TIRED: "not reached in the runs it was given",
}


@dataclass
class Search:
    """One search: what was asked, and what its runs said so far."""

    knob: Knob
    watched: Watched
    wanted: Wanted
    between: tuple[float, float]
    within: str | None
    most: int
    base: float = 0.0  # the result in the base
    tolerance: float = 0.0
    loop: float = 0.0  # what two runs of the same project differ by, as its loop ends before it has quite settled
    points: tuple[Point, ...] = ()
    made: int = 0  # the runs of them that this search made: the others were there
    seconds: float = 0.0
    end: End | None = None

    @property
    def goal(self) -> Goal:
        return Goal(self.wanted.of(self.base), self.tolerance, *self.between, self.most)

    def about(self) -> dict:
        """What batch.json says of it, which the app reads."""
        end = self.end
        return {
            "knob": self.knob.id,
            "own": self.knob.own,
            "between": list(self.between),
            "until": self.watched.said,
            "value": self.watched.value,
            "is": self.wanted.text,
            "within": self.within,
            "most": self.most,
            "base": self.base,
            "goal": self.goal.y,
            "tolerance": self.tolerance,
            "loop": self.loop,
            "points": [asdict(p) for p in self.points],
            "made": self.made,
            "seconds": round(self.seconds),
            "end": None
            if end is None
            else {
                "how": end.how,
                "best": None if end.best is None else asdict(end.best),
                "low": end.low,
                "high": end.high,
                "crossings": [[c.before.x, c.after.x, self.goal.tidy(c.at(self.goal.y))] for c in end.crossings],
            },
        }


# --------------------------------------------------------------------------- the command
def run_find(args) -> int:
    """Search, and say what was found. The exit code is 1 when a run failed or no value was found."""
    decl = ProjectDecl.load(args.project, flow=args.flow)
    knob = find_ask.knob(decl, args.what, skims_of(decl))
    between = limits(knob, args.between)
    if args.runs < find_search.FIRST:
        raise NotRun(f"--runs is at least {find_search.FIRST}: the first {find_search.FIRST} go together")
    if args.keep:
        _free(decl, args.keep)
    check(decl, knob, between[1])
    name = args.name or usual_name(knob)
    with Batch.open(
        args.project,
        kind=FIND,
        name=name,
        base=args.base,
        flow=args.flow,
        memory=args.memory,
        cores=args.cores,
        at_once=args.at_once,
        again=args.again,
    ) as batch:
        search = _asked(batch, knob, between, args)
        for line in lines(search, batch.base.name):
            say(line)
        end = follow(batch, search)
    say("")
    for line in answer(search):
        say(line)
    say(f"{runs_said(search)}, {search.seconds:.0f} s, in {batch.folder}")
    if end.how != find_search.MET or end.best is None:
        return 1
    if args.keep:
        path = keep(decl, args.keep, search, name)
        say(f"kept as {path}: {mark('next', f'choicegraph run {args.project} --scenario {args.keep}')}")
    return 0


def _asked(batch: Batch, knob: Knob, between: tuple[float, float], args) -> Search:
    """What was asked, with the table that it watches as the base has it."""
    name, rows = find_ask.split_watched(args.until)
    batch.board.also(ENDED, batch.base)
    tables = {
        s.panel.name: (s.panel, s.columns[0].pairs[0]) for s in batch.board.look(START, [ENDED]).shown if s.columns
    }
    start, before = tables[name][1] if name in tables else (None, None)
    if start is None or before is None:
        from .._closest_name import closest

        raise SpecError(f"--until {args.until}: the base has no table {name}{closest(name, list(tables))}")
    panel = tables[name][0]
    watched = find_ask.watched(panel, start.frame, keys_for(panel, [start]), rows, args.value)
    wanted = find_ask.wanted(getattr(args, "is"), watched.value)
    first = measured(start, before, panel, watched.keys, watched.value)
    search = Search(knob, watched, wanted, between, args.within, args.runs, base=first.base, loop=abs(first.change))
    if wanted.of(search.base) == search.base:
        raise SpecError(f"--is {wanted.text}: {watched.said} is that in the base already")
    if not search.base and wanted.kind == "percent":
        raise SpecError(f"--is {wanted.text}: {watched.said} is 0 in the base, and a percent of 0 is 0")
    asked_for = wanted.within(args.within, search.base, find_search.SHARE)
    search.tolerance = max(asked_for, search.loop)
    return search


def follow(batch: Batch, search: Search) -> End:
    """Run the values that the search asks for until it ends. Each run is read as it is made, so the app sees them come."""
    began = time.perf_counter()
    earlier = _earlier(batch, search.knob)
    values = [x for x in earlier if batch.find(_run_of(search.knob, x)) is not None]
    if batch.about.get(FIND) and not _same(batch.about[FIND], search):  # another question: its own runs come on top
        search.most += len(values)
    own = search.knob.own
    mine = (Point(own, search.base, own=True),) if search.between[0] <= own <= search.between[1] else ()
    search.points = (*mine, *(p for p in _measured(batch, search, values) if p.x != own))
    while True:
        batch.say(**{FIND: search.about()})
        next_ = find_search.after(search.points, search.goal)
        search.seconds = time.perf_counter() - began
        if isinstance(next_, End):
            search.end = next_
            batch.say(**{FIND: search.about()})
            return next_
        batch.say(**{FIND: {**search.about(), "next": next_}})
        for p in _measured(batch, search, next_):
            search.points = (*search.points, p)
            search.made += 1
            say(_line(search, p))


def _measured(batch: Batch, search: Search, values: Sequence[float]) -> list[Point]:
    """Run these values, all that are not there yet, and read what each gave."""
    if not values:
        return []
    each = {x: _run_of(search.knob, x) for x in values}
    made = batch.make(list(each.values()))
    lost = [x for x, run in each.items() if made[run.name] is None]
    if lost:
        what = ", ".join(f"{x:g}" for x in lost)
        raise NotRun(
            f"the run with {search.knob.name} at {what} failed, so the search stops: {batch.why(each[lost[0]].name)}. The runs "
            "that finished stay, and the same command goes on from them"
        )
    out = []
    for x, run in each.items():
        m = batch.measure(run.name, search.watched.panel, search.watched.keys, search.watched.value)
        ends = (None, None) if m.range is None else (m.base + m.range[0], m.base + m.range[1])
        out.append(Point(x, m.value, *ends))
    return out


def _run_of(knob: Knob, x: float) -> Asked:
    return asked(run_name(knob, x), knob.changes(x), f"{knob.name} at {x:g}, for choicegraph find")


def _earlier(batch: Batch, knob: Knob) -> list[float]:
    """The values that this batch ran before, in their order."""
    before = batch.about.get(FIND) or {}
    if before.get("knob") != knob.id:
        return []
    return [p["x"] for p in before.get("points", []) if not p["own"]] + list(before.get("next", []))


def _same(before: dict, search: Search) -> bool:
    now = search.about()
    return all(before.get(k) == now[k] for k in ("knob", "between", "until", "value", "is", "within"))


def run_name(knob: Knob, x: float) -> str:
    """The name of the run with a value: costPerMile-33.32."""
    return f"{_plain(knob.name)}-{x:g}".replace("--", "-minus-")


def usual_name(knob: Knob) -> str:
    """The folder in runs/ of a search that is given no name."""
    return f"find-{_plain(knob.name)}"


def _plain(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.]+", "-", name).strip("-._") or "value"


def limits(knob: Knob, between: Sequence[str]) -> tuple[float, float]:
    """The lowest and the highest value to look between, in either order."""
    low, high = sorted(knob.value(text, "--between") for text in between)
    if low == high:
        raise SpecError(f"--between {between[0]} {between[1]}: two different values, the lowest and the highest to try")
    return low, high


def check(decl: ProjectDecl, knob: Knob, x: float) -> None:
    """Refuse the search when check finds a problem in the project with the number at x, or when nothing in the run reads it."""
    with tempfile.TemporaryDirectory(prefix="choicegraph-find-") as scratch:
        file = Path(scratch) / f"{run_name(knob, x)}{scenarios.SUFFIX}"
        file.write_text(yaml.safe_dump(knob.changes(x), sort_keys=False, allow_unicode=True), encoding="utf-8")
        graph = describe(decl.root, None, None, flow=decl.flow, scenario=file)
        if graph.problems:
            problems = [p.replace(f"{scratch}/", "") for p in graph.problems]
            raise NotRun(
                f"check found problems in the project with {knob.name} at {x:g}, so nothing was run:", problems
            )
        refuse_unready(graph)
    if knob.part == find_ask.CONSTANTS:
        read = coefficient_rows.split(knob.name, knob.name)[0] in graph.constants_read
    else:
        names = {name for t in graph.touched[: len(graph.plan.steps)] for where, name in t.reads if where == "skims"}
        read = ALL in names or bool(Scaling({knob.name: x}, "").given(names))
    if not read:
        raise NotRun(f"no step of the run reads {knob.name}, so no result moves with it")


def skims_of(decl: ProjectDecl) -> list[str]:
    """The skims in the project's stores; none while they are not made."""
    folders = store_folders(decl.skims, decl.root, decl.options)
    if not folders or not all(map(is_store, folders)):
        return []
    return sorted(held_skims(folders))


# --------------------------------------------------------------------------- the answer as a scenario
def _free(decl: ProjectDecl, name: str) -> Path:
    path = decl.root / scenarios.FOLDER / f"{name}{scenarios.SUFFIX}"
    if not scenarios._NAME.fullmatch(name):
        raise SpecError(f"--keep {name!r}: a scenario's name is letters, digits, '-', '_' and '.'")
    if path.exists() and not written_by(path, MARK):
        raise SpecError(f"--keep {name}: the project has a scenario of this name already; give another")
    return path


def keep(decl: ProjectDecl, name: str, search: Search, run: str) -> Path:
    """Write the answer as scenarios/NAME.yaml. run: the search's folder in runs/."""
    path = _free(decl, name)
    assert search.end is not None and search.end.best is not None
    text = kept_text(search.knob, search.end.best.x, search.watched.said, search.wanted.text, run)
    with change_log.written(decl.root, change_log.SOUGHT, run):
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return path


def kept_text(knob: Knob, x: float, until: str, is_: str, run: str) -> str:
    said = {"description": f"{knob.name} at {x:g}, where {until} is {is_}", **knob.changes(x)}
    return f"{MARK}, runs/{run}\n{yaml.safe_dump(said, sort_keys=False, allow_unicode=True, width=120)}"


def kept_from(path: Path) -> str | None:
    """The search, by its folder in runs/, whose answer a scenario keeps; None for a scenario of another kind."""
    first = path.read_text(encoding="utf-8").partition("\n")[0]
    return first.removeprefix(f"{MARK}, runs/").strip() if first.startswith(MARK) else None


# --------------------------------------------------------------------------- in words
def lines(search: Search, base: str) -> list[str]:
    """The search in words, before its runs."""
    knob, goal, value = search.knob, search.goal, search.watched.value
    own = "read times" if knob.part == find_ask.SKIMS else "now"
    low, high = search.between
    out = [
        f"{mark('strong', knob.name)}, {own} {knob.own:g}, between {low:g} and {high:g}",
        f"until {mark('strong', search.watched.said)} ({value}) is {mark('strong', search.wanted.text)}: "
        f"{show(goal.y, value)}, from {show(search.base, value)} in {base}; {show(search.tolerance, value)} more or less will do",
    ]
    if search.loop and search.loop == search.tolerance:
        out.append(
            note("two runs of the project as it is differ by that much, as its loop ends before it has quite settled")
        )
    return [*out, ""]


def runs_said(search: Search) -> str:
    count = sum(not p.own for p in search.points)
    before = count - search.made
    return f"{count} runs{f', {before} of them there before' if before else ''}"


def _line(search: Search, p: Point) -> str:
    value = search.watched.value
    chance = "" if p.low is None or p.high is None else f" ± {show((p.high - p.low) / 2, value)}"
    return (
        f"  {search.knob.name} {mark('strong', f'{p.x:g}')}: {show(p.y, value)}{chance}, "
        f"{show_change(p.y, search.base, search.wanted, value)}"
    )


def answer(search: Search) -> list[str]:
    """What came of it, in words."""
    end, knob, value = search.end, search.knob, search.watched.value
    assert end is not None and end.best is not None
    gives = f"gives {show(end.best.y, value)}, {show_change(end.best.y, search.base, search.wanted, value)}"
    if end.how == find_search.MET:
        out = [f"{mark('good', f'{knob.name} {end.best.x:g}')} {gives}"]
        if end.low is not None and end.high is not None:
            out.append(f"by chance alone it could be from {end.low:.4g} to {end.high:.4g}")
            if end.high - end.low > (search.between[1] - search.between[0]) / 2:
                out.append(
                    note("chance leaves it this wide with so few households; a run of more of them says it closer")
                )
        return out
    out = [f"{mark('bad', SAID[end.how])}: "]
    low, high = search.between
    if end.how == find_search.SHORT:
        out[0] += f"nothing from {low:g} to {high:g} gives it. The nearest, {knob.name} {end.best.x:g}, {gives}"
    elif end.how == find_search.SEVERAL:
        at = ", ".join(
            f"about {search.goal.tidy(c.at(search.goal.y)):g} (between {c.before.x:g} and {c.after.x:g})"
            for c in end.crossings
        )
        out[0] += f"{at}. Give --between around one of them"
    elif end.how == find_search.JUMPS:
        (c,) = end.crossings
        out[0] += (
            f"{show(c.before.y, value)} at {c.before.x:g} and {show(c.after.y, value)} at {c.after.x:g}, with nothing between"
        )
    else:
        (c,) = end.crossings
        out[0] += f"it lies between {c.before.x:g} and {c.after.x:g}; the same command with more --runs goes on"
    return out
