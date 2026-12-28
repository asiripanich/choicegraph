"""A demand and supply loop in blocks (core.parallel.blocks): the loop runs pass by pass, each pass in blocks.

    before the loop   one process, every household: the steps before the loop, once. Saved.
    a pass            shared       a process, every household: the loop's steps up to the last where households
                                   meet (shadow prices). It starts from what the steps before the loop left and
                                   from the prices of the pass before. Saved. (None: the loop has no such step.)
                      blocks       B blocks, K at a time, each with its share of what the shared phase saved: the rest of
                                   the loop's household steps. Each block saves its own files and its share of the
                                   trips the loop adds up. Where a step among them needs every household, that step
                                   runs together between blocks (core.parallel.block_plan.Part).
                      once a pass  a process with no household table: adds up the blocks' shares, averages them
                                   over the passes (MSA), and runs the steps that need the whole region (the road
                                   assignment), which writes a new skim version.
    the hub           reads the pass's row (how far the demand moved) and goes round again or not, as a loop on
                      one process does.
    after the loop    blocks again, from the last pass's saves: the steps after the loop (a block cannot know
                      its pass is the last, and the steps after the loop read the skims the last assignment wrote),
                      then the combine phase as for a run without a loop (core.parallel.combine).

What a pass carries to the next is what `Project._run_loop` carries and nothing else: the skim versions (files, the
hub keeps their list), the measures its steps published (its save), the averaged matrices and what a step keeps for its next pass (the hub holds them between the
once-steps processes), the prices of the models in the shared phase (their save), and the households skipped so far. Draws are keyed by step and chooser, never by
pass, so the choices equal a loop on one process. Every pass starts from the tables as they stood before the loop:
each pass's block saves go to a new folder, and the pass before is deleted once the new one is whole.
"""

from __future__ import annotations

import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from ..packages.phases import BLOCKS, ONCE, SHARED
from ..reporting.colour import mark
from ..reporting.progress import FILE as EVENTS, SCHEMA, passed, working
from ..saved.resume import Made
from ..steps.loop import LoopState
from ..tables.matrices import OdMatrices
from .hub import Hub, Outcome, Ran, Start
from .merge import read_shadow_rounds, read_skipped, read_steps
from .phase_work import OncePass, SharedPass, shared


@dataclass
class Looped:
    """What the passes leave for the combine phase that the saves of the last blocks do not hold."""

    rows: list[dict] = field(default_factory=list)  # a row of log.loops per pass
    averages: dict[str, OdMatrices] = field(default_factory=dict)
    made: dict[str, Made] = field(default_factory=dict)  # what the last pass's once-steps were made of
    steps: list[pl.DataFrame] = field(default_factory=list)  # the rows of steps.csv
    skipped: list[pl.DataFrame] = field(default_factory=list)  # the records of the households skipped
    shadow_rounds: list[pl.DataFrame] = field(default_factory=list)  # those of every pass (log.shadow_rounds)

    def take(self, saves: list[Path]) -> None:
        """Keep what a phase leaves of its own: its saves go once the next pass is whole."""
        self.steps.append(read_steps(saves))
        self.skipped += read_skipped(saves)
        self.shadow_rounds += read_shadow_rounds(saves)


@dataclass(frozen=True)
class _Pass:
    """What a pass leaves for the next one and for the steps after the loop."""

    state: LoopState  # with the loop's matrices averaged over the passes so far
    summed: frozenset[str]  # those that a step of the shared phase adds up
    shared: list[Path]  # the saves of its shared phase; none when the loop has no such step
    before: list[
        list[Path]
    ]  # the saves of the phases before its parts: that of the steps before the loop, and the shared one's
    ran: list[Ran]  # its parts
    rows: int  # choice rows

    @property
    def saves(self) -> list[Path]:
        """Those of its last phase that holds households."""
        return self.ran[-1].saves if self.ran else self.before[-1]


AFTER = "after the last pass, "


