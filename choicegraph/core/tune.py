"""`choicegraph tune PROJECT`: how many blocks of households are best run at once on this machine, saved as
`max_workers:` in local.yaml, a ceiling that `core.parallel.budget.pick` takes in place of `most_at_once`.

A small sample would make more blocks look less useful than they are, so the size of a BLOCK is kept and only how many
run together changes. At each number N it runs N blocks of 12,500 and N of 25,000 households (smaller when the project
has fewer than N times as many), times the blocks, and draws a line through the two: what starting a block costs and
what each household costs, with N busy. With that it predicts the whole project at N. Nothing is kept of these runs.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from .. import __version__
from ..machine import cores as _cores
from .check.graph import describe
from .parallel import blocks, budget
from .parallel.block_plan import Plan, make_plan
from .project import Project
from .reporting.colour import mark, show
from .reporting.run_status import Board
from .saved import runs
from .settings import local
from .start_run import NotRun, RunRequest, compile_ahead, has_loop

SIZE = 25_000  # households of the larger of the two blocks that are timed; the other has half
GAIN = 0.05  # a step up that predicts less than this much time saved ends the ladder
STEADY = 0.10  # a repeat further than this from the first means the machine is busy with other work
STEP = 1.6  # each number of the ladder is about this many times the one before


@dataclass(frozen=True)
class Timed:
    """Seconds of one run of N blocks: of its blocks, and of everything else."""

    blocks: float
    rest: float


@dataclass(frozen=True)
class Rung:
    """What was timed at one number of blocks at once, and the line through the two sizes."""

    at_once: int
    start: float  # seconds to start a block, with `at_once` busy
    rate: float  # seconds per household of a block
    rest: tuple[float, float]  # what is not blocks: a fixed part, and seconds per household of the run
    size: int  # households of the larger block timed
    small: Timed
    large: Timed

    def total(self, households: int, blocks_of_run: int) -> float:
        """The predicted seconds of the whole run in `blocks_of_run` blocks, `at_once` of them at a time."""
        rounds = math.ceil(blocks_of_run / self.at_once)
        fixed, per = self.rest
        return fixed + per * households + rounds * (self.start + households / blocks_of_run * self.rate)


def line(at_small: tuple[float, float], at_large: tuple[float, float]) -> tuple[float, float]:
    """(fixed, per unit) of the line through two points (size, seconds); a line through the larger point and nothing
    when noise would make either of them negative."""
    (small, t1), (large, t2) = at_small, at_large
    per = (t2 - t1) / (large - small)
    fixed = t1 - small * per
    if per <= 0 or fixed < 0:
        return (0.0, t2 / large) if per > 0 else (t2, 0.0)
    return fixed, per


def fit(at_once: int, size: int, small: Timed, large: Timed) -> Rung:
    """The rung of `at_once`, from a run of blocks of `size` // 2 households and one of blocks of `size`."""
    half = size // 2
    start, rate = line((half, small.blocks), (size, large.blocks))
    fixed, per = line((at_once * half, small.rest), (at_once * size, large.rest))
    return Rung(at_once, start, rate, (fixed, per), size, small, large)


def again(first: Rung, second: Rung) -> tuple[Rung, float]:
    """One rung of two timings of the same number: the line through their means, and how far apart the seconds they
    timed are, as a share of the first. Seconds that were timed are compared, not predictions: a prediction for blocks
    many times the size timed moves far more than the seconds do."""
    timed = lambda r: r.small.blocks + r.large.blocks
    mean = lambda a, b: Timed((a.blocks + b.blocks) / 2, (a.rest + b.rest) / 2)
    both = fit(first.at_once, first.size, mean(first.small, second.small), mean(first.large, second.large))
    return both, abs(timed(second) - timed(first)) / timed(first)


def ladder(default: int, cores: int) -> tuple[list[int], int | None]:
    """The numbers to try: the default and those above it, up to every core, and the one below it that is tried when the
    first step up is no better."""
    up = [default]
    while up[-1] < cores:
        up.append(min(cores, max(up[-1] + 1, round(up[-1] * STEP))))
    down = max(1, round(default / STEP))
    return up, down if down < default else None


