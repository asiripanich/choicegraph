"""A demand and supply loop in blocks (core.blocks): the loop runs pass by pass, each pass in parts.

    before the loop   one process, every household: the steps before the loop, once. Saved.
    a pass            1 together   a process, every household: the loop's steps up to the last where households
                                   meet (shadow prices). It starts from what the steps before the loop left and
                                   from the prices of the pass before. Saved. (None: the loop has no such step.)
                      2 in blocks  B blocks, K at a time, each with its share of what part 1 saved: the rest of
                                   the loop's household steps. Each block saves its part and its share of the
                                   trips the loop adds up.
                      once a pass  a process with no household table: adds up the blocks' shares, averages them
                                   over the passes (MSA), and runs the steps that need the whole region (the road
                                   assignment), which writes a new skim version.
    the hub           reads the pass's row (how far the demand moved) and goes round again or not, as a loop on
                      one process does.
    after the loop    blocks again, from the last pass's parts: the steps after the loop (a block cannot know
                      its pass is the last, and the steps after the loop read the skims the last assignment wrote),
                      then part 3 as for a run without a loop (core.stage3).

What a pass carries to the next is what `Project._run_loop` carries and nothing else: the skim versions (files, the
hub keeps their list), the averaged matrices (the hub holds them between the once-steps processes), the prices of
the models in part 1 (their save), and the households skipped so far. Draws are keyed by step and chooser, never by
pass, so the choices equal a loop on one process. Every pass starts from the tables as they stood before the loop:
each pass's parts go to a new folder, and the pass before is deleted once the new one is whole.
"""

from __future__ import annotations

import shutil
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from .blocks import (
    BLOCKS,
    OD_WHY,
    ONCE,
    TOGETHER,
    Outcome,
    Plan,
    _stage1,
    _together,
    block_folder,
    cut_threads,
    part1_folders,
    run_blocks,
)
from .decl import OD_MATRICES
from .matrices import OdMatrices
from .merge import merge_steps
from .progress import logger, memory
from .progress import PeakWatch
from .team import Job, run_alone, run_team, threads_for

if TYPE_CHECKING:
    from .project import Project


# ===================================================================== what a pass saves
def enter_pass(project: "Project", inside: dict, block: bool) -> int:
    """Make a project that resumed a saved part ready to run one pass of the loop: the loop's state at this pass,
    the skim versions as the passes before left them, the households skipped so far out of every table and, in
    part 1, the prices of the models of the pass before. Returns the position to stop before."""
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
        if block:  # the part 1 save had them taken out, unless the blocks load what came before the loop
            end_households(project.world, removed.tolist())
        else:
            project.skip._skipped = set(removed.tolist())
            project.skip.remove()
    if not block and inside.get("shadow"):  # the pass before's part 1 save: with several processes, process 0's
        folder = Layout(inside["shadow"], flat=True).shadow
        for path in sorted(folder.glob("*.parquet")) if folder.exists() else []:
            project.results[path.stem] = ChoiceSummary(path.stem, "", "", 0, shadow=pl.read_parquet(path))
    return int(inside["stop"])


def _versions_gone(before: list[dict], after: list[dict]) -> list[Path]:
    kept = {v["folder"] for v in after}
    return [Path(v["folder"]) for v in before if v["folder"] not in kept]


# ===================================================================== the processes of a pass
def _part1(rank: int, size: int, job: Job, team) -> dict:
    """Part 1 of a pass: every household (on one process, or a keyed share on each of several that add up where
    households meet), the loop's steps up to the last where households meet."""
    import logging
    import sys

    from .project import Project

    inside = job.extra["inside"]
    where = part1_folders(inside["dest"], size, "")[rank] if size > 1 else Path(inside["dest"])
    cut_threads(size)
    handler = None
    if rank == 0 and not job.quiet:
        handler = logging.StreamHandler(sys.stdout)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    # each process of part 1 holds a keyed share of the households (the team gives it its slice)
    project = Project.resume(inside["source"], where, part=True, team=team, skims=inside["versions"])
    if job.extra.get("graph") is not None:
        project.graph = job.extra["graph"]
    project.skip._total = float(job.extra["skip_total"])
    stop = enter_pass(project, inside, block=False)
    project.run_range(project._upto[0] if project._upto else 0, stop, job.mode)
    project._upto = (stop, False)
    project.save(where, final=False)
    if handler is not None:
        logger.removeHandler(handler)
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
    import logging
    import sys

    from .project import Project, _LoopState

    inside = job.extra["inside"]
    handler = None
    if not job.quiet:
        handler = logging.StreamHandler(sys.stdout)
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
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
    project._mode = job.mode
    packages = project.declarations.packages
    for name, i in (plan.steps[k] for k in range(lp.first, lp.last + 1)):
        step = packages[name].steps[i]
        if step.kind != OD_MATRICES or (name, i) not in inside["od"]:
            continue
        shares = [OdMatrices.load(Path(p) / "sums" / f"{step.target}.npz") for p in inside["parts"]]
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
    if handler is not None:
        logger.removeHandler(handler)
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
    """What the passes leave for part 3: the loop's record, its final averages, the skim versions, the steps' rows
    and the households skipped, which no part holds whole once the passes before the last are deleted."""

    rows: list[dict] = field(default_factory=list)  # a row of log.loops per pass
    averages: dict[str, OdMatrices] = field(default_factory=dict)
    versions: list[dict] = field(default_factory=list)
    steps: list[pl.DataFrame] = field(default_factory=list)
    skipped: list[pl.DataFrame] = field(default_factory=list)  # the records of the households skipped
    skipped_ids: set[int] = field(default_factory=set)
    passes: list[dict] = field(default_factory=list)  # for the report: seconds and peak of each part of each pass


