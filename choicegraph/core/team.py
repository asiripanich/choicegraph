"""What a run knows of the processes it runs in: the one process of a run in one piece and of the shared and combine phases, and a
block of a run in blocks (core.blocks, `--workers N` or `--blocks B`).

A block never waits for another block; the project it holds calls its `Team`:

    team.sum("od_matrices NAME", m)   # a block saves its share of the trip matrices and the combine phase adds them up
    team.once("step ...", fn)         # a step that runs once for the whole region is put off to the combine phase
    team.add_skipped(n)               # households skipped so far, over every block (one counter)

`ALONE`, the team of a run in one piece, returns what its calls are given, so the code that calls a team needs no
second path. A step where households meet (shadow prices) runs in the shared phase.

The shared phase runs on one process, or on `--workers` processes (`run_team`): each holds a keyed share of the
households (the split the blocks make, so a block reads one process's save), and the processes meet where households do:

    team.sum("name", array)        # the sum over the processes, the same in every process (zone counts, per round)
    team.gather("name", value)     # every process's value, in process order
    team.once("name", fn)          # process 0 runs fn and every process gets its (small) result
    team.add_skipped(n)            # households skipped so far, over all processes

Every process of the team must make the same calls in the same order; the name says which call it is and the hub (the
process that started them) stops the run when they differ.
"""

from __future__ import annotations

import os
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from multiprocessing.connection import Connection, wait
from pathlib import Path

from .. import _cores
from .._spawn import SPAWN
from ..errors import TeamError
from ..spec_files import save_kept, take_kept
from . import failure, runlog
from .layout import block_saves
from .warm import COLD, Warm
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from .block_plan import Plan
    from .board import Board
    from .launch import RunRequest
    from .loop import LoopState
    from .phase_work import PhaseResult
    from .progress import At


class Team:
    """What a project knows of the run it is part of: one process among `size`."""

    rank: int = 0
    size: int = 1

    @property
    def alone(self) -> bool:
        return self.size == 1

    def sum(self, what: str, value: Any) -> Any:
        """The sum of every process's value (numbers, arrays and OdMatrices add). Alone: the value."""
        return value

    def gather(self, what: str, value: Any) -> list:
        """Every process's value, by process."""
        return [value]

    def once(self, what: str, fn: Callable[[], Any]) -> Any:
        """A step that runs once: alone, fn runs here."""
        return fn()

    def add_skipped(self, n: int) -> int:
        """Add n to the households skipped over all blocks; what the total is now."""
        raise NotImplementedError("only a team of blocks counts skipped households together")


ALONE = Team()


class _Member(Team):
    """One process's end of the hub, in the shared phase on several processes."""

    def __init__(self, rank: int, size: int, conn: Connection, skipped) -> None:
        self.rank, self.size, self._conn, self._skipped = rank, size, conn, skipped

    def _call(self, op: str, what: str, value: Any) -> Any:
        self._conn.send((op, what, value))
        reply = self._conn.recv()
        if isinstance(reply, _Stop):
            raise TeamError(reply.why)
        return reply

    def sum(self, what: str, value: Any) -> Any:
        return self._call("sum", what, value)

    def gather(self, what: str, value: Any) -> list:
        return self._call("gather", what, value)

    def once(self, what: str, fn: Callable[[], Any]) -> Any:
        return self._call("once", what, fn() if self.rank == 0 else None)

    def add_skipped(self, n: int) -> int:
        with self._skipped.get_lock():
            self._skipped.value += int(n)
            return int(self._skipped.value)


