"""choicegraph compare NAME: a scenario's saved run beside its base run.

    runs/NAME/compare/
      summaries/<name>.csv   every summary both runs wrote: its group columns, then each value as
                             <value>_base, <value>_scenario and <value>_change
      trips.csv              each trip matrix's total (file, matrix): base, scenario, change
      roads.csv              vehicle distance and vehicle hours by period, from each run's links.parquet
      transit.csv            boardings, passenger hours and passenger distance by period and line type, from each
                             run's transit.parquet
      runs.csv               time, peak memory, households skipped and loop passes of each run
      compare.json           which two runs, the households left out, and what the runs were told differently

Runs with several seeds (run --seeds N, core.saved.seeds) are compared seed by seed, and the tables above then hold the
means over the seeds, with the 95% range of each change in <value>_low and <value>_high (low and high in trips.csv and
the others; empty with fewer than 3 seeds). seeds.csv has the totals of each seed.

A summary's rows are matched on its group columns: by:, within: and share_of:, and a histogram's lo and hi.
A Python summary is matched on its text columns (and the whole numbers it takes to tell its rows apart) or, with
none, on a first column of whole numbers that has no repeats (a zone's id). A row that only one run has counts 0 in
the other (an empty group), except in a Python summary, where it is left empty.

Two runs of different people say little about a scenario: most of what differs is the sample or the random draws.
compare stops when the runs drew different households or ran with different seeds, and compares them all the same
when it is told to (`--anyway`). What else they were told differently (options, flow, packages, and edits to the
project between the two runs that are not the scenario's own) is in the printed header, since that can be the point of
the comparison.

Households that either run skipped (skip_failed_households) are left out of both: each run is loaded again
without them and its summaries are worked out afresh. The trip matrices, the road volumes and the transit riders
stay as the runs wrote them.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import polars as pl

from ..errors import SpecError
from .saved import runs, seeds
from .saved.beside import (
    OtherPeople,
    edited_between,
    keys_of,
    mean_of,
    other_people,
    scenario_ran,
    side_by_side,
    told_differently,
    unlike,
    value_of,
    values_of,
)
from .saved.results import MANY, SKIPPED, Results, key_columns

FOLDER = "compare"
ROWS = 8  # rows of a mode share that the printed table shows


@dataclass
class Comparison:
    base: Results
    scenario: Results
    summaries: dict[str, pl.DataFrame] = field(default_factory=dict)  # name -> the table side by side
    values: dict[str, str | None] = field(default_factory=dict)  # name -> the value the printed table shows
    kinds: dict[str, str] = field(default_factory=dict)  # name -> share_of, stat, bins or python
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
            **({"segment": self.segment} if self.segment is not None else {}),
        }
        (folder / "compare.json").write_text(json.dumps(about, indent=1), encoding="utf-8")
        return folder

    def lines(self, top: int = 6) -> list[str]:
        """The short table `choicegraph compare` prints: the totals, each small table of counts or shares by one
        column (trips by mode), then the other summaries that changed most. Tables by zone are only counted."""
        rows: list[tuple[str, ...]] = []
        if self.totals is not None:
            for r in self.totals.iter_rows(named=True):
                if r["measure"] == SKIPPED and not (r["base"] or r["scenario"]):
                    continue
                if r["measure"] not in self.summaries or r["change"]:
                    rows.append(self._row(r["measure"], r, ""))
        same = [name for name, df in self.summaries.items() if _biggest(name, df, self.values.get(name)) is None]
        shown = {name for name, df in self.summaries.items() if df.height == 1}
        long = [name for name, df in self.summaries.items() if self._long(name) and name not in same]
        for name in self._shares():
            if name in same:
                continue
            shown.add(name)
            df, value = self.summaries[name], value_of(self.summaries[name], self.values.get(name))
            key = keys_of(df)[0]
            df = df.sort(pl.col(f"{value}_base").fill_null(0), descending=True, maintain_order=True)
            rows.append((f"{name}{'' if value == name else f' ({value})'}", *[""] * (len(self._head()) - 1)))
            rows += [self._row(f"  {r[key]}", r, f"{value}_") for r in df.head(ROWS).iter_rows(named=True)]
            if df.height > ROWS:
                rows.append((f"  and {df.height - ROWS} more", *[""] * (len(self._head()) - 1)))
        moved = []
        for name, df in self.summaries.items():
            if name in shown or name in long or name in same:
                continue
            biggest = _biggest(name, df, self.values.get(name))
            assert biggest is not None  # it is not among the same
            moved.append(biggest)
        moved.sort(key=lambda m: -m[0])
        rows += [self._row(label, r, prefix) for _, label, r, prefix in moved[:top]]
        head = self._head()
        width = [max(len(r[i]) for r in [head, *rows]) for i in range(len(head))]
        out = [
            "  ".join(v.rjust(w) if i else v.ljust(w) for i, (v, w) in enumerate(zip(r, width, strict=True))).rstrip()
            for r in [head, *rows]
        ]
        if self.by_seed:
            n = len(self.by_seed)
            out.append(
                f"means over {n} seeds; the range holds the change 95 times in 100, and ? marks one that may be zero"
                if n >= seeds.FEWEST
                else f"means over {n} seed{'s' if n > 1 else ''}; {seeds.FEWEST} or more give the range of each change"
            )
        rest = len(moved[top:]) + len(long)
        if rest:
            out.append(f"{rest} more summaries changed; every table is in summaries/")
        if same:
            out.append(f"{len(same)} of {len(self.summaries)} summaries are the same in both runs")
        if self.only_one:
            out.append(f"only one run wrote {', '.join(self.only_one)}")
        return out

    def _head(self) -> tuple[str, ...]:
        head = ("", self.base.name, self.scenario.name, "change")
        return (*head, "95% range") if len(self.by_seed) >= seeds.FEWEST else head

    def _row(self, label: str, r: dict, prefix: str) -> tuple[str, ...]:
        """One printed line: the base, the scenario, the change and, over seeds, the range the change lies in."""
        base = r[f"{prefix}base"]
        cells = _cells(base, r[f"{prefix}scenario"], r[f"{prefix}change"])
        if len(self._head()) == 4:
            return (label, *cells)
        return (label, *cells, _range(base, r[f"{prefix}low"], r[f"{prefix}high"]))

    def _long(self, name: str) -> bool:
        """Whether a table's rows are too many, or too small, to name one: by zone, say."""
        df, keys = self.summaries[name], keys_of(self.summaries[name])
        numbered = len(keys) == 1 and df[keys[0]].dtype.is_integer() and self.kinds.get(name) == "python"
        return df.height > MANY or numbered

    def _shares(self) -> list[str]:
        """The summaries by one column of names with few rows: shares first, then those that changed most."""

        def moved(name: str) -> float:
            value = value_of(self.summaries[name], self.values.get(name))
            return float(self.summaries[name][f"{value}_change"].abs().sum() or 0) / self._whole(name, value)

        out = []
        for name, df in self.summaries.items():
            keys = keys_of(df)
            if len(keys) == 1 and 1 < df.height <= MANY and not df[keys[0]].dtype.is_numeric():
                out.append(name)
        return sorted(out, key=lambda n: (self.kinds.get(n) != "share_of", -moved(n), n))

    def _whole(self, name: str, value: str) -> float:
        return float(self.summaries[name][f"{value}_base"].abs().sum() or 0) or 1.0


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


