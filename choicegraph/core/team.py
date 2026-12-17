"""What a run knows of the processes it runs in: the one process of a run in one piece and of the shared and combine phases, and a
block of a run in blocks (core.blocks, `--workers N` or `--blocks B`).

A block never waits for another block; the project it holds calls its `Team`:

    team.sum("od_matrices NAME", m)   # a block saves its share of the trip matrices and the combine phase adds them up
    team.once("step ...", fn)         # a step that runs once for the whole region is put off to the combine phase
    team.add_skipped(n)               # households skipped so far, over every block (one counter)

`ALONE`, the team of a run in one piece, returns what its calls are given, so the code that calls a team needs no
second path. A step where households meet (shadow prices, capacity, match) runs in the shared phase, which holds every household.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import pickle
import traceback
from dataclasses import dataclass, field
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any, Callable


class TeamError(RuntimeError):
    """A phase or block stopped for a reason other than an error the run would give in one piece."""


class Team:
    """What a project knows of the run it is part of: one process among `size`."""

    rank: int = 0
    size: int = 1

    @property
    def alone(self) -> bool:
        return self.size == 1

    def sum(self, what: str, value: Any) -> Any:
        """The sum of every block's value (OdMatrices add). Alone: the value."""
        return value

    def once(self, what: str, fn: Callable[[], Any]) -> Any:
        """A step that runs once: alone, fn runs here."""
        return fn()

    def add_skipped(self, n: int) -> int:
        """Add n to the households skipped over all blocks; what the total is now."""
        raise NotImplementedError("only a team of blocks counts skipped households together")


ALONE = Team()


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

    def once(self, what: str, fn: Callable[[], Any]) -> Any:
        return None  # put off to the combine phase

    def add_skipped(self, n: int) -> int:
        with self._skipped.get_lock():
            self._skipped.value += int(n)
            return int(self._skipped.value)


OD_SUM = "od_matrices "


@dataclass
class Job:
    """What every phase and block is told: the arguments of `Project` and where to write."""

    project: str
    packages: list[str] | None
    run_id: str
    mode: str
    options: dict
    folder: str  # the run's folder: the shared phase's save (shared/) and every block's save go under it
    run_dir: str  # where the shared phase writes its files while it runs: the run's, or a scratch folder
    save: bool = True  # each phase saves into its folder
    quiet: bool = False
    flow: str | None = None  # the flow of run: the project runs (None: the first one written)
    extra: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- starting processes
THREAD_VARIABLES = ("POLARS_MAX_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")


def threads_for(size: int, cores: int | None = None) -> dict[str, str]:
    """The thread settings of each block: the cores shared out, so that blocks do not compete (a block
    that is told nothing starts a thread for every core). A variable the user already set is left alone.
    Numba's threads are cut in the block, not here (blocks.py), and OpenMP's are left at every core,
    because a step that runs in one process alone, such as the road assignment, should have them all."""
    each = str(max(1, (cores or os.cpu_count() or 1) // size))
    return {v: each for v in THREAD_VARIABLES if v not in os.environ}


def run_alone(job: Job, work: Callable[[int, int, Job, Team], Any], env: dict[str, str] | None = None) -> Any:
    """Run `work(0, 1, job, ALONE)` in one new process (spawned, never forked: the Numba and Polars thread pools do
    not survive a fork) and return what it returns, or raise its error. A phase that holds every household runs this
    way, so that what it held is given back to the system when it ends.
    env: environment variables the process starts with (this process keeps its own)."""
    ctx = mp.get_context("spawn")
    mine, theirs = ctx.Pipe()
    before = {k: os.environ.get(k) for k in env or {}}
    try:
        os.environ.update(env or {})  # a spawned process starts with this process's environment
        proc = ctx.Process(target=_main, args=(theirs, job, work), name="phase")
        proc.start()
    finally:
        for k, v in before.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    theirs.close()
    try:
        try:
            op, trace, value = mine.recv()
        except EOFError:
            proc.join(timeout=10)
            raise TeamError(f"the process died (exit code {proc.exitcode}); it may have run out of memory") from None
        if op == "failed":
            raise value
        return value
    finally:
        if proc.is_alive():
            proc.terminate()
        proc.join(timeout=10)
        mine.close()


def _main(conn: Connection, job: Job, work) -> None:
    try:
        conn.send(("done", "", work(0, 1, job, ALONE)))
    except BaseException as exc:  # noqa: BLE001 - reported to the parent, which raises it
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
