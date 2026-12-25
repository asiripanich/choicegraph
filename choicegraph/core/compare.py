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
A Python summary is matched on its text columns or, with none, on a first column of whole numbers that has no
repeats (a zone's id). A row that only one run has counts 0 in the other (an empty group), except in a Python
summary, where it is left empty.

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
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ..errors import SpecError
from .saved import runs, seeds
from .settings import scenarios
from .settings.extends import Layer
from .world.layout import Layout

if TYPE_CHECKING:
    from .settings.scenarios import Scenario

FOLDER = "compare"
SHOWN = 6  # edits that one line names
MANY = 24  # a table with more rows is by zone or the like: its rows are in the CSV, not in the printed table
ROWS = 8  # rows of a mode share that the printed table shows
ZERO_WHEN_MISSING = {"count", "sum", "share"}  # what a group that one run has no rows of holds in it


@dataclass
class Side:
    """One of the two runs."""

    folder: Path
    meta: dict

    @property
    def name(self) -> str:
        return str(self.meta.get("name") or self.folder.name)

    def skipped(self) -> set[int]:
        path = Layout(self.folder).skipped
        if not path.exists():
            return set()
        return set(pl.read_parquet(path, columns=["household"])["household"].to_list())


@dataclass
class Comparison:
    base: Side
    scenario: Side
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

    def write(self, folder: Path) -> Path:
        """Write the tables to folder (what was there goes first)."""
        if folder.exists():
            shutil.rmtree(folder)
        (folder / "summaries").mkdir(parents=True)
        for name, df in self.summaries.items():
            df.write_csv(folder / "summaries" / f"{name}.csv")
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
        }
        (folder / "compare.json").write_text(json.dumps(about, indent=1))
        return folder

    def lines(self, top: int = 6) -> list[str]:
        """The short table `choicegraph compare` prints: the totals, each small table of counts or shares by one
        column (trips by mode), then the other summaries that changed most. Tables by zone are only counted."""
        rows: list[tuple[str, ...]] = []
        if self.totals is not None:
            for r in self.totals.iter_rows(named=True):
                if r["measure"] == "households skipped" and not (r["base"] or r["scenario"]):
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
            df, value = self.summaries[name], _value(self.summaries[name], self.values.get(name))
            key = _keys_of(df)[0]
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
        df, keys = self.summaries[name], _keys_of(self.summaries[name])
        numbered = len(keys) == 1 and df[keys[0]].dtype.is_integer() and self.kinds.get(name) == "python"
        return df.height > MANY or numbered

    def _shares(self) -> list[str]:
        """The summaries by one column of names with few rows: shares first, then those that changed most."""

        def moved(name: str) -> float:
            value = _value(self.summaries[name], self.values.get(name))
            return float(self.summaries[name][f"{value}_change"].abs().sum() or 0) / self._whole(name, value)

        out = []
        for name, df in self.summaries.items():
            keys = _keys_of(df)
            if len(keys) == 1 and 1 < df.height <= MANY and not df[keys[0]].dtype.is_numeric():
                out.append(name)
        return sorted(out, key=lambda n: (self.kinds.get(n) != "share_of", -moved(n), n))

    def _whole(self, name: str, value: str) -> float:
        return float(self.summaries[name][f"{value}_base"].abs().sum() or 0) or 1.0


def _sample(meta: dict) -> dict[str, float]:
    """table -> the share of its rows the run kept, for the tables it sampled."""
    return {t: float(rate) for t, rate in (meta.get("sample_rates") or {}).items() if rate != 1}


def _share(sample: dict[str, float], table: str) -> str:
    return f"{100 * sample[table]:.3g}% of {table}" if table in sample else f"all {table}"


class OtherPeople(SpecError):
    """The two runs are of different households or random draws; `why` is the sentence that says so."""

    def __init__(self, why: str) -> None:
        super().__init__(f"{why}: run both on the same households and seed, or compare them with --anyway")
        self.why = why


