"""The work of each phase of a run in blocks (core.blocks).

    _shared        every household, up to where the blocks start (or up to the loop, core.passes)
    _shared_pass   the same for one pass of a loop, from what the steps before the loop left
    _block         one block's share of the households: the steps after the shared phase, or those of a pass
    _once          the steps of a pass that need the whole region

Each runs in a new process that core.team starts, opens the project from its files or from the save of the phase before,
runs its steps, saves to its own folder and returns the few numbers and records the hub needs."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from .. import _cores
from .combine import write_sums
from .layout import Layout, block_folder, block_source, shared_folders
from .progress import memory
from .team import BlockTeam, Job, cut_threads

if TYPE_CHECKING:
    from .project import Project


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


def enter_pass(project: "Project", inside: dict, block: bool) -> int:
    """Make a project that resumed a saved phase ready to run one pass of the loop: the loop's state at this pass,
    the skim versions as the passes before left them, the households skipped so far out of every table and, in
    the shared phase, the prices of the models of the pass before. Returns the position to stop before."""
    import numpy as np

    from .choice import ChoiceSummary
    from .project import _LoopState
    from .reasons import end_households

    lp = next(lp for lp in project.plan.loops if lp.name == inside["loop"])
    project._keep_versions = lp.keep_versions
    project.world.skim_catalog.set_versions(inside["versions"], lp.keep_versions)
    if not inside.get("after"):  # a step after the loop is not in it
        state = _LoopState(lp, block=block)
        state.begin(inside["k"])
        project._loop = state
        project.progress._at = (lp.name, inside["k"])
    removed = np.asarray(sorted(inside["removed"]), np.int64)
    if len(removed):
        if block:  # the shared phase save had them taken out, unless the blocks load what came before the loop
            end_households(project.world, removed.tolist())
        else:
            project._skip._skipped = set(removed.tolist())
            project._skip.remove()
    if not block and inside.get("shadow"):  # the pass before's shared save: with several processes, process 0's
        folder = Layout(inside["shadow"], flat=True).shadow
        for path in sorted(folder.glob("*.parquet")) if folder.exists() else []:
            project.results[path.stem] = ChoiceSummary(path.stem, "", "", 0, shadow=pl.read_parquet(path))
    return int(inside["stop"])


def _households(project) -> int:
    rows = project.world._rows.get("households")
    return 0 if rows is None else rows.height


# --------------------------------------------------------------------------- the shared phase, in a child process
def _shared(rank: int, size: int, job: Job, team) -> dict:
    from .project import Project
    from .project_decl import ProjectDecl

    cut_threads(size)
    where = shared_folders(job.folder, size)[rank]
    project = Project(
        ProjectDecl.load(job.project, flow=job.flow, scenario=job.scenario, seed=job.seed),
        job.packages,
        job.options,
        run_id=job.run_id,
        run_dir=Path(job.run_dir or job.folder) if size == 1 else where / "run",
        team=team,
        graph=job.extra.get("graph"),  # described once, by the command: a process need not do it again
    )
    project._warm_prices = job.extra.get("warm_prices")
    project.log._stream_to(where / "log")
    if size > 1 and project._skip._total is None:  # a project with no inputs: every process still adds its share up
        project._skip.share_total(team)
    skip_total = project._skip.total()  # the whole region's weight, before any household is skipped
    loop_first = job.extra.get("loop_first")
    if loop_first is None:
        package, index = job.extra["split"]
        project._run_until_at(project.declarations.packages[package], index, mode=job.mode, save=where)
    else:  # the steps before the loop run once, whatever they are; each pass starts from what they left
        project._run_range(0, loop_first, job.mode)
        project._upto = (loop_first, False)
        project.save(where)
    return {
        "rows": project.log.count(),
        "peak": memory().peak,
        "households": _households(project),
        "skipped": project._skip.summary(),
        "skip_total": skip_total,
        "skipped_ids": sorted(project._skip._skipped),
        "steps": len(project.progress.rows),
        "versions": project.world.skim_catalog.version_records(),
    }


def _together(firsts: list[dict]) -> dict:
    """What the shared phase on several processes returns, as one process would: counts add up, the rest is every
    process's own."""
    skipped = sum(f["skipped"]["households"] for f in firsts)
    total = firsts[0].get("skip_total", 0)  # a pass's shared phase has the run's total from the hub
    return {
        **firsts[0],
        "rows": sum(f["rows"] for f in firsts),
        "peak": None if any(f["peak"] is None for f in firsts) else sum(f["peak"] for f in firsts),
        "households": sum(f["households"] for f in firsts),
        "skipped": {"households": skipped, "share": skipped / total if total else 0.0},
        "skipped_ids": sorted({i for f in firsts for i in f["skipped_ids"]}),
    }


