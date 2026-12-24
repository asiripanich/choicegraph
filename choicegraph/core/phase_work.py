"""The work of each phase of a run in blocks (core.blocks): what a process does from the moment it starts to the save it
leaves.

    shared        every household, from the inputs up to where the blocks start, or up to the loop (core.passes)
    SharedPass    every household, the steps of a pass of the loop up to the last where households meet
    Block         one block's share of the households, from the shared phase's save on
    OncePass      the steps of a pass that run once for the whole region, on what its blocks add up

Each is called as `work(rank, size, job, team)` in a process that core.team starts; the last three hold what else they
start from. It opens the project, runs its steps, saves under `job.folder` (core.layout) and returns the few numbers and
records the hub needs. `run_shared` runs either of the first two, on one process or on several.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from .block_plan import Plan
from .board import Board
from .choice import ChoiceSummary
from .combine import write_sums
from .depends import node_id
from .layout import Layout, block_saves, shared_saves
from .options import STATE_OPTION
from .phases import BLOCKS, ONCE
from .progress import memory
from .project import Project, _LoopState
from .reasons import end_households
from .runplan import PlanLoop
from .team import Job, Team, Work, run_alone, run_team, threads_for

if TYPE_CHECKING:
    from .matrices import Msa


@dataclass
class Outcome:
    """What a run in blocks did, as the last line of `run` says it."""

    blocks: int
    at_once: int
    rows: int  # choice rows
    phase_peaks_gb: dict  # the shared phase, the blocks phase, the combine phase: own memory at its peak, summed over the processes alive together (hub included)
    skipped: dict  # households and share
    slowest: str
    folder: Path | None
    seconds: dict = field(default_factory=dict)  # per phase
    households: int = 0  # the run's households, as the shared phase loaded them
    block_peaks_gb: list = field(default_factory=list)  # each block's peak, by block
    block_households: list = field(default_factory=list)  # each block's households, by block
    passes: list = field(default_factory=list)  # a loop in blocks: each pass's seconds and peak by phase (core.passes)
    loop_passes: int = 0  # a loop in blocks: how many passes it ran
    shared_procs: int = 1  # the processes the shared phase ran on, each with a keyed share of the households


# --------------------------------------------------------------------------- the shared phase
def run_shared(job: Job, work: Work, board: Board, processes: int) -> dict:
    """The shared phase on so many processes, and what one process would return of it: counts add up, the rest is every
    process's own."""
    if processes == 1:
        return run_alone(job, work, board=board)
    firsts = run_team(processes, job, work, env=threads_for(processes), board=board)
    return {
        **firsts[0],
        "rows": sum(f["rows"] for f in firsts),
        "peak": None if any(f["peak"] is None for f in firsts) else sum(f["peak"] for f in firsts),
        "households": sum(f["households"] for f in firsts),
        "skipped_ids": [i for f in firsts for i in f["skipped_ids"]],
    }


def shared(rank: int, size: int, job: Job, team: Team) -> dict:
    """Every household, or a keyed share of them on each of several processes: the steps up to where the blocks start.
    With a loop in passes, the steps before the loop, which run once whatever they are (a loop among them runs whole);
    each pass starts from what they left."""
    where = shared_saves(job.folder, size)[rank]
    plan, request = job.plan, job.request
    assert plan.split is not None  # a plan with no split runs in one piece
    stop = plan.split.position if plan.loop is None else plan.loop.first
    project = Project(
        request.decl(),
        request.packages,
        {**request.options, STATE_OPTION: True},  # the blocks start from the state, kept in the run or not
        run_id=job.run_id,
        run_dir=job.folder if rank == 0 else where / "run",  # what several processes write is the same in each
        team=team,
        graph=plan.graph,
    )
    project._warm_prices = job.warm_prices
    project.log._stream_to(where / "log")
    if size > 1 and project._skip._total is None:  # a project with no inputs: every process still adds its share up
        project._skip.share_total(team)
    skip_total = project._skip.total()  # the whole region's weight, before any household is skipped
    project._mode = job.mode
    project._walk(project.plan, 0, stop, job.mode)
    project._upto = (stop, False)
    project.save(where)
    return {
        **_counts(project),
        "skip_total": skip_total,
        "steps": len(project.progress.rows),
        "versions": project.world.skim_catalog.version_records(),
    }


def _counts(project: Project) -> dict:
    """What the hub adds up over the processes and the blocks."""
    households = project.world._rows.get("households")
    return {
        "rows": project.log.count(),
        "peak": memory().peak,
        "households": 0 if households is None else households.height,
        "skipped_ids": sorted(project._skip._skipped),
    }


# --------------------------------------------------------------------------- a loop in passes
@dataclass(frozen=True)
class Turn:
    """Where a loop in passes (core.passes) stands as a phase starts."""

    k: int  # the pass
    versions: list[dict]  # the skim versions, as the passes before left them
    skipped: frozenset[int]  # the households skipped so far, which a save made before that still holds
    after: bool = False  # pass k was the last: the phase runs the steps after the loop


def _enter(project: Project, loop: PlanLoop, turn: Turn, block: bool = False) -> None:
    """Make a project that opened a save ready to run a phase of `turn`: the loop's state at this pass, and the skim
    versions as the passes before left them."""
    project._keep_versions = loop.keep_versions
    project.world.skim_catalog.set_versions(turn.versions, loop.keep_versions)
    if not turn.after:
        project._loop = _LoopState(loop, block=block)
        project._loop.begin(turn.k)
        project.progress._at = (loop.name, turn.k)