def other_people(a: Side, b: Side) -> str:
    """Why the runs' choices differ whatever the scenario does ('' when they are of the same people with the same
    random draws): another sample, or another seed."""
    was, now = _sample(a.meta), _sample(b.meta)
    tables = sorted(t for t in {*was, *now} if was.get(t) != now.get(t))
    if tables:
        return (
            f"{a.name} ran {', '.join(_share(was, t) for t in tables)} and {b.name} "
            f"{', '.join(_share(now, t) for t in tables)}, so the change between them is mostly the sample's"
        )
    if a.meta.get("seed") != b.meta.get("seed"):
        return (
            f"{a.name} ran with seed {a.meta.get('seed')} and {b.name} with seed {b.meta.get('seed')}, so part of the "
            f"change between them is the random draws'"
        )
    return ""


def told_differently(a: Side, b: Side) -> list[str]:
    """The flow, packages, mode and options that the runs do not share, but for the options the scenario itself sets."""
    out = []
    for what in ("flow", "packages"):
        if a.meta.get(what) != b.meta.get(what):
            out.append(f"{what}: {a.name} {a.meta.get(what)}, {b.name} {b.meta.get(what)}")
    modes = [(s.meta.get("state") or {}).get("mode", "micro") for s in (a, b)]
    if modes[0] != modes[1]:
        out.append(f"mode: {a.name} {modes[0]}, {b.name} {modes[1]}")
    was, now = (s.meta.get("options") or {} for s in (a, b))
    sources = [s.meta.get("option_sources") or {} for s in (a, b)]
    for k in sorted({*was, *now}):
        by_scenario = any(str(source.get(k, "")).startswith("scenarios/") for source in sources)
        if was.get(k) != now.get(k) and not by_scenario:
            out.append(f"option {k}: {a.name} {was.get(k)}, {b.name} {now.get(k)}")
    edits = edited_between(a, b)
    if edits:
        more = f" and {len(edits) - SHOWN} more" if len(edits) > SHOWN else ""
        out.append(f"the project was edited between the two runs: {', '.join(edits[:SHOWN])}{more}")
    made = [str(s.meta.get("choicegraph")) for s in (a, b)]
    if made[0] != made[1]:
        out.append(f"choicegraph: {a.name} {made[0]}, {b.name} {made[1]}")
    return out


def edited_between(a: Side, b: Side) -> list[str]:
    """What the two runs read that is not the same and that no scenario changes: files, constants, the settings of a
    step and those of the whole run, from the record each run keeps (core.saved.resume). The data itself is not in
    it."""
    was, now = (s.meta.get("state") or {} for s in (a, b))
    if "project" not in was or "project" not in now:
        return []  # a run from before these were kept
    own = [s for s in (_scenario(a), _scenario(b)) if s is not None]
    rows = {model for s in own for model in s.coefficients}
    out: list[str] = []
    for step in [k for k in was["reads"] if k in now["reads"]]:
        # by name: the scenario's project may read its own copy of a file
        x, y = ({Path(f).name: digest for f, digest in side["reads"][step].items()} for side in (was, now))
        by_scenario = step.partition(".")[2] in rows  # its coefficients, and those of the models it reads
        out += [f for f in _unlike(x, y) if not (by_scenario and f.endswith(".csv"))]
        if was["settings"].get(step) != now["settings"].get(step):
            out.append(f"the settings of {step}")
    out += ["/".join(Path(f).parts[-2:]) for f in _unlike(was["declared"], now["declared"])]
    mine = {name for s in own for name in s.constants}
    x, y = (_constants(side) for side in (was, now))
    out += [f"c.{n}" for n in _unlike(x, y) if n in x and n in y and n not in mine]
    # an option, the sample and the seed have a line of their own
    said = {"seed", *(k for s in (a, b) for k in s.meta.get("options") or {})}
    said |= {f"inputs: {table}" for s in own for table in s.inputs} | {"skims:" for s in own if s.skims is not None}
    out += [k for k in _unlike(was["project"], now["project"]) if k not in said]
    return list(dict.fromkeys(out))


def _unlike(x: dict, y: dict) -> list:
    return [k for k in {**x, **y} if x.get(k) != y.get(k)]


def _constants(state: dict) -> dict[str, str]:
    """name -> a hash of its value, of every constant the run read."""
    kept = state["constants"]
    return {**kept["declared"], **{n: digest for read in kept["steps"].values() for n, digest in read.items()}}


