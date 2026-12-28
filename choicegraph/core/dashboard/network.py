"""What the roads and the transit lines carry in a run, and in another beside it: each link and each piece of the transit
network, by period.

The numbers are those that the assignments wrote into the runs' folders (core.saved.results: links, pieces). Of a run of several
seeds they are the mean of its seeds. A link that only one of the two runs has carries nothing in the other.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import polars as pl

from ..saved.results import Results

ROAD = ["link_id"]
PIECE = ["from_node", "to_node", "type"]  # lines of one type between two nodes are drawn as one
LINE = ["line", "type"]
ENDS = ["from_node", "to_node"]

Runs = Mapping[str, Sequence[Results]]  # by name: the run, or each of its seeds


@dataclass(frozen=True)
class Net:
    """Links, pieces of the transit network or whole lines, in the order of `rows`."""

    rows: pl.DataFrame  # one for each; a link and a piece have their ends
    values: dict[str, dict[str, np.ndarray]]  # run -> measure -> a row for each period, nan where the run says nothing


@dataclass(frozen=True)
class Network:
    periods: list[str]
    roads: Net | None  # volume, in vehicles, and full: the volume over the capacity
    transit: Net | None  # load: the riders on it
    lines: Net | None  # boardings
    totals: dict[str, dict[str, dict[str, float]]]  # run -> measure -> period, or "all"


def has(run: Results) -> bool:
    """Whether the run put its trips on roads or lines."""
    return any((run.folder / "outputs").glob("*/links.parquet")) or any(
        (run.folder / "outputs").glob("*/transit.parquet")
    )


def side_by_side(runs: Runs) -> Network:
    """The network of these runs."""
    links = {
        name: _mean([r.links() for r in each], [*ROAD, *ENDS], ["volume", "volume_to_capacity"])
        for name, each in runs.items()
    }
    pieces = {
        name: _mean([_summed(r.pieces(), PIECE, "load") for r in each], PIECE, ["load"]) for name, each in runs.items()
    }
    lines = {
        name: _mean([_summed(r.pieces(), LINE, "boardings") for r in each], LINE, ["boardings"])
        for name, each in runs.items()
    }
    periods = _periods([*links.values(), *pieces.values()])
    return Network(
        periods,
        _net(links, ROAD, ENDS, periods, {"volume": "volume", "volume_to_capacity": "full"}),
        _net(pieces, PIECE, [], periods, {"load": "load"}),
        _net(lines, LINE, [], periods, {"boardings": "boardings"}),
        {name: _totals(each) for name, each in runs.items()},
    )


def _summed(pieces: pl.DataFrame | None, keys: list[str], value: str) -> pl.DataFrame | None:
    return None if pieces is None else pieces.group_by(*keys, "period", maintain_order=True).agg(pl.col(value).sum())


def _mean(tables: Sequence[pl.DataFrame | None], keys: list[str], values: Sequence[str]) -> pl.DataFrame | None:
    """The rows of every seed as one table, their numbers over how many seeds there are."""
    there = [t.select(*keys, "period", *values) for t in tables if t is not None]
    if not there:
        return None
    if len(tables) == 1:
        return there[0]
    summed = pl.concat(there, how="vertical_relaxed").group_by(*keys, "period", maintain_order=True)
    return summed.agg(pl.col(v).sum() / len(tables) for v in values)


def _periods(tables: Sequence[pl.DataFrame | None]) -> list[str]:
    """In the order that the assignments took them."""
    return list(dict.fromkeys(p for t in tables if t is not None for p in t["period"].unique(maintain_order=True)))


def _net(
    tables: Mapping[str, pl.DataFrame | None],
    keys: list[str],
    more: list[str],
    periods: list[str],
    measures: Mapping[str, str],
) -> Net | None:
    there = {name: t for name, t in tables.items() if t is not None}
    if not there:
        return None
    each = [t.select(*keys, *more) for t in there.values()]
    rows = pl.concat(each, how="vertical_relaxed").unique(keys, keep="first").sort(keys).with_row_index("row")
    when = pl.DataFrame({"period": periods, "at": range(len(periods))}, schema_overrides={"at": pl.Int64})
    values: dict[str, dict[str, np.ndarray]] = {}
    for name, table in there.items():
        placed = table.join(rows.select("row", *keys), on=keys).join(when, on="period")
        row, at = placed["row"].to_numpy(), placed["at"].to_numpy()
        values[name] = {}
        for column, measure in measures.items():
            out = np.full((len(periods), rows.height), np.nan)
            out[at, row] = placed[column].cast(pl.Float64).to_numpy()
            values[name][measure] = out
    return Net(rows.drop("row"), values)


def _totals(each: Sequence[Results]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for run in each:
        for table in (run.roads, None if run.transit is None else run.transit.filter(pl.col("type") == "all")):
            for period, measure, value in (
                () if table is None else table.select("period", "measure", "value").iter_rows()
            ):
                by = out.setdefault(measure, {})
                by[period] = by.get(period, 0.0) + value / len(each)
    return out


# --------------------------------------------------------------------------- one road, the lines at one place, one line
def road(runs: Runs, link: int) -> dict[str, dict[str, dict[str, float]]]:
    """What one link carries, how full it is and how long it takes: run -> measure -> period."""
    out: dict[str, dict[str, dict[str, float]]] = {}
    for name, each in runs.items():
        rows = [None if (t := run.links()) is None else t.filter(pl.col("link_id") == link) for run in each]
        there = {c for t in rows if t is not None for c in t.columns}
        measures = [c for c in ("volume", "volume_to_capacity", "time", "distance") if c in there]
        table = _mean(rows, ROAD, measures)
        if table is not None and table.height:
            out[name] = {m: dict(zip(table["period"], table[m], strict=True)) for m in measures}
    return out


def lines_at(runs: Runs, start: int, end: int, kind: str) -> dict[str, dict[str, dict[str, float]]]:
    """The lines of one type that run from one node to another: line -> run -> period -> riders on it there."""
    out: dict[str, dict[str, dict[str, float]]] = {}
    here = (pl.col("from_node") == start) & (pl.col("to_node") == end) & (pl.col("type") == kind)
    for name, each in runs.items():
        table = _mean([None if (t := run.pieces()) is None else t.filter(here) for run in each], ["line"], ["load"])
        for line, period, load in () if table is None else table.iter_rows():
            by = out.setdefault(line, {}).setdefault(name, {})
            by[period] = by.get(period, 0.0) + load
    return out


@dataclass(frozen=True)
class Line:
    kind: str
    ends: list[tuple[int, int]]  # of its pieces, in the line's order
    boardings: dict[str, dict[str, float]]  # run -> period
    load: dict[str, dict[str, list[float]]]  # run -> period -> the riders on each piece


def line(runs: Runs, name: str) -> Line | None:
    """One line from its first stop to its last; None where no run has it."""
    tables = {}
    for run, each in runs.items():
        rows = [None if (t := one.pieces()) is None else t.filter(pl.col("line") == name) for one in each]
        table = _mean(rows, ["segment_id", *PIECE], ["load", "boardings"])
        if table is not None and table.height:
            tables[run] = table
    if not tables:
        return None
    pieces = (
        pl.concat(t.select("segment_id", *PIECE) for t in tables.values())
        .unique("segment_id", keep="first")
        .sort("segment_id")
    )
    boardings = {
        run: dict(t.group_by("period").agg(pl.col("boardings").sum()).iter_rows()) for run, t in tables.items()
    }
    load = {
        run: {
            str(period): pieces.join(at, on="segment_id", how="left", maintain_order="left")["load"]
            .fill_null(0.0)
            .to_list()
            for (period,), at in t.partition_by("period", as_dict=True).items()
        }
        for run, t in tables.items()
    }
    return Line(pieces["type"][0], list(pieces.select(ENDS).iter_rows()), boardings, load)