def _run_to(project: Project, stop: int, mode: str) -> None:
    """Run from where the project stands to position `stop` of the plan, each step once: the hub goes round the loop."""
    project._run_range(project._upto[0] if project._upto else 0, stop, mode)
    project._upto = (stop, False)


@dataclass(frozen=True)
class SharedPass:
    """Every household (or a keyed share on each of several processes): the steps of a pass up to the last where households
    meet."""

    start: Path  # the save of the steps before the loop
    turn: Turn
    stop: int  # the position in the plan to stop before
    prices: Path | None  # the save of the pass before, whose shadow prices this one starts from

    def __call__(self, rank: int, size: int, job: Job, team: Team) -> dict:
        loop = job.plan.loop
        assert loop is not None
        where = shared_saves(job.folder, size)[rank]
        project = Project._resume(self.start, where, shared=True, team=team, skims=self.turn.versions)
        project.graph = job.plan.graph
        project._warm_prices = job.warm_prices  # the first pass's prices: the base run's (later: the pass before)
        project._skip._total = job.skip_total
        _enter(project, loop, self.turn)
        project._skip._skipped = set(self.turn.skipped)
        project._skip.remove()
        if self.prices is not None:
            for path in sorted(Layout(self.prices, flat=True).shadow.glob("*.parquet")):
                project.results[path.stem] = ChoiceSummary(path.stem, "", "", 0, shadow=pl.read_parquet(path))
        _run_to(project, self.stop, job.mode)
        project.save(where, final=False)
        return _counts(project)


@dataclass(frozen=True)
class OncePass:
    """What a pass does once for the whole region: add up the blocks' shares of the loop's matrices, average them over the
    passes, run the steps that need them (the road assignment), and say how far the demand moved."""

    start: Path  # the save of the steps before the loop
    turn: Turn
    saves: list[Path]  # of the pass's blocks
    msa: dict[str, Msa]  # the matrices, averaged over the passes before

    def __call__(self, rank: int, size: int, job: Job, team: Team) -> dict:
        plan, loop = job.plan, job.plan.loop
        assert loop is not None
        project = Project._load(self.start, only=_tables_read(plan), run_dir=job.folder, skims=self.turn.versions)
        project.graph = plan.graph
        _enter(project, loop, self.turn)
        state = project._loop
        assert state is not None
        state.msa = self.msa
        project._mode = job.mode
        packages = project.declarations.packages
        for s in plan.steps_in(BLOCKS, "in"):
            packages[s.package].steps[s.index].sum_blocks(project, self.saves)
        for s in plan.steps_in(ONCE, "in"):
            pkg = packages[s.package]
            if s.package not in project._ran:
                project._enter(s.package, job.mode)
            with project.progress.step(pkg, s.index):
                project._run_once(pkg, pkg.steps[s.index], job.mode)
        change = state.change()
        done = loop.demand_change is not None and change is not None and change < loop.demand_change
        row = {
            "demand_change": change,
            "trips": state.trips(),
            "skim_change": state.skim_change,
            "converged": done,
            "reported": dict(state.reported),
        }
        return {
            "row": row,
            "done": done,
            "msa": state.msa,
            "versions": project.world.skim_catalog.version_records(),
            "steps": project.progress.rows,
            "made": project._made,
        }


def _tables_read(plan: Plan) -> dict[str, set[str] | None]:
    """The tables the steps that run once a pass read, every column of each: what the process that runs them loads
    of the save (a household table is never one of them: the plan refuses it). What else they read, such as
    od_matrices, is no table there."""
    steps = {node_id(s.package, s.index) for s in plan.steps_in(ONCE, "in")}
    return {table: None for t in plan.graph.touched if t.step in steps for table, _ in t.reads}


# --------------------------------------------------------------------------- the blocks
@dataclass(frozen=True)
class Block:
    """One block's share of the households: every step after the shared phase, or those of `turn`."""

    # what the blocks load their households from: the save of each process of the shared phase, which divide the blocks (the
    # keyed split is nested: block b of B is inside process b // (B / N) of N), or the save of each block of a pass
    saves: list[Path]
    turn: Turn | None = None  # of a loop in passes
    stop: int | None = None  # the position in the plan to stop before; None: the end of the run
    keep_log: bool = False  # its log goes on from the save's, for steps that read the choices made before
    sums: bool = True  # leave its share of the summaries that the combine phase adds up

    def __call__(self, rank: int, size: int, job: Job, team: Team) -> dict:
        where, turn = block_saves(job.folder, size)[rank], self.turn
        project = Project._resume(
            self.saves[rank // (size // len(self.saves))],
            where,
            team=team,
            keep_log=self.keep_log,
            skims=None if turn is None else turn.versions,
        )
        project.graph = job.plan.graph
        project._skip._total = job.skip_total
        if turn is None:
            project.finish()
        else:
            assert job.plan.loop is not None
            _enter(project, job.plan.loop, turn, block=True)
            end_households(project.world, turn.skipped)
            _run_to(project, len(project.plan) if self.stop is None else self.stop, job.mode)
        if self.sums:
            write_sums(project, where)
        project.save(where, final=False)
        return {**_counts(project), "slowest": project.progress.slowest()}
