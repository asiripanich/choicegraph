"""How the hub of a run in blocks starts the processes of a phase, hears them and stops them.

    run_alone(job, work)          one new process, for a phase that households do not share
    run_team(size, job, work, ..) processes that meet: the hub answers the calls they make to their Team
    (core.steps.block_processes) run_blocks(job, work, board)  every block, `job.at_once` at a time

The work is called as work(rank, size, job, team); what it returns comes back to the hub, and so does its error. A `Job` is
what every process is told.
"""

from __future__ import annotations

import os
import tempfile
import time
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from multiprocessing.connection import Connection, wait
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...errors import TeamError
from ...kernels.when_to_use import NUMBA
from ...machine import cores as _cores
from ...machine.start_process import SPAWN
from ...spec_files import save_kept, take_kept
from ..reporting import failure, run_log
from ..reporting.colour import mark
from ..reporting.run_status import Board, Lines
from ..reporting.text_format import warnings_as_notes
from ..saved.checkpoints import Under
from ..saved.warm_start import COLD, Warm
from ..steps.block_processes import ALONE, BlockTeam, Carried, Team, _Member, add
from ..world.run_folder_layout import block_saves

if TYPE_CHECKING:
    from ..reporting.progress import At
    from ..settings.segments import Segment
    from ..start_run import RunRequest
    from .block_plan import Plan
    from .phase_work import PhaseResult


@dataclass(frozen=True)
class Job:
    """What every process of a run in blocks is told. The hub makes one for the run (core.parallel.blocks), and gives
    each phase a copy with its own place and counts (`dataclasses.replace`)."""

    request: RunRequest  # what was asked for: the project, its packages and options, the flow, the scenario, the seed
    plan: Plan  # the phase of every step, and the described system, which a process need not describe again
    folder: Path  # the run's: a scratch folder when the run is not saved
    run_id: str  # in the choice log
    name: str  # in run.json
    blocks: int = 1
    at_once: int = 1  # how many of the blocks run side by side
    out: Path | None = None  # the folder the run is saved in; None: it is not saved
    key: str | None = None  # of the run in that folder (core.saved.runs.claim)
    warm: Warm = COLD  # where a scenario's loop and its shadow prices start
    # the segments whose tables the run works out as it ends (core.result_tables.results_only_runs); None: it keeps its state, or nothing
    segments: Mapping[str, Segment] | None = None
    carried_on: dict | None = None  # what run.json says of the run whose checkpoint this one carries on from
    under: Under | None = None  # of one that is not the rest of that run (core.reused_steps)
    specs: Path | None = None  # the file of the specs the hub parsed and compiled (`hand_over_specs`)
    # ---- of one phase
    place: str = ""  # what the log and the errors call it: shared phase; pass 2, once
    within: str = (
        ""  # the part of the run's folder that it saves in: that of a pass of a loop (core.parallel.loop_passes)
    )
    carried: Carried | None = None  # from the phases before it; None: it is the first
    places: tuple[
        int, ...
    ] = ()  # the positions of the plan before which its processes save their shares (core.parallel.block_checkpoints)
    steps: int | None = None  # the steps each of its processes runs
    verbose: bool = False  # a line for every step on the console
    live: bool = False  # the hub draws a screen, so what a process prints goes to it, to put above

    @property
    def base(self) -> Path:
        """What the phase saves under (core.world.run_folder_layout)."""
        return self.folder / self.within

    @property
    def mode(self) -> str:
        return self.request.mode or "micro"

    @property
    def skipped(self) -> tuple[int, float]:
        """The households skipped before the phase and what they weigh, which its count goes on from."""
        before = {} if self.carried is None else self.carried.skipped
        return len(before), sum(before.values())

    @property
    def log(self) -> Path | None:
        """The run's run.log (core.reporting.run_log), which every process adds its steps to."""
        return None if self.out is None else self.out / run_log.FILE


# What a process does, called as work(rank, size, job, team): a function, or an object that holds what it starts from
# (core.parallel.phase_work). It is pickled to the process, and so is what it returns.
Work = Callable[[int, int, Job, Team], Any]


