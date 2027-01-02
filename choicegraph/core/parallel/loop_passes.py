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
                      then the combine phase as for a run without a loop (core.parallel.combine_phase).

What a pass carries to the next is what `Project._run_loop` carries and nothing else: the skim versions (files, the
hub keeps their list), the measures its steps published (its save), the averaged matrices and what a step keeps for its next pass (the hub holds them between the
once-steps processes), the prices of the models in the shared phase (their save), and the households skipped so far. Draws are keyed by step and chooser, never by
pass, so the choices equal a loop on one process. Every pass starts from the tables as they stood before the loop:
each pass's block saves go to a new folder, and the pass before is deleted once the new one is whole.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

import polars as pl

from ...errors import SpecError
from ...machine.files import delete
from ..choices.skip_households import skipped_share
from ..packages.block_phases import BLOCKS, ONCE, SHARED
from ..packages.declarations import HOUSEHOLDS
from ..packages.run_order import PlanLoop
from ..reporting.colour import mark
from ..reporting.progress import FILE as EVENTS, SCHEMA, passed, working
from ..reporting.text_format import note
from ..saved import checkpoints, kept_passes, run_state as saved_state, runs
from ..saved.resume import Made
from ..settings.options import PASSES_OPTION, STATE_OPTION
from ..settings.save import Passes
from ..steps.loop import LoopState
from ..tables.matrices import OdMatrices
from ..world.choice_log import ChoiceLog
from ..world.links import partitioned_entities
from ..world.run_folder_layout import Layout
from .block_checkpoints import Before
from .block_manager import Hub, Outcome, Ran, Start
from .join_block_saves import merge, read_shadow_rounds, read_skipped, read_steps, write_skipped
from .phase_work import OncePass, PhaseResult, Rest, SharedPass, shared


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


class _Keeping:
    """The passes of a loop that the run keeps (core.saved.kept_passes), put together here from the blocks' saves."""

    def __init__(self, hub: Hub, wanted: Passes, folder: Path, loop: PlanLoop) -> None:
        self.hub, self.wanted, self.loop = hub, wanted, loop
        self.folder = kept_passes.of_loop(folder, loop.name, len(hub.job.plan.graph.plan.loops) > 1)
        self.changes = kept_passes.Changes(folder, loop.name)

    @classmethod
    def of(cls, hub: Hub) -> _Keeping | None:
        """None when the run keeps no passes, or is not saved."""
        job = hub.job
        decl = job.request.decl()
        wanted = decl.save.keeps_passes(job.request.options.get(PASSES_OPTION))
        if not wanted.on:
            return None
        if not decl.save.keeps_state(job.request.options.get(STATE_OPTION)):
            raise SpecError("save: passes need the tables and the choices, so not save: {state: false}")
        if job.out is None:
            hub.board.say(
                note("save: passes asks for the passes of the loop, which a run with --no-save does not keep")
            )
            return None
        assert job.plan.loop is not None
        return cls(hub, wanted, job.folder, job.plan.loop)

    def add(self, k: int, last: _Pass, looped: Looped) -> None:
        """Compare pass k with the one before, and save it if it is kept."""
        job = self.hub.job
        decl = job.request.decl()
        partitioned = partitioned_entities(decl.declarations(job.request.packages))
        logs = [Layout(p, flat=True).log for p in [*last.shared, *(s for r in last.ran for s in r.saves)]]
        self.changes.add(k, _chosen(ChoiceLog._files_of(logs, partitioned)), last.state.raw)
        if not self.wanted.wants(k):
            return
        self._save(k, last, looped, partitioned)
        kept_passes.drop_old(self.folder, k, self.wanted.last)

    def close(self, k: int) -> None:
        self.changes.close()
        if missed := [n for n in self.wanted.numbers if n > k]:
            self.hub.board.say(
                note(
                    f"loop {self.loop.name} ended at pass {k}, so there is no pass {', '.join(map(str, missed))} to keep"
                )
            )

    def _save(self, k: int, last: _Pass, looped: Looped, partitioned: frozenset[str]) -> None:
        """Pass k as a saved run stopped after the loop's last step, in the layout of a checkpoint."""
        job, carried = self.hub.job, self.hub.job.carried
        assert carried is not None
        decl = job.request.decl()
        declarations = decl.declarations(job.request.packages)
        folder = self.folder / str(k)
        delete(folder)  # of an earlier run in the folder
        checkpoints.copy_outputs(job.folder, folder)
        *others, saves = [*last.before, *(r.saves for r in last.ran)]
        earlier = [save for phase in others for save in phase]
        meta = merge(saves, folder, declarations, partitioned, earlier, decl.data, keep=True)
        for name in ("world", "log", "shadow_prices"):  # the layout of a checkpoint, which the saves merged have not
            made = Layout(folder)
            source = {"world": made.world, "log": made.log, "shadow_prices": made.shadow}[name]
            if source.is_dir():
                shutil.move(source, folder / name)
        flat = Layout(folder, flat=True)
        averages = last.state.averages()
        record = ChoiceLog()
        for row in looped.rows:
            record._record_loop(run=job.run_id, loop=self.loop.name, **row)
        record._save_record(flat.log)
        kept_passes.write_demand(flat.log, job.run_id, averages, last.state.raw)
        for name, summed in averages.items():
            (folder / "state" / "matrices").mkdir(parents=True, exist_ok=True)
            summed.save(folder / "state" / "matrices" / f"{name}.npz")
        versions = saved_state.link_skims(carried.versions, folder)
        meta["state"] = {
            **meta["state"],
            "upto": [self.loop.last + 1, False],
            "matrices": list(averages),
            "skim_versions": saved_state.rebase(versions, folder, folder),
        }
        write_skipped(looped.skipped, folder)
        meta["skipped"] = skipped_share(carried.skipped, carried.skip_total)
        homes = pl.scan_parquet(flat.world / "entity" / f"{HOUSEHOLDS}.parquet")
        meta["households"] = homes.select(pl.len()).collect().item() + len(carried.skipped)
        meta["project"] = runs.project_ref(decl.root, folder)
        meta.update(name=job.name, status="checkpoint", saved_run=True)
        meta.update(job.warm.record())
        meta[kept_passes.META] = {"loop": self.loop.name, "iteration": k}
        steps = pl.concat(looped.steps) if looped.steps else pl.DataFrame(schema=SCHEMA)
        if steps.height:
            steps.write_csv(flat.steps)
        runs.write(folder, meta)


