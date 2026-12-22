"""A demand and supply loop in blocks (core.blocks): the loop runs pass by pass, each pass in blocks.

    before the loop   one process, every household: the steps before the loop, once. Saved.
    a pass            shared       a process, every household: the loop's steps up to the last where households
                                   meet (shadow prices). It starts from what the steps before the loop left and
                                   from the prices of the pass before. Saved. (None: the loop has no such step.)
                      blocks       B blocks, K at a time, each with its share of what the shared phase saved: the rest of
                                   the loop's household steps. Each block saves its own files and its share of the
                                   trips the loop adds up.
                      once a pass  a process with no household table: adds up the blocks' shares, averages them
                                   over the passes (MSA), and runs the steps that need the whole region (the road
                                   assignment), which writes a new skim version.
    the hub           reads the pass's row (how far the demand moved) and goes round again or not, as a loop on
                      one process does.
    after the loop    blocks again, from the last pass's saves: the steps after the loop (a block cannot know
                      its pass is the last, and the steps after the loop read the skims the last assignment wrote),
                      then the combine phase as for a run without a loop (core.combine).

What a pass carries to the next is what `Project._run_loop` carries and nothing else: the skim versions (files, the
hub keeps their list), the averaged matrices (the hub holds them between the once-steps processes), the prices of
the models in the shared phase (their save), and the households skipped so far. Draws are keyed by step and chooser, never by
pass, so the choices equal a loop on one process. Every pass starts from the tables as they stood before the loop:
each pass's block saves go to a new folder, and the pass before is deleted once the new one is whole.
"""

from __future__ import annotations

import shutil
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from .board import Board
from .blocks import (
    BLOCKS,
    COMBINE,
    OD_WHY,
    ONCE,
    SHARED,
    Outcome,
    Plan,
    _shared,
    _together,
    block_folder,
    cut_threads,
    run_blocks,
    shared_folders,
    shared_label,
)
from .decl import OD_MATRICES
from .matrices import OdMatrices
from .merge import merge_steps, read_steps
from .progress import memory
from .progress import PeakWatch
from .team import PLACE, Job, run_alone, run_team, threads_for

if TYPE_CHECKING:
    from .project import Project


# ===================================================================== what a pass saves
def enter_pass(project: "Project", inside: dict, block: bool) -> int:
    """Make a project that resumed a saved phase ready to run one pass of the loop: the loop's state at this pass,
    the skim versions as the passes before left them, the households skipped so far out of every table and, in
    the shared phase, the prices of the models of the pass before. Returns the position to stop before."""
    import numpy as np

    from .choice import ChoiceSummary
    from .layout import Layout
    from .project import _LoopState
    from .reasons import end_households

    lp = next(lp for lp in project.plan.loops if lp.name == inside["loop"])
    project.keep_versions = lp.keep_versions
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
            project.skip._skipped = set(removed.tolist())
            project.skip.remove()
    if not block and inside.get("shadow"):  # the pass before's shared save: with several processes, process 0's
        folder = Layout(inside["shadow"], flat=True).shadow
        for path in sorted(folder.glob("*.parquet")) if folder.exists() else []:
            project.results[path.stem] = ChoiceSummary(path.stem, "", "", 0, shadow=pl.read_parquet(path))
    return int(inside["stop"])


def _versions_gone(before: list[dict], after: list[dict]) -> list[Path]:
    kept = {v["folder"] for v in after}
    return [Path(v["folder"]) for v in before if v["folder"] not in kept]


