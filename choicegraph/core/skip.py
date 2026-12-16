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
from typing import TYPE_CHECKING, Iterator

import polars as pl

from ..no_alternative import NoAlternative, clause_lines
from ..spec import SpecError
from .reasons import households_of, linked_keys, link_path

if TYPE_CHECKING:
    from .project import Project

OPTION = "skip_failed_households"
FILE = "skipped_households.parquet"
ROOT = "households"
COLUMNS = {
    "household": pl.Int64,
    "year": pl.Int64,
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


class Skipper:
    """The households a run has skipped, and the limit on them. One per project."""

    def __init__(self, project: "Project", limit: SkipLimit):
        self.project, self.limit = project, limit
        self.year = project.decl.base_year  # the year of the step running
        self.records: list[dict] = []
        self._by_year: dict[int, set[int]] = {}
        self._total: dict[int, float] = {}

    @property
    def skipped(self) -> int:
        return len({h for hs in self._by_year.values() for h in hs})

    def total(self, year: int) -> float:
        """The households' weight in year (their count, with no weight column)."""
        if year not in self._total:
            table = self.project.world.snapshot(year).raw(ROOT)
            self._total[year] = float(table["weight"].sum()) if "weight" in table.columns else float(table.height)
        return self._total[year]

    def summary(self) -> dict:
        """What run.json and the run's last line say: how many households, and which share."""
        total = self.total(self.year) if self.skipped else 0.0
        return {"households": self.skipped, "share": self.skipped / total if total else 0.0}

    def skip(self, error: NoAlternative) -> None:
        """Take the households of the stranded choosers out of the step: record them, and stop with
        `error` when they cannot be skipped or are more than the limit allows."""
        world, year = self.project.world, self.year
        households = households_of(world, year, error.unit, error.ids)
        if households is None or any(int(i) not in households for i in error.ids):
            raise self.project._explain_stop(error, year, reason="these choosers are not linked to a household")
        fresh = {h for h in households.values() if h not in self._by_year.get(year, set())}
        already = {h for hs in self._by_year.values() for h in hs}
        limit = self.limit.households(self.total(year))
        if len(already | fresh) > limit:
            reason = (
                f"skipping their households would take the skipped households to {len(already | fresh)}, "
                f"over {OPTION}: {self.limit} ({limit:g})"
            )
            raise self.project._explain_stop(error, year, reason=reason)
        self._by_year.setdefault(year, set()).update(fresh)
        root = str(self.project.decl.root)
        for cid in error.ids.tolist():
            h = households[int(cid)]
            lines = clause_lines(error.rows.filter(pl.col("id") == cid)).strip()
            self.records.append(
                {
                    "household": h,
                    "year": year,
                    "model": error.model,
                    "unit": error.unit,
                    "chooser": int(cid),
                    "diagnosis": lines,
                    "rerun": f'choicegraph run {root} --option households="[{h}]" --option log.reasons="{{households: [{h}]}}"',
                }
            )

    def flush(self, folder: Path | None = None) -> Path | None:
        """Write skipped_households.parquet to the run folder, or to folder (None when nothing was skipped)."""
        if not self.records:
            return None
        path = (folder or self.project.run_dir) / FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        pl.DataFrame(self.records, schema=COLUMNS).write_parquet(path)
        return path

    def remove(self, year: int) -> None:
        """End the skipped households of year, and everything that belongs to them, in the world."""
        households = self._by_year.get(year)
        if not households:
            return
        world = self.project.world
        found = {}
        for entity in world.decl.entities:  # find them all first: ending a household ends the links to it
            if link_path(world.decl, entity, ROOT) is None:
                continue
            keys = linked_keys(world, year, entity, ROOT, households)
            if keys is not None and len(keys):
                found[entity] = keys
        for entity, keys in found.items():
            world.remove(entity, keys, year)

    def remove_all(self) -> None:
        for year in sorted(self._by_year):
            self.remove(year)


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