def _chosen(files: dict[str, tuple[bool, list[Path]]]) -> Iterator[tuple[str, pl.DataFrame]]:
    """What each model chose in a pass, as core.saved.kept_passes compares it, from the files of its choices."""
    for model, (fractional, found) in sorted(files.items()):
        yield model, kept_passes.compared(pl.scan_parquet(found), fractional)


def before_the_blocks(hub: Hub, before: Before | None = None) -> tuple[PhaseResult, list[list[Path]]]:
    """The steps up to where the blocks start, or before the loop that runs in passes: what its process gives back, and the
    saves of every phase so far. before: the checkpoint that the run carries on from, which has some of them."""
    plan = hub.job.plan
    assert plan.split is not None
    lp, over = plan.loop, before.position if before else 0
    stop = plan.split.position if lp is None else lp.first
    steps = sum(s.position >= over for s in plan.steps_in(SHARED, "before"))
    processes = hub.shared_procs if lp is None else 1
    name, note, place = ("shared", "", "shared phase") if lp is None else ("before the loop", ", together", "")
    if processes > 1:
        note = f", on {processes} processes"
    elif lp is None and hub.job.at_once > 1 and plan.shared_alone:
        note = f" (in one process: {plan.shared_alone})"
    phases = before.phases if before else []
    work = (
        Rest(phases[-1], stop, True, tuple(phases), first=before.checkpoint, loop=lp is not None, sums=False)
        if before
        else shared
    )
    done, saves = hub.run(
        work, name, steps, note=note, place=place, processes=processes, before=phases, span=(over, stop)
    )
    if before is not None:
        done = replace(done, rows=done.rows + before.rows)
    return done, [*phases, saves]


