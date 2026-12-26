"""Draw a run's road volumes beside the traffic counts, for docs/bay-area-counts.md.

    python benchmarks/aequilibrae/count_charts.py counts.parquet RUN OUT_DIR

counts.parquet comes from counts.py and RUN is a run's folder with trucks on its roads. Three SVG files: counts-by-time.svg, the
vehicle miles counted and modelled by time of day, counts-by-road.svg, one dot a counted link, and counts-map.svg, one dot a mile of
road where it is.
"""

import math
import sys
from collections.abc import Callable
from pathlib import Path

import polars as pl
from compare_counts import PERIODS, rmse, with_volumes

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "docs"))
from _look import FONT, token

COUNTED, CARS, TRUCKS = token("rest"), token("focus"), token("focus-soft")
INK, SOFT, GRID, PAPER = token("ink"), token("mid"), token("line"), token("paper")
# the model over the count, up to each limit: too few in orange, near in grey, too many in violet
SHADES = [
    (0.75, token("low"), "under 0.75"),
    (0.9, token("low-soft"), "0.75 to 0.90"),
    (1.1, token("rest-soft"), "0.90 to 1.10"),
]
SHADES += [(1.25, token("high-soft"), "1.10 to 1.25"), (math.inf, token("high"), "over 1.25")]
CITIES = {"San Francisco": (37.75, -122.66), "Oakland": (37.83, -122.08), "San Jose": (37.3, -121.83)}
CITIES |= {"Santa Rosa": (38.44, -122.68), "Vallejo": (38.12, -122.2), "Livermore": (37.66, -121.77)}
HEAD = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{label}" '
    'font-family="' + FONT + '" font-size="13" fill="' + SOFT + '">\n'
    '<rect width="{w}" height="{h}" rx="6" fill="'
    + PAPER
    + '"/>\n<text class="cg-title" x="16" y="24">{title}</text>\n'
)


def bar(x: float, y: float, width: float, base: float, colour: str, rounded: bool = True) -> str:
    """A bar from `y` down to `base`, its top corners rounded."""
    r = min(4, base - y) if rounded else 0
    top = f"M{x:.1f},{base:.1f}V{y + r:.1f}q0,-{r},{r},-{r}h{width - 2 * r:.1f}q{r},0,{r},{r}V{base:.1f}Z"
    return f'<path d="{top}" fill="{colour}"/>'


