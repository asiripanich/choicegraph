"""What the roads and the transit lines carry in a run, and in another beside it: each link and each piece of the transit
network, by period.

The numbers are those that the assignments wrote into the runs' folders (core.saved.results: links, pieces). Of a run of several
seeds they are the mean of its seeds. A link that only one of the two runs has carries nothing in the other.

Where the matrices of a run have by:, its folder says who uses them too (Results.road_users, transit_users), by the name of
each split and its value. All of it counts trips of the run's own people: those that a file brings have no group.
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
ROADS, TRANSIT = "roads", "transit"
IN_ALL = {ROADS: "vehicle_distance", TRANSIT: "boardings"}  # what a whole run says of each in one number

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


def carried(run: Results) -> list[str]:
    """Which of the two the run put its trips on, by what an assignment wrote into its folder: roads, transit."""
    files, outputs = {ROADS: "links", TRANSIT: "transit"}, run.folder / "outputs"
    return [what for what, name in files.items() if any(outputs.glob(f"*/{name}.parquet"))]


def in_all(pairs: Sequence[tuple[Results, Results]]) -> dict[str, list[float]]:
    """The distance driven and the boardings of a whole day, [in the base, in the run], where both say it: the same numbers as
    `totals` of `side_by_side`, without the map."""
    was, now = (_totals([pair[k] for pair in pairs]) for k in (0, 1))
    each = {what: [t.get(m, {}).get("all") for t in (was, now)] for what, m in IN_ALL.items()}
    return {what: both for what, both in each.items() if None not in both}  # type: ignore[misc]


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


# --------------------------------------------------------------------------- who uses them
Who = dict[str, dict[str, dict[str, float]]]  # split -> value -> period, or "all"


def averages(runs: Runs) -> dict[str, dict[str, Who]]:
    """Each group's share of all the distance driven, and of all boardings: what -> run -> split -> value -> period. Only
    what runs say who uses it."""
    out: dict[str, dict[str, Who]] = {}
    for what in (ROADS, TRANSIT):
        for name, each in runs.items():
            tables = [_used_most(run, what) for run in each]
            there = [t for t in tables if t is not None]
            if there:
                out.setdefault(what, {})[name] = _shares(pl.concat(there, how="vertical_relaxed"))
    return out


def _used_most(run: Results, what: str) -> pl.DataFrame | None:
    """period, by, value, much: what each group drives in all, or how often it boards."""
    users = _users(run, what)
    if users is None:
        return None
    links = run.links() if what == ROADS else None
    if links is not None and "distance" in links.columns:
        users = users.join(links.select("link_id", "period", "distance"), on=["link_id", "period"])
        much = pl.col("vehicles") * pl.col("distance")
    else:
        much = pl.col("vehicles" if what == ROADS else "boardings")
    return users.group_by("period", "by", "value").agg(much.cast(pl.Float64).sum().alias("much"))


def _shares(used: pl.DataFrame) -> Who:
    both = pl.concat([used, used.with_columns(pl.lit("all").alias("period"))], how="vertical_relaxed")
    both = both.group_by("period", "by", "value").agg(pl.col("much").sum())
    both = both.with_columns(share=pl.col("much") / pl.col("much").sum().over("period", "by"))
    out: Who = {}
    for by, value, period, share in both.sort("by", "value").select("by", "value", "period", "share").iter_rows():
        out.setdefault(by, {}).setdefault(value, {})[period] = share
    return out


def _users(run: Results, what: str) -> pl.DataFrame | None:
    """The rows of who uses the links, or the pieces of the lines, with the line of each piece and its ends."""
    if what == ROADS:
        return run.road_users()
    users, pieces = run.transit_users(), run.pieces()
    if users is None or pieces is None:
        return None
    return users.join(pieces.select("segment_id", *PIECE, "line").unique("segment_id"), on="segment_id")


@dataclass(frozen=True)
class Users:
    """One group on the links, pieces or lines that anybody of the split uses in a period."""

    ids: pl.DataFrame
    part: np.ndarray  # the vehicles, riders or boardings of the group
    all: np.ndarray  # those of every group
    sampled: np.ndarray  # about how many trips of the run `all` stands for


def group(runs: Runs, what: str, by: str, value: str) -> dict[str, dict[str, dict[str, Users]]]:
    """Where one group is: links, pieces or lines -> run -> period."""
    measures = (
        {"links": (ROAD, "vehicles")} if what == ROADS else {"pieces": (PIECE, "load"), "lines": (LINE, "boardings")}
    )
    out: dict[str, dict[str, dict[str, Users]]] = {k: {} for k in measures}
    for name, each in runs.items():
        there = [t.filter(pl.col("by") == by) for run in each if (t := _users(run, what)) is not None]
        for kind, (keys, amount) in measures.items() if there else ():
            table = _counted(pl.concat(there, how="vertical_relaxed"), [*keys, "period"], amount, len(each), value)
            out[kind][name] = {
                str(period): Users(
                    of.select(keys), of["part"].to_numpy(), of["all"].to_numpy(), of["sampled"].to_numpy()
                )
                for (period,), of in table.partition_by("period", as_dict=True, maintain_order=True).items()
            }
    return out


def _counted(users: pl.DataFrame, keys: list[str], amount: str, seeds: int, value: str) -> pl.DataFrame:
    """part, all and sampled for each of `keys`; seeds: how many each amount is the mean of."""
    many = pl.col(amount).cast(pl.Float64)
    rows = pl.col("sampled").cast(pl.Float64)
    if amount == "boardings":  # `sampled` goes with those on board
        rows = pl.when(pl.col("load") > 0).then(rows * many / pl.col("load")).otherwise(0.0)
    return (
        users.group_by(keys, maintain_order=True)
        .agg(
            part=many.filter(pl.col("value") == value).sum() / seeds,
            all=many.sum() / seeds,
            sampled=rows.sum(),
        )
        .filter(pl.col("all") > 0)
    )


def who(runs: Runs, what: str, here: pl.Expr, amount: str) -> dict[str, dict]:
    """Who uses the links or pieces that `here` picks: `amount` and `sampled` -> run -> split -> value -> period. `sampled` is the
    trips of all the run's seeds, and `seeds` -> run says how many these are: they are the same homes over again."""
    out: dict[str, dict] = {"amount": {}, "sampled": {}, "seeds": {name: len(each) for name, each in runs.items()}}
    for name, each in runs.items():
        there = [t.filter(here) for run in each if (t := _users(run, what)) is not None]
        if not there:
            continue
        out["amount"][name], out["sampled"][name] = {}, {}
        for (by, value), of in (
            pl.concat(there, how="vertical_relaxed")
            .sort("by", "value")
            .partition_by("by", "value", as_dict=True)
            .items()
        ):
            for period, _, many, sampled in (
                _counted(of, ["period", "by"], amount, len(each), value)
                .select("period", "by", "all", "sampled")
                .iter_rows()
            ):
                out["amount"][name].setdefault(by, {}).setdefault(value, {})[period] = many
                out["sampled"][name].setdefault(by, {}).setdefault(value, {})[period] = sampled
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
