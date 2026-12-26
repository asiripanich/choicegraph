"""`choicegraph run --workers N` or `--blocks B`: one run in three phases, so that its peak memory is set by the
size of a block of households and not by the size of the region.

    shared          one process, every household: every step up to and including the last step where
                    households meet inside the step (shadow prices, lot capacity). Saved as a checkpoint
                    (what `run --until` makes), in a process that ends, so its memory is given back.
    blocks          B blocks, K at a time. A block is a keyed share of the households with their persons,
                    tours and trips (a keyed split, so the choices do not depend on B). It
                    loads its share of the shared phase's save, runs every step that is left, streams its log,
                    saves its own files and exits. Inside a block each step works in chunks of rows.
    combine         the blocks' saves are put together (core.parallel.merge) by stacking files, what blocks left for the
                    whole (the trip matrices' sums, the steps that run once) is done, and the summaries and
                    tables are worked out from the columns they read, never from every table whole.

Which phase each step runs in is worked out before anything runs (core.parallel.block_plan).
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..packages.phases import BLOCKS, COMBINE, SHARED
from ..panels.kept import to_keep
from ..reporting.board import Board
from ..reporting.colour import mark
from ..saved import runs
from ..saved.warm import COLD, Warm
from .block_plan import Plan
from .hub import Hub, Outcome
from .passes import run_passes
from .phase_work import Block, shared
from .processes import Job, hand_over_specs

if TYPE_CHECKING:
    from ..launch import RunRequest


def run(
    request: RunRequest,
    plan: Plan,
    blocks: int,
    at_once: int,
    *,
    out: Path | None = None,
    name: str | None = None,
    warm: Warm = COLD,
    board: Board | None = None,
) -> Outcome:
    """Run what `request` asks for in `blocks` blocks, `at_once` of them at a time, by `plan` (which must have a split).
    With out, the saved run goes there as a run in one process saves it, under `name` (left out: the request's, or the
    default of its flow and scenario). warm: where a scenario's loop and its shadow prices start."""
    assert plan.split is not None, "a plan with no split runs in one piece"
    assert request.project is not None
    decl = request.decl()
    run_id = request.name or runs.default_name(decl)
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
        segments=None if out is None else to_keep(decl, decl.declarations(request.packages), request.options),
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
    plan, hub = job.plan, Hub(job, board)
    alone = f" (in one process: {plan.shared_alone})" if job.at_once > 1 and plan.shared_alone else ""
    first, before = hub.run(
        shared,
        "shared",
        len(plan.in_phase(SHARED)),
        note=alone if hub.shared_procs == 1 else f", on {hub.shared_procs} processes",
        place="shared phase",
        processes=hub.shared_procs,
    )
    board.say(f"{mark('good', 'shared done')} in {hub.seconds} s ({len(first.steps)} steps)")
    steps = len(plan.in_phase(BLOCKS)) + len(plan.in_phase(COMBINE))  # a block passes those it puts off
    done, saves = hub.blocks(Block(before), "blocks", steps)
    hub.combine(before, saves)
    return hub.outcome(first.rows + done.rows)


def describe(outcome: Outcome) -> str:
    """The last line of a run: what `choicegraph run` prints."""
    text = f"{outcome.rows:,} choice rows in {outcome.blocks} blocks, {outcome.at_once} at once"
    if outcome.loop_passes:
        text += f", {outcome.loop_passes} pass{'es' if outcome.loop_passes != 1 else ''} of the loop"
    return text
