"""models/summaries.yaml: the tables every run reports.

    summaries:
      mode_share:    {from: tours, share_of: tour_mode, within: [income_group]}
      tour_distance: {from: tours, value: distance, bins: [0, 2, 5, 10, .inf]}
      cars_by_mode:  {from: tours, value: cars, by: [tour_mode], stat: mean}
      cbd_inflow:    {python: summaries.cbd_inflow, reads: [tours]}
      cbd_trips:     {python: summaries.cbd_trips, reads: [trips.destination, trips.depart]}
      vmt_per_person: {python: summaries.per_person, summaries: [total_vmt, persons_count]}

Each is worked out from the table at the end of the run (`from:`, optionally filtered by
`where:`), every row counting its weight column, or 1. A Python summary takes
the tables it names under `reads:` and the package's other summaries it names under `summaries:` as its
arguments and returns one table. A table named alone (`tours`) comes with every column; named as
`table.column`, with those columns only (and its key, links and weight), which is all a run in blocks loads of it
(core.parallel.combine_phase).

A run in blocks works the first three kinds out in each block, as sums a block can add to the others' (`partial`), and
puts them together in the combine phase (`merged`), so that the combine phase holds no household table for them. A Python
summary that reads only summaries is worked out from those; one that reads tables gets the whole region's columns.
"""

from __future__ import annotations

import ast
import inspect
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import DataError, SpecError
from . import road_counts, table_formulas as cexpr

if TYPE_CHECKING:
    from .constants import Constants

STATS = ("count", "sum", "mean", "min", "max")
# the keys of each kind, beside description:
KINDS = {
    "share_of": {"from", "where", "share_of", "within"},
    "bins": {"from", "where", "value", "bins", "by"},
    "stat": {"from", "where", "value", "stat", "by"},
    "python": {"python", "reads", "summaries"},
}


@dataclass(frozen=True)
class Summary:
    name: str
    kind: str  # a key of KINDS
    table: str | None = None  # from:
    where: str | None = None
    share_of: str | None = None
    by: tuple[str, ...] = ()  # by:, or a share's within:
    value: str | None = None
    bins: tuple[float, ...] | tuple[float, float] = ()  # edges, or (start, width)
    width: bool = False  # bins: {start:, width:}
    stat: str | None = None
    function: str | None = None  # module.function
    reads: tuple[str, ...] = field(default=())
    summaries: tuple[str, ...] = field(default=())  # a python summary's other summaries, of the same package
    counts: Path | None = None  # of kind road_counts.KIND, which only a calibration makes: the file of traffic counts
    description: str = field(default="", compare=False)  # what the page says of it: two that count alike are the same

    def tables(self) -> list[str]:
        """The tables a python summary takes, in the order of reads:."""
        return list(dict.fromkeys(r.partition(".")[0] for r in self.reads))

    def wanted(self, table: str) -> set[str] | None:
        """The columns of `table` that a python summary reads (None: every column, as when the table is named alone)."""
        columns: set[str] = set()
        for r in self.reads:
            name, _, column = r.partition(".")
            if name == table:
                if not column:
                    return None
                columns.add(column)
        return columns

    def columns(self) -> list[str]:
        """The columns of from: it reads."""
        used = [self.share_of, *self.by]
        for source in (self.where, self.value):
            if source is not None:
                tree = cexpr.parse(source)
                used += sorted(cexpr.names(tree) | cexpr.paths(tree))
        return list(dict.fromkeys(c for c in used if c))


