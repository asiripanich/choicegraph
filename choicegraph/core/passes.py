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

import polars as pl

from .board import Board
from .combine import finish
from .layout import Layout, block_saves, shared_saves
from .matrices import Msa, OdMatrices
from .merge import merge_steps, read_skipped, read_steps
from .phase_work import Block, OncePass, Outcome, SharedPass, Turn, run_shared, shared
from .phases import BLOCKS, COMBINE, ONCE, SHARED
from .progress import PeakWatch
from .project import _LoopState
from .resume import Made
from .skip import skipped_share
from .team import Job, run_alone, run_blocks


@dataclass
class Looped:
    """What the passes leave for the combine phase: the loop's record, its final averages, the skim versions, the steps' rows
    and the households skipped, which no phase holds whole once the passes before the last are deleted."""

    rows: list[dict] = field(default_factory=list)  # a row of log.loops per pass
    averages: dict[str, OdMatrices] = field(default_factory=dict)
    versions: list[dict] = field(default_factory=list)
    made: dict[str, Made] = field(default_factory=dict)  # what the last pass's once-steps were made of
    steps: list[pl.DataFrame] = field(default_factory=list)
    skipped: list[pl.DataFrame] = field(default_factory=list)  # the records of the households skipped
    skipped_ids: set[int] = field(default_factory=set)
    passes: list[dict] = field(default_factory=list)  # for the report: seconds and peak of each phase of each pass

    def keep_versions(self, versions: list[dict]) -> None:
        """The skim versions as a phase leaves them: its catalog keeps the newest few, and the files of the others go."""
        kept = {v["folder"] for v in versions}
        for v in self.versions:
            if v["folder"] not in kept:
                shutil.rmtree(v["folder"], ignore_errors=True)
        self.versions = versions


def _frame(rows: list[dict]) -> pl.DataFrame:
    from .progress import SCHEMA

    return pl.DataFrame(rows, schema=SCHEMA)


def _csv(path: Path) -> pl.DataFrame | None:
    return read_steps(path) if path.exists() else None


def _take(looped: Looped, saves: list[Path], steps: Path | None = None) -> None:
    """Keep what the saves of a pass hold that no later phase has (they are deleted when the next pass is whole): the
    records of the households skipped and the rows of the steps run in them. `steps` is a folder to put the rows of
    several blocks together in, as the slowest block took them."""
    looped.skipped += read_skipped(saves)
    if steps is not None:
        steps.mkdir(parents=True, exist_ok=True)
        merge_steps(saves, steps)
        frame = _csv(Layout(steps).steps)
    else:
        frame = _csv(Layout(saves[0]).steps) if len(saves) == 1 else None
    if frame is not None:
        looped.steps.append(frame)