def run_passes(hub: Hub) -> Outcome:
    """Run the plan's loop pass by pass, then what is left of the run (core.parallel.blocks.run calls this when the
    plan has a loop that runs in blocks)."""
    plan, lp, board = hub.job.plan, hub.job.plan.loop, hub.board
    assert lp is not None
    looped = Looped()
    first, start = hub.run(shared, "before the loop", len(plan.steps_in(SHARED, "before")), note=", together")
    board.say(f"{mark('good', 'before the loop done')} in {hub.seconds} s ({len(first.steps)} steps)")
    looped.take(start)
    last, done, k = _Pass(LoopState(lp), frozenset(), [], [start], [], 0), False, 0
    while k < lp.max_iterations and not done:
        k += 1
        board.loop_pass(f"pass {k}")
        began = time.perf_counter()
        last = _run_pass(hub, k, start, last, looped)
        if k > 1:  # the pass is whole: the one before it is not needed
            shutil.rmtree(hub.job.folder / "passes" / str(k - 1), ignore_errors=True)
        row = last.state.row()
        looped.rows.append(row)
        change, done = row["demand_change"], row["converged"]
        said = [] if change is None else [f"demand changed {change:.2%}"]
        said += ["the demand has settled"] if done else []
        ended, seconds = mark("good", f"pass {k} done"), time.perf_counter() - began
        board.say(", ".join([f"{ended} in {round(seconds, 1)} s", *said]))
        with working(None, events=None if hub.job.log is None else hub.job.log.parent / EVENTS):
            passed(lp.name, row, seconds)
        board.loop_pass(f"pass {k}", ", ".join(said))
    looped.averages = last.state.averages()
    # blocks again, from the last pass's saves
    after = hub.parts(plan.parts("after"), [*last.before, *(r.saves for r in last.ran)], name=AFTER, within="tail")
    for ran in after:
        looped.take(ran.saves)
    hub.combine(last.before, [*last.ran, *after], looped)
    return hub.outcome(first.rows + last.rows + sum(r.done.rows for r in after), passes=k)


def _run_pass(hub: Hub, k: int, start: list[Path], last: _Pass, looped: Looped) -> _Pass:
    """Pass k of the loop. start: the save of the steps before the loop. last: the pass before."""
    plan, lp = hub.job.plan, hub.job.plan.loop
    assert lp is not None
    meeting, once = (plan.steps_in(phase, "in") for phase in (SHARED, ONCE))
    name, within = f"pass {k}", f"passes/{k}"
    state, rows = LoopState(lp, k), 0
    of_shared: list[Path] = []
    left = last.saves[0] if k > 1 else None  # every process holds the whole of its prices and measures
    if meeting:
        state.msa = {n: last.state.msa[n] for n in last.summed}
        if hub.shared_procs == 1:  # a step on one of several may not read it (StepContext.kept)
            state.kept = last.state.kept
        done, of_shared = hub.run(
            SharedPass(start[0], lp.first + len(meeting), left),
            f"{name}, shared",
            len(meeting),
            place=f"{name}, shared phase",
            within=within,
            loop=state,
            processes=hub.shared_procs,
        )
        hub.board.say(f"{mark('good', f'{name}, shared done')} in {hub.seconds} s")
        assert done.carried.loop is not None
        state, rows = done.carried.loop, done.rows
        looped.take(of_shared)
    summed = frozenset(state.msa)
    before = [start, of_shared] if of_shared else [start]
    ran = hub.parts(
        plan.parts("in"),
        before,
        name=f"{name}, ",
        within=within,
        state=state,
        start=Start(None if of_shared else left, last.state.kept),
        # The combine phase adds up the sums of the last blocks to run. With steps after the loop, those are not
        # these, and a summary may read a column those steps make.
        sums=not plan.parts("after"),
    )
    for part in ran:
        looped.take(part.saves)
        state = part.state or state
        rows += part.done.rows
    state.msa = {**last.state.msa, **state.msa}
    state.kept = {**last.state.kept, **state.kept}
    summing = tuple(r.saves for r in ran for s in r.part.steps if s.phase == BLOCKS)
    saves = ran[-1].saves if ran else before[-1]
    done, _ = hub.run(OncePass(saves, summing), f"{name}, once", len(once), loop=state, kind="loop once-steps")
    assert done.carried.loop is not None
    looped.made = done.made
    looped.steps.append(pl.DataFrame(done.steps, schema=SCHEMA))
    return _Pass(done.carried.loop, summed, of_shared, before, ran, rows)
