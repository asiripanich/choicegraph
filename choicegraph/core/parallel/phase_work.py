"""The work of each phase of a run in blocks (core.parallel.blocks): what a process does from the moment it starts to
the save it leaves.

    shared        every household, from the inputs up to where the blocks start, or up to the loop (core.parallel.loop_passes)
    SharedPass    every household, the steps of a pass of the loop up to the last where households meet
    Rest          one block's share of the households, or every one of them, from the saves of the phase before on
    OncePass      the steps of a pass that run once for the whole region, on what its blocks add up

Each is called as `work(rank, size, job, team)` in a process that core.parallel.processes starts; the last three hold
what else they start from. It opens the project, runs its steps, saves under `job.base` (core.world.run_folder_layout) and gives
the hub (core.parallel.block_manager) a `PhaseResult` back.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import polars as pl

from ...machine.memory import memory
from ..choices.choice import ChoiceSummary
from ..packages.block_phases import BLOCKS, COMBINE, ONCE
from ..packages.declarations import HOUSEHOLDS
from ..packages.step_dependencies import node_id
from ..project import Project
from ..result_tables import results_only_runs
from ..saved import runs
from ..saved.resume import Made
from ..steps.block_processes import Carried, Team
from ..world.block_rows import overlap
from ..world.links import partitioned_entities
from ..world.run_folder_layout import Layout, block_saves, shared_saves
from .block_plan import Plan
from .combine_phase import write_sums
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
    # the households skipped by each checkpoint that it saved a share of, by the position in the plan
    skipped: dict[int, dict[int, float]] = field(default_factory=dict)


def _watched(project: Project, job: Job) -> Project:
    """The project, which runs no step once another run has taken the run's folder."""
    if job.out is not None and job.key is not None:
        project._still_there = runs.claim(job.out, job.key)
    return project


def _logged(project: Project) -> int:
    """The choice rows in its log. Every process holds the choices of a whole table (zones), and the first counts them."""
    return project.log._own_rows(partitioned_entities(project.declarations) if project._team.rank else None)


def _result(project: Project) -> PhaseResult:
    households = project.world._rows.get(HOUSEHOLDS)
    skip = project._skip
    return PhaseResult(
        Carried(skip.total(), skip.households, project.world.skim_catalog.version_records(), project._loop),
        rows=_logged(project),
        households=0 if households is None else households.height,
        peak=memory().peak,
        steps=project.progress.rows,
        made=project._made,
        skipped=project._checkpoints.skipped,
    )


def together(results: list[PhaseResult]) -> PhaseResult:
    """What one process that held every household would give back, of processes that held a share each: counts add up,
    and the rest is the same in every one of them."""
    first, peaks = results[0], [r.peak for r in results if r.peak is not None]
    return replace(
        first,
        carried=replace(first.carried, skipped={h: w for r in results for h, w in r.carried.skipped.items()}),
        rows=sum(r.rows for r in results),
        households=sum(r.households for r in results),
        skipped={p: {h: w for r in results for h, w in r.skipped[p].items()} for p in first.skipped},
        peak=sum(peaks) if len(peaks) == len(results) else None,
    )


def _share_places(project: Project, job: Job, rank: int, *, whole: bool) -> None:
    """Have a process save its share of the checkpoints in its phase, but for one at its end: that is what it saves then.
    whole: it is the process that writes the run's own files."""
    places = {p: job.folder / "places" / str(p) / str(rank) for p in job.places}
    project._checkpoints.share(places, whole)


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
    _share_places(project, job, rank, whole=rank == 0)
    project._run_to(plan.split.position if plan.loop is None else plan.loop.first, job.mode)
    project.save(where, final=False)
    if plan.loop is not None:
        project._start_loop(plan.loop)
    return _result(project)


# --------------------------------------------------------------------------- a loop in passes
@dataclass(frozen=True)
class SharedPass:
    """Every household (or a keyed share on each of several processes): the steps of a pass up to the last where households
    meet."""

    before: tuple[list[Path], ...]  # the saves of the phases before the loop, whose choices its steps may read
    stop: int  # the position in the plan to stop before
    last: Path | None  # the save of the pass before, whose shadow prices and measures stand until they are made again

    def __call__(self, rank: int, size: int, job: Job, team: Team) -> PhaseResult:
        where = shared_saves(job.base, size)[rank]
        (start,) = self.before[-1]  # one process ran the last of them
        project = Project._resume(start, where, shared=True, team=team, carried=job.carried)
        if rank == 0:  # as `shared` does: what the steps write as they run is the run's
            project.run_dir = job.folder
        _watched(project, job).graph = job.plan.graph
        project.warm = job.warm  # the first pass's prices: the base run's (later: the pass before)
        _take_last(project, self.last)
        project.log._read_before(_logs(project, self.before, rank, size))
        project._run_to(self.stop, loops=False)
        project.save(where, final=False)
        return _result(project)


def _take_last(project: Project, save: Path | None) -> None:
    """Give the first phase of a pass the shadow prices and the measures that the pass before left. (None: there is none.)"""
    if save is not None:
        _take_prices(project, save)
        project.world._take_measures(Layout(save, flat=True).world)


