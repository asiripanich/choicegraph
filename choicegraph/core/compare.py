"""The tables of a run beside its base, as `choicegraph compare NAME` writes them (core.compare_many puts them together).

    runs/NAME/compare/
      summaries/<name>.csv   every summary both runs wrote: its group columns, then each value as
                             <value>_base, <value>_scenario and <value>_change
      models/<model>.csv     the same of what each model chose, where that was asked for
      trips.csv              each trip matrix's total (file, matrix): base, scenario, change
      roads.csv              vehicle distance and vehicle hours by period, from each run's links.parquet
      transit.csv            boardings, passenger hours and passenger distance by period and line type, from each
                             run's transit.parquet
      runs.csv               time, peak memory, households skipped and loop passes of each run
      compare.json           which two runs, the households left out, and what the runs were told differently

Runs with several seeds (run --seeds N, core.saved.seeds) are compared seed by seed, and the tables above then hold the
means over the seeds, with the 95% range of each change in <value>_low and <value>_high (low and high in trips.csv and
the others). seeds.csv has the totals of each seed. With fewer than 3 seeds the range of a summary's or a model's change is
worked out from its households (core.result_tables.chance_margin), and compare.json says which tables have none.

A summary's rows are matched on its group columns: by:, within: and share_of:, and a histogram's lo and hi.
A Python summary is matched on its text columns (and the whole numbers it takes to tell its rows apart) or, with
none, on a first column of whole numbers that has no repeats (a zone's id). A row that only one run has counts 0 in
the other (an empty group), except in a Python summary, where it is left empty. A share within a group that nobody
is in (of the whole table, or of a within: group) is left empty too: a share of nobody is no number.

Households that either run skipped (skip_failed_households) are left out of both, and the summaries are worked out
afresh. The trip matrices, the road volumes and the transit riders stay as the runs wrote them.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from .saved import runs
from .saved.compare_two_runs import (
    edited_between,
    keys_of,
    mean_of,
    scenario_ran,
    unlike,
    value_of,
)
from .saved.results import Results

FOLDER = "compare"


@dataclass
class Comparison:
    base: Results
    scenario: Results
    summaries: dict[str, pl.DataFrame] = field(default_factory=dict)  # name -> the table side by side
    values: dict[str, str | None] = field(default_factory=dict)  # name -> its value; None: whichever it has
    kinds: dict[str, str] = field(default_factory=dict)  # name -> share_of, stat, bins or python
    within: dict[str, list[str]] = field(default_factory=dict)  # name -> the group columns that its shares are within
    totals: pl.DataFrame | None = None  # one row each: time, vehicle distance, trips and the summaries of one row
    by_seed: dict[int, pl.DataFrame] = field(default_factory=dict)  # seed -> its totals (run --seeds)
    trips: pl.DataFrame | None = None
    roads: pl.DataFrame | None = None
    transit: pl.DataFrame | None = None
    costs: pl.DataFrame | None = None
    left_out: dict[str, int] = field(default_factory=dict)  # households each run skipped, left out of both
    only_one: list[str] = field(default_factory=list)  # summaries that only one run wrote
    told: list[str] = field(default_factory=list)  # what the two runs were told differently, one line each
    models: dict[str, pl.DataFrame] = field(default_factory=dict)  # model -> its shares (core.compare_many)
    range: str | None = None  # what its ranges are worked out from, as the Results screen says it; None: it has none
    segment: dict | None = None  # the part of the population it is of, for compare.json (core.compare_many)

    def write(self, folder: Path) -> Path:
        """Write the tables to folder (those that were there go first)."""
        clear(folder)
        for kind, tables in (("summaries", self.summaries), ("models", self.models)):
            if tables or kind == "summaries":
                (folder / kind).mkdir(parents=True)
            for name, df in tables.items():
                df.write_csv(folder / kind / f"{name}.csv")
        for name, table in (
            ("trips", self.trips),
            ("roads", self.roads),
            ("transit", self.transit),
            ("runs", self.costs),
        ):
            if table is not None and table.height:
                table.write_csv(folder / f"{name}.csv")
        if self.by_seed:
            each = [df.select(pl.lit(k).alias("seed"), *df.columns) for k, df in self.by_seed.items()]
            pl.concat(each).sort("measure", "seed", maintain_order=True).write_csv(folder / "seeds.csv")
        about = {
            "base": runs.relative_to(self.base.folder, self.scenario.folder.parent),
            "scenario": runs.relative_to(self.scenario.folder, self.scenario.folder.parent),
            "left_out_households": self.left_out,
            "told_differently": self.told,
            **({"seeds": list(self.by_seed)} if self.by_seed else {}),
            "ranges": self._ranges(),
            **({"segment": self.segment} if self.segment is not None else {}),
        }
        (folder / "compare.json").write_text(json.dumps(about, indent=1), encoding="utf-8")
        return folder

    def _ranges(self) -> dict:
        """What the ranges of the changes hold, which tables have none, and the command that gives those one."""
        parts = {"trips": self.trips, "roads": self.roads, "transit": self.transit, **self.summaries, **self.models}
        none = [name for name, df in parts.items() if df is not None and df.height and not _ranged(df)]
        return {
            "of": "chance alone: other random numbers, and other households like these" if self.range else None,
            "worked_out_from": self.range,
            "without": none,
            **({"for_those": "run both with --seeds 4"} if none else {}),
            "for_coefficients_and_inputs": "choicegraph study",
        }


def _ranged(df: pl.DataFrame) -> bool:
    return any((c == "low" or c.endswith("_low")) and df[c].null_count() < df.height for c in df.columns)


def clear(folder: Path) -> None:
    """Take away what `Comparison.write` put in a folder. What it holds besides, the folders of segments, stays."""
    for kind in ("summaries", "models"):
        if (folder / kind).exists():
            shutil.rmtree(folder / kind)
    for path in [*folder.glob("*.csv"), folder / "compare.json"]:
        path.unlink(missing_ok=True)


def edited_since(first: Results, run: Results) -> list[str]:
    """What a run of a study read that is not what the study's first run read and that its own scenario file does not
    change: `edited_between`, and what `compare` has lines of its own for."""
    was, now = (s.meta["state"] for s in (first, run))
    own = scenario_ran(run)
    given = {"seed", *(k for s in (first, run) for k in s.meta.get("options") or {})} - set(own.options if own else ())
    out = edited_between(first, run)
    out += [k for k in unlike(was["project"], now["project"]) if k in given]
    if _steps(was) != _steps(now):
        out.append("the steps of the run")
    if was["summaries"] != now["summaries"]:
        out.append("the summaries")
    return out


def _steps(state: dict) -> tuple:
    """The steps of a run in order, and its loops; how many versions a loop keeps on disk changes no result."""
    loops = {name: {**loop, "keep_versions": None} for name, loop in state["plan"]["loops"].items()}
    return state["plan"]["steps"], state["plan"]["stages"], loops


def read_region(c: Comparison) -> None:
    """Put in what a run says of the whole region and not of its households: the trip matrices, the roads, transit, and
    what the run cost."""
    c.trips, c.roads, c.transit = (table(c.base, c.scenario) for table in (_trips, _roads, _transit))
    c.costs = _side_by_side(c.base.costs, c.scenario.costs)


def totals(c: Comparison) -> pl.DataFrame:
    """measure, base, scenario, change: what each run cost, the roads' and the transit lines' totals, the trips in
    the matrices, and each summary of one row. Of a segment those summaries alone."""
    parts = [_side_by_side(c.base.totals(), c.scenario.totals()) if c.segment is None else _side_by_side({}, {})]
    for name, df in c.summaries.items():
        if df.height == 1 and (c.segment is None or not keys_of(df)):  # a segment may keep one row of a long table
            v = value_of(df, c.values.get(name))
            ends = [pl.col(f"{v}_{e}").alias(e) for e in ("base", "scenario", "change")]
            parts.append(df.select(pl.lit(name).alias("measure"), *ends))
    return pl.concat(parts)


def _side_by_side(base: dict[str, float | None], scenario: dict[str, float | None]) -> pl.DataFrame:
    """measure, base, scenario, change: a row for each measure of either run."""
    rows = list(dict.fromkeys([*base, *scenario]))
    df = pl.DataFrame(
        {"measure": rows, "base": [base.get(m) for m in rows], "scenario": [scenario.get(m) for m in rows]},
        schema={"measure": pl.String, "base": pl.Float64, "scenario": pl.Float64},
    )
    return df.with_columns(change=pl.col("scenario") - pl.col("base"))


# --------------------------------------------------------------------------- several seeds
def together(base: Results, scenario: Results, each: dict[int, Comparison], told: list[str]) -> Comparison:
    """The comparisons of each seed as one: the mean of every value, and the range of its change."""
    first = next(iter(each.values()))
    out = Comparison(base, scenario, kinds=first.kinds, values=first.values, only_one=first.only_one, told=told)
    out.within = first.within
    for part in ("summaries", "models"):
        for name in getattr(first, part):
            frames = [tables[name] for c in each.values() if name in (tables := getattr(c, part))]
            getattr(out, part)[name] = mean_of(
                frames, zero=first.kinds.get(name) != "python", within=first.within.get(name, ())
            )

    def table(part: Callable[[Comparison], pl.DataFrame | None]) -> pl.DataFrame | None:
        frames = [df for c in each.values() if (df := part(c)) is not None]
        return mean_of(frames) if frames else None

    out.trips = table(lambda c: c.trips)
    out.roads = table(lambda c: c.roads)
    out.transit = table(lambda c: c.transit)
    out.costs = table(lambda c: c.costs)
    out.totals = table(lambda c: c.totals)
    out.by_seed = {k: c.totals for k, c in each.items() if c.totals is not None}
    out.segment = first.segment
    return out


# --------------------------------------------------------------------------- trips, roads and what each run cost
def _trips(a: Results, b: Results) -> pl.DataFrame | None:
    base, scen = a.matrices, b.matrices
    if not base and not scen:
        return None
    keys = sorted(set(base) | set(scen))
    df = pl.DataFrame(
        {
            "file": [k[0] for k in keys],
            "matrix": [k[1] for k in keys],
            "base": [base.get(k) for k in keys],
            "scenario": [scen.get(k) for k in keys],
        },
        schema={"file": pl.String, "matrix": pl.String, "base": pl.Float64, "scenario": pl.Float64},
    )
    return df.with_columns(change=pl.col("scenario") - pl.col("base"))


def _roads(a: Results, b: Results) -> pl.DataFrame | None:
    base, scen = a.roads, b.roads
    if base is None and scen is None:
        return None
    empty = pl.DataFrame(schema={"period": pl.String, "measure": pl.String, "value": pl.Float64})
    joined = (base if base is not None else empty).join(
        scen if scen is not None else empty, on=["period", "measure"], how="full", coalesce=True, maintain_order="left"
    )
    joined = joined.rename({"value": "base", "value_right": "scenario"})
    return joined.select("measure", "period", "base", "scenario", change=pl.col("scenario") - pl.col("base"))


def _transit(a: Results, b: Results) -> pl.DataFrame | None:
    base, scen = a.transit, b.transit
    if base is None and scen is None:
        return None
    empty = pl.DataFrame(schema={"period": pl.String, "type": pl.String, "measure": pl.String, "value": pl.Float64})
    joined = (base if base is not None else empty).join(
        scen if scen is not None else empty,
        on=["period", "type", "measure"],
        how="full",
        coalesce=True,
        maintain_order="left",
    )
    joined = joined.rename({"value": "base", "value_right": "scenario"})
    return joined.select("measure", "period", "type", "base", "scenario", change=pl.col("scenario") - pl.col("base"))
