"""skip_failed_households: go on without the households whose choosers have no available alternative.

By default such a run stops (see choicegraph.no_alternative). With a limit, `Skipper` takes the
failing choosers' households out of the choosing step, writes each to skipped_households.parquet
with the clauses that left it nothing and a command that runs it alone, and, once the step is
done, removes them from every table from that step on. A run that skips more than the limit
stops with the same error it would have stopped with.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from collections.abc import Iterable, Iterator

import polars as pl

from ...no_alternative import NoAlternative
from ...errors import SpecError
from ..packages.decl import HOUSEHOLDS
from ..world.layout import Layout
from ..world.links import end_households, households_of

if TYPE_CHECKING:
    from ..project import Project

OPTION = "skip_failed_households"
COLUMNS = {
    "household": pl.Int64,
    "model": pl.String,
    "unit": pl.String,
    "chooser": pl.Int64,
    "diagnosis": pl.String,
    "rerun": pl.String,
}


@dataclass(frozen=True)
class SkipLimit:
    """none (stop, the default), a count of households, or a share of the households by weight."""

    count: int | None = None
    share: float | None = None  # a fraction: 0.0001 for 0.01%

    @property
    def on(self) -> bool:
        return self.count is not None or self.share is not None

    def households(self, total: float) -> float:
        """The most households (by weight) that may be skipped when `total` is their weight."""
        if self.count is not None:
            return float(self.count)
        assert self.share is not None
        return self.share * total

    def __str__(self) -> str:
        if self.count is not None:
            return str(self.count)
        if self.share is not None:
            return f"{self.share * 100:g}%"
        return "none"


NONE = SkipLimit()


def parse_skip_limit(raw: object, where: str) -> SkipLimit:
    """skip_failed_households: none, a number of households (10) or a share of them (0.01%)."""
    if raw is None or (isinstance(raw, str) and raw.strip().lower() in ("", "none")):
        return NONE
    text = str(raw).strip()
    if not isinstance(raw, bool):
        if text.endswith("%"):
            try:
                share = float(text[:-1])
            except ValueError:
                share = -1.0
            if 0 < share <= 100:
                return SkipLimit(share=share / 100)
        elif text.isdigit() and int(text) > 0:
            return SkipLimit(count=int(text))
    raise SpecError(
        f"{where}: {OPTION}: is none (stop, the default), a number of households such as 10, "
        f"or a share of them such as 0.01%; got {raw!r}"
    )


def skipped_share(households: int, total: float) -> dict:
    """What run.json and the run's last line say: how many households were skipped, and which share of `total`
    (`Skipper.total`), which is kept beside them for a run that carries on from this one."""
    if not households:
        return {"households": 0, "share": 0.0}
    return {"households": households, "share": households / total if total else 0.0, "total": total}


class Skipper:
    """The households a run has skipped, and the limit on them. One per project."""

    def __init__(self, project: "Project", limit: SkipLimit):
        self.project, self.limit = project, limit
        self.records: list[dict] = []
        self._skipped: set[int] = set()
        self._total: float | None = None

    @property
    def ids(self) -> frozenset[int]:
        """The households skipped."""
        return frozenset(self._skipped)

    @property
    def skipped(self) -> int:
        return len(self._skipped)

    def carry(self, total: float, skipped: Iterable[int]) -> None:
        """Go on from what the phases of a run in blocks before this one counted: the weight of the whole region's
        households, and the households skipped, which leave the tables if a save made before that still holds them."""
        self._total, self._skipped = total, set(skipped)
        self.remove()

    def read(self, saved: Layout, said: dict) -> None:
        """Go on from what a saved run skipped: its skipped_households.parquet, and what run.json says of it
        (`summary`). Its tables hold none of these households."""
        if saved.skipped.exists():
            self.records = pl.read_parquet(saved.skipped).to_dicts()
            self._skipped, self._total = {r["household"] for r in self.records}, said.get("total")

    def total(self) -> float:
        """The households' weight (their count, with no weight column), over every household of the run."""
        if self._total is None:
            self._total = self._weight()
        return self._total

    def _weight(self) -> float:
        table = self.project.world.snapshot().raw(HOUSEHOLDS)
        return float(table["weight"].sum()) if "weight" in table.columns else float(table.height)

    def share_total(self, team) -> None:
        """In the shared phase on several processes: add up the households' weight over them now, while every one is at
        this call, because skipping asks for it when one process finds a household to skip, and the others are not
        waiting."""
        self._total = float(team.sum("skip: weight of the households", self._weight()))

    def summary(self) -> dict:
        return skipped_share(self.skipped, self.total() if self.skipped else 0.0)

    def skip(self, error: NoAlternative) -> None:
        """Take the households of the stranded choosers out of the step: record them, and stop with
        `error` when they cannot be skipped or are more than the limit allows."""
        households = households_of(self.project.world, error.unit, error.ids)
        if households is None or any(int(i) not in households for i in error.ids):
            raise self.project._explain_stop(error, reason="these choosers are not linked to a household")
        fresh = {h for h in households.values() if h not in self._skipped}
        already = self._skipped
        limit = self.limit.households(self.total())
        team = self.project._team
        # the households skipped by every block so far, this step's included
        so_far = len(already | fresh) if team.alone else team.add_skipped(len(fresh))
        if so_far > limit:
            reason = (
                f"skipping their households would take the skipped households to {so_far}, "
                f"over {OPTION}: {self.limit} ({limit:g})"
            )
            raise self.project._explain_stop(error, reason=reason)
        self._skipped = self._skipped | fresh
        root = str(self.project.decl.root)
        for cid in error.ids.tolist():
            h = households[int(cid)]
            lines = error.lines(int(cid)).strip()
            self.records.append(
                {
                    "household": h,
                    "model": error.model,
                    "unit": error.unit,
                    "chooser": int(cid),
                    "diagnosis": lines,
                    "rerun": f'choicegraph run {root} --sample "[{h}]" --option save.reasons="{{households: [{h}]}}"',
                }
            )

    def flush(self, saved: Layout | None = None) -> Path | None:
        """Write skipped_households.parquet of the run, or of what is saved there (None when nothing was skipped)."""
        path = (saved or Layout(self.project.run_dir)).skipped
        if not self.records:
            path.unlink(missing_ok=True)  # an earlier run's, which this one replaces
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        pl.DataFrame(self.records, schema=COLUMNS).write_parquet(path)
        return path

    def remove(self) -> None:
        """End the skipped households, and everything that belongs to them, in the world."""
        end_households(self.project.world, self._skipped)


SKIPPER: ContextVar[Skipper | None] = ContextVar("skipper", default=None)


@contextmanager
def skipping(skipper: Skipper | None) -> Iterator[None]:
    token = SKIPPER.set(skipper)
    try:
        yield
    finally:
        SKIPPER.reset(token)


def skip_choosers(choosers: pl.DataFrame, id_column: str, error: NoAlternative) -> pl.DataFrame:
    """The choosers without the stranded ones, once their households are skipped."""
    skipper = SKIPPER.get()
    if skipper is None:
        raise error
    skipper.skip(error)
    return choosers.filter(~pl.col(id_column).is_in(pl.Series(error.ids).implode()))