def compare(scenario: Path, base: Path, anyway: bool = False) -> Comparison:
    """The scenario's run beside the base run (see the module). anyway: also when the runs are of different
    households or seeds. Two folders of seeds (run --seeds) are compared seed by seed; a run beside a folder of
    seeds is compared with the one of its own seed."""
    scenario, base = Path(scenario), Path(base)
    if seeds.is_seeds(scenario) and seeds.is_seeds(base):
        return _over_seeds(scenario, base, anyway)
    if seeds.is_seeds(base):
        base = seeds.of_seed(base, runs.read(scenario).get("seed", 0))
    elif seeds.is_seeds(scenario):
        n = len(seeds.read(scenario)["seeds"])
        raise SpecError(
            f"{scenario} holds {n} seeds and {base} is one run: run the base with --seeds {n} too, or compare one "
            f"of the seeds, such as {scenario.name}/{seeds.PREFIX}{seeds.read(scenario)['seeds'][0]}"
        )
    return _one(scenario, base, anyway)


def _one(scenario: Path, base: Path, anyway: bool) -> Comparison:
    """One saved run beside another."""
    a, b = (Results.of(folder, "compare") for folder in (base, scenario))
    if a.folder.resolve() == b.folder.resolve():
        raise SpecError(f"{a.folder} is the run itself; give --base another run")
    other = other_people(a, b)
    if other and not anyway:
        raise OtherPeople(other)
    out = Comparison(a, b, told=[*([other] if other else []), *told_differently(a, b)])
    skipped = {a.name: a.skipped(), b.name: b.skipped()}
    left_out = set().union(*skipped.values())
    out.left_out = {name: len(ids) for name, ids in skipped.items()}
    tables = (_recomputed(a, left_out), _recomputed(b, left_out)) if left_out else (a.summaries, b.summaries)
    for name in sorted(set(tables[0]) | set(tables[1])):
        if name not in tables[0] or name not in tables[1]:
            out.only_one.append(name)
            continue
        summary = b.declared.get(name) or a.declared.get(name)
        kind = summary.kind if summary is not None else "python"
        keys = key_columns(summary, tables[0][name], tables[1][name])
        out.summaries[name] = side_by_side(tables[0][name], tables[1][name], keys, zero=kind != "python")
        out.kinds[name] = kind
        out.values[name] = None if summary is None or kind == "python" else (summary.stat or "share")
    read_region(out)
    out.totals = totals(out)
    return out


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
def _over_seeds(scenario: Path, base: Path, anyway: bool) -> Comparison:
    """The runs of two folders of seeds, paired seed by seed: the mean of each value, and the range of its change."""
    both, left = seeds.pairs(scenario, base)
    each = {k: _one(ours, theirs, anyway) for k, (ours, theirs) in both.items()}
    a, b = (Results(folder, {"name": folder.name}) for folder in (base, scenario))
    told = [line.replace(f"/{seeds.PREFIX}{k}", "") for k, c in each.items() for line in c.told]
    out = together(a, b, each, [*left, *dict.fromkeys(told)])
    for c in each.values():
        for side, name in ((c.base, base.name), (c.scenario, scenario.name)):
            out.left_out[name] = out.left_out.get(name, 0) + c.left_out[side.name]
    return out