def _scenario(side: Side) -> Scenario | None:
    """The scenario a run ran, as its own config/ has it; None for a base run."""
    name = side.meta.get("scenario")
    return scenarios.read([Layer(side.folder / runs.CONFIG)], name) if name else None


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
    sides = []
    for folder in (base, scenario):
        meta = runs.read(folder)
        if meta.get("status") != "finished":
            raise SpecError(f"{folder}: the run is {meta.get('status', 'not finished')}; compare reads finished runs")
        sides.append(Side(Path(folder), meta))
    a, b = sides
    if a.folder.resolve() == b.folder.resolve():
        raise SpecError(f"{a.folder} is the run itself; give --base another run")
    other = other_people(a, b)
    if other and not anyway:
        raise OtherPeople(other)
    out = Comparison(a, b, told=[*([other] if other else []), *told_differently(a, b)])
    skipped = {a.name: a.skipped(), b.name: b.skipped()}
    left_out = set().union(*skipped.values())
    out.left_out = {name: len(ids) for name, ids in skipped.items()}
    tables = (_recomputed(a, left_out), _recomputed(b, left_out)) if left_out else (_written(a), _written(b))
    decls = (_summaries(a), _summaries(b))
    for name in sorted(set(tables[0]) | set(tables[1])):
        if name not in tables[0] or name not in tables[1]:
            out.only_one.append(name)
            continue
        summary = decls[1].get(name) or decls[0].get(name)
        kind = summary.kind if summary is not None else "python"
        keys = _keys(summary, tables[0][name], tables[1][name])
        out.summaries[name] = side_by_side(tables[0][name], tables[1][name], keys, zero=kind != "python")
        out.kinds[name] = kind
        out.values[name] = None if summary is None or kind == "python" else (summary.stat or "share")
    out.trips = _trips(a, b)
    out.roads = _roads(a, b)
    out.transit = _transit(a, b)
    out.costs = _costs(a, b)
    out.totals = _totals(out)
    return out


def _totals(c: Comparison) -> pl.DataFrame:
    """measure, base, scenario, change: what each run cost, the roads' and the transit lines' totals, the trips in
    the matrices, and each summary of one row."""
    parts = []
    if c.costs is not None:
        parts.append(c.costs)
    if c.roads is not None:
        parts.append(c.roads.filter(pl.col("period") == "all").with_columns(pl.col("measure").str.replace("_", " ")))
    if c.transit is not None:
        whole = c.transit.filter((pl.col("period") == "all") & (pl.col("type") == "all"))
        parts.append(whole.with_columns(measure=pl.lit("transit ") + pl.col("measure").str.replace("_", " ")))
    if c.trips is not None and c.trips.height:
        parts.append(
            c.trips.select(pl.lit("trips in the matrices").alias("measure"), pl.col("base", "scenario", "change").sum())
        )
    for name, df in c.summaries.items():
        if df.height == 1:
            v = _value(df, c.values.get(name))
            ends = [pl.col(f"{v}_{e}").alias(e) for e in ("base", "scenario", "change")]
            parts.append(df.select(pl.lit(name).alias("measure"), *ends))
    return pl.concat([p.select("measure", "base", "scenario", "change") for p in parts])


# --------------------------------------------------------------------------- several seeds
def _over_seeds(scenario: Path, base: Path, anyway: bool) -> Comparison:
    """The runs of two folders of seeds, paired seed by seed: the mean of each value, and the range of its change."""
    both, left = seeds.pairs(scenario, base)
    each = {k: _one(ours, theirs, anyway) for k, (ours, theirs) in both.items()}
    first = next(iter(each.values()))
    a, b = (Side(folder, {"name": folder.name}) for folder in (base, scenario))
    out = Comparison(a, b, kinds=first.kinds, values=first.values, only_one=first.only_one)
    told = [line.replace(f"/{seeds.PREFIX}{k}", "") for k, c in each.items() for line in c.told]
    out.told = [*left, *dict.fromkeys(told)]
    for c in each.values():
        for side, name in ((c.base, base.name), (c.scenario, scenario.name)):
            out.left_out[name] = out.left_out.get(name, 0) + c.left_out[side.name]
    for name, kind in first.kinds.items():
        frames = [c.summaries[name] for c in each.values() if name in c.summaries]
        out.summaries[name] = mean_of(frames, zero=kind != "python")

    def table(part: Callable[[Comparison], pl.DataFrame | None]) -> pl.DataFrame | None:
        frames = [df for c in each.values() if (df := part(c)) is not None]
        return mean_of(frames) if frames else None

    out.trips = table(lambda c: c.trips)
    out.roads = table(lambda c: c.roads)
    out.transit = table(lambda c: c.transit)
    out.costs = table(lambda c: c.costs)
    out.totals = table(lambda c: c.totals)
    out.by_seed = {k: c.totals for k, c in each.items() if c.totals is not None}
    return out


