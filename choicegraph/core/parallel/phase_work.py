"""The work of each phase of a run in blocks (core.parallel.blocks): what a process does from the moment it starts to
the save it leaves.

    shared        every household, from the inputs up to where the blocks start, or up to the loop (core.parallel.passes)
    SharedPass    every household, the steps of a pass of the loop up to the last where households meet
    Block         one block's share of the households, from the shared phase's save on
    OncePass      the steps of a pass that run once for the whole region, on what its blocks add up

Each is called as `work(rank, size, job, team)` in a process that core.parallel.processes starts; the last three hold
what else they start from. It opens the project, runs its steps, saves under `job.base` (core.world.layout) and gives
the hub (core.parallel.hub) a `PhaseResult` back.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import polars as pl

from ...machine.memory import memory
from ..choices.choice import ChoiceSummary
from ..packages.decl import HOUSEHOLDS
from ..packages.depends import ALL, node_id
from ..packages.phases import BLOCKS, ONCE
from ..panels import kept
from ..project import Project
from ..saved import runs
from ..saved.resume import Made
from ..steps.team import Carried, Team
from ..world.crossing import Crossing, crossings_of_blocks, links_named, links_of
from ..world.layout import Layout, block_saves, shared_saves
from ..world.links import household_links, partitioned_entities
from .block_plan import Plan
from .combine import write_sums
from .processes import Job


@dataclass(frozen=True)
class PhaseResult:
    """What a process gives the hub back of its phase, besides what it saved."""

    carried: Carried  # for the next phase
    rows: int  # the choice rows it logged
    households: int  # those it holds
    peak: int | None  # the most memory it held, in bytes
    steps: list[dict]  # a row for each step it ran (core.reporting.progress)
    made: dict[str, Made]  # what the steps so far were made of (core.saved.resume)
    named: dict[tuple[str, str], Crossing]  # by step and link: `_named`


def _watched(project: Project, job: Job) -> Project:
    """The project, which runs no step once another run has taken the run's folder."""
    if job.out is not None and job.key is not None:
        project._still_there = runs.claim(job.out, job.key)
    return project


def _logged(project: Project) -> int:
    """The choice rows in its log. Every process holds the choices of a whole table (zones), and the first counts them."""
    return project.log.count(partitioned_entities(project.declarations) if project._team.rank else None)


def _result(project: Project, logged: int = 0) -> PhaseResult:
    """logged: the choice rows its log held before the phase."""
    households = project.world._rows.get(HOUSEHOLDS)
    skip = project._skip
    return PhaseResult(
        Carried(skip.total(), skip.households, project.world.skim_catalog.version_records(), project._loop),
        rows=_logged(project) - logged,
        households=0 if households is None else households.height,
        peak=memory().peak,
        steps=project.progress.rows,
        made=project._made,
        named=_named(project),
    )


def _named(project: Project) -> dict[tuple[str, str], Crossing]:
    """The links to rows that another process or block holds, that the steps which ran name and do not visibly go by."""
    if not (found := project.world._crossing):
        return {}
    ran = {node_id(r["package"], r["step"] - 1): f"{r['package']}.{r['name']}" for r in project.progress.rows}
    steps = [t for t in project.graph.touched if t.step in ran]
    return {(ran[t.step], link): found[link] for t in steps for link in sorted(found.keys() & links_named(t))}


def together(results: list[PhaseResult]) -> PhaseResult:
    """What one process that held every household would give back, of processes that held a share each: counts add up,
    and the rest is the same in every one of them."""
    first, peaks = results[0], [r.peak for r in results if r.peak is not None]
    return replace(
        first,
        carried=replace(first.carried, skipped={h: w for r in results for h, w in r.carried.skipped.items()}),
        rows=sum(r.rows for r in results),
        households=sum(r.households for r in results),
        peak=sum(peaks) if len(peaks) == len(results) else None,
        named={at: Crossing.together(r.named[at] for r in results if at in r.named) for r in results for at in r.named},
    )


# --------------------------------------------------------------------------- the shared phase
def shared(rank: int, size: int, job: Job, team: Team) -> PhaseResult:
    """Every household, or a keyed share of them on each of several processes: the steps up to where the blocks start.
    With a loop in passes, the steps before the loop, which run once whatever they are (a loop among them runs whole);
    each pass starts from what they left."""
    where = shared_saves(job.base, size)[rank]
    plan, request = job.plan, job.request
    assert plan.split is not None  # a plan with no split runs in one piece
    project = Project(
        request.decl(),
        request.packages,
        request.options,
        run_id=job.run_id,
        run_dir=job.folder if rank == 0 else where / "run",  # what several processes write is the same in each
        team=team,
        graph=plan.graph,
    )
    _watched(project, job).warm = job.warm
    project.log._stream_to(where / "log")
    project._skip.total()  # worked out before any household is skipped, for the phases after this one
    _refuse_crossing(project, plan, job.blocks)
    project._run_to(plan.split.position if plan.loop is None else plan.loop.first, job.mode)
    project.save(where, final=False)
    if plan.loop is not None:
        project._start_loop(plan.loop)
    return _result(project)


