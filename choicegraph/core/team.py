"""A run on several worker processes, each with its share of the households.

    choicegraph run PROJECT --workers 4

Every worker is a whole run of the project on its own households (a household and all its
persons, tours and trips go together; which worker gets a household is a keyed draw, so the
split is the same in every run). Nothing is shared but the memory-mapped skim store, so
workers do not wait for one another except where households meet. A worker then calls the
`Team` its project holds:

    team.sum("name", array)        # the sum over the workers, the same on every worker
    team.gather("name", value)     # every worker's value, in worker order
    team.once("name", fn)          # worker 0 runs fn and every worker gets its (small) result
    team.add_skipped(n)            # households skipped so far, over all workers

Every worker must make the same calls in the same order; the name says which call it is and the
hub (the process that started the workers) stops the run when they differ. A run with one
worker has `ALONE`, whose calls just return what they were given, so the code that
calls a team needs no second path.

Where households meet today: shadow prices (zone counts add up), od_matrices (the trips add up),
steps that write no table (worker 0 runs them), and the skipped-households limit.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import pickle
import traceback
from dataclasses import dataclass, field
from multiprocessing.connection import Connection, wait
from pathlib import Path
from typing import Any, Callable

from ..data import DataError


class TeamError(RuntimeError):
    """A worker stopped for a reason other than an error the run would give on one process."""


class Team:
    """What a project knows of the run it is part of: one worker among `size`."""

    rank: int = 0
    size: int = 1

    @property
    def alone(self) -> bool:
        return self.size == 1

    def sum(self, what: str, value: Any) -> Any:
        """The sum of every worker's value (numbers, arrays and OdMatrices add). Alone: the value."""
        return value

    def gather(self, what: str, value: Any) -> list:
        """Every worker's value, by worker."""
        return [value]

    def once(self, what: str, fn: Callable[[], Any]) -> Any:
        """Worker 0 runs fn; every worker gets what it returns, which must pickle."""
        return fn()

    def add_skipped(self, n: int) -> int:
        """Add n to the households skipped over all workers; what the total is now."""
        raise NotImplementedError("only a team of workers counts skipped households together")


ALONE = Team()


class _Worker(Team):
    """One worker's end of the hub."""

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
    """One block of a run in blocks (core.blocks): it never waits for another block. What a worker would
    add up with the others it leaves for part 3, and a step that runs once is put off to part 3 too.

        team.sum("od_matrices NAME", m)   # this block's share goes to <part>/sums/NAME.npz; its own is returned
        team.once("step ...", fn)         # not run here: the run puts it off until every block has finished
        team.add_skipped(n)               # households skipped so far, over every block (one counter)

    Any other call is a step whose households meet; the plan puts such a step in part 1, so this is a TeamError."""

    def __init__(self, rank: int, size: int, part: Path, skipped) -> None:
        self.rank, self.size, self.part, self._skipped = rank, size, Path(part), skipped

    @property
    def alone(self) -> bool:  # a run in one block is still a block: its sums and once-steps are put off too
        return False

    def sum(self, what: str, value: Any) -> Any:
        if not what.startswith(OD_SUM):
            raise TeamError(f"{what!r}: households meet in this step, which a block cannot do; run it in part 1")
        (self.part / "sums").mkdir(parents=True, exist_ok=True)
        value.save(self.part / "sums" / f"{what[len(OD_SUM) :]}.npz")
        return value

    def gather(self, what: str, value: Any) -> list:
        raise TeamError(f"{what!r}: households meet in this step, which a block cannot do; run it in part 1")

    def once(self, what: str, fn: Callable[[], Any]) -> Any:
        return None  # put off to part 3

    def add_skipped(self, n: int) -> int:
        with self._skipped.get_lock():
            self._skipped.value += int(n)
            return int(self._skipped.value)


OD_SUM = "od_matrices "


@dataclass(frozen=True)
class _Stop:
    why: str


def add(values: list) -> Any:
    """The sum of values, in worker order: numbers, arrays, and anything with an `added` method
    (OdMatrices)."""
    first, *rest = values
    if hasattr(first, "added"):
        return first.added(rest)
    total = first
    for v in rest:
        total = total + v
    return total


@dataclass
class Job:
    """What every worker is told: the arguments of `Project` and where to write."""

    project: str
    packages: list[str] | None
    run_id: str
    mode: str
    options: dict
    folder: str  # workers/<rank>/ of each worker go here
    run_dir: str  # worker 0's run folder: the run's own, or a scratch folder for a run that is not saved
    save: bool = True  # each worker saves its part into <folder>/<rank>/save
    quiet: bool = False
    flow: str | None = None  # the flow of run: the project runs (None: the first one written)
    extra: dict = field(default_factory=dict)


def resolve(workers: int | str | None, available: int | None = None) -> int:
    """The number of workers a run asks for: a number, or auto (the cores, at most as many as fit in memory:
    about a gigabyte of the machine's memory each)."""
    if workers is None:
        return 1
    if isinstance(workers, str) and workers.strip().lower() == "auto":
        cores = available if available is not None else (os.cpu_count() or 1)
        return max(1, min(cores, _memory_limit()))
    try:
        n = int(workers)
    except (TypeError, ValueError):
        raise DataError(f"--workers is a number or auto, not {workers!r}") from None
    if n < 1:
        raise DataError(f"--workers is at least 1, not {n}")
    return n