def mean_of(frames: list[pl.DataFrame], *, zero: bool = False) -> pl.DataFrame:
    """One side by side table from the same table of each seed: the mean of every value, and after each change the
    range it lies in (core.saved.seeds.interval). zero: a group that a seed has no rows of counts 0 in that seed."""
    keys = _keys_of(frames[0])
    positional = not keys
    if positional:
        frames, keys = [df.with_row_index("__row") for df in frames], ["__row"]
    values = list(dict.fromkeys(v for df in frames for v in _values_of(df)))
    rows = pl.concat([df.with_columns(__seed=pl.lit(k)) for k, df in enumerate(frames)], how="diagonal_relaxed")
    groups = rows.select(keys).unique(maintain_order=True).with_row_index("__order")
    grid = groups.join(pl.DataFrame({"__seed": range(len(frames))}, schema={"__seed": pl.Int32}), how="cross")
    full = grid.join(rows, on=[*keys, "__seed"], how="left", nulls_equal=True, maintain_order="left")
    aggs: list[pl.Expr] = []
    columns: list[str] = []
    for v in values:
        named = {e: f"{v}{e}" for e in ("base", "scenario", "change", "low", "high")}
        three = [named[e] for e in ("base", "scenario", "change")]
        if zero and v.removesuffix("_") in ZERO_WHEN_MISSING:
            full = full.with_columns(pl.col(three).fill_null(0.0))
        low, high = seeds.interval(named["change"])
        aggs += [pl.col(three).mean(), low.alias(named["low"]), high.alias(named["high"])]
        columns += named.values()
    out = full.group_by("__order", *keys, maintain_order=True).agg(aggs)
    return out.select(*([] if positional else keys), *columns)


# --------------------------------------------------------------------------- summaries
def _summaries(side: Side) -> dict:
    """The summaries the run declared, by name, as its own config/ has them (empty when it cannot be read)."""
    from .settings.project_decl import ProjectDecl

    try:
        config = side.folder / runs.CONFIG
        decl = ProjectDecl.load(
            runs.project_of(side.folder, side.meta),
            config if config.is_dir() else None,
            flow=side.meta.get("flow"),
            scenario=side.meta.get("scenario"),
        )
        packages = decl.declarations(side.meta.get("packages")).packages
    except (SpecError, OSError):
        return {}
    return {s.name: s for p in side.meta.get("packages") or packages for s in packages[p].summaries.values()}


def _written(side: Side) -> dict[str, pl.DataFrame]:
    """The summaries the run wrote: outputs/<package>/summaries/<name>.csv."""
    out: dict[str, pl.DataFrame] = {}
    for path in sorted((side.folder / "outputs").glob("*/summaries/*.csv")):
        out.setdefault(path.stem, pl.read_csv(path, infer_schema_length=None))
    return out