class BlockTeam(Team):
    """One block of a run in blocks (core.blocks): it never waits for another block. What the blocks add up
    it leaves for the combine phase, and a step that runs once is put off to the combine phase too.

        team.sum("od_matrices NAME", m)   # this block's share goes to <save>/sums/NAME.npz; its own is returned
        team.once("step ...", fn)         # not run here: the run puts it off until every block has finished
        team.add_skipped(n)               # households skipped so far, over every block (one counter)

    Any other call is a step whose households meet; the plan puts such a step in the shared phase, so this is a TeamError."""

    def __init__(self, rank: int, size: int, save_dir: Path, skipped) -> None:
        self.rank, self.size, self.save_dir, self._skipped = rank, size, Path(save_dir), skipped

    @property
    def alone(self) -> bool:  # a run in one block is still a block: its sums and once-steps are put off too
        return False

    def sum(self, what: str, value: Any) -> Any:
        if not what.startswith(OD_SUM):
            raise TeamError(
                f"{what!r}: households meet in this step, which a block cannot do; run it in the shared phase"
            )
        (self.save_dir / "sums").mkdir(parents=True, exist_ok=True)
        value.save(self.save_dir / "sums" / f"{what[len(OD_SUM) :]}.npz")
        return value

    def gather(self, what: str, value: Any) -> list:
        raise TeamError(f"{what!r}: households meet in this step, which a block cannot do; run it in the shared phase")

    def once(self, what: str, fn: Callable[[], Any]) -> Any:
        return None  # put off to the combine phase

    def add_skipped(self, n: int) -> int:
        with self._skipped.get_lock():
            self._skipped.value += int(n)
            return int(self._skipped.value)


OD_SUM = "od_matrices "


@dataclass(frozen=True)
class _Stop:
    why: str


def add(values: list) -> Any:
    """The sum of values, in process order: numbers, arrays, and anything with an `added` method (OdMatrices)."""
    first, *rest = values
    if hasattr(first, "added"):
        return first.added(rest)
    total = first
    for v in rest:
        total = total + v
    return total


@dataclass(frozen=True)
class Carried:
    """What the phases of a run in blocks that are over leave to the next one, besides what they saved."""

    skip_total: float  # the weight of the region's households, before any was skipped
    skipped: frozenset[int]  # the households skipped so far, which a save made before that still holds
    versions: list[dict]  # the skim versions (SkimCatalog.version_records)
    loop: LoopState | None = None  # the loop that runs in passes (core.passes), begun on this pass; None outside it


@dataclass(frozen=True)
class Job:
    """What every process of a run in blocks is told. The hub makes one for the run (core.blocks), and gives each phase a
    copy with its own place and counts (`dataclasses.replace`)."""

    request: RunRequest  # what was asked for: the project, its packages and options, the flow, the scenario, the seed
    plan: Plan  # the phase of every step, and the described system, which a process need not describe again
    folder: Path  # the run's: a scratch folder when the run is not saved
    run_id: str  # in the choice log
    name: str  # in run.json
    blocks: int = 1
    at_once: int = 1  # how many of the blocks run side by side
    out: Path | None = None  # the folder the run is saved in; None: it is not saved
    warm: Warm = COLD  # where a scenario's loop and its shadow prices start
    specs: Path | None = None  # the file of the specs the hub parsed and compiled (`hand_over_specs`)
    # ---- of one phase
    place: str = ""  # what the log and the errors call it: shared phase; pass 2, once
    within: str = ""  # the part of the run's folder that it saves in: that of a pass of a loop (core.passes)
    carried: Carried | None = None  # from the phases before it; None: it is the first
    steps: int | None = None  # the steps each of its processes runs
    verbose: bool = False  # a line for every step on the console
    live: bool = False  # the hub draws a screen, so what a process prints goes to it, to put above

    @property
    def base(self) -> Path:
        """What the phase saves under (core.layout)."""
        return self.folder / self.within

    @property
    def mode(self) -> str:
        return self.request.mode or "micro"

    @property
    def skipped(self) -> int:
        """The households skipped before the phase, which its count goes on from."""
        return 0 if self.carried is None else len(self.carried.skipped)

    @property
    def log(self) -> Path | None:
        """The run's run.log (core.runlog), which every process adds its steps to."""
        return None if self.out is None else self.out / runlog.FILE


# What a process does, called as work(rank, size, job, team): a function, or an object that holds what it starts from
# (core.phase_work). It is pickled to the process, and so is what it returns.
Work = Callable[[int, int, Job, Team], Any]