def run_passes(job: Job, board: Board) -> Outcome:
    """Run the plan's loop pass by pass, then what is left of the run (core.blocks.run calls this when the
    plan has a loop that runs in blocks)."""
    plan, lp = job.plan, job.plan.loop
    assert lp is not None
    job = replace(job, folder=job.folder.resolve())
    folder = job.folder
    shared_steps = plan.steps_in(SHARED, "in")
    inside = plan.steps_in(BLOCKS, "in")
    once = plan.steps_in(ONCE, "in")
    tail = plan.steps_in(BLOCKS, "after")
    seconds: dict = {"before the loop": 0.0, "shared": 0.0, "blocks": 0.0, "once a pass": 0.0, "combine": 0.0}
    peaks: dict = {}
    looped = Looped()

    def keep(phase: str, peak) -> None:
        if peak is not None:
            peaks[phase] = max(peaks.get(phase, 0), peak)

    procs = plan.shared_processes(job.at_once, job.blocks)  # the shared phase of each pass: a process each, or one
    board.phase("before the loop", len(plan.steps_in(SHARED, "before")), ", together")
    t = time.perf_counter()
    with PeakWatch() as watch:
        first = run_shared(replace(job, place="before the loop"), shared, board, processes=1)
    [start] = shared_saves(folder, 1)
    seconds["before the loop"] = round(time.perf_counter() - t, 1)
    keep("shared", watch.peak)
    board.say(f"before the loop done in {seconds['before the loop']} s ({first['steps']} steps)")
    _take(looped, [start])
    job = replace(job, skip_total=first["skip_total"])
    looped.versions = first["versions"]
    if job.warm is not None:  # a scenario's loop starts from the base run's final road times (core.warm)
        n = max((int(v["iteration"]) for v in looped.versions), default=0) + 1
        here = job.warm.copy_to(Layout(folder).skims / f"iter_{n:02d}")
        looped.versions = [*looped.versions, {"iteration": n, "folder": str(here), "digest": job.warm.digest}]
    looped.skipped_ids = set(first["skipped_ids"])
    prices: Path | None = None
    msa: dict[str, Msa] = {}  # the loop's matrices, averaged over the passes so far
    together: set[str] = set()  # those of them that a step of the shared phase adds up
    saves: list[Path] = []
    results: list[dict] = []
    rows_last = 0
    done, k = False, 0
    while k < lp.max_iterations and not done:
        k += 1
        board.loop_pass(f"pass {k}")
        began = time.perf_counter()
        in_pass = replace(job, within=f"passes/{k}")
        state = _LoopState(lp, k)
        skipped = frozenset(looped.skipped_ids)
        record: dict = {"pass": k}
        saves = [start]
        rows_last = 0
        # ---- the shared phase
        if shared_steps:
            board.phase(f"pass {k}, shared", len(shared_steps))
            t = time.perf_counter()
            state.msa = {n: msa[n] for n in together}
            turn = Turn(state, looped.versions, skipped)
            work = SharedPass(start, turn, lp.first + len(shared_steps), prices)
            task = replace(in_pass, place=f"pass {k}, shared phase", skipped=len(looped.skipped_ids))
            with PeakWatch() as watch:
                got = run_shared(task, work, board, procs)
            state, together = got["state"], set(got["state"].msa)
            looped.keep_versions(got["versions"])
            saves = shared_saves(in_pass.base, procs)
            prices = saves[0]  # every process works out the same prices: the next pass reads process 0's
            record["shared"] = (round(time.perf_counter() - t, 1), watch.peak)
            seconds["shared"] += record["shared"][0]
            keep("shared", watch.peak)
            board.say(f"pass {k}, shared done in {record['shared'][0]} s")
            looped.skipped_ids |= set(got["skipped_ids"])
            rows_last += got["rows"]
            _take(looped, saves, in_pass.base / "steps-shared" if procs > 1 else None)
        # ---- the blocks phase
        results = []
        if inside:
            board.phase(f"pass {k}, blocks", len(inside))
            t = time.perf_counter()
            block = Block(
                saves,
                Turn(_LoopState(lp, k, block=True), looped.versions, skipped),
                stop=min([s.position for s in once], default=lp.last + 1),  # the steps for the whole region wait
                # The combine phase adds up the sums of the last blocks to run. With steps after the loop, those are not
                # these, and a summary may read a column those steps make.
                sums=not tail,
            )
            task = replace(in_pass, place=f"pass {k}, ", skipped=len(looped.skipped_ids))
            with PeakWatch() as watch:
                results = run_blocks(task, block, board)
            saves = block_saves(in_pass.base, job.blocks)
            record["blocks"] = (round(time.perf_counter() - t, 1), watch.peak)
            seconds["blocks"] += record["blocks"][0]
            keep("blocks", record["blocks"][1])
            for r in results:
                looped.skipped_ids |= set(r["skipped_ids"])
                rows_last += r["rows"]
            _take(looped, saves, in_pass.base / "steps")
        # ---- once a pass, for the whole region
        board.phase(f"pass {k}, once", len(once))
        t = time.perf_counter()
        state.msa = {**msa, **state.msa}
        turn = Turn(state, looped.versions, skipped)
        with PeakWatch() as watch:
            got = run_alone(replace(job, place=f"pass {k}, once"), OncePass(start, turn, saves), board=board)
        state = got["state"]
        msa = state.msa
        record["once a pass"] = (round(time.perf_counter() - t, 1), watch.peak)
        seconds["once a pass"] += record["once a pass"][0]
        keep("loop once-steps", watch.peak)
        looped.keep_versions(got["versions"])
        looped.made = got["made"]
        looped.steps.append(_frame(got["steps"]))
        change = state.change()
        done = lp.demand_change is not None and change is not None and change < lp.demand_change
        looped.rows.append(
            {
                "iteration": k,
                "demand_change": change,
                "trips": state.trips(),
                "skim_change": state.skim_change,
                "converged": done,
                "reported": state.reported,
            }
        )
        if k > 1:  # the pass is whole: the one before it is not needed
            shutil.rmtree(folder / "passes" / str(k - 1), ignore_errors=True)
        record["seconds"] = round(time.perf_counter() - began, 1)
        looped.passes.append(record)
        said = ([] if change is None else [f"demand changed {change:.2%}"]) + (
            ["the demand has settled"] if done else []
        )
        board.say(", ".join([f"pass {k} done in {record['seconds']} s", *said]))
        board.loop_pass(f"pass {k}", ", ".join(said))
    looped.averages = {n: m.average for n, m in msa.items() if m.average is not None}
    before = [start] + (shared_saves(folder / "passes" / str(k), procs) if shared_steps else [])
    # ---- the steps after the loop, in blocks again, from the last pass's saves
    if tail:
        board.phase("after the last pass, blocks", len(tail) + len(plan.steps_in(COMBINE, "after")))
        t = time.perf_counter()
        turn = Turn(None, looped.versions, frozenset(looped.skipped_ids))
        block = Block(saves, turn, keep_log=bool(inside))
        task = replace(job, within="tail", place="after the loop, ", skipped=len(looped.skipped_ids))
        pass_results = results
        with PeakWatch() as watch:
            results = run_blocks(task, block, board)
        seconds["blocks"] += round(time.perf_counter() - t, 1)
        keep("blocks", watch.peak)
        if inside:  # the tail blocks' logs carry on from the pass's blocks' logs: their rows are the tail's
            rows_last -= sum(r["rows"] for r in pass_results)
        saves = block_saves(task.base, job.blocks)
        for r in results:
            looped.skipped_ids |= set(r["skipped_ids"])
            rows_last += r["rows"]
        _take(looped, saves, task.base / "steps")
    # ---- the combine phase
    board.phase("combine", len(plan.in_phase(COMBINE)))
    t = time.perf_counter()
    told = skipped_share(len(looped.skipped_ids), job.skip_total)
    with PeakWatch() as watch:
        finish(job, told, before, saves, lambda at: board.tell("", at), looped)
    seconds["combine"] = round(time.perf_counter() - t, 1)
    keep("combine", watch.peak)
    seconds = {k_: round(v, 1) for k_, v in seconds.items()}
    looped.passes.append({"seconds": seconds})
    return Outcome(
        job.blocks,
        job.at_once,
        first["rows"] + rows_last,
        {k_: (None if v is None else v / 1e9) for k_, v in peaks.items()},
        told,
        "",
        folder if job.out else None,
        seconds,
        first["households"],
        [None if r["peak"] is None else r["peak"] / 1e9 for r in results],
        [r["households"] for r in results],
        passes=looped.passes,
        loop_passes=k,
        shared_procs=procs,
    )