# ===================================================================== the processes of a pass
def _shared_pass(rank: int, size: int, job: Job, team) -> dict:
    """The shared phase of a pass: every household (on one process, or a keyed share on each of several that add up
    where households meet), the loop's steps up to the last where households meet."""
    from .project import Project

    inside = job.extra["inside"]
    where = shared_folders(inside["dest"], size, "")[rank] if size > 1 else Path(inside["dest"])
    cut_threads(size)
    # each process of the shared phase holds a keyed share of the households (the team gives it its slice)
    project = Project.resume(inside["source"], where, shared=True, team=team, skims=inside["versions"])
    project.progress.where = shared_label(rank, size)
    if job.extra.get("graph") is not None:
        project.graph = job.extra["graph"]
    project.warm_prices = job.extra.get(
        "warm_prices"
    )  # the first pass's prices: the base run's (later: the pass before)
    project.skip._total = float(job.extra["skip_total"])
    stop = enter_pass(project, inside, block=False)
    project.run_range(project._upto[0] if project._upto else 0, stop, job.mode)
    project._upto = (stop, False)
    project.save(where, final=False)
    return {
        "rows": project.log.count(),
        "peak": memory().peak,
        "households": _households(project),
        "skipped": project.skip.summary(),
        "skipped_ids": sorted(project.skip._skipped),
        "steps": project.progress.rows,
    }


def _once(rank: int, size: int, job: Job, team) -> dict:
    """What a pass does once for the whole region: add up the blocks' shares of the loop's matrices, average them
    over the passes, run the steps that need them (the road assignment), and say how far the demand moved."""
    from .project import Project, _LoopState

    inside = job.extra["inside"]
    project = Project.load(
        inside["base"], only=_tables_read(job, inside["once"]), run_dir=job.run_dir, skims=inside["versions"]
    )
    if job.extra.get("graph") is not None:
        project.graph = job.extra["graph"]
    plan = project.plan
    lp = next(lp for lp in plan.loops if lp.name == inside["loop"])
    state = _LoopState(lp)
    state.msa = inside["msa"]
    state.begin(inside["k"])
    project._loop = state
    project.keep_versions = lp.keep_versions
    project.world.skim_catalog.set_versions(inside["versions"], lp.keep_versions)
    project.progress._at = (lp.name, inside["k"])
    project.progress.where = "once"
    project._mode = job.mode
    packages = project.declarations.packages
    for name, i in (plan.steps[k] for k in range(lp.first, lp.last + 1)):
        step = packages[name].steps[i]
        if step.kind != OD_MATRICES or (name, i) not in inside["od"]:
            continue
        shares = [OdMatrices.load(Path(p) / "sums" / f"{step.target}.npz") for p in inside["saves"]]
        project.keep_matrices(step, shares[0].added(shares[1:]))
    for name, i in inside["once"]:
        pkg = packages[name]
        if name not in project._ran:
            project._enter(name, job.mode)
        with project.progress.step(pkg, i):
            project.run_once(pkg, pkg.steps[i], job.mode)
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
    }


def _households(project) -> int:
    rows = project.world._rows.get("households")
    return 0 if rows is None else rows.height


# ===================================================================== the hub
@dataclass
class Looped:
    """What the passes leave for the combine phase: the loop's record, its final averages, the skim versions, the steps' rows
    and the households skipped, which no phase holds whole once the passes before the last are deleted."""

    rows: list[dict] = field(default_factory=list)  # a row of log.loops per pass
    averages: dict[str, OdMatrices] = field(default_factory=dict)
    versions: list[dict] = field(default_factory=list)
    steps: list[pl.DataFrame] = field(default_factory=list)
    skipped: list[pl.DataFrame] = field(default_factory=list)  # the records of the households skipped
    skipped_ids: set[int] = field(default_factory=set)
    passes: list[dict] = field(default_factory=list)  # for the report: seconds and peak of each phase of each pass


def _frame(rows: list[dict]) -> pl.DataFrame:
    from .progress import SCHEMA

    return pl.DataFrame(rows, schema=SCHEMA)


def _csv(path: Path) -> pl.DataFrame | None:
    return read_steps(path) if path.exists() else None


