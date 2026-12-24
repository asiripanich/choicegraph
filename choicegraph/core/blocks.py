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
from pathlib import Path

from . import runlog
from .block_plan import Plan
from .board import Board
from .combine import finish
from .options import STATE_OPTION
from .passes import run_passes
from .phase_work import Outcome, _block, _shared, _together
from .phases import BLOCKS, COMBINE, SHARED
from .progress import PeakWatch
from .runs import DEFAULT_NAME
from .team import LOG, PLACE, Job, hand_over_specs, run_alone, run_blocks, run_team, threads_for


def run(
    root: str | Path,
    packages: list[str] | None,
    plan: Plan,
    blocks: int,
    at_once: int,
    *,
    mode: str = "micro",
    run_id: str = DEFAULT_NAME,
    out: str | Path | None = None,
    name: str | None = None,
    options: dict | None = None,
    quiet: bool = False,
    board: Board | None = None,
    flow: str | None = None,
    scenario: str | None = None,
    seed: int | None = None,
    warm=None,
    warm_prices: Path | None = None,
) -> Outcome:
    """Run the project in `blocks` blocks, `at_once` of them at a time, by `plan` (which must have a split).
    With out, the saved run goes there as a run in one process saves it."""
    split = plan.split
    assert split is not None, "a plan with no split runs in one piece"
    scratch = None if out else tempfile.mkdtemp(prefix="choicegraph-blocks-")
    folder = Path(out) if out else Path(scratch)  # type: ignore[arg-type]
    job = Job(
        project=str(Path(root).resolve()),
        packages=packages,
        run_id=run_id,
        mode=mode,
        flow=flow,
        scenario=scenario,
        seed=seed,
        options={**(options or {}), STATE_OPTION: True},
        folder=str(folder),
        run_dir=str(folder / "shared" / "run"),
        save=True,
        quiet=quiet,
        extra={
            "split": [split.package, split.index],
            "options": options or {},
            "graph": plan.graph,
            "name": name or run_id,
            LOG: None if out is None else str(Path(out) / runlog.FILE),  # every process adds its steps to it
            PLACE: "shared phase",
            "warm": warm,  # a scenario's loop starts from the base run's final road times (core.warm.WarmStart)
            "warm_prices": warm_prices,  # and its shadow prices from the base run's (core.warm.base_prices)
        },
    )
    board = board or Board(show=not quiet)
    t0 = time.perf_counter()
    seconds: dict = {}
    peaks: dict = {}
    specs = hand_over_specs(job)  # every block starts with what this process parsed and compiled
    try:
        if plan.loop is not None:  # the loop runs in passes
            return run_passes(folder, job, plan, blocks, at_once, out is not None, board)
        # ---- the shared phase
        procs = plan.shared_processes(at_once, blocks)
        job.extra["shared_procs"] = procs
        note = f" (in one process: {plan.shared_alone})" if at_once > 1 and plan.shared_alone else ""
        board.phase("shared", len(plan.in_phase(SHARED)), note if procs == 1 else f", on {procs} processes")
        with PeakWatch() as watch:
            if procs == 1:
                first = run_alone(job, _shared, board=board)
            else:
                first = _together(run_team(procs, job, _shared, env=threads_for(procs), board=board))
        seconds["shared"] = round(time.perf_counter() - t0, 1)
        peaks["shared"] = watch.peak  # the hub and the process that runs the shared phase
        board.say(f"shared done in {seconds['shared']} s ({first['steps']} steps)")
        job.extra.update(skip_total=first["skip_total"], skipped=first["skipped"]["households"])
        # ---- the blocks phase
        t1 = time.perf_counter()
        board.phase("blocks", len(plan.in_phase(BLOCKS)) + len(plan.in_phase(COMBINE)))  # it passes those it puts off
        with PeakWatch() as watch:
            results = run_blocks(blocks, at_once, job, _block, board)
        seconds["blocks"] = round(time.perf_counter() - t1, 1)
        peaks["blocks"] = watch.peak  # the hub and the blocks alive together, summed
        # ---- the combine phase
        t2 = time.perf_counter()
        board.phase("combine", len(plan.in_phase(COMBINE)))
        with PeakWatch() as watch:
            finish(folder, job, plan, first, results, out is not None, tell=lambda at: board.tell("", at))
        seconds["combine"] = round(time.perf_counter() - t2, 1)
        peaks["combine"] = watch.peak
        skipped = first["skipped"]["households"] + sum(r["skipped"]["households"] for r in results)
        share = skipped / first["skip_total"] if first["skip_total"] else 0.0
        return Outcome(
            blocks,
            at_once,
            first["rows"] + sum(r["rows"] for r in results),
            {k: (None if v is None else v / 1e9) for k, v in peaks.items()},
            {"households": skipped, "share": share},
            results[0]["slowest"],
            Path(out) if out else None,
            seconds,
            first["households"],
            [None if r["peak"] is None else r["peak"] / 1e9 for r in results],
            [r["households"] for r in results],
            shared_procs=procs,
        )
    finally:
        if specs is not None:
            specs.unlink(missing_ok=True)
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)


def describe(outcome: Outcome) -> str:
    """The last line of a run: what `choicegraph run` prints."""
    text = f"{outcome.rows:,} choice rows in {outcome.blocks} blocks, {outcome.at_once} at once"
    if outcome.loop_passes:
        text += f", {outcome.loop_passes} pass{'es' if outcome.loop_passes != 1 else ''} of the loop"
    return text