def _refuse_crossing(project: Project, plan: Plan, blocks: int) -> None:
    """Stop before the first step, and not once the shared phase is done, when a step of the blocks reads through a link of
    the inputs that leads from one block to another. What a step of the shared phase changes on the way, the blocks see
    for themselves (`Project._run_to`)."""
    decl, world, whose = project.declarations, project.world, household_links(project.declarations)
    places = [s.position for s in plan.in_phase(BLOCKS)]
    noted = {t.step: t for t in plan.graph.touched}
    steps = [noted[node_id(*at)] for at in project.plan.steps]
    before = set().union(*(t.writes for t in steps[: min(places, default=0)]))
    if any((table, link.name) in before for table, links in whose.items() for link in links):
        return  # persons move
    first = {links[0].id for links in whose.values()}  # they say whose a row is, so they lead to no other block
    links = []
    for link in (decl.links[name] for name in set().union(*(links_of(decl, steps[k]) for k in places)) - first):
        ends = {link.source, link.target}
        if ends <= {HOUSEHOLDS, *whose} and before.isdisjoint({(link.source, link.name), *((e, ALL) for e in ends)}):
            links.append(link.id)
    found = {name: some for name, some in world._crossing.items() if name in links}
    project._refuse_crossing(crossings_of_blocks(world, links, blocks) | found, places, blocks=True)


# --------------------------------------------------------------------------- a loop in passes
@dataclass(frozen=True)
class SharedPass:
    """Every household (or a keyed share on each of several processes): the steps of a pass up to the last where households
    meet."""

    start: Path  # the save of the steps before the loop
    stop: int  # the position in the plan to stop before
    prices: Path | None  # the save of the pass before, whose shadow prices this one starts from
    measures: Path | None  # that of its last phase, whose measures stand until a step publishes them again

    def __call__(self, rank: int, size: int, job: Job, team: Team) -> PhaseResult:
        where = shared_saves(job.base, size)[rank]
        project = Project._resume(self.start, where, shared=True, team=team, carried=job.carried)
        if rank == 0:  # as `shared` does: what the steps write as they run is the run's
            project.run_dir = job.folder
        _watched(project, job).graph = job.plan.graph
        project.warm = job.warm  # the first pass's prices: the base run's (later: the pass before)
        if self.prices is not None:
            for path in sorted(Layout(self.prices, flat=True).shadow.glob("*.parquet")):
                project.results[path.stem] = ChoiceSummary(path.stem, "", "", 0, shadow=pl.read_parquet(path))
        _take_measures(project, self.measures)
        project._run_to(self.stop, loops=False)
        project.save(where, final=False)
        return _result(project)


def _take_measures(project: Project, save: Path | None) -> None:
    """Give a project the measures that the pass before left."""
    if save is not None:
        project.world._take_measures(Layout(save, flat=True).world)


@dataclass(frozen=True)
class OncePass:
    """What a pass does once for the whole region: add up the blocks' shares of the loop's matrices, average them over the
    passes, and run the steps that need them (the road assignment)."""

    saves: list[Path]  # of the pass's blocks, which hold the pass's own tables: each has every row of those read here

    def __call__(self, rank: int, size: int, job: Job, team: Team) -> PhaseResult:
        plan = job.plan
        project = Project._load(self.saves[0], only=_tables_read(plan), run_dir=job.folder, carried=job.carried)
        _watched(project, job).graph = plan.graph
        for s in plan.steps_in(BLOCKS, "in"):
            project.declarations.packages[s.package].steps[s.index].sum_blocks(project, self.saves)
        for s in plan.steps_in(ONCE, "in"):
            project._run_once(s.package, s.index)
        return _result(project)


def _tables_read(plan: Plan) -> dict[str, set[str] | None]:
    """The tables the steps that run once a pass read, every column of each: what the process that runs them loads
    of the save (a household table is never one of them: the plan refuses it). What else they read, such as
    od_matrices, is no table there."""
    steps = {node_id(s.package, s.index) for s in plan.steps_in(ONCE, "in")}
    return {table: None for t in plan.graph.touched if t.step in steps for table, _ in t.reads}


# --------------------------------------------------------------------------- the blocks
@dataclass(frozen=True)
class Block:
    """One block's share of the households: the steps from where its save stopped, those of a loop once each."""

    # what the blocks load their households from: the save of each process of the shared phase, which divide the blocks (the
    # keyed split is nested: block b of B is inside process b // (B / N) of N), or the save of each block of a pass
    saves: list[Path]
    stop: int | None = None  # the position in the plan to stop before; None: the end of the run
    keep_log: bool = False  # its log goes on from the save's, for steps that read the choices made before
    # the saves of the phases before the one it goes on from, whose choices neither log has (a table's logsum column reads them)
    earlier: tuple[list[Path], ...] = ()
    measures: Path | None = None  # the save of the pass before, when `saves` are older (`SharedPass.measures`)
    sums: bool = True  # leave its share of the summaries, and of the dashboard's tables, that the combine phase adds up

    def __call__(self, rank: int, size: int, job: Job, team: Team) -> PhaseResult:
        where = block_saves(job.base, size)[rank]
        mine = lambda saves: saves[rank // (size // len(saves))]
        project = Project._resume(
            mine(self.saves), where, team=team, saves=self.saves, keep_log=self.keep_log, carried=job.carried
        )
        _take_measures(project, self.measures)
        project._earlier_saves = [mine(saves) for saves in self.earlier]
        _watched(project, job).graph = job.plan.graph
        logged = _logged(project)
        project._run_to(len(project.plan) if self.stop is None else self.stop, loops=False)
        if self.sums:
            write_sums(project, where)
            if job.segments is not None:
                kept.write_part(project, job.segments, where)
        project.save(where, final=False)
        return _result(project, logged)