def whole_region(s: Summary, decl, partitioned: frozenset[str]) -> str | None:
    """Why a run in blocks works summary `s` out in the combine phase from every household's rows, or None when it does
    not: when each block adds up its share (`partial`), when it reads only other summaries, or when it reads only
    tables that every block holds whole (zones). decl: the run's Declarations; partitioned: the tables blocks divide."""
    if s.kind == "python":
        held = [t for t in s.tables() if t in partitioned]
        return f"a Python summary that reads {', '.join(held)}" if held else None
    if s.table not in partitioned:
        return None
    seen: set[tuple[str, str]] = set()

    def expression(entity: str, tree) -> str | None:
        if cexpr.skims_used(tree):
            return "it reads skims, which the run's last road assignment may change after the blocks"
        for n in sorted(cexpr.names(tree)):
            why = column(entity, n)
            if why:
                return why
        for path in sorted(cexpr.paths(tree)):
            resolved = decl.resolve_path(entity, path)
            if resolved is not None:
                hops, last = resolved
                why = column(hops[-1].target if hops else entity, last)
                if why:
                    return why
        return None

    def column(entity: str, c: str) -> str | None:
        e = decl.entities.get(entity)
        if (entity, c) in seen or e is None or c not in e.derived:
            return None
        seen.add((entity, c))
        tree = cexpr.parse(e.derived[c], f"{entity}.{c}")
        aggregates = cexpr.aggregates(tree)
        if aggregates and entity not in partitioned:
            return f"{entity}.{c} adds up rows of the whole region"
        why = expression(entity, tree)
        for agg in aggregates:
            assert isinstance(agg.args[0], ast.Name)
            related = decl.rows_of(entity, agg.args[0].id)[1]
            for arg in agg.args[1:]:
                why = why or expression(related, arg)
        return why

    for source in (s.where, s.value):
        if source is not None:
            why = expression(s.table, cexpr.parse(source))
            if why:
                return why
    for c in (s.share_of, *s.by):
        why = column(s.table, c) if c else None
        if why:
            return why
    return None


def merge_files(files: list, origins: dict | None = None) -> dict:
    """A package's models/summaries.yaml files as one: {"summaries": ..., "targets": ...}. files: (path, what it
    holds) of every folder of the package that has one, nearest first. Entries merge by name, the nearest file's
    winning, and `name: null` takes away an entry of a file below (and a summary's target with it), so a project
    adds a summary or a target without copying the file it extends. An empty mapping, `summaries: {}`, takes away
    every summary of the files below (and their targets); `targets: {}` every target.
    origins: filled with (key, name) -> the files that hold the entry, from the farthest to the one that wins."""
    merged: dict = {"summaries": {}, "targets": {}}
    found: dict = {} if origins is None else origins
    for path, raw in reversed(files):
        if not isinstance(raw, dict) or set(raw) - set(merged):
            raise SpecError(f"{path}: holds summaries: and, for the summaries that have one, targets:")
        for key in merged:
            body = raw.get(key)
            if body == {}:  # written empty, not left out: none of the files below
                for gone in ("summaries", "targets") if key == "summaries" else (key,):
                    merged[gone].clear()
                    for k in [k for k in found if k[0] == gone]:
                        del found[k]
            body = body or {}
            if not isinstance(body, dict):
                raise SpecError(f"{path}: {key}: maps each name to its settings")
            for name, entry in body.items():
                if entry is None:
                    merged[key].pop(str(name), None)
                    found.pop((key, str(name)), None)
                    if key == "summaries":
                        merged["targets"].pop(str(name), None)
                        found.pop(("targets", str(name)), None)
                else:
                    merged[key][str(name)] = entry
                    found.setdefault((key, str(name)), []).append(path)
    return merged


def parse_summaries(raw, where: str) -> dict[str, Summary]:
    if not isinstance(raw, dict) or set(raw) - {"summaries", "targets"}:
        raise SpecError(f"{where}: holds summaries: and, for the summaries that have one, targets:")
    body = raw.get("summaries") or {}
    if not isinstance(body, dict):
        raise SpecError(f"{where}: summaries: maps each summary's name to its settings")
    out = {}
    for name, s in body.items():
        parsed = _parse(str(name), s, f"{where}: summaries.{name}")
        out[str(name)] = replace(parsed, description=" ".join(str(s.get("description") or "").split()))
    return out