def together(base: Results, scenario: Results, each: dict[int, Comparison], told: list[str]) -> Comparison:
    """The comparisons of each seed as one: the mean of every value, and the range of its change."""
    first = next(iter(each.values()))
    out = Comparison(base, scenario, kinds=first.kinds, values=first.values, only_one=first.only_one, told=told)
    for part in ("summaries", "models"):
        for name in getattr(first, part):
            frames = [tables[name] for c in each.values() if name in (tables := getattr(c, part))]
            getattr(out, part)[name] = mean_of(frames, zero=first.kinds.get(name) != "python")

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


# --------------------------------------------------------------------------- summaries
def _recomputed(side: Results, households: set[int]) -> dict[str, pl.DataFrame]:
    """The run's summaries worked out again without these households."""
    from .parallel.combine import needed
    from .project import Project
    from .world.links import end_households, partitioned_entities

    if not side.meta.get("saved_run", True):
        raise SpecError(
            f"{side.folder} was run with save: {{state: false}}, so its summaries cannot be worked out again "
            f"without the {len(households)} households a run skipped; run it again with --option save.state=true"
        )
    from .settings.project_decl import ProjectDecl

    decl = ProjectDecl.load(
        runs.project_of(side.folder, side.meta),
        side.folder / runs.CONFIG,
        flow=side.meta.get("flow"),
        scenario=side.meta.get("scenario"),
    )
    declarations = decl.declarations(side.meta["packages"])
    only = needed(declarations, side.meta["packages"])
    for entity in partitioned_entities(declarations):  # their keys and links, to find what belongs to a household
        only.setdefault(entity, set())
    project = Project._load(side.folder, only=only)
    end_households(project.world, households)
    return {name: df for tables in project._summaries_by_package().values() for name, df in tables.items()}


def _biggest(name: str, df: pl.DataFrame, value: str | None = None) -> tuple[float, str, dict, str] | None:
    """The row of a summary that changed most, for the printed table: (how much, label, the row, its value's prefix).
    value: the column to show (a share, or the stat: of a summary; None: share, sum, mean or count, whichever it has).
    The row is the one with the largest change; summaries are ranked by that change over the summary's whole
    base (all its rows), so a few trips moving between small groups do not come first. None when nothing changed."""
    if not values_of(df):
        return None
    value, keys = value_of(df, value), keys_of(df)
    b, s, c = (np.nan_to_num(df[f"{value}_{e}"].to_numpy().astype(float)) for e in ("base", "scenario", "change"))
    if not len(c) or np.abs(c).max() <= 1e-12:
        return None
    i = int(np.abs(c).argmax())
    whole = np.abs(b).sum()
    size = abs(c[i]) / whole if whole else np.inf
    where = ", ".join(str(df[k][i]) for k in keys)
    if len(where) > 32:
        where = where[:31] + "…"
    label = f"{name}{f' [{where}]' if where else ''}{'' if value == name else f' {value}'}"
    return float(size), label, df.row(i, named=True), f"{value}_"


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


def _cells(base, scenario, change) -> tuple[str, str, str]:
    def number(x) -> str:
        if x is None or (isinstance(x, float) and np.isnan(x)):
            return "-"
        x = float(x)
        if x == int(x) and abs(x) < 1e15:
            return f"{int(x):,}"
        return f"{x:,.1f}" if abs(x) >= 100 else f"{x:.4g}"

    if change is None or base is None or scenario is None:
        return number(base), number(scenario), "-"
    pct = f" ({change / base:+.1%})" if base and change else ""
    sign = "+" if change > 0 else ""
    return number(base), number(scenario), f"{sign}{number(change)}{pct}"


def _range(base: float | None, low: float | None, high: float | None) -> str:
    """The range of a change, in percent of the base when there is one; ? when the change may be zero."""
    if low is None or high is None or low == high == 0:  # no range, or the same in every seed
        return "-  "
    ends = [f"{x / base:+.1%}" for x in (low, high)] if base else [f"{x:+.4g}" for x in (low, high)]
    unsure = low <= 0 <= high
    return f"{ends[0]} to {ends[1]}{' ?' if unsure else '  '}"