def _take_prices(project: Project, save: Path) -> None:
    """Give a project the shadow prices in a save, by the name of the model."""
    for path in sorted(Layout(save, flat=True).shadow.glob("*.parquet")):
        project.results[path.stem] = ChoiceSummary(path.stem, "", "", 0, shadow=pl.read_parquet(path))


@dataclass(frozen=True)
class OncePass:
    """What a pass does once for the whole region: add up the blocks' shares of the loop's matrices, average them over the
    passes, and run the steps that need them (the road assignment)."""

    saves: list[
        Path
    ]  # of the pass's last blocks, which hold the pass's own tables: each has every row of those read here
    summing: tuple[
        list[Path], ...
    ]  # for each step of the pass in blocks, the saves with the blocks' shares of its sums

    def __call__(self, rank: int, size: int, job: Job, team: Team) -> PhaseResult:
        plan = job.plan
        project = Project._load(self.saves[0], only=_tables_read(plan), run_dir=job.folder, carried=job.carried)
        _watched(project, job).graph = plan.graph
        for s, saves in zip(plan.steps_in(BLOCKS, "in"), self.summing, strict=True):
            project.declarations.packages[s.package].steps[s.index].sum_blocks(project, saves)
        for s in plan.steps_in(ONCE, "in"):
            project._run_once(s.package, s.index)
        return _result(project)


def _tables_read(plan: Plan) -> dict[str, set[str] | None]:
    """The tables the steps that run once a pass read, every column of each: what the process that runs them loads
    of the save (a household table is never one of them: the plan refuses it). What else they read, such as
    od_matrices, is no table there."""
    steps = {node_id(s.package, s.index) for s in plan.steps_in(ONCE, "in")}
    return {table: None for t in plan.graph.touched if t.step in steps for table, _ in t.reads}


# --------------------------------------------------------------------------- the parts after the shared phase
@dataclass(frozen=True)
class Rest:
    """The steps of a part of the run after the shared phase (core.parallel.block_plan.Part), once each: on one block's share
    of the households, or on every household together."""

    # what its households are loaded from: the saves of the phase before, each with a share of them (of a process, or of a
    # block), whatever their number (core.world.block_rows)
    saves: list[Path]
    stop: int  # the position in the plan to stop before
    together: bool = False  # every household, or a keyed share of them on each of several processes that add up
    earlier: tuple[list[Path], ...] = ()  # the saves of every phase before it, whose choices its steps may read
    last: Path | None = None  # the save of the pass before, when `saves` are older (`SharedPass.last`)
    first: Path | None = None  # the checkpoint that the run carries on from, when it is the first phase after it
    loop: bool = False  # the loop that runs in passes comes after it
    sums: bool = True  # leave its share of the summaries, and of the dashboard's tables, that the combine phase adds up

    def __call__(self, rank: int, size: int, job: Job, team: Team) -> PhaseResult:
        where = (shared_saves if self.together else block_saves)(job.base, size)[rank]
        first = self.saves[overlap(rank, size, len(self.saves))[0]]
        project = Project._resume(
            first,
            where,
            team=team,
            saves=self.saves,
            shared=self.together,
            carried=job.carried,
            first=self.first,
            under=None if self.first is None else job.under,  # what this run saves says itself what it is
        )
        if self.together:
            if rank == 0:  # as `shared` does: what the steps write as they run is the run's
                project.run_dir = job.folder
            project.warm = job.warm
        if project._loop is not None and self.last is None:  # its pass has begun: `first` has the prices as they stand
            _take_prices(project, first)
        _take_last(project, self.last)
        project.log._read_before(_logs(project, self.earlier, rank, size))
        project._put_off = frozenset((s.package, s.index) for s in job.plan.steps if s.phase in (COMBINE, ONCE))
        _watched(project, job).graph = job.plan.graph
        _share_places(project, job, rank, whole=self.together and rank == 0)
        project._run_to(self.stop, loops=False)
        if self.sums:
            write_sums(project, where)
            if job.segments is not None:
                results_only_runs.write_part(project, job.segments, where)
        project.save(where, final=False)
        if self.loop:
            assert job.plan.loop is not None
            project._start_loop(job.plan.loop)
        return _result(project)


def _logs(project: Project, earlier: Sequence[list[Path]], rank: int, size: int) -> list[tuple[Path, bool]]:
    """The logs of the saves of earlier phases that hold choices of the households of this process, `rank` of `size`, each
    with whether it holds others' too. A household is in the save of its share, or, when a step made it, in that of
    the process that did."""
    if size == 1:
        return [(Layout.of(save).log, False) for saves in earlier for save in saves]
    key = project.declarations.entities[HOUSEHOLDS].key
    held = project.world._rows[HOUSEHOLDS][key].cast(pl.Int64).implode()
    out = []
    for saves in earlier:
        near = overlap(rank, size, len(saves))
        for k, save in enumerate(saves):
            there = pl.read_parquet(Layout.of(save).world / f"entity/{HOUSEHOLDS}.parquet", columns=[key])[key]
            ours = there.cast(pl.Int64).is_in(held)
            if k in near or ours.any():
                rest = there.filter(~ours)  # one that was skipped since is in no process, and its choices stay
                mixed = len(overlap(k, len(saves), size)) > 1 or not project.world._in_slice(rest, (rank, size)).all()
                out.append((Layout.of(save).log, mixed))
    return out