def _frame(rows: list[dict]) -> pl.DataFrame:
    from .progress import SCHEMA

    return pl.DataFrame(rows, schema=SCHEMA)


def _csv(path: Path) -> pl.DataFrame | None:
    return pl.read_csv(path, try_parse_dates=True) if path.exists() else None


def _take(looped: Looped, saves: list[Path], steps: Path | None = None) -> None:
    """Keep what the saves of a pass hold that no later part has (they are deleted when the next pass is whole): the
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


def run_passes(folder: Path, job: Job, plan: Plan, blocks: int, at_once: int, saving: bool, say) -> Outcome:
    """Run the plan's loop pass by pass in parts, then what is left of the run (core.blocks.run calls this when the
    plan has a loop that runs in blocks)."""
    from .stage3 import finish

    lp = plan.loop
    assert lp is not None
    folder = Path(folder).resolve()
    part1 = plan.steps_in(TOGETHER, "in")
    inside = plan.steps_in(BLOCKS, "in")
    once = plan.steps_in(ONCE, "in")
    tail = plan.steps_in(BLOCKS, "after")
    stop_in = lp.first + len(part1)  # part 1 of a pass runs the loop's steps before this position
    od_in = {(s.package, s.index) for s in inside if s.why.startswith(OD_WHY)}
    job = replace(
        job,
        folder=str(folder),
        run_dir=str(folder),  # skim versions go to the run's own folder, as a run on one process writes them
        extra={**job.extra, "loop_first": lp.first},
    )
    seconds: dict = {"before the loop": 0.0, "part 1": 0.0, "part 2": 0.0, "once a pass": 0.0, "part 3": 0.0}
    peaks: dict = {}
    looped = Looped()

    def keep(part: str, peak) -> None:
        if peak is not None:
            peaks[part] = max(peaks.get(part, 0), peak)

    stage1 = folder / "stage1"
    procs = plan.part1_processes(at_once, blocks)  # part 1 of each pass: a process each, or one
    say("-> before the loop, together")
    t = time.perf_counter()
    with PeakWatch() as watch:
        first = run_alone(job, _stage1)
    seconds["before the loop"] = round(time.perf_counter() - t, 1)
    keep("part 1", watch.peak)
    say(f"before the loop done in {seconds['before the loop']} s ({first['steps']} steps)")
    _take(looped, [stage1])
    job.extra.update(skip_total=first["skip_total"])
    looped.versions = first["versions"]
    looped.skipped_ids = set(first["skipped_ids"])
    shadow: Path | None = None
    msa: dict = {}
    parts: list[Path] = []
    results: list[dict] = []
    rows_last = 0
    done, k = False, 0
    while k < lp.max_iterations and not done:
        k += 1
        began = time.perf_counter()
        pass_base = folder / "passes" / str(k)
        here = {"k": k, "loop": lp.name, "versions": looped.versions}
        record: dict = {"pass": k}
        source: str | list[str] = str(stage1)
        rows_last = 0
        # ---- part 1
        if part1:
            say(f"-> pass {k}, part 1 together")
            t = time.perf_counter()
            dest = pass_base / "part1"
            inner = {**here, "removed": sorted(looped.skipped_ids), "source": str(source), "dest": str(dest)}
            task = replace(
                job,
                extra={
                    **job.extra,
                    "inside": {**inner, "stop": stop_in, "shadow": shadow},
                    "skipped": len(looped.skipped_ids),
                },
            )
            with PeakWatch() as watch:
                if procs == 1:
                    got = run_alone(task, _part1)
                else:
                    got = _together(run_team(procs, task, _part1, env=threads_for(procs)))
            saves = part1_folders(pass_base, procs, "part1")
            source = [str(p) for p in saves] if procs > 1 else str(dest)
            shadow = saves[0]  # every process works out the same prices: the next pass reads process 0's
            record["part 1"] = (round(time.perf_counter() - t, 1), watch.peak)
            seconds["part 1"] += record["part 1"][0]
            keep("part 1", watch.peak)
            say(f"pass {k}, part 1 done in {record['part 1'][0]} s")
            looped.skipped_ids |= set(got["skipped_ids"])
            rows_last += got["rows"]
            _take(looped, saves, pass_base / "steps-part1" if procs > 1 else None)
        # ---- part 2
        parts = [Path(p) for p in source] if isinstance(source, list) else [Path(source)]
        results = []
        if inside:
            say(f"-> pass {k}, part 2 in blocks")
            t = time.perf_counter()
            block = {
                **here,
                "removed": [] if part1 else sorted(looped.skipped_ids),  # part 1 took them out of what it saved
                "source": source,
                "per_block": False,
                "stop": min([s.position for s in once], default=lp.last + 1),  # the steps for the whole region wait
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
                    say,
                    label=f"pass {k}, ",
                )
            parts = [block_folder(pass_base, r) / "save" for r in range(blocks)]
            record["part 2"] = (round(time.perf_counter() - t, 1), watch.peak)
            seconds["part 2"] += record["part 2"][0]
            keep("part 2", record["part 2"][1])
            for r in results:
                looped.skipped_ids |= set(r["skipped_ids"])
                rows_last += r["rows"]
            _take(looped, parts, pass_base / "steps")
        # ---- once a pass, for the whole region
        say(f"-> pass {k}, once")
        t = time.perf_counter()
        inner = {
            **here,
            "base": str(stage1),
            "msa": msa,
            "parts": [str(p) for p in parts] if inside else [],
            "od": od_in,
            "once": [(s.package, s.index) for s in once],
        }
        with PeakWatch() as watch:
            got = run_alone(replace(job, extra={**job.extra, "inside": inner}), _once)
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
        say(
            f"pass {k} done in {record['seconds']} s"
            + ("" if change is None else f", demand changed {change:.2%}")
            + (", the demand has settled" if done else "")
        )
    looped.averages = {n: m.average for n, m in msa.items() if m.average is not None}
    last = folder / "passes" / str(k)
    before = [stage1] + (part1_folders(last, procs, "part1") if part1 else [])
    # ---- the steps after the loop, in blocks again, from the last pass's parts
    if tail:
        say("-> after the last pass, part 2 in blocks")
        t = time.perf_counter()
        saves = part1_folders(last, procs, "part1")
        if inside:
            source = str(last)
        elif part1:
            source = [str(p) for p in saves] if procs > 1 else str(saves[0])
        else:
            source = str(stage1)
        block = {
            "k": k,
            "loop": lp.name,
            "versions": looped.versions,
            "removed": [] if (inside or part1) else sorted(looped.skipped_ids),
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
                say,
                label="after the loop, ",
            )
        seconds["part 2"] += round(time.perf_counter() - t, 1)
        keep("part 2", watch.peak)
        if inside:  # the tail blocks' logs carry on from the pass's blocks' logs: their rows are the tail's
            rows_last -= sum(r["rows"] for r in pass_results)
        parts = [block_folder(folder / "tail", r) / "save" for r in range(blocks)]
        for r in results:
            looped.skipped_ids |= set(r["skipped_ids"])
            rows_last += r["rows"]
        _take(looped, parts, folder / "tail" / "steps")
    # ---- part 3
    say("-> part 3 whole region")
    t = time.perf_counter()
    with PeakWatch() as watch:
        finish(folder, job, plan, first, results, saving, before=before, parts=parts, looped=looped)
    seconds["part 3"] = round(time.perf_counter() - t, 1)
    keep("part 3", watch.peak)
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
        part1=procs,
    )


def _tables_read(job: Job, once: list) -> dict[str, set[str] | None]:
    """The tables the steps that run once a pass read, every column of each: what the process that runs them loads
    of the save (a household table is never one of them: the plan refuses it)."""
    from .contract import contract
    from .project import ProjectDecl

    declarations = ProjectDecl.load(job.project).declarations(job.packages)
    only: dict[str, set[str] | None] = {}
    for name, i in once:
        found, _ = contract(declarations, declarations.packages[name].steps[i], "")
        only.update({t: None for t in found.reads if t in declarations.entities})
    return only