def _take(looped: Looped, saves: list[Path], steps: Path | None = None) -> None:
    """Keep what the saves of a pass hold that no later phase has (they are deleted when the next pass is whole): the
    records of the households skipped and the rows of the steps run in them. `steps` is a folder to put the rows of
    several blocks together in, as the slowest block took them."""
    for p in saves:
        f = p / "skipped_households.parquet"
        if f.exists():
            looped.skipped.append(pl.read_parquet(f))
    if steps is not None:
        steps.mkdir(parents=True, exist_ok=True)
        merge_steps(saves, steps)
        frame = _csv(steps / "steps.csv")
    else:
        frame = _csv(saves[0] / "steps.csv") if len(saves) == 1 else None
    if frame is not None:
        looped.steps.append(frame)


def run_passes(folder: Path, job: Job, plan: Plan, blocks: int, at_once: int, saving: bool, board: Board) -> Outcome:
    """Run the plan's loop pass by pass, then what is left of the run (core.blocks.run calls this when the
    plan has a loop that runs in blocks)."""
    from .combine import finish

    lp = plan.loop
    assert lp is not None
    folder = Path(folder).resolve()
    shared_steps = plan.steps_in(SHARED, "in")
    inside = plan.steps_in(BLOCKS, "in")
    once = plan.steps_in(ONCE, "in")
    tail = plan.steps_in(BLOCKS, "after")
    stop_in = lp.first + len(shared_steps)  # the shared phase of a pass runs the loop's steps before this position
    od_in = {(s.package, s.index) for s in inside if s.why.startswith(OD_WHY)}
    job = replace(
        job,
        folder=str(folder),
        run_dir=str(folder),  # skim versions go to the run's own folder, as a run on one process writes them
        extra={**job.extra, "loop_first": lp.first},
    )
    seconds: dict = {"before the loop": 0.0, "shared": 0.0, "blocks": 0.0, "once a pass": 0.0, "combine": 0.0}
    peaks: dict = {}
    looped = Looped()

    def keep(phase: str, peak) -> None:
        if peak is not None:
            peaks[phase] = max(peaks.get(phase, 0), peak)

    shared = folder / "shared"
    procs = plan.shared_processes(at_once, blocks)  # the shared phase of each pass: a process each, or one
    board.phase("before the loop", len(plan.steps_in(SHARED, "before")), ", together")
    t = time.perf_counter()
    with PeakWatch() as watch:
        first = run_alone(replace(job, extra={**job.extra, PLACE: "before the loop"}), _shared, board=board)
    seconds["before the loop"] = round(time.perf_counter() - t, 1)
    keep("shared", watch.peak)
    board.say(f"before the loop done in {seconds['before the loop']} s ({first['steps']} steps)")
    _take(looped, [shared])
    job.extra.update(skip_total=first["skip_total"])
    looped.versions = first["versions"]
    warm = job.extra.get("warm")
    if warm is not None:  # a scenario's loop starts from the base run's final road times (core.warm)
        from .layout import Layout

        n = max((int(v["iteration"]) for v in looped.versions), default=0) + 1
        here = warm.copy_to(Layout(folder).skims / f"iter_{n:02d}")
        looped.versions = [*looped.versions, {"iteration": n, "folder": str(here), "digest": warm.digest}]
    looped.skipped_ids = set(first["skipped_ids"])
    shadow: Path | None = None
    msa: dict = {}
    saves: list[Path] = []
    results: list[dict] = []
    rows_last = 0
    done, k = False, 0
    while k < lp.max_iterations and not done:
        k += 1
        board.loop_pass(f"pass {k}")
        began = time.perf_counter()
        pass_base = folder / "passes" / str(k)
        here = {"k": k, "loop": lp.name, "versions": looped.versions}
        record: dict = {"pass": k}
        source: str | list[str] = str(shared)
        rows_last = 0
        # ---- the shared phase
        if shared_steps:
            board.phase(f"pass {k}, shared", len(shared_steps))
            t = time.perf_counter()
            dest = pass_base / "shared_steps"
            inner = {**here, "removed": sorted(looped.skipped_ids), "source": str(source), "dest": str(dest)}
            task = replace(
                job,
                extra={
                    **job.extra,
                    "inside": {**inner, "stop": stop_in, "shadow": shadow},
                    "skipped": len(looped.skipped_ids),
                    PLACE: f"pass {k}, shared phase",
                },
            )
            with PeakWatch() as watch:
                if procs == 1:
                    got = run_alone(task, _shared_pass, board=board)
                else:
                    got = _together(run_team(procs, task, _shared_pass, env=threads_for(procs), board=board))
            firsts = shared_folders(pass_base, procs, "shared_steps")
            source = [str(p) for p in firsts] if procs > 1 else str(dest)
            shadow = firsts[0]  # every process works out the same prices: the next pass reads process 0's
            record["shared"] = (round(time.perf_counter() - t, 1), watch.peak)
            seconds["shared"] += record["shared"][0]
            keep("shared", watch.peak)
            board.say(f"pass {k}, shared done in {record['shared'][0]} s")
            looped.skipped_ids |= set(got["skipped_ids"])
            rows_last += got["rows"]
            _take(looped, firsts, pass_base / "steps-shared" if procs > 1 else None)
        # ---- the blocks phase
        saves = [Path(p) for p in source] if isinstance(source, list) else [Path(source)]
        results = []
        if inside:
            board.phase(f"pass {k}, blocks", len(inside))
            t = time.perf_counter()
            block = {
                **here,
                "removed": []
                if shared_steps
                else sorted(looped.skipped_ids),  # the shared phase took them out of what it saved
                "source": source,
                "per_block": False,
                "stop": min([s.position for s in once], default=lp.last + 1),  # the steps for the whole region wait
                # The combine phase adds up the sums of the last blocks to run. With steps after the loop, those are not
                # these, and a summary may read a column those steps make.
                "sums": not tail,
            }
            with PeakWatch() as watch:
                results = run_blocks(
                    blocks,
                    at_once,
                    replace(
                        job,
                        folder=str(pass_base),
                        extra={**job.extra, "skipped": len(looped.skipped_ids), "block": block},
                    ),
                    board,
                    label=f"pass {k}, ",
                )
            saves = [block_folder(pass_base, r) / "save" for r in range(blocks)]
            record["blocks"] = (round(time.perf_counter() - t, 1), watch.peak)
            seconds["blocks"] += record["blocks"][0]
            keep("blocks", record["blocks"][1])
            for r in results:
                looped.skipped_ids |= set(r["skipped_ids"])
                rows_last += r["rows"]
            _take(looped, saves, pass_base / "steps")
        # ---- once a pass, for the whole region
        board.phase(f"pass {k}, once", len(once))
        t = time.perf_counter()
        inner = {
            **here,
            "base": str(shared),
            "msa": msa,
            "saves": [str(p) for p in saves] if inside else [],
            "od": od_in,
            "once": [(s.package, s.index) for s in once],
        }
        with PeakWatch() as watch:
            got = run_alone(
                replace(job, extra={**job.extra, "inside": inner, PLACE: f"pass {k}, once"}), _once, board=board
            )
        msa = got["msa"]
        record["once a pass"] = (round(time.perf_counter() - t, 1), watch.peak)
        seconds["once a pass"] += record["once a pass"][0]
        keep("loop once-steps", watch.peak)
        for gone in _versions_gone(looped.versions, got["versions"]):  # the catalog keeps the newest few
            shutil.rmtree(gone, ignore_errors=True)
        looped.versions = got["versions"]
        looped.rows.append({"iteration": k, **got["row"]})
        looped.steps.append(_frame(got["steps"]))
        done = got["done"]
        if k > 1:  # the pass is whole: the one before it is not needed
            shutil.rmtree(folder / "passes" / str(k - 1), ignore_errors=True)
        record["seconds"] = round(time.perf_counter() - began, 1)
        looped.passes.append(record)
        change = got["row"]["demand_change"]
        said = ([] if change is None else [f"demand changed {change:.2%}"]) + (
            ["the demand has settled"] if done else []
        )
        board.say(", ".join([f"pass {k} done in {record['seconds']} s", *said]))
        board.loop_pass(f"pass {k}", ", ".join(said))
    looped.averages = {n: m.average for n, m in msa.items() if m.average is not None}
    last = folder / "passes" / str(k)
    before = [shared] + (shared_folders(last, procs, "shared_steps") if shared_steps else [])
    # ---- the steps after the loop, in blocks again, from the last pass's saves
    if tail:
        board.phase("after the last pass, blocks", len(tail) + len(plan.steps_in(COMBINE, "after")))
        t = time.perf_counter()
        firsts = shared_folders(last, procs, "shared_steps")
        if inside:
            source = str(last)
        elif shared_steps:
            source = [str(p) for p in firsts] if procs > 1 else str(firsts[0])
        else:
            source = str(shared)
        block = {
            "k": k,
            "loop": lp.name,
            "versions": looped.versions,
            "removed": [] if (inside or shared_steps) else sorted(looped.skipped_ids),
            "source": source,
            "per_block": bool(inside),
            "stop": len(plan.steps),
            "after": True,
        }
        pass_results = results
        with PeakWatch() as watch:
            results = run_blocks(
                blocks,
                at_once,
                replace(
                    job,
                    folder=str(folder / "tail"),
                    extra={**job.extra, "skipped": len(looped.skipped_ids), "block": block},
                ),
                board,
                label="after the loop, ",
            )
        seconds["blocks"] += round(time.perf_counter() - t, 1)
        keep("blocks", watch.peak)
        if inside:  # the tail blocks' logs carry on from the pass's blocks' logs: their rows are the tail's
            rows_last -= sum(r["rows"] for r in pass_results)
        saves = [block_folder(folder / "tail", r) / "save" for r in range(blocks)]
        for r in results:
            looped.skipped_ids |= set(r["skipped_ids"])
            rows_last += r["rows"]
        _take(looped, saves, folder / "tail" / "steps")
    # ---- the combine phase
    board.phase("combine", len(plan.in_phase(COMBINE)))
    t = time.perf_counter()
    with PeakWatch() as watch:
        finish(
            folder,
            job,
            plan,
            first,
            results,
            saving,
            before=before,
            saves=saves,
            looped=looped,
            tell=lambda at: board.tell("", at),
        )
    seconds["combine"] = round(time.perf_counter() - t, 1)
    keep("combine", watch.peak)
    seconds = {k_: round(v, 1) for k_, v in seconds.items()}
    looped.passes.append({"seconds": seconds})
    return Outcome(
        blocks,
        at_once,
        first["rows"] + rows_last,
        {k_: (None if v is None else v / 1e9) for k_, v in peaks.items()},
        {
            "households": len(looped.skipped_ids),
            "share": len(looped.skipped_ids) / first["skip_total"] if first["skip_total"] else 0.0,
        },
        "",
        folder if saving else None,
        seconds,
        first["households"],
        [None if r["peak"] is None else r["peak"] / 1e9 for r in results],
        [r["households"] for r in results],
        passes=looped.passes,
        loop_passes=k,
        shared_procs=procs,
    )


def _tables_read(job: Job, once: list) -> dict[str, set[str] | None]:
    """The tables the steps that run once a pass read, every column of each: what the process that runs them loads
    of the save (a household table is never one of them: the plan refuses it)."""
    from .contract import contract
    from .project_decl import ProjectDecl

    declarations = ProjectDecl.load(job.project).declarations(job.packages)
    only: dict[str, set[str] | None] = {}
    for name, i in once:
        found, _ = contract(declarations, declarations.packages[name].steps[i], "")
        only.update({t: None for t in found.reads if t in declarations.entities})
    return only
