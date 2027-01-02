"""`choicegraph run --workers N` or `--blocks B`: one run in phases, so that its peak memory is set by the
size of a block of households and not by the size of the region.

    shared          one process, every household: the first steps, up to the last where households meet
                    inside the step (shadow prices) before any step makes tours. Saved as a checkpoint
                    (what `run --until` makes), in a process that ends, so its memory is given back.
    blocks          B blocks, K at a time. A block is a keyed share of the households with their persons,
                    tours and trips (a keyed split, so the choices do not depend on B). It
                    loads its share of what the phase before saved, runs its steps, streams its log,
                    saves its own files and exits. Inside a block each step works in chunks of rows.
    together        every household again, for a step after that where households meet (the capacity of a car park),
                    or that asks for it (blocks: 1). Then blocks again: as many as the run has, or as the steps
                    ask for (blocks: 4), since a block loads its households from every save that has some of them.
    combine         the blocks' saves are put together (core.parallel.join_block_saves) by stacking files, what blocks left for the
                    whole (the trip matrices' sums, the steps that run once) is done, and the summaries and
                    tables are worked out from the columns they read, never from every table whole.

Which phase each step runs in is worked out before anything runs (core.parallel.block_plan).
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..reporting.colour import mark
from ..reporting.run_status import Board
from ..result_tables.results_only_runs import to_keep
from ..saved import runs
from ..saved.checkpoints import Under
from ..saved.warm_start import COLD, Warm
from ..settings.save import NO_CHECKPOINTS, Checkpoint
from ..world.links import partitioned_entities
from .block_checkpoints import Before, Places, carry_on, wanted
from .block_manager import Hub, Outcome
from .block_plan import Part, Plan
from .loop_passes import before_the_blocks, first_pass, run_passes
from .processes import Job, hand_over_specs

if TYPE_CHECKING:
    from ..start_run import RunRequest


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
    own: Mapping[int, int] | None = None,
    one_pass: bool = False,
    checkpoints: Checkpoint = NO_CHECKPOINTS,
    checkpoint: Path | None = None,
    carried_on: dict | None = None,
    under: Under | None = None,
) -> Outcome:
    """Run what `request` asks for in `blocks` blocks, `at_once` of them at a time, by `plan` (which must have a split).
    With out, the saved run goes there as a run in one process saves it, under `name` (left out: the request's, or the
    default of its flow and scenario). warm: where a scenario's loop and its shadow prices start.
    own: how many blocks run at once of steps that ask for a number of their own, by the number; left out: `at_once`.
    one_pass: of a loop, only the households' steps of one pass, for `choicegraph tune` to time; no road assignment, no
    steps after the loop and no combine.
    checkpoints: those to make as it goes, of the ones that the plan can have (core.parallel.block_checkpoints). checkpoint: the one that
    it carries on from, which `request` holds the settings of; carried_on: what run.json says of that; under: what this run
    is, when it is not the rest of that one."""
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
        key=runs.read(out).get("key") if out is not None and runs.is_run(out) else None,
        warm=warm,
        segments=None if out is None else to_keep(decl, decl.declarations(request.packages), request.options),
        carried_on=carried_on,
        under=under,
        specs=hand_over_specs(),  # every block starts with what this process parsed and compiled
    )
    job = replace(job, folder=job.folder.resolve())
    try:
        divided = partitioned_entities(decl.declarations(request.packages))
        before = None if checkpoint is None else carry_on(checkpoint, job.folder, decl.root, divided)
        over = 0 if before is None else before.position
        asked = [p for p in wanted(checkpoints, plan) if p > over]
        places = Places.of(decl.root, job.folder, job.name, plan, checkpoints, asked) if asked and out else None
        if before is not None:
            job = replace(job, carried=before.carried)
        hub = Hub(job, board or Board(show=not request.quiet), own, places)
        if plan.loop is None:
            return _run_phases(hub, before)
        return first_pass(hub) if one_pass else run_passes(hub, before)
    finally:
        if job.specs is not None:
            job.specs.unlink(missing_ok=True)
        if out is None:
            shutil.rmtree(job.folder, ignore_errors=True)


def _run_phases(hub: Hub, before: Before | None) -> Outcome:
    """The phases of a plan with no loop in passes: any loop it has runs whole in the shared phase. before: the checkpoint
    that the run carries on from."""
    plan, board = hub.job.plan, hub.board
    assert plan.split is not None
    over, rows = (0, 0) if before is None else (before.position, before.rows)
    parts = plan.parts()
    if before is None or over < plan.split.position:
        first, saves = before_the_blocks(hub, before)
        board.say(f"{mark('good', 'shared done')} in {hub.seconds} s ({len(first.steps)} steps)")
        rows = first.rows
    else:
        saves = before.phases
        parts = [replace(p, steps=[s for s in p.steps if s.position >= over]) for p in parts]
        parts = [p for p in parts if p.steps] or [Part([], len(plan.steps))]  # the blocks still add up their summaries
    ran = hub.parts(parts, saves, first=before.checkpoint if before is not None and saves is before.phases else None)
    hub.combine(saves, ran)
    return hub.outcome(rows + sum(r.done.rows for r in ran))


def describe(outcome: Outcome) -> str:
    """The last line of a run: what `choicegraph run` prints."""
    text = f"{outcome.rows:,} choice rows in {outcome.blocks} blocks, {outcome.at_once} at once"
    if outcome.loop_passes:
        text += f", {outcome.loop_passes} pass{'es' if outcome.loop_passes != 1 else ''} of the loop"
    return text
