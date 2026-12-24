"""`choicegraph run --workers N` or `--blocks B`: one run in three phases, so that its peak memory is set by the
size of a block of households and not by the size of the region.

    shared          one process, every household: every step up to and including the last step where
                    households meet inside the step (shadow prices, lot capacity). Saved as a checkpoint
                    (what `run --until` makes), in a process that ends, so its memory is given back.
    blocks          B blocks, K at a time. A block is a keyed share of the households with their persons,
                    tours and trips (a keyed split, so the choices do not depend on B). It
                    loads its share of the shared phase's save, runs every step that is left, streams its log,
                    saves its own files and exits. Inside a block each step works in chunks of rows.
    combine         the blocks' saves are put together (core.merge) by stacking files, what blocks left for the
                    whole (the trip matrices' sums, the steps that run once) is done, and the summaries and
                    tables are worked out from the columns they read, never from every table whole.

Which phase each step runs in is worked out before anything runs (core.block_plan).
"""

from __future__ import annotations

import shutil
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from . import runs
from .block_plan import Plan
from .board import Board
from .combine import finish
from .layout import block_saves, shared_saves
from .passes import run_passes
from .phase_work import Block, Outcome, run_shared, shared
from .phases import BLOCKS, COMBINE, SHARED
from .progress import PeakWatch
from .skip import skipped_share
from .team import Job, hand_over_specs, run_blocks

if TYPE_CHECKING:
    from .launch import RunRequest
    from .warm import WarmStart


def run(
    request: RunRequest,
    plan: Plan,
    blocks: int,
    at_once: int,
    *,
    out: Path | None = None,
    name: str | None = None,
    warm: WarmStart | None = None,
    warm_prices: Path | None = None,
    board: Board | None = None,
) -> Outcome:
    """Run what `request` asks for in `blocks` blocks, `at_once` of them at a time, by `plan` (which must have a split).
    With out, the saved run goes there as a run in one process saves it, under `name` (left out: the request's, or the
    default of its flow and scenario). warm, warm_prices: where a scenario's loop and its shadow prices start (core.warm)."""
    assert plan.split is not None, "a plan with no split runs in one piece"
    assert request.project is not None
    run_id = request.name or runs.default_name(request.decl())
    job = Job(
        request=replace(request, project=Path(request.project).resolve()),
        plan=plan,
        folder=out or Path(tempfile.mkdtemp(prefix="choicegraph-blocks-")),
        run_id=run_id,
        name=name or run_id,
        blocks=blocks,
        at_once=at_once,
        out=out,
        warm=warm,
        warm_prices=warm_prices,
        specs=hand_over_specs(),  # every block starts with what this process parsed and compiled
    )
    board = board or Board(show=not request.quiet)
    try:
        return _run_phases(job, board) if plan.loop is None else run_passes(job, board)
    finally:
        if job.specs is not None:
            job.specs.unlink(missing_ok=True)
        if out is None:
            shutil.rmtree(job.folder, ignore_errors=True)


def _run_phases(job: Job, board: Board) -> Outcome:
    """The three phases of a plan with no loop in passes: any loop it has runs whole in the shared phase."""
    plan = job.plan
    t0 = time.perf_counter()
    seconds: dict = {}
    peaks: dict = {}
    # ---- the shared phase
    procs = plan.shared_processes(job.at_once, job.blocks)
    note = f" (in one process: {plan.shared_alone})" if job.at_once > 1 and plan.shared_alone else ""
    board.phase("shared", len(plan.in_phase(SHARED)), note if procs == 1 else f", on {procs} processes")
    with PeakWatch() as watch:
        first = run_shared(replace(job, place="shared phase"), shared, board, procs)
    seconds["shared"] = round(time.perf_counter() - t0, 1)
    peaks["shared"] = watch.peak  # the hub and the process that runs the shared phase
    board.say(f"shared done in {seconds['shared']} s ({first['steps']} steps)")
    skipped = len(first["skipped_ids"])
    # ---- the blocks phase
    t1 = time.perf_counter()
    board.phase("blocks", len(plan.in_phase(BLOCKS)) + len(plan.in_phase(COMBINE)))  # it passes those it puts off
    before = shared_saves(job.folder, procs)
    task = replace(job, skipped=skipped, skip_total=first["skip_total"])
    with PeakWatch() as watch:
        results = run_blocks(task, Block(before), board)
    seconds["blocks"] = round(time.perf_counter() - t1, 1)
    peaks["blocks"] = watch.peak  # the hub and the blocks alive together, summed
    skipped += sum(len(r["skipped_ids"]) for r in results)
    # ---- the combine phase
    t2 = time.perf_counter()
    board.phase("combine", len(plan.in_phase(COMBINE)))
    told = skipped_share(skipped, first["skip_total"])
    with PeakWatch() as watch:
        finish(job, told, before, block_saves(job.folder, job.blocks), lambda at: board.tell("", at))
    seconds["combine"] = round(time.perf_counter() - t2, 1)
    peaks["combine"] = watch.peak
    return Outcome(
        job.blocks,
        job.at_once,
        first["rows"] + sum(r["rows"] for r in results),
        {k: (None if v is None else v / 1e9) for k, v in peaks.items()},
        told,
        results[0]["slowest"],
        job.out,
        seconds,
        first["households"],
        [None if r["peak"] is None else r["peak"] / 1e9 for r in results],
        [r["households"] for r in results],
        shared_procs=procs,
    )


def describe(outcome: Outcome) -> str:
    """The last line of a run: what `choicegraph run` prints."""
    text = f"{outcome.rows:,} choice rows in {outcome.blocks} blocks, {outcome.at_once} at once"
    if outcome.loop_passes:
        text += f", {outcome.loop_passes} pass{'es' if outcome.loop_passes != 1 else ''} of the loop"
    return text
