"""The hub of a run in blocks: the process that starts the processes of each phase (core.parallel.processes). `Hub`
keeps what goes on from one phase to the next (the households skipped, the skim versions), the most memory each held and
what the last line of the run says, so that core.parallel.blocks and core.parallel.loop_passes only say which phase does
what."""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...machine.memory import PeakWatch
from ..choices.skip_households import skipped_share
from ..packages.block_phases import COMBINE
from ..packages.step_dependencies import ALL, node_id
from ..reporting.run_status import Board
from ..steps.block_processes import Carried
from ..steps.loop import LoopState
from ..world.run_folder_layout import block_saves, shared_saves
from ..world.skim_catalog import newest_versions
from .block_checkpoints import Places
from .block_plan import Part
from .combine_phase import finish
from .join_block_saves import each_row_once
from .phase_work import PhaseResult, Rest, together
from .processes import Job, Work, run_alone, run_blocks, run_team

if TYPE_CHECKING:
    from .loop_passes import Looped


@dataclass
class Outcome:
    """What a run in blocks did, as the last lines of `run` say it."""

    blocks: int
    at_once: int
    rows: int  # choice rows
    skipped: dict  # households and share
    # the most own memory of each kind of phase, summed over the processes alive together (the hub is one)
    phase_peaks_gb: dict = field(default_factory=dict)
    block_peaks_gb: list = field(
        default_factory=list
    )  # each block's peak, by block, of the part whose blocks took the most
    block_households: list = field(default_factory=list)  # each block's households, by block
    loop_passes: int = 0  # a loop in blocks: how many passes it ran
    shared_procs: int = 1  # the processes the shared phase ran on, each with a keyed share of the households
    phase_seconds: dict = field(default_factory=dict)  # what the phases of each kind took together


@dataclass(frozen=True)
class Ran:
    """A part that ran, and what it left."""

    part: Part
    done: PhaseResult
    saves: list[Path]  # each with a share of the households
    state: LoopState | None = None  # of the pass it is in


@dataclass(frozen=True)
class Start:
    """What a pass takes over from the one before besides its saves (core.parallel.loop_passes)."""

    last: Path | None = None  # a save with its shadow prices and measures, when what the pass starts from is older
    kept: dict[tuple[str, str], Any] = field(default_factory=dict)  # what a step keeps for its next pass


START = Start()