# --------------------------------------------------------------------------- specs for the blocks
def hand_over_specs() -> Path | None:
    """Write the specs and compiled models this process holds (check read them all) to a file that every block
    takes over as it starts (`Job.specs`): a spawned process starts with nothing, and parsing and
    compiling a project's specs again costs each block seconds. The file's path, for the caller to remove when
    the run ends; None when there was nothing to write.
    The processes of the shared phase do not take it: they compile few of the specs, and to take them all over costs
    about what it saves."""
    handle, name = tempfile.mkstemp(prefix="choicegraph-specs-", suffix=".pkl")
    os.close(handle)
    if not save_kept(name):
        os.unlink(name)
        return None
    return Path(name)


# --------------------------------------------------------------------------- starting processes
def place_of(job: Job, rank: int = 0, size: int = 1) -> str:
    """What the log and an error call process `rank` of `size` of a phase."""
    return job.place if size == 1 else f"{job.place}, process {rank + 1} of {size}".lstrip(", ")


def _short(job: Job) -> str:
    return job.place.removesuffix(" phase")


def for_board(job: Job, board: Board) -> Job:
    """The job as the processes of the board's phase get it."""
    return replace(job, steps=board.steps, verbose=board.verbose, live=board.live)


@contextmanager
def reporting(conn: Connection, job: Job, place: str, who: str | None, blocks: int | None = None) -> Iterator[None]:
    """In a new process, around its work: its prints and steps go to the run's log, it tells the hub each step it
    starts, and its error goes to the hub, with what is known of where it was raised, in place of being raised.
    who: what heads the lines this process prints of its steps (run_status.Lines); None: another process says them.
    blocks: how many there are, in one of them."""
    said = who is not None and not job.request.quiet and not job.live
    lines = Lines(run_log.terminal(), str(who), job.steps, job.verbose) if said else None
    sent = run_log.Sent(lambda text: conn.send(("print", "", text)))

    def tell(at: At | None) -> None:
        sent.flush()
        conn.send(("at", "", at))

    try:
        with (
            sent if job.live else nullcontext(),
            run_log.logged(job.log),
            run_log.phase(place, job.log, tell, lines, blocks),
            warnings_as_notes(),
        ):
            yield
    except BaseException as exc:  # reported to the hub, which raises it
        try:
            conn.send(("failed", *failure.packed(exc)))
        except (OSError, BrokenPipeError):
            pass
    finally:
        conn.close()