def _parse(name: str, s, where: str) -> Summary:
    if not name.replace("_", "").isalnum():
        raise SpecError(f"{where}: the name is a file name, so use letters, digits and _")
    if not isinstance(s, dict):
        raise SpecError(f"{where}: must be a mapping, such as {{from: tours, share_of: tour_mode}}")
    found = [k for k in KINDS if k in s]
    if len(found) != 1:
        raise SpecError(f"{where}: needs exactly one of share_of:, bins:, stat: or python:")
    kind = found[0]
    unknown = set(s) - KINDS[kind] - {"description"}
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}; with {kind}: it takes {sorted(KINDS[kind])}")
    if kind == "python":
        reads = tuple(str(t) for t in _list(s.get("reads")))
        given = tuple(str(t) for t in _list(s.get("summaries")))
        if "." not in str(s["python"]) or not (reads or given):
            raise SpecError(
                f"{where}: needs python: module.function, and reads: the tables it takes or summaries: the summaries it takes"
            )
        if name in given:
            raise SpecError(f"{where}: summaries: names {name} itself")
        return Summary(name, kind, function=str(s["python"]), reads=reads, summaries=given)
    if not isinstance(s.get("from"), str):
        raise SpecError(f"{where}: needs from:, the table it summarizes")
    for key in ("where", "value"):
        if s.get(key) is not None:
            if counts := cexpr.aggregates(cexpr.parse(str(s[key]), f"{where}.{key}")):
                raise SpecError(
                    f"{where}: {key}: cannot count or sum other rows: {ast.unparse(counts[0])!r}; make it a derived column of "
                    f"{s['from']} in entities.yaml and name that here"
                )
    base = {
        "table": s["from"],
        "where": None if s.get("where") is None else str(s["where"]),
        "value": None if s.get("value") is None else str(s["value"]),
        "by": tuple(str(c) for c in _list(s.get("within" if kind == "share_of" else "by"))),
    }
    if kind == "share_of":
        return Summary(name, kind, share_of=str(s["share_of"]), **base)
    if kind == "stat":
        stat = s["stat"]
        if stat not in STATS:
            raise SpecError(f"{where}: stat: is one of {', '.join(STATS)}; got {stat!r}")
        if (base["value"] is None) != (stat == "count"):
            raise SpecError(f"{where}: stat: {stat} {'takes no' if stat == 'count' else 'needs'} value:")
        return Summary(name, kind, stat=stat, **base)
    if base["value"] is None:
        raise SpecError(f"{where}: bins: needs value:, what is counted in them")
    bins = s["bins"]
    if isinstance(bins, dict):
        if set(bins) != {"start", "width"} or not all(_number(v) for v in bins.values()) or bins["width"] <= 0:
            raise SpecError(f"{where}: bins: is a list of edges, or {{start: 0, width: 0.25}}")
        return Summary(name, kind, bins=(float(bins["start"]), float(bins["width"])), width=True, **base)
    if (
        not isinstance(bins, list)
        or len(bins) < 2
        or not all(_number(v) for v in bins)
        or any(b <= a for a, b in zip(bins, bins[1:]))
    ):
        raise SpecError(f"{where}: bins: is a list of two or more edges, each above the one before")
    return Summary(name, kind, bins=tuple(float(v) for v in bins), **base)


def _list(v) -> list:
    if v is None:
        return []
    return [v] if isinstance(v, str) else list(v)


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def compute(
    s: Summary,
    package,
    table,
    skims=None,
    done: dict[str, pl.DataFrame] | None = None,
    constants: "Constants | None" = None,
) -> pl.DataFrame:
    """One summary. `table(s, name)` gives table `name` as `s` reads it (of a summary of traffic counts: what the road assignment
    wrote); `done` holds the package's summaries worked out before it, which
    a python summary's summaries: names (compute_all orders them)."""
    where = f"{package.name}.summaries.{s.name}"
    if s.kind == "python":
        fn = package.function(s.function)
        params = list(inspect.signature(fn).parameters)
        unread = [p for p in params if p not in s.tables() and p not in s.summaries]
        if unread:
            raise SpecError(f"{where}: {s.function} takes {unread}, which are not under reads: or summaries:")
        given = done or {}
        out = fn(**{p: given[p] if p in s.summaries else table(s, p) for p in params})
        if not isinstance(out, pl.DataFrame):
            raise SpecError(f"{where}: {s.function} must return one table (a polars DataFrame)")
        return out
    if s.counts is not None:
        return road_counts.modelled(s.counts, s.by, table(s, road_counts.VOLUME), where)
    df, by = counted_rows(s, table(s, s.table), skims, where, constants)
    if s.kind == "share_of":
        keys = [*by, str(s.share_of)]
        return _shares(df.group_by(keys).agg(count=pl.col("__w").sum()), keys, by)
    if s.kind == "stat":
        return _stat(s, df.group_by(by).agg(**_sums(s)) if by else df.select(**_sums(s)), by)
    return _histogram(s, _binned(s, df, by, where), by)