class Hub:
    """Runs the phases of a run in blocks, one after another: each starts with what those before it left."""

    def __init__(
        self, job: Job, board: Board, own: Mapping[int, int] | None = None, places: Places | None = None
    ) -> None:
        """own: how many blocks run at once of steps that ask for a number of their own, by the number (core.parallel.budget).
        places: the checkpoints that the run makes; None: it makes none."""
        self.places = places
        self.job, self.board, self.own = job, board, own or {}
        self.shared_procs = job.plan.shared_processes(job.at_once, job.blocks)
        self.seconds = 0.0  # what the last phase took
        self._peaks: dict[str, int] = {}  # the most memory of the phases of each kind, in bytes
        self._seconds: dict[str, float] = {}  # and the time of all of them
        self._blocks: list[PhaseResult] = []  # of the part whose largest block held the most memory

    def run(
        self,
        work: Work,
        name: str,
        steps: int,
        *,
        note: str = "",
        place: str = "",
        within: str = "",
        loop: LoopState | None = None,
        processes: int = 1,
        kind: str = "shared",
        before: Sequence[list[Path]] = (),
        span: tuple[int, int] = (0, 0),
    ) -> tuple[PhaseResult, list[Path]]:
        """Run a phase on one process, or on several that each hold a keyed share of the households: what one process would
        give back of it, and where each saved.
        name, steps, note: what the board says of it. place: what an error calls it (left out: name). within, loop: the
        folder and the state of a pass of a loop. kind: what the report of the peaks calls it. before: the saves of the phases
        before it; span: the positions in the plan that it runs from and to; both for the checkpoints in it."""
        job = self._job(place or name, within, loop, span)
        with self._phase(kind, name, steps, note):
            if processes == 1:
                done = run_alone(job, work, self.board)
            else:
                done = together(run_team(processes, job, work, self.board))
        self._go_on(done)
        saves = shared_saves(job.base, processes)
        self._close_places(before, saves, done, span)
        return done, saves

    def blocks(
        self,
        work: Work,
        part: Part,
        name: str,
        *,
        place: str = "",
        within: str = "",
        loop: LoopState | None = None,
        span: tuple[int, int] = (0, 0),
    ) -> tuple[PhaseResult, list[Path]]:
        """Run a phase of blocks, as `run` does another. place: what comes before `block 2` in what an error calls one."""
        job = self._job(place, within, loop, span)
        if part.own is not None:
            job = replace(job, blocks=part.own, at_once=min(self.own.get(part.own, job.at_once), part.own))
        with self._phase("blocks", name, len(part.steps), part.note):
            each = run_blocks(job, work, self.board)
        largest = lambda results: max((r.peak or 0 for r in results), default=-1)
        if largest(each) >= largest(self._blocks):
            self._blocks = each
        done = together(each)
        self._go_on(done)
        return done, block_saves(job.base, job.blocks)

    def parts(
        self,
        parts: list[Part],
        earlier: list[list[Path]],
        *,
        name: str = "",
        within: str = "",
        state: LoopState | None = None,
        start: Start = START,
        sums: bool = True,
        first: Path | None = None,
    ) -> list[Ran]:
        """Run parts one after another, each from what the one before it saved, the first from the last of `earlier`: the
        saves of the phases so far, whose choices a step may read.
        name: what comes before a part's in what the board and an error call it. within: the folder they save in. state: of
        the pass of a loop they are in, which steps that run together count in. start: what the first pass does not have.
        sums: the last leaves its share of the summaries. first: the checkpoint that the run carries on from, when
        they are the first phases after it."""
        out: list[Ran] = []
        kept = {**start.kept, **(state.kept if state is not None else {})}
        for k, part in enumerate(parts):
            before = [*earlier, *(ran.saves for ran in out)]
            work = Rest(
                before[-1],
                part.stop,
                part.together,
                tuple(before),
                last=start.last if k == 0 else None,
                first=first if k == 0 else None,
                sums=sums and part is parts[-1],
            )
            called, folder = f"{name}{part.name}", f"{within}/parts/{k}".lstrip("/") if k or part.together else within
            span = (part.steps[0].position if part.steps else part.stop, part.stop)
            if part.together:
                processes = part.processes(self.job.at_once)
                if state is not None:
                    state.kept = {} if processes > 1 else dict(kept)  # on one of several a step may not read it
                done, saves = self.run(
                    work,
                    called,
                    len(part.steps),
                    note=part.note,
                    within=folder,
                    loop=state,
                    processes=processes,
                    kind="together",
                    before=before,
                    span=span,
                )
                state = done.carried.loop
                if state is not None:
                    kept.update(state.kept)
                    state.kept = kept
            else:
                loop = None if state is None else LoopState(state.loop, state.iteration, block=True)
                done, saves = self.blocks(work, part, called, place=name, within=folder, loop=loop, span=span)
            if len(saves) > 1 and part is not parts[-1]:  # the combine phase looks at what the last one leaves
                self._rows_once(part, saves)
            if not part.together:
                self._close_places(before, saves, done, span)
            out.append(Ran(part, done, saves, state))
        return out

    def _rows_once(self, part: Part, saves: list[Path]) -> None:
        """Raise BlocksError when two blocks of a part made the same row and a step after it there read it: each block has
        then chosen for it, or counted it."""
        touched = {t.step: t for t in self.job.plan.graph.touched}
        made, read = set[str](), set[str]()
        for t in (touched[node_id(s.package, s.index)] for s in part.steps):
            read |= made.intersection(table for table, _ in t.reads)
            made |= {table for table, name in t.writes if name == ALL}
        if read:
            decl = self.job.request.decl()
            each_row_once(saves, read, decl.declarations(self.job.request.packages), decl.data)

    def combine(self, before: list[list[Path]], ran: list[Ran], looped: Looped | None = None) -> None:
        """Put the run together (core.parallel.combine_phase.finish), here in the hub. before: the saves of each phase before the
        parts that ran."""
        with self._phase("combine", "combine", len(self.job.plan.in_phase(COMBINE))):
            saves = [(r.part.steps, r.saves) for r in ran]
            finish(self.job, before, saves, lambda at: self.board.tell("", at), looped)

    def prune_skims(self, keep: int | None) -> None:
        """Delete the skim versions before the newest `keep`, as a catalog does, once a pass that is kept is saved."""
        carried = self.job.carried
        assert carried is not None
        self._go_on_with(replace(carried, versions=newest_versions(carried.versions, keep)))

    def outcome(self, rows: int, passes: int = 0) -> Outcome:
        carried = self.job.carried
        assert carried is not None  # a phase has run
        return Outcome(
            self.job.blocks,
            self.job.at_once,
            rows,
            skipped=skipped_share(carried.skipped, carried.skip_total),
            phase_peaks_gb={kind: peak / 1e9 for kind, peak in self._peaks.items()},
            block_peaks_gb=[None if b.peak is None else b.peak / 1e9 for b in self._blocks],
            block_households=[b.households for b in self._blocks],
            loop_passes=passes,
            shared_procs=self.shared_procs,
            phase_seconds=dict(self._seconds),
        )

    def _job(self, place: str, within: str, loop: LoopState | None, span: tuple[int, int]) -> Job:
        carried = self.job.carried and replace(self.job.carried, loop=loop)
        # what a phase saves as it ends is the checkpoint at its end
        places = () if self.places is None else tuple(p for p in self.places.within(*span) if p < span[1])
        return replace(self.job, place=place, within=within, carried=carried, places=places)

    def _close_places(
        self, before: Sequence[list[Path]], saves: list[Path], done: PhaseResult, span: tuple[int, int]
    ) -> None:
        """Make the checkpoints that a phase saved the shares of."""
        if self.places is not None:
            self.places.close(self.places.within(*span), span[1], before, saves, done.skipped, done.carried)

    @contextmanager
    def _phase(self, kind: str, name: str, steps: int, note: str = "") -> Iterator[None]:
        self.board.phase(name, steps, note)
        began = time.perf_counter()
        with PeakWatch() as watch:
            yield
        took = time.perf_counter() - began
        self.seconds = round(took, 1)
        self._seconds[kind] = self._seconds.get(kind, 0.0) + took
        if watch.peak is not None:
            self._peaks[kind] = max(self._peaks.get(kind, 0), watch.peak)

    def _go_on(self, done: PhaseResult) -> None:
        """The next phase starts with what this one left."""
        self._go_on_with(done.carried)

    def _go_on_with(self, carried: Carried) -> None:
        """A catalog keeps the newest few skim versions: the files of those it dropped go."""
        if self.job.carried is not None:
            kept = {v["folder"] for v in carried.versions}
            for v in self.job.carried.versions:
                if v["folder"] not in kept:
                    shutil.rmtree(v["folder"], ignore_errors=True)
        self.job = replace(self.job, carried=carried)
