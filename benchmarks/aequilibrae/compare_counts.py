"""The road volumes of saved runs beside the traffic counts of counts.py, as Markdown tables.

    python benchmarks/aequilibrae/compare_counts.py counts.parquet RUN [RUN ...]

RUN is a run's folder (its outputs/aequilibrae/links.parquet is read). Each table gives a run's vehicles over the counted ones
on the same links, 1.00 being equal, so several runs stand side by side; the ratios depend on which links are counted, so compare
only runs beside the same counts. A counted link enters once, however many detectors it has, weighed by its length: the ratios are of
vehicle miles (at a bridge or a county line, and for trucks, of vehicles). The root mean square error (RMSE) is of single links over
the day (by time of day, over the period), as a share of the mean count.

What goes over the region's edge is no result of a model: other_traffic.py puts the gateways' counted traffic there, so those
places have a table of their own. The trucks of four or more axles in the truck census are set beside the class TRUCK_LARGE of a run
that has one (`examples/mtc/loop-region/build.py --other-traffic`).
"""

import sys
from pathlib import Path

import polars as pl

PERIODS = {"EA": "3 to 6", "AM": "6 to 10", "MD": "10 to 15", "PM": "15 to 19", "EV": "19 to 3"}
OUTSIDE = "Yolo|Tracy|San Benito|Santa Cruz|Mendocino"  # county lines at the region's edge
BUSY = 40  # a route with this many counted links has a row of its own


def with_volumes(counts: pl.DataFrame, runs: dict[str, Path], column: str = "volume") -> pl.DataFrame:
    """The counts with a column of vehicles for each run, over all the links side by side there (HOV lanes too)."""
    counts = counts.with_row_index("row").with_columns(pl.col("period").cast(pl.String))
    lanes = counts.select("row", "period", link_id="link_ids").explode("link_id")
    for name, links in runs.items():
        volumes = pl.read_parquet(links, columns=["link_id", "period", column]).with_columns(
            pl.col("period").cast(pl.String)
        )
        found = lanes.join(volumes, on=["link_id", "period"], how="left", validate="m:1")
        if missing := found[column].null_count():
            raise SystemExit(f"{links}: {missing} counted links and periods are not there")
        counts = counts.join(found.group_by("row").agg(pl.col(column).sum().alias(name)), on="row")
    return counts.with_columns(link=pl.col("link_ids").list.first())


def table(title: str, points: pl.DataFrame, by: str, runs: list[str], order: list[str] | None = None) -> None:
    """One row a group: its links and miles, the vehicle miles counted a day, and each run's over them."""
    groups = [(name, points.filter(pl.col(by) == name)) for name in order or sorted(points[by].drop_nulls().unique())]
    print(f"\n### {title}\n")
    print("| | Links | Miles | Million vehicle miles counted | " + " | ".join(runs) + " | RMSE |")
    print("| --- |" + " ---: |" * (len(runs) + 4))
    for name, g in [*groups, ("**All**", points)]:
        if g.is_empty():
            continue
        counted = (g["count"] * g["miles"]).sum()
        ratios = [f"{(g[r] * g['miles']).sum() / counted:.2f}" for r in runs]
        cells = [f"{g['link'].n_unique()}", f"{g.unique('link')['miles'].sum():,.0f}", f"{counted / 1e6:.1f}"]
        print(f"| {name} | " + " | ".join([*cells, *ratios, rmse(g, runs[-1])]) + " |")


def lines(title: str, points: pl.DataFrame, runs: list[str]) -> None:
    """One row a bridge or county line: the vehicles counted a day, both ways where both are, and each run's over them, by period too."""
    print(f"\n### {title}\n")
    print("| | Links | Thousand vehicles counted | " + " | ".join(runs) + f" | {runs[-1]}, 6 to 10 | 15 to 19 |")
    print("| --- |" + " ---: |" * (len(runs) + 4))
    for (name,), g in points.sort("screenline").group_by("screenline", maintain_order=True):
        ratios = [f"{g[r].sum() / g['count'].sum():.2f}" for r in runs]
        for period in ("AM", "PM"):
            peak = g.filter(pl.col("period") == period)
            ratios.append(f"{peak[runs[-1]].sum() / peak['count'].sum():.2f}")
        cells = [f"{g['link'].n_unique()}", f"{g['count'].sum() / 1e3:,.0f}", *ratios]
        if g["direction"].n_unique() == 1:
            name = f"{name}, {g['direction'][0]} only"
        print(f"| {name} | " + " | ".join(cells) + " |")


def rmse(points: pl.DataFrame, run: str) -> str:
    """The root mean square error of the links' day, over the mean count."""
    day = points.group_by("link").agg(pl.col("count", run).sum())
    return f"{((day[run] - day['count']) ** 2).mean() ** 0.5 / day['count'].mean():.0%}"


def main(counts: Path, folders: list[Path]) -> None:
    runs = {f.name: f / "outputs" / "aequilibrae" / "links.parquet" for f in folders}
    names = list(runs)
    points = with_volumes(pl.read_parquet(counts), runs)
    busy = points.group_by("route").agg(pl.col("link").n_unique()).filter(pl.col("link") >= BUSY)["route"].sort()
    road = pl.when(pl.col("route").is_in(busy.implode())).then(pl.format("Route {}", "route"))
    road = road.when(pl.col("road") == "freeway").then(pl.lit("Other freeways")).otherwise(pl.lit("Other roads"))
    points = points.with_columns(road=road, time=pl.col("period").replace_strict(PERIODS))
    print(f"Vehicles over the counted ones, by run (RMSE: {names[-1]})")
    table("By time of day", points, "time", names, list(PERIODS.values()))
    table("By county", points, "county", names)
    table("By road", points, "road", names, [f"Route {r}" for r in busy] + ["Other freeways", "Other roads"])
    line = pl.col("screenline")
    lines("Bridges", points.filter(line.str.contains("Bridge")), names)
    lines("County lines", points.filter(~line.str.contains(f"Bridge|{OUTSIDE}")), names)
    lines("The region's edge", points.filter(line.str.contains(OUTSIDE)), names)
    large = {n: f for n, f in runs.items() if "volume_TRUCK_LARGE" in pl.read_parquet_schema(f)}
    if large:
        trucks = pl.read_parquet(counts.with_name("trucks.parquet")).filter(pl.col("trucks").cast(pl.String) == "large")
        trucks = with_volumes(trucks, large, "volume_TRUCK_LARGE")
        whole = trucks.with_columns(screenline=pl.lit("**All**"))
        trucks = pl.concat([trucks.with_columns(screenline=pl.format("Route {}", "route")), whole])
        lines("Trucks of four or more axles", trucks, list(large))


if __name__ == "__main__":
    main(Path(sys.argv[1]), [Path(a) for a in sys.argv[2:]])