def compute_all(
    package,
    table,
    skims=None,
    merged: dict[str, pl.DataFrame] | None = None,
    constants: "Constants | None" = None,
    only: tuple[str, ...] | None = None,
) -> dict[str, pl.DataFrame]:
    """Every summary of the package (only: these), in its file's order, each python summary after the summaries it takes.
    merged: summaries already worked out (from the blocks' sums, core.parallel.combine_phase), which are not worked out
    again."""
    done: dict[str, pl.DataFrame] = dict(merged or {})
    summaries = package.summaries

    def one(name: str, path: tuple[str, ...]) -> pl.DataFrame:
        if name in done:
            return done[name]
        if name in path:
            raise SpecError(f"{package.name}.summaries: {' -> '.join((*path, name))} goes round in a circle")
        s = summaries.get(name)
        if s is None:
            raise SpecError(
                f"{package.name}.summaries.{path[-1]}: summaries: names {name!r}, which the package does not have"
            )
        for other in s.summaries:
            one(other, (*path, name))
        done[name] = compute(s, package, table, skims, done, constants)
        return done[name]

    names = tuple(summaries) if only is None else only
    for name in names:
        one(name, ())
    return {name: done[name] for name in names}


def partial(
    s: Summary, df: pl.DataFrame, skims=None, where: str = "", constants: "Constants | None" = None
) -> pl.DataFrame:
    """What one block adds to a summary of the first three kinds, from its own rows of `from:`: weighted counts and sums
    by group (a mean as its sum and count, a histogram's values by bin, its largest value beside them). `merged` puts
    the blocks' tables together into what compute gives for all the rows."""
    rows, by = counted_rows(s, df, skims, where or s.name, constants)
    if s.kind == "share_of":
        return rows.group_by([*by, s.share_of]).agg(count=pl.col("__w").sum())
    if s.kind == "stat":
        return rows.group_by(by).agg(**_sums(s)) if by else rows.select(**_sums(s))
    return _binned(s, rows, by, where or s.name)


def merged(s: Summary, parts: list[pl.DataFrame]) -> pl.DataFrame:
    """The summary of all the blocks' rows, from each block's `partial`. Counts are added; a sum, a mean and a share are
    worked out from the added sums, so they equal compute's up to the order floats are added in."""
    df = pl.concat(parts, how="vertical_relaxed")
    by = list(s.by)
    if s.kind == "share_of":
        keys = [*by, str(s.share_of)]
        return _shares(df.group_by(keys).agg(count=pl.col("count").sum()), keys, by)
    if s.kind == "stat":
        add = {
            c: getattr(pl.col(c), "min" if c == "min" else "max" if c == "max" else "sum")()
            for c in df.columns
            if c not in by
        }
        return _stat(s, df.group_by(by).agg(**add) if by else df.select(**add), by)
    return _histogram(s, df, by)


def counted_rows(
    s: Summary, df: pl.DataFrame, skims, where: str, constants: "Constants | None"
) -> tuple[pl.DataFrame, list[str]]:
    """The rows of `from:` the summary counts: `__w` their weight, `__v` the value (where it is a number)."""
    missing = [c for c in s.columns() if c not in df.columns]
    if missing:
        raise DataError(f"{where}: {s.table} has no column {', '.join(map(repr, missing))}")
    weight = pl.col("weight").cast(pl.Float64) if "weight" in df.columns else pl.lit(1.0)
    df = df.with_columns(weight.alias("__w"))
    if s.where is not None:
        df = df.filter(cexpr.condition(cexpr.parse(s.where), skims, df.schema, constants))
    if s.value is not None:
        value = cexpr.to_polars(cexpr.parse(s.value), skims, df.schema, constants).cast(pl.Float64)
        df = df.with_columns(value.alias("__v")).filter(pl.col("__v").is_not_null() & pl.col("__v").is_not_nan())
    return df, list(s.by)


def _shares(counts: pl.DataFrame, keys: list[str], by: list[str]) -> pl.DataFrame:
    out = counts.sort(keys)
    total = pl.col("count").sum().over(by) if by else pl.col("count").sum()
    return out.with_columns(share=pl.col("count") / total)


