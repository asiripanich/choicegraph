"""models/summaries.yaml: the tables every run reports.

    summaries:
      mode_share:    {from: tours, share_of: tour_mode, within: [income_group]}
      tour_distance: {from: tours, value: distance, bins: [0, 2, 5, 10, .inf]}
      cars_by_mode:  {from: tours, value: cars, by: [tour_mode], stat: mean}
      cbd_inflow:    {python: summaries.cbd_inflow, reads: [tours]}
      cbd_trips:     {python: summaries.cbd_trips, reads: [trips.destination, trips.depart]}

Each is worked out from the table at the end of the run (`from:`, optionally filtered by
`where:`), every row counting its weight column, or 1. A Python summary takes
the tables it names under `reads:` as its arguments and returns one table. A table named alone (`tours`) comes
with every column; named as `table.column`, with those columns only (and its key, links and weight), which is
all a run in blocks loads of it (core.combine).
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field

import numpy as np
import polars as pl

from ..data import DataError
from ..spec import SpecError
from . import expr as cexpr

STATS = ("count", "sum", "mean", "min", "max")
# the keys of each kind, beside description:
KINDS = {
    "share_of": {"from", "where", "share_of", "within"},
    "bins": {"from", "where", "value", "bins", "by"},
    "stat": {"from", "where", "value", "stat", "by"},
    "python": {"python", "reads"},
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


def parse_summaries(raw, where: str) -> dict[str, Summary]:
    if not isinstance(raw, dict) or set(raw) - {"summaries"}:
        raise SpecError(f"{where}: holds one key, summaries:")
    body = raw.get("summaries") or {}
    if not isinstance(body, dict):
        raise SpecError(f"{where}: summaries: maps each summary's name to its settings")
    return {str(n): _parse(str(n), s, f"{where}: summaries.{n}") for n, s in body.items()}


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
        if "." not in str(s["python"]) or not reads:
            raise SpecError(f"{where}: needs python: module.function and reads: the tables it takes")
        return Summary(name, kind, function=str(s["python"]), reads=reads)
    if not isinstance(s.get("from"), str):
        raise SpecError(f"{where}: needs from:, the table it summarizes")
    for key in ("where", "value"):
        if s.get(key) is not None:
            cexpr.parse(str(s[key]), f"{where}.{key}")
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


def compute(s: Summary, package, table, skims=None) -> pl.DataFrame:
    """One summary. `table` gives a table by name."""
    where = f"{package.name}.summaries.{s.name}"
    if s.kind == "python":
        fn = package.function(s.function)
        params = list(inspect.signature(fn).parameters)
        unread = [p for p in params if p not in s.tables()]
        if unread:
            raise SpecError(f"{where}: {s.function} takes {unread}, which are not under reads:")
        out = fn(**{p: table(p) for p in params})
        if not isinstance(out, pl.DataFrame):
            raise SpecError(f"{where}: {s.function} must return one table (a polars DataFrame)")
        return out

    df = table(s.table)
    missing = [c for c in s.columns() if c not in df.columns]
    if missing:
        raise DataError(f"{where}: {s.table} has no column {', '.join(map(repr, missing))}")
    weight = pl.col("weight").cast(pl.Float64) if "weight" in df.columns else pl.lit(1.0)
    df = df.with_columns(weight.alias("__w"))
    if s.where is not None:
        df = df.filter(cexpr.to_polars(cexpr.parse(s.where), skims, df.schema))
    if s.value is not None:
        value = cexpr.to_polars(cexpr.parse(s.value), skims, df.schema).cast(pl.Float64)
        df = df.with_columns(value.alias("__v")).filter(pl.col("__v").is_not_null() & pl.col("__v").is_not_nan())
    by = list(s.by)

    if s.kind == "share_of":
        keys = [*by, s.share_of]
        out = df.group_by(keys).agg(count=pl.col("__w").sum()).sort(keys)
        total = pl.col("count").sum().over(by) if by else pl.col("count").sum()
        return out.with_columns(share=pl.col("count") / total)

    if s.kind == "stat":
        v, w = pl.col("__v"), pl.col("__w")
        aggregate = {
            "count": w.sum(),
            "sum": (v * w).sum(),
            "mean": (v * w).sum() / w.sum(),
            "min": v.filter(w > 0).min(),
            "max": v.filter(w > 0).max(),
        }[str(s.stat)]
        aggs = {"count": w.sum()}
        if s.stat != "count":
            aggs[str(s.stat)] = aggregate
        return df.group_by(by).agg(**aggs).sort(by) if by else df.select(**aggs)

    return _histogram(s, df, by, where)


def _histogram(s: Summary, df: pl.DataFrame, by: list[str], where: str) -> pl.DataFrame:
    """Weighted counts in (lo, hi] bins; the first bin also holds its lower edge."""
    v = df["__v"].to_numpy()
    if s.width:
        start, width = s.bins
        top = max(float(v.max()), start) if len(v) else start
        n = max(int(np.ceil((top - start) / width - 1e-9)), 1)
        edges = start + width * np.arange(n + 1)
    else:
        edges = np.asarray(s.bins)
    outside = (v < edges[0]) | (v > edges[-1] + 1e-9)
    if outside.any():
        raise DataError(
            f"{where}: {int(outside.sum())} values of {s.value!r} are outside the bins, such as "
            f"{v[outside][0]:g}; widen bins: (an edge may be .inf)"
        )
    index = np.clip(np.searchsorted(edges, v, side="left") - 1, 0, len(edges) - 2)
    counts = (
        df.with_columns(pl.Series("__bin", index, dtype=pl.Int64))
        .group_by([*by, "__bin"])
        .agg(count=pl.col("__w").sum())
    )
    bins = pl.DataFrame({"__bin": np.arange(len(edges) - 1), "lo": edges[:-1], "hi": edges[1:]})
    if by:  # every bin for every group, empty ones included
        bins = counts.select(by).unique().join(bins, how="cross")
    out = bins.join(counts, on=[*by, "__bin"], how="left", nulls_equal=True).sort([*by, "__bin"])
    out = out.with_columns(pl.col("count").fill_null(0.0))
    total = pl.col("count").sum().over(by) if by else pl.col("count").sum()
    return out.with_columns(share=pl.col("count") / total).drop("__bin")