THREAD_VARIABLES = ("POLARS_MAX_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


def threads_for(size: int, cores: int | None = None) -> dict[str, str]:
    """The thread settings of each block: the cores shared out, so that blocks do not compete (a block
    that is told nothing starts a thread for every core). A variable the user already set is left alone, except
    under `--cores`, which set them all to the cap and which are cut to the share here.
    Numba's threads are cut in the process, not here (`_cut_threads`), and OpenMP's are left at every core,
    because a step that runs in one process alone, such as the road assignment, should have them all."""
    each = str(max(1, (cores or _cores.available()) // size))
    return {v: each for v in THREAD_VARIABLES if v not in os.environ or _cores.capped()}


def _cut_threads(size: int) -> None:
    """The cores shared out among `size` processes alive together (Numba's threads; Polars' and BLAS's are cut by the
    environment the processes start with, `threads_for`)."""
    if size > 1 and NUMBA and _cores.share_numba_threads():
        import numba  # here: 0.2 s that the commands which run no model do without

        numba.set_num_threads(max(1, min(numba.get_num_threads(), _cores.available() // size)))


@contextmanager
def _environment(values: dict[str, str]) -> Iterator[None]:
    """The processes started inside have these variables: a spawned process starts with the hub's environment, which is
    put back after."""
    before = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for k, v in before.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class _Process:
    """A process that the hub starts (spawned, never forked: the Numba and Polars thread pools do not survive a fork), and
    the hub's end of its pipe. `main` is called as main(conn, *args)."""

    def __init__(self, main: Callable, args: tuple, name: str, called: str, place: str, who: str) -> None:
        """name: the process's own. called, place: what an error calls it and where that was (core.reporting.failure).
        who: what the board calls it."""
        self.conn, theirs = SPAWN.Pipe()
        self.proc = SPAWN.Process(target=main, args=(theirs, *args), name=name)
        self.proc.start()
        theirs.close()
        self.called, self.place, self.who = called, place, who
        self.began = time.perf_counter()
        self.at: At | None = None  # the step it is in
        self.done = False

    def receive(self, ready: list) -> tuple[str, Any, Any] | None:
        """What it says, when it is among the `ready`: ("died", "", None) once it has ended without a word."""
        if self.conn in ready:
            try:
                return self.conn.recv()
            except EOFError:
                return "died", "", None
        return ("died", "", None) if not self.proc.is_alive() and not self.conn.poll() else None


def _messages(processes: dict[int, _Process], board: Board | None) -> Iterator[tuple[int, str, str, Any]]:
    """What the processes say to the hub, as (rank, op, what, value), until each is done: its result ("done"), or a call to
    its team. The step a process is in goes to the board, what it prints above the board, and the error of the first that
    fails or dies is raised here. The caller may add processes as it goes."""
    while alive := {rank: p for rank, p in processes.items() if not p.done}:
        ready = wait([p.conn for p in alive.values()], 1.0)  # Windows hears Ctrl-C only between two waits
        for rank, p in sorted(alive.items()):
            message = p.receive(ready)
            if message is None:
                continue
            op, what, value = message
            if op == "at":
                p.at = value
                if board is not None:
                    board.tell(p.who, value)
            elif op == "print":
                run_log.above(value)
            elif op == "failed":
                raise failure.unpacked(what, value)
            elif op == "died":
                p.proc.join(timeout=10)
                raise failure.died(p.called, p.proc.exitcode, p.place or None, p.at)
            else:
                p.done = op == "done"
                yield rank, op, what, value


def _stop(processes: Collection[_Process]) -> None:
    for p in processes:
        if p.proc.is_alive():
            p.proc.terminate()
    for p in processes:
        p.proc.join(timeout=10)
        p.conn.close()


def run_alone(job: Job, work: Work, board: Board | None = None) -> Any:
    """Run `work(0, 1, job, ALONE)` in one new process and return what it returns, or raise its error. A phase that holds
    every household runs this way, so that what it held is given back to the system when it ends.
    board: what is told how far it is."""
    if board is not None:
        job = for_board(job, board)
    process = _Process(_main, (job, work), name="phase", called="the process", place=place_of(job), who="")
    try:
        ((_, _, _, value),) = _messages({0: process}, board)
        return value
    finally:
        _stop([process])


def _main(conn: Connection, job: Job, work: Work) -> None:
    with reporting(conn, job, place_of(job), _short(job)):
        conn.send(("done", "", work(0, 1, job, ALONE)))


def run_team(size: int, job: Job, work: Work, board: Board | None = None) -> list:
    """Run `work(rank, size, job, team)` in `size` processes, which share the cores, and answer their calls to the team.
    Returns what each returned. The first to fail stops the others, and its error is raised here.
    board: what is told how far they are."""
    if board is not None:
        job = for_board(job, board)
    skipped = SPAWN.Array("d", job.skipped)
    processes: dict[int, _Process] = {}
    results: dict[int, Any] = {}
    waiting: dict[int, tuple[str, str, Any]] = {}  # the call each process waits for the answer of
    try:
        with _environment(threads_for(size)):
            for rank in range(size):
                processes[rank] = _Process(
                    _member_main,
                    (rank, size, skipped, job, work),
                    name=f"part-{rank}",
                    called=f"process {rank}",
                    place=place_of(job, rank, size),
                    who=f"process {rank + 1}",
                )
        for rank, op, what, value in _messages(processes, board):
            if op == "done":
                results[rank] = value
            else:
                waiting[rank] = (op, what, value)
            if waiting and results:
                names = ", ".join(f"{w[1]!r}" for w in waiting.values())
                raise TeamError(
                    f"process {min(results)} finished while processes {sorted(waiting)} waited at {names}: "
                    "every process must make the same calls"
                )
            if len(waiting) == size:
                reply = _answer(waiting)
                waiting.clear()
                for p in processes.values():
                    p.conn.send(reply)
        return [results[r] for r in range(size)]
    finally:
        _stop(processes.values())


def _member_main(conn: Connection, rank: int, size: int, skipped, job: Job, work: Work) -> None:
    # one process says its steps on the console: they are every process's steps
    with reporting(conn, job, place_of(job, rank, size), _short(job) if rank == 0 else None):
        _cut_threads(size)
        conn.send(("done", "", work(rank, size, job, _Member(rank, size, conn, skipped))))


def _answer(waiting: dict[int, tuple[str, str, Any]]) -> Any:
    """What every process gets back of the call they all wait at."""
    if len({(op, what) for op, what, _ in waiting.values()}) != 1:
        why = "; ".join(f"process {r} is at {op} {what!r}" for r, (op, what, _) in sorted(waiting.items()))
        raise TeamError(f"processes made different calls: {why}")
    op, what, _ = waiting[0]
    values = [waiting[r][2] for r in sorted(waiting)]
    try:
        return add(values) if op == "sum" else (values if op == "gather" else values[0])
    except Exception as exc:
        raise TeamError(f"adding the processes' {what!r} failed: {type(exc).__name__}: {exc}") from exc


# --------------------------------------------------------------------------- the blocks, a process each
def run_blocks(job: Job, work: Callable[[int, int, Job, Team], PhaseResult], board: Board) -> list[PhaseResult]:
    """Run `work(rank, job.blocks, job, team)` for every block, `job.at_once` alive at a time (a process each, so its memory
    goes back when it ends), with a `BlockTeam` each.
    The first to fail stops the others and its error is raised here. Returns what each block returned, by block."""
    blocks, at_once, label = job.blocks, job.at_once, job.place
    job = for_board(job, board)
    assert board.phase_now is not None
    phase = board.phase_now
    phase.blocks = (0, blocks)
    skipped = SPAWN.Array("d", job.skipped)
    processes: dict[int, _Process] = {}
    results: dict[int, PhaseResult] = {}
    took: list[float] = []  # seconds, of the blocks that ended

    def start_next() -> None:
        rank = len(processes)
        processes[rank] = _Process(
            _block_main,
            (rank, skipped, job, work),
            name=f"block-{rank}",
            called=f"block {rank + 1}",
            place=f"{label}block {rank + 1}",
            who=f"b{rank + 1}",
        )
        board.say(f"{label}block {rank + 1} of {blocks} started", detail=True)

    try:
        with _environment(threads_for(at_once)):
            for _ in range(min(at_once, blocks)):
                start_next()
            for rank, _, _, result in _messages(processes, board):
                results[rank], ended = result, processes[rank]
                ended.proc.join(timeout=30)  # its memory is given back before another block starts
                ended.conn.close()
                took.append(time.perf_counter() - ended.began)
                board.gone(ended.who)
                phase.blocks = (len(results), blocks)
                running = [time.perf_counter() - p.began for p in processes.values() if not p.done]
                left = _left(took, blocks - len(processes), running, at_once)
                phase.due = time.perf_counter() + left
                board.say(
                    f"{mark('good', f'{label}block {rank + 1} of {blocks} done')} in {took[-1]:.1f} s"
                    + ("" if result.peak is None else f", {result.peak / 1e9:.2f} GB peak")
                    + (f"; the other blocks need about {round(left / 60)}m" if left >= 60 else "")
                )
                if len(processes) < blocks:
                    start_next()
    finally:
        _stop(processes.values())
    return [results[r] for r in range(blocks)]


def _left(took: list[float], waiting: int, running: list[float], at_once: int) -> float:
    """The seconds until every block is done: what the blocks that ended took, for those that wait and what is left of
    those that run."""
    if not waiting and not running:
        return 0.0
    each = sum(took) / len(took)
    return max((waiting * each + sum(max(each - r, 0) for r in running)) / at_once, *(each - r for r in running), 0)


def _block_main(conn: Connection, rank: int, skipped, job: Job, work: Work) -> None:
    with reporting(conn, job, f"{job.place}block {rank + 1}", f"b{rank + 1}", job.blocks):
        _cut_threads(job.at_once)
        if job.specs is not None:
            take_kept(job.specs)
        team = BlockTeam(rank, job.blocks, block_saves(job.base, job.blocks)[rank], skipped)
        conn.send(("done", "", work(rank, job.blocks, job, team)))
