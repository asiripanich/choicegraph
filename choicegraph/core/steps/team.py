"""What a run knows of the processes it runs in: the one process of a run in one piece and of the shared and combine phases, and a
block of a run in blocks (core.parallel.blocks, `--workers N` or `--blocks B`).

A block never waits for another block; the project it holds calls its `Team`:

    team.sum("od_matrices NAME", m)   # a block saves its share of the trip matrices and the combine phase adds them up
    team.add_skipped(n, weight)       # households skipped so far and what they weigh, over every block (one counter)

`ALONE`, the team of a run in one piece, returns what its calls are given, so the code that calls a team needs no
second path. A step where households meet (shadow prices) runs in the shared phase, and one that runs once for the whole
region waits for the combine phase (`StepDecl.waits`).

The shared phase runs on one process, or on `--workers` processes (`processes.run_team`): each holds a keyed share of the
households (the split the blocks make, so a block reads one process's save), and the processes meet where households do:

    team.sum("name", array)        # the sum over the processes, the same in every process (zone counts, per round)
    team.gather("name", value)     # every process's value, in process order
    team.once("name", fn)          # process 0 runs fn and every process gets its (small) result
    team.divide("name", n, fn)     # fn(slice)'s array for n rows that every process holds (zones), a share worked out by each
    team.add_skipped(n, weight)    # households skipped so far and what they weigh, over all processes

Every process of the team must make the same calls in the same order; the name says which call it is and the hub (the
process that started them) stops the run when they differ.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from multiprocessing.connection import Connection
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from ...errors import TeamError

if TYPE_CHECKING:
    from .loop import LoopState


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

    def divide(self, what: str, rows: int, fn: Callable[[slice], np.ndarray]) -> np.ndarray:
        """fn's array, a row for each of the `rows` rows of a table that every process holds whole (zones). The processes
        of the shared phase work out a share each; a run in one piece, and a block, all of it."""
        return np.concatenate(self.shares(what, rows, fn))

    def shares(self, what: str, rows: int, fn: Callable[[slice], Any]) -> list:
        """As `divide`, for an fn that gives something else than such an array: what it gave for each share, in order."""
        return [fn(slice(0, rows))]

    def once(self, what: str, fn: Callable[[], Any]) -> Any:
        """A step that runs once: alone, fn runs here."""
        return fn()

    def add_skipped(self, n: int, weight: float) -> tuple[int, float]:
        """Add n households of this weight to those skipped over all blocks; how many they are now and their weight."""
        raise NotImplementedError("only a team of blocks counts skipped households together")


ALONE = Team()


class _Counting(Team):
    """One of the processes that count the households they skip together."""

    def __init__(self, rank: int, size: int, skipped) -> None:
        """skipped: the count and the weight that the processes share (multiprocessing.Array)."""
        self.rank, self.size, self._skipped = rank, size, skipped

    def add_skipped(self, n: int, weight: float) -> tuple[int, float]:
        with self._skipped.get_lock():
            self._skipped[0] += n
            self._skipped[1] += weight
            return int(self._skipped[0]), self._skipped[1]


class _Member(_Counting):
    """One process's end of the hub, in the shared phase on several processes."""

    def __init__(self, rank: int, size: int, conn: Connection, skipped) -> None:
        super().__init__(rank, size, skipped)
        self._conn = conn

    def _call(self, op: str, what: str, value: Any) -> Any:
        self._conn.send((op, what, value))
        return self._conn.recv()

    def sum(self, what: str, value: Any) -> Any:
        return self._call("sum", what, value)

    def gather(self, what: str, value: Any) -> list:
        return self._call("gather", what, value)

    def shares(self, what: str, rows: int, fn: Callable[[slice], Any]) -> list:
        return self.gather(what, fn(slice(rows * self.rank // self.size, rows * (self.rank + 1) // self.size)))

    def once(self, what: str, fn: Callable[[], Any]) -> Any:
        return self._call("once", what, fn() if self.rank == 0 else None)


OD_SUM = "od_matrices "  # what a block calls a sum of trip matrices: this, then their name


class BlockTeam(_Counting):
    """One block of a run in blocks (core.parallel.blocks): it never waits for another block. What the blocks add up
    it leaves for the combine phase.

        team.sum("od_matrices NAME", m)   # this block's share goes to <save>/sums/NAME.npz; its own is returned
        team.add_skipped(n, weight)       # households skipped so far and what they weigh, over every block (one counter)

    Any other call is a step whose households meet; the plan puts such a step in the shared phase, so this is a TeamError."""

    def __init__(self, rank: int, size: int, save_dir: Path, skipped) -> None:
        super().__init__(rank, size, skipped)
        self.save_dir = Path(save_dir)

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
        raise TeamError(
            f"{what!r}: a block cannot run what runs once for every household: the other blocks run beside it. Do that in "
            "a python step of its own with writes: [], which runs once after the blocks"
        )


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
    skipped: dict[int, float]  # the households skipped so far with their weights, which a save made before still holds
    versions: list[dict]  # the skim versions (SkimCatalog.version_records)
    loop: LoopState | None = (
        None  # the loop that runs in passes (core.parallel.loop_passes), begun on this pass; None outside it
    )