GB_PER_WORKER = 1.0  # the memory each worker holds beyond the shared skims; see docs/performance.md


def _memory_limit() -> int:
    """Workers that fit in this machine's memory, a gigabyte each after two for the parent and the skims."""
    try:
        pages, size = os.sysconf("SC_PHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
        total_gb = pages * size / 1e9
    except (ValueError, OSError, AttributeError):
        return 1 << 20
    return max(1, int((total_gb - 2.0) / GB_PER_WORKER))


# --------------------------------------------------------------------------- the hub
THREAD_VARIABLES = ("POLARS_MAX_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


def threads_for(size: int, cores: int | None = None) -> dict[str, str]:
    """The thread settings of each worker: the cores shared out, so that workers do not compete (a worker
    that is told nothing starts a thread for every core). A variable the user already set is left alone.
    Numba's threads are cut in the worker, not here (workers.py), and OpenMP's are left at every core,
    because a step that runs on worker 0 alone, such as the road assignment, should have them all."""
    each = str(max(1, (cores or os.cpu_count() or 1) // size))
    return {v: each for v in THREAD_VARIABLES if v not in os.environ}


def run_team(
    size: int, job: Job, worker: Callable[[int, int, Job, Team], Any], env: dict[str, str] | None = None
) -> list:
    """Run `worker(rank, size, job, team)` in `size` processes (spawned, never forked: the Numba and
    Polars thread pools do not survive a fork) and answer their calls to the team. Returns what each
    returned. The first worker to fail stops the others, and its error is raised here.
    env: environment variables the workers start with (this process keeps its own)."""
    ctx = mp.get_context("spawn")
    skipped = ctx.Value("q", 0)
    conns: list[Connection] = []
    procs = []
    before = {k: os.environ.get(k) for k in env or {}}
    try:
        os.environ.update(env or {})  # a spawned process starts with this process's environment
        for rank in range(size):
            mine, theirs = ctx.Pipe()
            p = ctx.Process(target=_main, args=(rank, size, theirs, skipped, job, worker), name=f"worker-{rank}")
            p.start()
            theirs.close()
            conns.append(mine)
            procs.append(p)
        for k, v in before.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        return _serve(conns, procs)
    finally:
        for p in procs:
            if p.is_alive():
                p.terminate()
        for p in procs:
            p.join(timeout=10)
        for c in conns:
            c.close()


def _main(rank: int, size: int, conn: Connection, skipped, job: Job, worker) -> None:
    team = _Worker(rank, size, conn, skipped)
    try:
        result = worker(rank, size, job, team)
        conn.send(("done", "", result))
    except BaseException as exc:  # noqa: BLE001 - reported to the hub, which raises it
        try:
            pickle.loads(pickle.dumps(exc))
            reported: BaseException = exc
        except Exception:  # an error that cannot cross the pipe
            reported = TeamError(f"{type(exc).__name__}: {exc}")
        try:
            conn.send(("failed", traceback.format_exc(), reported))
        except (OSError, BrokenPipeError):
            pass
    finally:
        conn.close()


def _serve(conns: list[Connection], procs) -> list:
    size = len(conns)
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
            elif op == "failed":
                _stop_all(conns, alive - {rank}, f"worker {rank} stopped")
                raise value
            elif op == "died":
                _stop_all(conns, alive - {rank}, f"worker {rank} died")
                raise TeamError(f"worker {rank} died (exit code {proc.exitcode}); it may have run out of memory")
            else:
                waiting[rank] = (op, what, value)
        if waiting and len(waiting) == len(alive) and len(alive) == size:
            _answer(conns, waiting)
            waiting.clear()
        elif waiting and len(alive) < size:
            gone = sorted(set(range(size)) - alive)
            names = ", ".join(f"{w[1]!r}" for w in waiting.values())
            _stop_all(conns, alive, f"worker {gone[0]} finished while the others waited at {names}")
            raise TeamError(
                f"worker {gone[0]} finished while workers {sorted(waiting)} waited at {names}: "
                "every worker must make the same calls"
            )
    return [results[r] for r in range(size)]


def _answer(conns: list[Connection], waiting: dict[int, tuple[str, str, Any]]) -> None:
    ops = {(op, what) for op, what, _ in waiting.values()}
    if len(ops) != 1:
        why = "; ".join(f"worker {r} is at {op} {what!r}" for r, (op, what, _) in sorted(waiting.items()))
        _stop_all(conns, set(waiting), f"workers made different calls: {why}")
        raise TeamError(f"workers made different calls: {why}")
    ((op, what),) = ops
    values = [waiting[r][2] for r in sorted(waiting)]
    try:
        reply = add(values) if op == "sum" else (values if op == "gather" else values[0])
    except Exception as exc:  # noqa: BLE001
        _stop_all(conns, set(waiting), f"the sum {what!r} failed: {exc}")
        raise TeamError(f"adding the workers' {what!r} failed: {type(exc).__name__}: {exc}") from exc
    for rank in waiting:
        conns[rank].send(reply)


def _stop_all(conns: list[Connection], ranks: set[int], why: str) -> None:
    for r in ranks:
        try:
            conns[r].send(_Stop(why))
        except (OSError, BrokenPipeError):
            pass


def worker_folder(base: str | Path, rank: int) -> Path:
    return Path(base) / "workers" / str(rank)
