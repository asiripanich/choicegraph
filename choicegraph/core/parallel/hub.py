"""The hub of a run in blocks: the process that starts the processes of each phase (core.parallel.processes). `Hub`
keeps what goes on from one phase to the next (the households skipped, the skim versions), the most memory each held and
what the last line of the run says, so that core.parallel.blocks and core.parallel.passes only say which phase does
what."""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from ...machine.memory import PeakWatch
from ..choices.skip import skipped_share
from ..packages.phases import COMBINE
from ..reporting import runlog
from ..reporting.board import Board
from ..reporting.words import note
from ..world.crossing import noted
from ..world.layout import block_saves, shared_saves
from .combine import finish
from .phase_work import PhaseResult, together
from .processes import Job, Work, run_alone, run_blocks, run_team

if TYPE_CHECKING:
    from ..steps.loop import LoopState
    from .passes import Looped


@dataclass
class Outcome:
    """What a run in blocks did, as the last lines of `run` say it."""

    blocks: int
    at_once: int
    rows: int  # choice rows
    skipped: dict  # households and share
    # the most own memory of each kind of phase, summed over the processes alive together (the hub is one)
    phase_peaks_gb: dict = field(default_factory=dict)
    block_peaks_gb: list = field(default_factory=list)  # each block's peak, by block
    block_households: list = field(default_factory=list)  # each block's households, by block
    loop_passes: int = 0  # a loop in blocks: how many passes it ran
    shared_procs: int = 1  # the processes the shared phase ran on, each with a keyed share of the households


class Hub:
    """Runs the phases of a run in blocks, one after another: each starts with what those before it left."""

    def __init__(self, job: Job, board: Board) -> None:
        self.job, self.board = job, board
        self.shared_procs = job.plan.shared_processes(job.at_once, job.blocks)
        self.seconds = 0.0  # what the last phase took
        self._peaks: dict[str, int] = {}  # the most memory of the phases of each kind, in bytes
        self._blocks: list[PhaseResult] = []  # of the last blocks that ran
        self._noted: set[tuple[str, str]] = set()  # the steps and links that a note named, of an earlier pass too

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
    ) -> tuple[PhaseResult, list[Path]]:
        """Run a phase on one process, or on several that each hold a keyed share of the households: what one process would
        give back of it, and where each saved.
        name, steps, note: what the board says of it. place: what an error calls it (left out: name). within, loop: the
        folder and the state of a pass of a loop. kind: what the report of the peaks calls it."""
        job = self._job(place or name, within, loop)
        with self._phase(kind, name, steps, note):
            if processes == 1:
                done = run_alone(job, work, self.board)
            else:
                done = together(run_team(processes, job, work, self.board))
        self._go_on(done, "process")
        return done, shared_saves(job.base, processes)

    def blocks(
        self, work: Work, name: str, steps: int, *, place: str = "", within: str = "", loop: LoopState | None = None
    ) -> tuple[PhaseResult, list[Path]]:
        """Run a phase of blocks, as `run` does another. place: what comes before `block 2` in what an error calls one."""
        job = self._job(place, within, loop)
        with self._phase("blocks", name, steps):
            self._blocks = run_blocks(job, work, self.board)
        done = together(self._blocks)
        self._go_on(done, "block")
        return done, block_saves(job.base, job.blocks)

    def combine(self, before: list[Path], saves: list[Path], looped: Looped | None = None) -> None:
        """Put the run together (core.parallel.combine.finish), here in the hub."""
        with self._phase("combine", "combine", len(self.job.plan.in_phase(COMBINE))):
            finish(self.job, before, saves, lambda at: self.board.tell("", at), looped)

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
        )

    def _job(self, place: str, within: str, loop: LoopState | None) -> Job:
        carried = self.job.carried and replace(self.job.carried, loop=loop)
        return replace(self.job, place=place, within=within, carried=carried)

    @contextmanager
    def _phase(self, kind: str, name: str, steps: int, note: str = "") -> Iterator[None]:
        self.board.phase(name, steps, note)
        began = time.perf_counter()
        with PeakWatch() as watch:
            yield
        self.seconds = round(time.perf_counter() - began, 1)
        if watch.peak is not None:
            self._peaks[kind] = max(self._peaks.get(kind, 0), watch.peak)

    def _go_on(self, done: PhaseResult, part: str) -> None:
        """The next phase starts with what this one left. A catalog keeps the newest few skim versions: the files of those
        it dropped go. part: what held a share of the households each."""
        for step, link in sorted(done.named.keys() - self._noted):
            runlog.say(note(noted(link, done.named[step, link], step, part)), self.board.show)
        self._noted |= done.named.keys()
        if self.job.carried is not None:
            kept = {v["folder"] for v in done.carried.versions}
            for v in self.job.carried.versions:
                if v["folder"] not in kept:
                    shutil.rmtree(v["folder"], ignore_errors=True)
        self.job = replace(self.job, carried=done.carried)