def run_passes(hub: Hub, before: Before | None = None) -> Outcome:
    """Run the plan's loop pass by pass, then what is left of the run (core.parallel.blocks.run calls this when the
    plan has a loop that runs in blocks). before: the checkpoint that the run carries on from."""
    plan, lp, board = hub.job.plan, hub.job.plan.loop, hub.board
    assert lp is not None
    looped = Looped()
    keeping = _Keeping.of(hub)
    keep_versions = lp.keep_versions
    if keeping is not None:  # what a pass read must outlive what it writes, until it is saved
        lp = replace(lp, settings=replace(lp.settings, keep_versions=None))
    first, start = before_the_blocks(hub, before)
    board.say(f"{mark('good', 'before the loop done')} in {hub.seconds} s ({len(first.steps)} steps)")
    for saves in start:
        looped.take(saves)
    last, done, k = _Pass(LoopState(lp), frozenset(), [], start, [], 0), False, 0
    while k < lp.max_iterations and not done:
        k += 1
        board.loop_pass(f"pass {k}")
        began = time.perf_counter()
        last = _run_pass(hub, lp, k, start, last, looped, keeping is not None)
        if k > 1:  # the pass is whole: the one before it is not needed
            shutil.rmtree(hub.job.folder / "passes" / str(k - 1), ignore_errors=True)
        row = last.state.row()
        looped.rows.append(row)
        if keeping is not None:
            keeping.add(k, last, looped)
            hub.prune_skims(keep_versions)
        change, done = row["demand_change"], row["converged"]
        said = [] if change is None else [f"demand changed {change:.2%}"]
        said += ["the demand has settled"] if done else []
        ended, seconds = mark("good", f"pass {k} done"), time.perf_counter() - began
        board.say(", ".join([f"{ended} in {round(seconds, 1)} s", *said]))
        with working(None, events=None if hub.job.log is None else hub.job.log.parent / EVENTS):
            passed(lp.name, row, seconds)
        board.loop_pass(f"pass {k}", ", ".join(said))
    looped.averages = last.state.averages()
    if keeping is not None:
        keeping.close(k)
    # blocks again, from the last pass's saves
    after = hub.parts(plan.parts("after"), [*last.before, *(r.saves for r in last.ran)], name=AFTER, within="tail")
    for ran in after:
        looped.take(ran.saves)
    hub.combine(last.before, [*last.ran, *after], looped)
    return hub.outcome(first.rows + last.rows + sum(r.done.rows for r in after), passes=k)


def first_pass(hub: Hub) -> Outcome:
    """The households' steps of the loop's first pass, and no more (core.parallel.blocks.run, one_pass): the steps
    before the loop, the pass's shared phase and its blocks."""
    plan, lp = hub.job.plan, hub.job.plan.loop
    assert lp is not None
    first, start = before_the_blocks(hub)
    state, before, rows = LoopState(lp, 1), start, first.rows
    meeting = plan.steps_in(SHARED, "in")
    if meeting:
        done, saves = hub.run(
            SharedPass(tuple(start), lp.first + len(meeting), None),
            "shared",
            len(meeting),
            within="passes/1",
            loop=state,
            processes=hub.shared_procs,
        )
        assert done.carried.loop is not None
        state, rows, before = done.carried.loop, rows + done.rows, [*start, saves]
    ran = hub.parts(plan.parts("in"), before, within="passes/1", state=state, sums=False)
    return hub.outcome(rows + sum(r.done.rows for r in ran), passes=1)


def _run_pass(
    hub: Hub, lp: PlanLoop, k: int, start: list[list[Path]], last: _Pass, looped: Looped, keep_raw: bool
) -> _Pass:
    """Pass k of the loop. start: the saves of the phases before the loop. last: the pass before. keep_raw: hold the
    matrices of the pass as summed."""
    plan = hub.job.plan
    meeting, once = (plan.steps_in(phase, "in") for phase in (SHARED, ONCE))
    name, within = f"pass {k}", f"passes/{k}"
    state, rows = LoopState(lp, k), 0
    state.keep_raw = keep_raw
    of_shared: list[Path] = []
    left = last.saves[0] if k > 1 else None  # every process holds the whole of its prices and measures
    if meeting:
        state.msa = {n: last.state.msa[n] for n in last.summed}
        if hub.shared_procs == 1:  # a step on one of several may not read it (StepContext.kept)
            state.kept = last.state.kept
        done, of_shared = hub.run(
            SharedPass(tuple(start), lp.first + len(meeting), left),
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
    before = [*start, of_shared] if of_shared else start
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