def by_time(points: pl.DataFrame) -> str:
    """Two bars a time of day: the million vehicle miles counted, and the model's, its trucks on top of its cars."""
    miles = {c: (pl.col(c) * pl.col("miles")).sum() / 1e6 for c in ("count", "run", "trucks")}
    found = {p: row for p, *row in points.group_by("period").agg(**miles).iter_rows()}
    w, h, left, base, tall = 720, 330, 56, 282, 200
    top = 5 * -(-max(max(counted, made) for counted, made, _ in found.values()) // 5)
    out = [
        HEAD.format(
            w=w,
            h=h,
            title="Million vehicle miles a weekday on the counted roads",
            label="Vehicle miles by time of day, counted and modelled",
        )
    ]
    for i, (colour, name) in enumerate(
        ((COUNTED, "Counted, 2015"), (CARS, "Model: cars"), (TRUCKS, "Model: trucks and commercial vehicles"))
    ):
        x = 16 + (0, 124, 228)[i]
        out.append(
            f'<rect x="{x}" y="38" width="11" height="11" rx="2" fill="{colour}"/><text x="{x + 17}" y="48">{name}</text>'
        )
    for tick in range(0, int(top) + 1, 5):
        y = base - tick / top * tall
        out.append(
            f'<line x1="{left}" x2="{w - 16}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/><text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end">{tick}</text>'
        )
    step, width = (w - 16 - left) / len(PERIODS), 44
    for i, (period, hours) in enumerate(PERIODS.items()):
        counted, made, trucks = found[period]
        x = left + step * i + (step - 2 * width - 2) / 2
        y, split, second = base - counted / top * tall, base - (made - trucks) / top * tall, x + width + 2
        out.append(
            bar(x, y, width, base, COUNTED)
            + bar(second, base - made / top * tall, width, split - 2, TRUCKS)
            + bar(second, split, width, base, CARS, rounded=False)
        )
        out.append(
            f'<text x="{x + width / 2:.1f}" y="{y - 6:.1f}" text-anchor="middle" fill="{INK}">{counted:.1f}</text>'
        )
        out.append(
            f'<text x="{second + width / 2:.1f}" y="{base - made / top * tall - 6:.1f}" text-anchor="middle" fill="{INK}">{made:.1f}</text>'
        )
        out.append(f'<text x="{x + width + 1:.1f}" y="{base + 20}" text-anchor="middle">{hours} h</text>')
    return "\n".join([*out, "</svg>\n"])


def by_road(points: pl.DataFrame) -> str:
    """A dot a counted link: the thousand vehicles a day counted (across) and modelled (up), with the line where they are equal."""
    day = points.group_by("link").agg(pl.col("count", "run").sum() / 1e3).sort("link")
    side, left, top, size = 420, 56, 58, 470
    most = 25 * -(-max(day["count"].max(), day["run"].max()) // 25)
    out = [
        HEAD.format(
            w=size + 200,
            h=top + side + 48,
            title="Thousand vehicles a weekday, one dot a road link in one direction",
            label="Counted and modelled vehicles by link",
        )
    ]
    at = lambda v: v / most * side
    for tick in range(0, int(most) + 1, 50):
        y, x = top + side - at(tick), left + at(tick)
        out.append(
            f'<line x1="{left}" x2="{left + side}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/><text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end">{tick}</text>'
        )
        out.append(f'<text x="{x:.1f}" y="{top + side + 18}" text-anchor="middle">{tick}</text>')
    out.append(
        f'<line x1="{left}" y1="{top + side}" x2="{left + side}" y2="{top}" stroke="{SOFT}" stroke-dasharray="4 4"/>'
    )
    out += [
        f'<circle cx="{left + at(c):.1f}" cy="{top + side - at(r):.1f}" r="3" fill="{CARS}" fill-opacity="0.45"/>'
        for _, c, r in day.iter_rows()
    ]
    out.append(f'<text x="{left + side / 2}" y="{top + side + 38}" text-anchor="middle">Counted, 2015</text>')
    out.append(f'<text x="{left + side + 8}" y="{top + 4}">equal</text>')
    ratio = (points["run"] * points["miles"]).sum() / (points["count"] * points["miles"]).sum()
    near = day.select(((pl.col("run") / pl.col("count") - 1).abs() <= 0.25).mean()).item()
    said = [
        ("Model over count, by mile", f"{ratio:.2f}"),
        ("Links within a quarter", f"{near:.0%}"),
        ("Typical miss (RMSE)", rmse(points, "run")),
    ]
    for i, (what, number) in enumerate(said):
        y = top + 90 + 62 * i
        out.append(
            f'<text x="{size + 24}" y="{y}" font-size="22" font-weight="600" fill="{INK}">{number}</text><text x="{size + 24}" y="{y + 18}">{what}</text>'
        )
    out.append(f'<text x="{left}" y="{top - 6}" text-anchor="start">Model</text>')
    return "\n".join([*out, "</svg>\n"])


def by_place(points: pl.DataFrame) -> str:
    """A dot a mile of counted road, in its place, coloured by the model's vehicles a day over the counted ones, both directions
    together."""
    mile = pl.col("abs_pm").round(0)
    spots = (
        points.group_by("road", "county", mile.alias("mile"))
        .agg(pl.col("latitude", "longitude").mean(), ratio=pl.col("run").sum() / pl.col("count").sum())
        .sort("road", "county", "mile")
    )
    north, south = spots["latitude"].max() + 0.03, spots["latitude"].min() - 0.03
    west, east = spots["longitude"].min() - 0.05, spots["longitude"].max() + 0.05
    left, top, tall = 16, 44, 560
    up = tall / (north - south)  # a degree of longitude is shorter than one of latitude
    along = up * math.cos(math.radians((north + south) / 2))
    x, y = lambda lon: left + (lon - west) * along, lambda lat: top + (north - lat) * up
    wide = x(east)
    out = [
        HEAD.format(
            w=round(wide + 170),
            h=top + tall + 16,
            title="The model's vehicles over the counted ones, by mile of road",
            label="A map of the counted roads, coloured by the model over the count",
        )
    ]
    for lat, lon, ratio in spots.select("latitude", "longitude", "ratio").iter_rows():
        colour = next(c for limit, c, _ in SHADES if ratio < limit)
        out.append(
            f'<circle cx="{x(lon):.1f}" cy="{y(lat):.1f}" r="4" fill="{colour}" stroke="{PAPER}" stroke-width="0.5"/>'
        )
    out += [
        f'<text x="{x(lon):.1f}" y="{y(lat):.1f}" text-anchor="middle" fill="{INK}" stroke="{PAPER}" stroke-width="3" paint-order="stroke">{city}</text>'
        for city, (lat, lon) in CITIES.items()
    ]
    below = -math.inf
    for i, (limit, colour, name) in enumerate(SHADES):
        share = spots.select(((pl.col("ratio") >= below) & (pl.col("ratio") < limit)).mean()).item()
        out.append(
            f'<circle cx="{wide + 12:.1f}" cy="{top + 40 + 24 * i}" r="5" fill="{colour}"/><text x="{wide + 24:.1f}" y="{top + 44 + 24 * i}">{name}: {share:.0%}</text>'
        )
        below = limit
    return "\n".join([*out, "</svg>\n"])


def bars(title: str, runs: list[str], rows: dict[str, list[float]], said: Callable[[float], str]) -> str:
    """A bar across for each number of a row: what was observed, and the model in each of the runs, the last one darkest."""
    names = ["Observed, 2012 to 2015", *(["Model"] if len(runs) == 1 else [f"Model, {name}" for name in runs])]
    colours = [COUNTED, *[TRUCKS] * (len(runs) - 1), CARS]
    left, right, top, thick = 300, 60, 66, 13 if len(runs) == 1 else 11
    step = (thick + 2) * len(names) + 10
    w, most = 720, max(max(r) for r in rows.values())
    out = [HEAD.format(w=w, h=top + step * len(rows) + 6, title=title, label=f"{title}, observed and modelled")]
    x = 16
    for colour, name in zip(colours, names):
        out.append(
            f'<rect x="{x}" y="38" width="11" height="11" rx="2" fill="{colour}"/><text x="{x + 17}" y="48">{name}</text>'
        )
        x += 32 + 7 * len(name)
    for i, (name, row) in enumerate(rows.items()):
        y = top + step * i
        middle = y + (thick + 2) * len(row) / 2 + 3
        out.append(f'<text x="{left - 12}" y="{middle:.0f}" text-anchor="end" fill="{INK}">{name}</text>')
        for k, (value, colour) in enumerate(zip(row, colours, strict=True)):
            at, long = y + k * (thick + 2), max(value / most * (w - left - right), 1)
            r = min(4, long)
            out.append(
                f'<path d="M{left},{at}h{long - r:.1f}q{r:.1f},0,{r:.1f},{r:.1f}v{thick - 2 * r:.1f}q0,{r:.1f},-{r:.1f},{r:.1f}H{left}Z" fill="{colour}"/>'
                f'<text x="{left + long + 6:.1f}" y="{at + thick - 2}" font-size="{thick - 1}">{said(value)}</text>'
            )
    return "\n".join([*out, "</svg>\n"])


def main(counts: Path, run: Path, out: Path) -> None:
    links = run / "outputs" / "aequilibrae" / "links.parquet"
    points = with_volumes(pl.read_parquet(counts), {"run": links})
    for name in ("TRUCK", "TRUCK_LARGE"):
        points = with_volumes(points.drop("row", "link"), {name: links}, f"volume_{name}")
    points = points.with_columns(trucks=pl.col("TRUCK") + pl.col("TRUCK_LARGE"))
    out.mkdir(parents=True, exist_ok=True)
    (out / "counts-by-time.svg").write_text(by_time(points), encoding="utf-8")
    (out / "counts-by-road.svg").write_text(by_road(points), encoding="utf-8")
    (out / "counts-map.svg").write_text(by_place(points), encoding="utf-8")


if __name__ == "__main__":
    main(*(Path(a) for a in sys.argv[1:4]))