# --------------------------------------------------------------------------- the phases of a pass
def _shared_pass(rank: int, size: int, job: Job, team) -> dict:
    """The shared phase of a pass: every household (on one process, or a keyed share on each of several that add up
    where households meet), the loop's steps up to the last where households meet."""
    from .project import Project

    inside = job.extra["inside"]
    where = shared_folders(inside["dest"], size, "")[rank] if size > 1 else Path(inside["dest"])
    cut_threads(size)
    # each process of the shared phase holds a keyed share of the households (the team gives it its slice)
    project = Project._resume(inside["source"], where, shared=True, team=team, skims=inside["versions"])
    if job.extra.get("graph") is not None:
        project.graph = job.extra["graph"]
    project._warm_prices = job.extra.get(
        "warm_prices"
    )  # the first pass's prices: the base run's (later: the pass before)
    project._skip._total = float(job.extra["skip_total"])
    stop = enter_pass(project, inside, block=False)
    project._run_range(project._upto[0] if project._upto else 0, stop, job.mode)
    project._upto = (stop, False)
    project.save(where, final=False)
    return {
        "rows": project.log.count(),
        "peak": memory().peak,
        "households": _households(project),
        "skipped": project._skip.summary(),
        "skipped_ids": sorted(project._skip._skipped),
        "steps": project.progress.rows,
    }


def _once(rank: int, size: int, job: Job, team) -> dict:
    """What a pass does once for the whole region: add up the blocks' shares of the loop's matrices, average them
    over the passes, run the steps that need them (the road assignment), and say how far the demand moved."""
    from .project import Project, _LoopState

    inside = job.extra["inside"]
    project = Project._load(inside["base"], only=inside["tables"], run_dir=job.run_dir, skims=inside["versions"])
    if job.extra.get("graph") is not None:
        project.graph = job.extra["graph"]
    plan = project.plan
    lp = next(lp for lp in plan.loops if lp.name == inside["loop"])
    state = _LoopState(lp)
    state.msa = inside["msa"]
    state.begin(inside["k"])
    project._loop = state
    project._keep_versions = lp.keep_versions
    project.world.skim_catalog.set_versions(inside["versions"], lp.keep_versions)
    project.progress._at = (lp.name, inside["k"])
    project._mode = job.mode
    packages = project.declarations.packages
    for name, i in inside["blocks"]:
        packages[name].steps[i].sum_blocks(project, [Path(p) for p in inside["saves"]])
    for name, i in inside["once"]:
        pkg = packages[name]
        if name not in project._ran:
            project._enter(name, job.mode)
        with project.progress.step(pkg, i):
            project._run_once(pkg, pkg.steps[i], job.mode)
    change = state.change()
    done = lp.demand_change is not None and change is not None and change < lp.demand_change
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
        "peak": memory().peak,
        "steps": project.progress.rows,
        "made": project._made,
    }


# --------------------------------------------------------------------------- the blocks
def shared_of_block(job: Job, rank: int, blocks: int) -> Path:
    """The save of the shared phase that block `rank` of `blocks` loads its households from. The shared phase ran on `processes`
    processes, which divide the blocks: the keyed split is nested (block b of B is inside process
    b // (B / N) of N), so a block reads the one save that holds its households."""
    return block_source(
        [str(p) for p in shared_folders(job.folder, int(job.extra.get("shared_procs", 1)))], rank, blocks
    )


def _block(rank: int, blocks: int, at_once: int, skipped, job: Job) -> dict:
    from .project import Project

    if _cores.share_numba_threads():  # the cores shared out among the blocks alive together
        import numba

        numba.set_num_threads(max(1, min(numba.get_num_threads(), _cores.available() // at_once)))
    where = block_folder(job.folder, rank) / "save"
    team = BlockTeam(rank, blocks, where, skipped)
    inside = job.extra.get("block")  # a pass of a loop in blocks (core.passes): which save to carry on from, how far
    if inside is None:
        project = Project._resume(shared_of_block(job, rank, blocks), where, team=team)
    else:
        source = inside["source"]
        project = Project._resume(
            block_folder(source, rank) / "save" if inside["per_block"] else block_source(source, rank, blocks),
            where,
            team=team,
            keep_log=inside["per_block"],  # the steps after a loop read the choices the pass's blocks made
            skims=inside["versions"],
        )
    if job.extra.get("graph") is not None:
        project.graph = job.extra["graph"]
    project._skip._total = float(job.extra["skip_total"])
    if inside is None:
        project.finish()
    else:
        stop = enter_pass(project, inside, block=True)
        project._run_range(project._upto[0] if project._upto else 0, stop, job.mode)
        project._upto = (stop, False)
    if inside is None or inside.get("sums", True):  # a pass with steps left for after the loop writes none
        write_sums(project, where)  # the summaries the combine phase adds up, from this block's households
    project.save(where, final=False)
    return {
        "rows": project.log.count(),
        "peak": memory().peak,
        "households": _households(project),
        "skipped": project._skip.summary(),
        "skipped_ids": sorted(project._skip._skipped),
        "slowest": project.progress.slowest(),
        "steps": len(project.progress.rows),
    }