def _sums(s: Summary) -> dict[str, pl.Expr]:
    """A stat's sums over a group's rows: its weight, and what its stat: needs (a mean: the weighted sum)."""
    v, w = pl.col("__v"), pl.col("__w")
    out = {"count": w.sum()}
    if s.stat in ("sum", "mean"):
        out["sum"] = (v * w).sum()
    elif s.stat in ("min", "max"):
        out[str(s.stat)] = getattr(v.filter(w > 0), str(s.stat))()
    return out


def _stat(s: Summary, sums: pl.DataFrame, by: list[str]) -> pl.DataFrame:
    """A stat's table from its sums: by, count and the stat."""
    if s.stat == "mean":
        sums = sums.with_columns(mean=pl.col("sum") / pl.col("count")).drop("sum")
    elif s.stat == "count":
        sums = sums.select(*by, "count")
    return sums.sort(by) if by else sums


def _edges(s: Summary, top: float | None) -> np.ndarray:
    """A histogram's bin edges; equal bins (width:) reach `top`, the largest value (None: no values)."""
    if not s.width:
        return np.asarray(s.bins)
    start, width = s.bins
    return start + width * np.arange(int(equal_bins(s, start if top is None else top)) + 1)


def equal_bins(s: Summary, value: float | np.ndarray) -> np.ndarray:
    """How many equal bins (width:) it takes to reach the value, or each of them: at least one."""
    start, width = s.bins
    return np.maximum(np.ceil((np.maximum(value, start) - start) / width - 1e-9), 1).astype(np.int64)


def edges_named(s: Summary, numbers: np.ndarray) -> np.ndarray:
    """The edges of equal bins (width:) that these numbers name, as `_edges` has them: 0.3, as a person writes it, is
    0.30000000000000004, three times 0.1. A number that names none stays as it is."""
    start, width = s.bins
    near = start + width * np.rint((numbers - start) / width)
    return np.where(np.abs(numbers - near) < 1e-6 * width, near, numbers)


def bin_index(s: Summary, v: np.ndarray, where: str) -> np.ndarray:
    """The bin of each value, from 0. Bins hold values in (lo, hi]; the first also holds its lower edge. Equal bins are
    numbered from the edges these values reach, and not cut at the last of them: the bins of several blocks' rows line up."""
    edges = _edges(s, float(v.max()) if len(v) else None)
    outside = (v < edges[0]) | (v > edges[-1] + 1e-9)
    if outside.any():
        raise DataError(
            f"{where}: {int(outside.sum())} values of {s.value!r} are outside the bins, such as "
            f"{v[outside][0]:g}; widen bins: (an edge may be .inf)"
        )
    index = np.searchsorted(edges, v, side="left") - 1
    return np.clip(index, 0, None if s.width else len(edges) - 2)


def _binned(s: Summary, df: pl.DataFrame, by: list[str], where: str) -> pl.DataFrame:
    """Weighted counts by group and bin (`__bin`, see `bin_index`), and the largest value of each (`__max`). `merged` cuts
    equal bins at the edges of all the rows."""
    index = bin_index(s, df["__v"].to_numpy(), where)
    return (
        df.with_columns(pl.Series("__bin", index, dtype=pl.Int64))
        .group_by([*by, "__bin"])
        .agg(count=pl.col("__w").sum(), __max=pl.col("__v").max())
    )


def _histogram(s: Summary, counts: pl.DataFrame, by: list[str]) -> pl.DataFrame:
    """The histogram from the counts by group and bin (one block's or several's): every bin for every group, empty ones
    included, with its edges and share. A value just above the last equal bin's edge (by 1e-9 at most) is in that bin."""
    top = counts.select(pl.col("__max").max()).item()
    edges = _edges(s, None if top is None else float(top))
    counts = (
        counts.with_columns(pl.col("__bin").clip(upper_bound=len(edges) - 2))
        .group_by([*by, "__bin"])
        .agg(pl.col("count").sum())
    )
    bins = pl.DataFrame({"__bin": np.arange(len(edges) - 1), "lo": edges[:-1], "hi": edges[1:]})
    if by:  # every bin for every group, empty ones included
        bins = counts.select(by).unique().join(bins, how="cross")
    out = bins.join(counts, on=[*by, "__bin"], how="left", nulls_equal=True).sort([*by, "__bin"])
    out = out.with_columns(pl.col("count").fill_null(0.0))
    total = pl.col("count").sum().over(by) if by else pl.col("count").sum()
    return out.with_columns(share=pl.col("count") / total).drop("__bin")