def _recomputed(side: Side, households: set[int]) -> dict[str, pl.DataFrame]:
    """The run's summaries worked out again without these households."""
    from .parallel.combine import needed
    from .project import Project
    from .world.links import end_households, partitioned_entities

    if not side.meta.get("saved_run", True):
        raise SpecError(
            f"{side.folder} was run with save: {{state: false}}, so its summaries cannot be worked out again "
            f"without the {len(households)} households a run skipped; run it again saving the run"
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


def _keys(summary, base: pl.DataFrame, scenario: pl.DataFrame) -> list[str]:
    """The columns a summary's rows are matched on (see the module)."""
    if summary is not None and summary.kind == "share_of":
        return [*summary.by, summary.share_of]
    if summary is not None and summary.kind == "stat":
        return list(summary.by)
    if summary is not None and summary.kind == "bins":
        return [*summary.by, "lo", "hi"]
    text = [c for c in base.columns if not base[c].dtype.is_numeric()]
    if text:
        return text
    first = base.columns[0] if base.width > 1 else None
    if (
        first is not None
        and first in scenario.columns
        and all(df[first].dtype.is_integer() and df[first].n_unique() == df.height for df in (base, scenario))
    ):
        return [first]
    return []


def side_by_side(base: pl.DataFrame, scenario: pl.DataFrame, keys: list[str], *, zero: bool = True) -> pl.DataFrame:
    """One table: the key columns, then <value>_base, <value>_scenario and <value>_change for each other column.
    With no keys the rows are matched in order. zero: a row only one table has counts 0 in the other."""
    positional = not keys
    if positional:
        base, scenario = (df.with_row_index("__row") for df in (base, scenario))
        keys = ["__row"]
    scenario = scenario.with_columns(
        pl.col(k).cast(base[k].dtype, strict=False) for k in keys if k in scenario.columns and k in base.columns
    )
    values = [c for c in base.columns if c not in keys and base[c].dtype.is_numeric()]
    values += [c for c in scenario.columns if c not in keys and c not in values and scenario[c].dtype.is_numeric()]
    a = base.select(*keys, *(pl.col(v).cast(pl.Float64).alias(f"{v}_base") for v in values if v in base.columns))
    b = scenario.select(
        *keys, *(pl.col(v).cast(pl.Float64).alias(f"{v}_scenario") for v in values if v in scenario.columns)
    )
    out = a.join(b, on=keys, how="full", coalesce=True, nulls_equal=True)
    columns: list[str] = []
    for v in values:
        for end in ("base", "scenario"):
            name = f"{v}_{end}"
            if name not in out.columns:
                out = out.with_columns(pl.lit(None, pl.Float64).alias(name))
            if zero and v in ZERO_WHEN_MISSING:
                out = out.with_columns(pl.col(name).fill_null(0.0))
        out = out.with_columns((pl.col(f"{v}_scenario") - pl.col(f"{v}_base")).alias(f"{v}_change"))
        columns += [f"{v}_base", f"{v}_scenario", f"{v}_change"]
    out = out.sort(keys, nulls_last=True).select(*keys, *columns)
    return out.drop("__row") if positional else out


_ENDS = ("base", "scenario", "change", "low", "high")


def _values_of(df: pl.DataFrame) -> list[str]:
    """What stands before base, scenario and change in the columns of a side by side table: ["count_", "share_"],
    or [""] for a table of one value."""
    return [c[: -len("change")] for c in df.columns if c == "change" or c.endswith("_change")]


def _keys_of(df: pl.DataFrame) -> list[str]:
    values = {f"{v}{e}" for v in _values_of(df) for e in _ENDS}
    return [c for c in df.columns if c not in values]


def _value(df: pl.DataFrame, value: str | None) -> str:
    """The value of a summary that the printed table shows: the one given, else share, sum, mean or count."""
    values = [v.removesuffix("_") for v in _values_of(df)]
    if value in values:
        assert value is not None
        return value
    return next((v for v in ("share", "sum", "mean", "count") if v in values), values[0])


def _biggest(name: str, df: pl.DataFrame, value: str | None = None) -> tuple[float, str, dict, str] | None:
    """The row of a summary that changed most, for the printed table: (how much, label, the row, its value's prefix).
    value: the column to show (a share, or the stat: of a summary; None: share, sum, mean or count, whichever it has).
    The row is the one with the largest change; summaries are ranked by that change over the summary's whole
    base (all its rows), so a few trips moving between small groups do not come first. None when nothing changed."""
    if not _values_of(df):
        return None
    value, keys = _value(df, value), _keys_of(df)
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
def _matrix_totals(folder: Path) -> dict[tuple[str, str], float]:
    """The total of every matrix in the .omx files the packages wrote: (file, matrix) -> total."""
    files = sorted((folder / "outputs").glob("*/*.omx"))
    if not files:
        return {}
    import h5py

    out = {}
    for path in files:
        with h5py.File(path, "r") as f:
            for name, data in f["data"].items():
                out[(f"{path.parent.name}/{path.name}", name)] = float(np.nansum(data[()]))
    return out


def _trips(a: Side, b: Side) -> pl.DataFrame | None:
    base, scen = _matrix_totals(a.folder), _matrix_totals(b.folder)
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


def road_totals(folder: Path) -> pl.DataFrame | None:
    """Vehicle distance and vehicle hours by period (and over all of them, period "all") from the links.parquet
    the road assignment wrote: volume times distance, and volume times time (minutes) over 60."""
    files = sorted((folder / "outputs").glob("*/links.parquet"))
    if not files:
        return None
    links = pl.concat([pl.read_parquet(p) for p in files], how="diagonal_relaxed")
    measures = {"vehicle_hours": pl.col("volume") * pl.col("time") / 60}
    if "distance" in links.columns:
        measures = {"vehicle_distance": pl.col("volume") * pl.col("distance"), **measures}
    by = links.group_by("period", maintain_order=True).agg(**{k: v.sum() for k, v in measures.items()})
    total = by.select(pl.lit("all").alias("period"), pl.exclude("period").sum())
    wide = pl.concat([by, total])
    return wide.unpivot(index="period", variable_name="measure", value_name="value")


def _roads(a: Side, b: Side) -> pl.DataFrame | None:
    base, scen = road_totals(a.folder), road_totals(b.folder)
    if base is None and scen is None:
        return None
    empty = pl.DataFrame(schema={"period": pl.String, "measure": pl.String, "value": pl.Float64})
    joined = (base if base is not None else empty).join(
        scen if scen is not None else empty, on=["period", "measure"], how="full", coalesce=True, maintain_order="left"
    )
    joined = joined.rename({"value": "base", "value_right": "scenario"})
    return joined.select("measure", "period", "base", "scenario", change=pl.col("scenario") - pl.col("base"))


def transit_totals(folder: Path) -> pl.DataFrame | None:
    """Boardings, passenger hours (load times minutes over 60) and passenger distance (load times distance) by
    period and line type, and over all of them ("all"), from the transit.parquet the transit assignment wrote."""
    files = sorted((folder / "outputs").glob("*/transit.parquet"))
    if not files:
        return None
    pieces = pl.concat([pl.read_parquet(p) for p in files], how="diagonal_relaxed")
    measures = {"boardings": pl.col("boardings"), "passenger_hours": pl.col("load") * pl.col("minutes") / 60}
    if "distance" in pieces.columns:
        measures["passenger_distance"] = pl.col("load") * pl.col("distance")
    sums = [v.sum().alias(k) for k, v in measures.items()]
    by = pieces.group_by("period", "type", maintain_order=True).agg(sums)
    wide = pl.concat(
        [
            by,
            pieces.group_by("period", maintain_order=True)
            .agg(sums)
            .select("period", pl.lit("all").alias("type"), *measures),
            pieces.group_by("type", maintain_order=True)
            .agg(sums)
            .select(pl.lit("all").alias("period"), "type", *measures),
            pieces.select(pl.lit("all").alias("period"), pl.lit("all").alias("type"), *sums),
        ]
    )
    return wide.unpivot(index=["period", "type"], variable_name="measure", value_name="value")


def _transit(a: Side, b: Side) -> pl.DataFrame | None:
    base, scen = transit_totals(a.folder), transit_totals(b.folder)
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


def _passes(side: Side) -> dict[str, float]:
    """How many passes each loop of the run took, from outputs/loop.parquet."""
    path = Layout(side.folder).outputs / "loop.parquet"
    if not path.exists():
        return {}
    log = pl.read_parquet(path, columns=["loop", "iteration"])
    return {
        r["loop"]: float(r["iteration"])
        for r in log.group_by("loop").agg(pl.col("iteration").max()).iter_rows(named=True)
    }


def _costs(a: Side, b: Side) -> pl.DataFrame:
    def numbers(side: Side) -> dict[str, float | None]:
        meta = side.meta
        out = {
            "seconds": meta.get("seconds"),
            "peak memory (GB)": meta.get("peak_gb"),
            "households skipped": (meta.get("skipped") or {}).get("households"),
        }
        out.update({f"loop passes: {loop}": n for loop, n in _passes(side).items()})
        return out

    base, scen = numbers(a), numbers(b)
    rows = list(dict.fromkeys([*base, *scen]))
    df = pl.DataFrame(
        {"measure": rows, "base": [base.get(m) for m in rows], "scenario": [scen.get(m) for m in rows]},
        schema={"measure": pl.String, "base": pl.Float64, "scenario": pl.Float64},
    )
    return df.with_columns(change=pl.col("scenario") - pl.col("base"))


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