# --------------------------------------------------------------------------- specs for the blocks
def hand_over_specs() -> Path | None:
    """Write the specs and compiled models this process holds (lint read them all) to a file that every block
    takes over as it starts (`Job.specs`): a spawned process starts with nothing, and parsing and
    compiling a project's specs again costs each block seconds. The file's path, for the caller to remove when
    the run ends; None when there was nothing to write.
    The processes of the shared phase do not take it: they read few of the specs, so holding them all would
    cost them more memory than the parsing costs time."""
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
def reporting(conn: Connection, job: Job, place: str, who: str | None) -> Iterator[None]:
    """In a new process, around its work: its prints and steps go to the run's log, it tells the hub each step it
    starts, and its error goes to the hub, with what is known of where it was raised, in place of being raised.
    who: what heads the lines this process prints of its steps (board.Lines); None: another process says them."""
    from .board import Lines
    from .runlog import Sent, logged, phase, terminal

    lines = None if who is None or job.request.quiet or job.live else Lines(terminal(), who, job.steps, job.verbose)
    sent = Sent(lambda text: conn.send(("print", "", text)))

    def tell(at: At | None) -> None:
        sent.flush()
        conn.send(("at", "", at))

    try:
        with sent if job.live else nullcontext(), logged(job.log), phase(place, job.log, tell, lines):
            yield
    except BaseException as exc:  # noqa: BLE001 - reported to the hub, which raises it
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
    if size > 1 and _cores.share_numba_threads():
        import numba

        numba.set_num_threads(max(1, min(numba.get_num_threads(), _cores.available() // size)))


def run_alone(job: Job, work: Work, env: dict[str, str] | None = None, board: Board | None = None) -> Any:
    """Run `work(0, 1, job, ALONE)` in one new process (spawned, never forked: the Numba and Polars thread pools do
    not survive a fork) and return what it returns, or raise its error. A phase that holds every household runs this
    way, so that what it held is given back to the system when it ends.
    env: environment variables the process starts with (this process keeps its own). board: what is told how far it is."""
    if board is not None:
        job = for_board(job, board)
    mine, theirs = SPAWN.Pipe()
    before = {k: os.environ.get(k) for k in env or {}}
    try:
        os.environ.update(env or {})  # a spawned process starts with this process's environment
        proc = SPAWN.Process(target=_main, args=(theirs, job, work), name="phase")
        proc.start()
    finally:
        for k, v in before.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    theirs.close()
    try:
        at = None  # the step the process is in
        while True:
            try:
                op, what, value = mine.recv()
            except EOFError:
                proc.join(timeout=10)
                raise failure.died("the process", proc.exitcode, place_of(job) or None, at) from None
            if op == "at":
                at = value
                if board is not None:
                    board.tell("", at)
            elif op == "print":
                runlog.above(value)
            elif op == "failed":
                raise failure.unpacked(what, value)
            else:
                return value
    finally:
        if proc.is_alive():
            proc.terminate()
        proc.join(timeout=10)
        mine.close()


def _main(conn: Connection, job: Job, work: Work) -> None:
    with reporting(conn, job, place_of(job), _short(job)):
        conn.send(("done", "", work(0, 1, job, ALONE)))


def run_team(
    size: int,
    job: Job,
    work: Work,
    env: dict[str, str] | None = None,
    board: Board | None = None,
) -> list:
    """Run `work(rank, size, job, team)` in `size` processes (spawned, never forked) and answer their calls to the team.
    Returns what each returned. The first to fail stops the others, and its error is raised here.
    env: environment variables the processes start with (this process keeps its own). board: what is told how far they
    are."""
    if board is not None:
        job = for_board(job, board)
    skipped = SPAWN.Value("q", job.skipped)
    conns: list[Connection] = []
    procs = []
    before = {k: os.environ.get(k) for k in env or {}}
    try:
        os.environ.update(env or {})  # a spawned process starts with this process's environment
        for rank in range(size):
            mine, theirs = SPAWN.Pipe()
            p = SPAWN.Process(target=_member_main, args=(rank, size, theirs, skipped, job, work), name=f"part-{rank}")
            p.start()
            theirs.close()
            conns.append(mine)
            procs.append(p)
        for k, v in before.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        return _serve(conns, procs, [place_of(job, rank, size) for rank in range(size)], board)
    finally:
        for k, v in before.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        for p in procs:
            if p.is_alive():
                p.terminate()
        for p in procs:
            p.join(timeout=10)
        for c in conns:
            c.close()


def _member_main(rank: int, size: int, conn: Connection, skipped, job: Job, work: Work) -> None:
    # one process says its steps on the console: they are every process's steps
    with reporting(conn, job, place_of(job, rank, size), _short(job) if rank == 0 else None):
        _cut_threads(size)
        conn.send(("done", "", work(rank, size, job, _Member(rank, size, conn, skipped))))


def _serve(conns: list[Connection], procs, places: list[str], board: Board | None) -> list:
    size = len(conns)
    at: dict[int, At | None] = {}  # the step each process is in
    results: dict[int, Any] = {}
    waiting: dict[int, tuple[str, str, Any]] = {}
    alive = set(range(size))
    while alive:
        ready = wait([conns[r] for r in alive] + [procs[r].sentinel for r in alive])
        for rank in sorted(alive):
            conn, proc = conns[rank], procs[rank]
            if conn in ready:
                try:
                    message = conn.recv()
                except EOFError:
                    message = ("died", "", None)
            elif proc.sentinel in ready and not conn.poll():
                message = ("died", "", None)
            else:
                continue
            op, what, value = message
            if op == "done":
                results[rank] = value
                alive.discard(rank)
            elif op == "at":
                at[rank] = value
                if board is not None:
                    board.tell(f"process {rank + 1}", value)
            elif op == "print":
                runlog.above(value)
            elif op == "failed":
                _stop_all(conns, alive - {rank}, f"process {rank} stopped")
                raise failure.unpacked(what, value)
            elif op == "died":
                _stop_all(conns, alive - {rank}, f"process {rank} died")
                proc.join(timeout=10)
                raise failure.died(f"process {rank}", proc.exitcode, places[rank], at.get(rank))
            else:
                waiting[rank] = (op, what, value)
        if waiting and len(waiting) == len(alive) and len(alive) == size:
            _answer(conns, waiting)
            waiting.clear()
        elif waiting and len(alive) < size:
            gone = sorted(set(range(size)) - alive)
            names = ", ".join(f"{w[1]!r}" for w in waiting.values())
            _stop_all(conns, alive, f"process {gone[0]} finished while the others waited at {names}")
            raise TeamError(
                f"process {gone[0]} finished while processes {sorted(waiting)} waited at {names}: "
                "every process must make the same calls"
            )
    return [results[r] for r in range(size)]


def _answer(conns: list[Connection], waiting: dict[int, tuple[str, str, Any]]) -> None:
    ops = {(op, what) for op, what, _ in waiting.values()}
    if len(ops) != 1:
        why = "; ".join(f"process {r} is at {op} {what!r}" for r, (op, what, _) in sorted(waiting.items()))
        _stop_all(conns, set(waiting), f"processes made different calls: {why}")
        raise TeamError(f"processes made different calls: {why}")
    ((op, what),) = ops
    values = [waiting[r][2] for r in sorted(waiting)]
    try:
        reply = add(values) if op == "sum" else (values if op == "gather" else values[0])
    except Exception as exc:  # noqa: BLE001
        _stop_all(conns, set(waiting), f"the sum {what!r} failed: {exc}")
        raise TeamError(f"adding the processes' {what!r} failed: {type(exc).__name__}: {exc}") from exc
    for rank in waiting:
        conns[rank].send(reply)


def _stop_all(conns: list[Connection], ranks: set[int], why: str) -> None:
    for r in ranks:
        try:
            conns[r].send(_Stop(why))
        except (OSError, BrokenPipeError):
            pass


# --------------------------------------------------------------------------- the blocks, a process each
def run_blocks(job: Job, work: Callable[[int, int, Job, Team], PhaseResult], board: Board) -> list[PhaseResult]:
    """Run `work(rank, job.blocks, job, team)` for every block, `job.at_once` alive at a time (a spawned process each,
    so its memory goes back when it ends), with a `BlockTeam` each.
    The first to fail stops the others and its error is raised here. Returns what each block returned, by block."""
    blocks, at_once, label = job.blocks, job.at_once, job.place
    skipped = SPAWN.Value("q", job.skipped)
    env = threads_for(at_once)
    before = {k: os.environ.get(k) for k in env}
    waiting = list(range(blocks))
    alive: dict[int, tuple[Any, Connection, float]] = {}
    at: dict[int, At | None] = {}  # the step each block is in
    job = for_board(job, board)
    assert board.phase_now is not None
    board.phase_now.blocks = (0, blocks)
    took: list[float] = []  # seconds, of the blocks that ended
    results: dict[int, PhaseResult] = {}
    try:
        os.environ.update(env)
        while waiting or alive:
            while waiting and len(alive) < at_once:
                rank = waiting.pop(0)
                mine, theirs = SPAWN.Pipe()
                p = SPAWN.Process(target=_block_main, args=(rank, theirs, skipped, job, work), name=f"block-{rank}")
                p.start()
                theirs.close()
                board.say(f"{label}block {rank + 1} of {blocks} started", detail=True)
                alive[rank] = (p, mine, time.perf_counter())
            ready = wait([c for _, c, _ in alive.values()] + [p.sentinel for p, _, _ in alive.values()])
            for rank in sorted(alive):
                proc, conn, began = alive[rank]
                if conn in ready:
                    try:
                        op, what, value = conn.recv()
                    except EOFError:
                        op, what, value = "died", None, None
                elif proc.sentinel in ready and not conn.poll():
                    op, what, value = "died", None, None
                else:
                    continue
                if op == "at":
                    at[rank] = value
                    board.tell(f"b{rank + 1}", value)
                    continue
                if op == "print":
                    runlog.above(value)
                    continue
                if op == "done":
                    results[rank] = value
                    del alive[rank]
                    proc.join(timeout=30)
                    peak = value.peak
                    took.append(time.perf_counter() - began)
                    board.gone(f"b{rank + 1}")
                    board.phase_now.blocks = (len(results), blocks)
                    running = [time.perf_counter() - b for _, _, b in alive.values()]
                    left = _left(took, len(waiting), running, at_once)
                    board.phase_now.due = time.perf_counter() + left
                    board.say(
                        f"{label}block {rank + 1} of {blocks} done in {took[-1]:.1f} s"
                        + ("" if peak is None else f", {peak / 1e9:.2f} GB peak")
                        + (f"; the other blocks need about {round(left / 60)}m" if left >= 60 else "")
                    )
                elif op == "failed":
                    _stop_blocks(alive, rank)
                    raise failure.unpacked(what, value)
                else:
                    _stop_blocks(alive, rank)
                    proc.join(timeout=10)
                    raise failure.died(f"block {rank + 1}", proc.exitcode, f"{label}block {rank + 1}", at.get(rank))
    finally:
        for p, c, _ in alive.values():
            if p.is_alive():
                p.terminate()
        for p, c, _ in alive.values():
            p.join(timeout=10)
            c.close()
        for k, v in before.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    return [results[r] for r in range(blocks)]


def _left(took: list[float], waiting: int, running: list[float], at_once: int) -> float:
    """The seconds until every block is done: what the blocks that ended took, for those that wait and what is left of
    those that run."""
    if not waiting and not running:
        return 0.0
    each = sum(took) / len(took)
    return max((waiting * each + sum(max(each - r, 0) for r in running)) / at_once, *(each - r for r in running), 0)


def _stop_blocks(alive: dict, failed: int) -> None:
    for rank, (p, _, _) in alive.items():
        if rank != failed and p.is_alive():
            p.terminate()


def _block_main(rank: int, conn: Connection, skipped, job: Job, work: Work) -> None:
    with reporting(conn, job, f"{job.place}block {rank + 1}", f"b{rank + 1}"):
        _cut_threads(job.at_once)
        if job.specs is not None:
            take_kept(job.specs)
        team = BlockTeam(rank, job.blocks, block_saves(job.base, job.blocks)[rank], skipped)
        conn.send(("done", "", work(rank, job.blocks, job, team)))