def best(totals: dict[int, float]) -> int:
    """The fewest at once within GAIN of the fastest."""
    fastest = min(totals.values())
    return min(n for n, t in totals.items() if t <= fastest * (1 + GAIN))


def search(up: list[int], down: int | None, predict: Callable[[int], float | None]) -> dict[int, float]:
    """Climb while each step saves GAIN; the step down is tried when the first step up does not. `predict` times a
    number and gives the predicted seconds of the whole run, None when it cannot be tried. Returns the seconds by number."""
    totals: dict[int, float] = {}

    def tried(n: int) -> float | None:
        seconds = predict(n)
        if seconds is not None:
            totals[n] = seconds
        return seconds

    last = tried(up[0])
    for k, n in enumerate(up[1:]):
        seconds = tried(n) if last is not None else None
        if seconds is None or last is None or seconds > last * (1 - GAIN):
            if k == 0 and down is not None:
                tried(down)
            return totals
        last = seconds
    if len(up) == 1 and down is not None:
        tried(down)
    return totals


@dataclass
class _Trials:
    """The timed runs of a project."""

    request: RunRequest
    plan: Plan
    households: int
    budget_gb: float

    def size(self, at_once: int) -> int:
        """The households of the larger block at `at_once`."""
        return min(SIZE, self.households // at_once)

    def possible(self, at_once: int) -> bool:
        """Whether `at_once` blocks can be tried: big enough to time, and within the memory, now and in a whole run."""
        size = self.size(at_once)
        if size // 2 < budget.MIN_BLOCK_HOUSEHOLDS:
            return False
        room = budget.SPARE * self.budget_gb
        return (
            budget.blocks_gb(at_once * size, at_once, at_once) <= room
            and budget.fewest_blocks(self.households, self.budget_gb, at_once) is not None
        )

    def run(self, at_once: int, size: int) -> Timed:
        """N blocks of `size` households, N at once."""
        request = replace(self.request, options={**self.request.options, "sample": at_once * size})
        outcome = blocks.run(request, self.plan, at_once, at_once, board=Board(show=False), one_pass=True)
        took = outcome.phase_seconds
        return Timed(took.get("blocks", 0.0), sum(v for k, v in took.items() if k != "blocks"))

    def rung(self, at_once: int) -> Rung:
        size = self.size(at_once)
        return fit(at_once, size, self.run(at_once, size // 2), self.run(at_once, size))

    def total(self, rung: Rung) -> float:
        fewest = budget.fewest_blocks(self.households, self.budget_gb, rung.at_once)
        assert fewest is not None
        return rung.total(self.households, fewest)


def _bars(totals: dict[int, float], chosen: int) -> list[str]:
    most = max(totals.values())
    width = len(str(max(totals)))
    return [
        f"  {n:>{width}} at once  {'█' * max(1, round(32 * t / most)):<32} {t:7,.0f} s"
        + (mark("good", "  best") if n == chosen else "")
        for n, t in sorted(totals.items())
    ]


def _prepare(request: RunRequest) -> tuple[_Trials, int]:
    """The trials of a project and the default number at once, or NotRun saying why there is nothing to tune."""
    cores = _cores.available()
    if cores < 2:
        raise NotRun("there is nothing to tune: this run has one core, so it runs one block at a time")
    assert request.project is not None
    decl = request.decl()
    households = budget.count_households(decl, request.options)
    limit = budget.settle(None if request.memory is None else float(request.memory), decl)
    if households is None or limit is None:
        raise NotRun(
            "tune needs to know the households before a run and the machine's memory: "
            "name a households file under inputs: (or give --memory)"
        )
    graph = describe(request.project, request.packages, request.options, flow=request.flow)
    if graph.problems:
        raise NotRun("check found problems, so nothing was tried:", graph.problems)
    plan = make_plan(Project(decl, request.packages, request.options, build=False, graph=graph), graph)
    if plan.split is None or plan.problems or plan.whole_because or plan.made:
        why = "; ".join(plan.problems) or plan.whole_because or "households meet in every step, or rows are made first"
        raise NotRun(f"there is nothing to tune: this project runs in one piece ({why})")
    # by the cores, not by what an earlier tune found
    if why := budget.why_whole(households, cores):
        raise NotRun(f"there is nothing to tune: {households:,} households, {why}")
    trials = _Trials(replace(request, save=False, quiet=True), plan, households, limit.gb)
    return trials, budget.cores_at_once()


def tune(request: RunRequest, *, dry_run: bool = False, say: Callable[[str], None] = show) -> int | None:
    """Time numbers of blocks at once for the project of `request`, print them, and save the best as `max_workers:` in
    its local.yaml. Returns that number; None when the machine was too busy to say, and nothing was saved."""
    decl = request.decl()
    kept = budget.kept_skims_gb(decl, request.options)
    block = runs.busiest_block(decl.root, list(request.packages or decl.packages))
    with budget.keeping(kept), budget.learnt(block):  # as `run` estimates
        return _tune(request, dry_run, say)


def _tune(request: RunRequest, dry_run: bool, say: Callable[[str], None]) -> int | None:
    trials, default = _prepare(request)
    cores, households = _cores.available(), trials.households
    up, down = ladder(default, cores)
    if not any(trials.possible(n) for n in up):
        up = [n for n in range(default, 1, -1) if trials.possible(n)][:1]
    if not up:
        raise NotRun("there is nothing to tune: two blocks at once do not fit the memory")
    say(f"tune: {cores} cores, {households:,} households; nothing of these runs is kept, and Ctrl-C changes nothing")
    background = compile_ahead(replace(trials.request, compile=True)) if request.compile else None
    if background is not None:
        say(mark("quiet", "  compiling the kernels first (not timed)"))
        background.wait()
    probe = Project(request.decl(), request.packages, request.options, build=False)
    probe.world.skim_catalog.build_stores()

    rungs: dict[int, Rung] = {}
    spent: list[float] = []

    def predict(n: int) -> float | None:
        if not trials.possible(n):
            return None
        left = len([m for m in up if m > n]) + 2  # the ones above, and two repeats
        about = f", about {sum(spent) / len(spent) * left / 60:.0f} min left at the most" if spent else ""
        say(f"  trying {n} at once{about}")
        began = time.perf_counter()
        rungs[n] = trials.rung(n)
        spent.append(time.perf_counter() - began)
        return trials.total(rungs[n])

    totals = search(up, down, predict)
    if not totals:
        raise NotRun("there is nothing to tune: no number of blocks at once could be tried within the memory")
    leaders = sorted(totals, key=totals.__getitem__)[:2]
    for n in leaders if len(totals) > 1 else []:
        say(f"  {n} at once, again, to see how steady the machine is")
        both, apart = again(rungs[n], trials.rung(n))
        if apart > STEADY:
            say(
                mark(
                    "bad",
                    f"the machine is busy with other work: {n} at once took {apart:.0%} more or less time the second "
                    "time. Nothing was saved; run `choicegraph tune` again when it is quiet.",
                )
            )
            return None
        totals[n] = trials.total(both)
    chosen = best(totals)
    say(f"predicted time of the whole run of {households:,} households:")
    for text in _bars(totals, chosen):
        say(text)
    if dry_run:
        say(f"--dry-run: nothing saved. The line would be max_workers: {chosen}")
        return chosen
    comment = f"{time.strftime('%Y-%m-%d')}, {cores} cores, choicegraph {__version__}"
    path = local.save_max_workers(request.decl().root, chosen, _cores.machine(), comment)
    say(f"max_workers: {chosen} saved to {mark('next', str(path))}: runs use at most that many blocks at once")
    if has_loop(request.decl()):
        say(mark("quiet", "  timed on one pass of the loop, without the road assignment"))
    return chosen
