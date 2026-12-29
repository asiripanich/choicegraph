"""Draw what the policies did, for docs/bay-area-policies.md: the runs of examples/mtc/loop-region/policies.py beside the base run.

    uv run python benchmarks/aequilibrae/policy_charts.py WORK OUT [--small RESULTS]

WORK is the folder that build.py built in, with the base run and the six runs of CASES. OUT gets one SVG file for each chart and
results.json with the numbers in them. `--small` is the results.json of a trial with fewer households: it is drawn beside this one.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "docs"), str(ROOT / "examples" / "mtc" / "loop-region")]
import network
from _look import FONT, token
from check_policies import EXPECTED, GEARY, NOT_DRIVING, TRANSIT, figures
from policies import region_scale

REST, REST_SOFT, FOCUS, FOCUS_SOFT = token("rest"), token("rest-soft"), token("focus"), token("focus-soft")
INK, SOFT, GRID, PAPER = token("ink"), token("mid"), token("line"), token("paper")
LESS, MORE = token("low"), token("high")
CASES = {
    "bay_bridge_closed": "Bay Bridge closed",
    "downtown_charge": "Downtown charge",
    "geary_rail": "Geary rail line",
    "downtown_jobs_up": "More jobs downtown",
    "downtown_jobs_down": "Fewer jobs downtown",
    "homes_near_transit": "Homes near transit",
}
MOVES = {  # what the table of all cases shows, and how a figure of check_policies.py is called there
    "trips": "trips",
    "transit trips": "transit trips",
    "residents' car miles": "car miles of residents",
    "vehicle hours": "hours on the road, all vehicles",
    "BART boardings": "BART boardings",
    "toll bridge crossings": "cars over the toll bridges",
    "car trips into downtown": "car trips into downtown",
    "work downtown": "people who work downtown",
}
WAYS = {
    "car": "Car",
    "ride hail": "Taxi, ride hail",
    "BART": "BART",
    "other transit": "Other transit",
    "on foot": "Walk, bike",
}
WEST, EAST = (1, 2), (4, 5)  # counties: San Francisco and San Mateo; Alameda and Contra Costa
CITIES = {"San Francisco": (547_500, 4_175_800), "Oakland": (572_500, 4_186_500), "San Jose": (606_000, 4_127_500)}
CITIES |= {"Richmond": (561_000, 4_199_500), "Hayward": (589_500, 4_170_500), "Palo Alto": (567_500, 4_141_500)}


# ---------------------------------------------------------------- the numbers
def results(run: Path, scale: float) -> dict:
    """What the charts need of one run. scale: how many people each of its own stands for, as on its roads."""
    demand, supply = run / "outputs" / "activitysim", run / "outputs" / "aequilibrae"
    zones = pl.read_parquet(demand / "final_land_use.parquet", columns=["zone_id", "county_id", "area_type"])
    downtown = zones.filter(pl.col("county_id") == 1, pl.col("area_type") == 0)["zone_id"].implode()
    core = zones.filter(pl.col("area_type") <= 1)["zone_id"].implode()  # the regional core and the city centres
    west, east = (zones.filter(pl.col("county_id").is_in(c))["zone_id"].implode() for c in (WEST, EAST))
    mode, people = pl.col("trip_mode").cast(pl.String), pl.col("number_of_participants") * pl.col("weight") * scale
    way = (
        pl.when(mode.str.ends_with("_HVY"))
        .then(pl.lit("BART"))
        .when(pl.any_horizontal(mode.str.starts_with(t) for t in TRANSIT))
        .then(pl.lit("other transit"))
        .when(mode.is_in(NOT_DRIVING))
        .then(pl.lit("on foot"))
        .when(mode.str.contains("TNC|TAXI"))
        .then(pl.lit("ride hail"))
        .otherwise(pl.lit("car"))
    )
    start, end = pl.col("origin_id"), pl.col("destination_id")
    households = pl.scan_parquet(demand / "final_households.parquet").select("household_id", home="home_zone_id")
    trips = (
        pl.scan_parquet(demand / "final_trips.parquet")
        .join(households, on="household_id", how="left")
        .select(
            "depart",
            people=people,
            way=way,
            into=end.is_in(downtown) & ~start.is_in(downtown),
            across=(start.is_in(west) & end.is_in(east)) | (start.is_in(east) & end.is_in(west)),
            core=pl.col("home").is_in(core),
        )
    )
    total = pl.col("people").sum()
    into_hour, into_way, across, homes = pl.collect_all(
        [
            trips.filter("into", pl.col("way") == "car").group_by("depart").agg(total).sort("depart"),
            trips.filter("into").group_by("way").agg(total),
            trips.filter("across").group_by("way").agg(total),
            trips.group_by("core", "way").agg(total),
        ]
    )
    persons = pl.scan_parquet(demand / "final_persons.parquet").filter(pl.col("workplace_zone_id") >= 0)
    works = persons.group_by(zone="workplace_zone_id").agg(pl.col("weight").sum() * scale).collect()
    found = {
        "figures": figures(run),
        "into by hour": dict(into_hour.iter_rows()),
        "into": dict(into_way.iter_rows()),
        "across": dict(across.iter_rows()),
        "homes": {
            k: dict(homes.filter(core=v).select("way", "people").iter_rows())
            for k, v in (("centre", True), ("else", False))
        },
        "people": dict(
            pl.scan_parquet(demand / "final_persons.parquet")
            .join(households, on="household_id", how="left")
            .group_by(core=pl.when(pl.col("home").is_in(core)).then(pl.lit("centre")).otherwise(pl.lit("else")))
            .agg(pl.col("weight").sum() * scale)
            .collect()
            .iter_rows()
        ),
        "works": works,
    }
    if (supply / "links.parquet").exists():
        found["roads"] = (
            pl.scan_parquet(supply / "links.parquet")
            .group_by("from_node", "to_node")
            .agg(pl.col("volume").sum())
            .collect()
        )
    if (supply / "transit.parquet").exists():
        line = pl.col("line").cast(pl.String)
        group = (
            pl.when(line.str.contains(GEARY))
            .then(pl.lit("Geary"))
            .when(line.str.contains("^(21|110)_"))
            .then(pl.lit("other Muni"))
            .when(pl.col("type") == "heavy_rail")
            .then(pl.lit("BART"))
            .otherwise(pl.lit("other operators"))
        )
        found["boardings"] = dict(
            pl.scan_parquet(supply / "transit.parquet")
            .group_by(g=group)
            .agg(pl.col("boardings").sum())
            .collect()
            .iter_rows()
        )
    if (run / "outputs" / "loop.parquet").exists():
        loop = pl.read_parquet(run / "outputs" / "loop.parquet")
        found["passes"] = [None if c is None else 100 * c for c in loop["demand_change"]]
    return found


def change(now: float, before: float) -> float:
    return 100 * (now / before - 1)


# ---------------------------------------------------------------- the charts
def head(w: float, h: float, title: str, label: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.0f} {h:.0f}" width="{w:.0f}" height="{h:.0f}" role="img" '
        f'aria-label="{label}" font-family="{FONT}" font-size="13" fill="{SOFT}">',
        f'<rect width="{w:.0f}" height="{h:.0f}" rx="6" fill="{PAPER}"/>',
        f'<text class="cg-title" x="16" y="24">{title}</text>',
    ]


def text(x: float, y: float, said: str, anchor: str = "start", colour: str = SOFT, more: str = "") -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" fill="{colour}"{more}>{said}</text>'


def key(x: float, y: float, colour: str, said: str) -> str:
    return f'<rect x="{x}" y="{y - 10}" width="11" height="11" rx="2" fill="{colour}"/>' + text(x + 17, y, said)


def across_bar(x: float, y: float, long: float, thick: float, colour: str) -> str:
    """A bar from x to the right, or to the left for a negative length, rounded at its end."""
    r, way = min(3, abs(long)), 1 if long >= 0 else -1
    return (
        f'<path d="M{x:.1f},{y:.1f}h{long - way * r:.1f}q{way * r:.1f},0,{way * r:.1f},{r:.1f}v{thick - 2 * r:.1f}'
        f'q0,{r:.1f},{-way * r:.1f},{r:.1f}H{x:.1f}Z" fill="{colour}"/>'
    )


def signed(v: float, digits: int = 1) -> str:
    shown = f"{abs(v):.{digits}f}"
    return shown if float(shown) == 0 else ("+" if v > 0 else "−") + shown


def thousand(v: float) -> str:
    return f"{v / 1e3:,.0f}"


def table(found: dict[str, dict]) -> str:
    """Every case across and every figure down: how much each moved, in percent, darker for more."""
    base = found["base"]["figures"]
    left, top, wide, tall = 232, 84, 98, 34
    w, h = left + wide * len(CASES) + 16, top + tall * len(MOVES) + 14
    out = head(
        w, h, "What each case moves, in percent of the base run", "A table of how much each figure moves in each case"
    )
    for i, name in enumerate(CASES.values()):
        first, last = name.rsplit(" ", 1) if len(name) > 12 else (name, "")
        x = left + wide * (i + 0.5)
        out += [text(x, 56, first, "middle", INK), text(x, 72, last, "middle", INK)]
    for j, (figure, said) in enumerate(MOVES.items()):
        y = top + tall * j
        out.append(text(left - 12, y + 21, said, "end", INK))
        for i, case in enumerate(CASES):
            now = found[case]["figures"]
            if figure not in now or figure not in base:
                continue
            moved = change(now[figure], base[figure])
            size = min(abs(moved) / 25, 1) ** 0.6
            colour = MORE if moved > 0 else LESS
            x = left + wide * i
            out.append(
                f'<rect x="{x + 1.5}" y="{y + 1.5}" width="{wide - 3}" height="{tall - 3}" rx="4" fill="{GRID}" opacity="0.5"/>'
            )
            if abs(moved) >= 0.05:
                out.append(
                    f'<rect x="{x + 1.5}" y="{y + 1.5}" width="{wide - 3}" height="{tall - 3}" rx="4" fill="{colour}" opacity="{0.1 + 0.5 * size:.2f}"/>'
                )
            out.append(
                text(
                    x + wide / 2,
                    y + 21,
                    f"{signed(moved)}%",
                    "middle",
                    INK,
                    ' font-weight="600"' if abs(moved) >= 5 else "",
                )
            )
    return "\n".join([*out, "</svg>\n"])


class Ground:
    """The part of the region on a map: from metres (UTM 10) to the picture."""

    def __init__(self, west: float, south: float, east: float, north: float, wide: float, top: float = 44):
        self.box, self.k, self.top, self.wide = (west, south, east, north), wide / (east - west), top, wide
        self.tall = (north - south) * self.k

    def at(self, x: float, y: float) -> tuple[float, float]:
        return 16 + (x - self.box[0]) * self.k, self.top + (self.box[3] - y) * self.k

    def holds(self) -> pl.Expr:
        west, south, east, north = self.box
        inside = lambda x, y: pl.col(x).is_between(west, east) & pl.col(y).is_between(south, north)
        return inside("x1", "y1") & inside("x2", "y2")

    def lines(self, some: pl.DataFrame, colour: str, thick: float, opacity: float = 1) -> str:
        """One path for all the links, in tenths of a pixel."""
        drawn = []
        for x1, y1, x2, y2 in some.select("x1", "y1", "x2", "y2").iter_rows():
            (a, b), (c, d) = self.at(x1, y1), self.at(x2, y2)
            drawn.append(f"M{a:.1f},{b:.1f}L{c:.1f},{d:.1f}")
        return f'<path d="{"".join(drawn)}" stroke="{colour}" stroke-width="{thick}" stroke-linecap="round" fill="none" opacity="{opacity}"/>'

    def cities(self) -> list[str]:
        halo = f' stroke="{PAPER}" stroke-width="3" paint-order="stroke"'
        west, south, east, north = self.box
        return [
            text(*self.at(x, y), city, "middle", INK, halo)
            for city, (x, y) in CITIES.items()
            if west < x < east and south < y < north
        ]


def placed(work: Path) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The roads with the places of their ends, and the nodes, of which 1 to 1454 are the zones."""
    nodes = network.read_dbf(work / "cache" / "freeflow_nodes.dbf").select(
        node=pl.col("N").cast(pl.Int64), x="X", y="Y"
    )
    roads = network.read_dbf(work / "cache" / "freeflow_links.dbf").select(
        from_node=pl.col("A").cast(pl.Int64), to_node=pl.col("B").cast(pl.Int64), kind=pl.col("FT").cast(pl.Int64)
    )
    for end, n in (("from_node", 1), ("to_node", 2)):
        roads = roads.join(nodes.rename({"node": end, "x": f"x{n}", "y": f"y{n}"}), on=end)
    return roads, nodes


def road_map(found: dict[str, dict], case: str, title: str, work: Path) -> str:
    """Roads that carry more and fewer vehicles a day than in the base run, thicker for more."""
    roads, _ = placed(work)
    ground = Ground(538_000, 4_124_000, 612_000, 4_212_000, 560)
    both = found["base"]["roads"].join(
        found[case]["roads"], on=["from_node", "to_node"], how="full", coalesce=True, suffix="_now"
    )
    moved = both.select(
        "from_node", "to_node", change=pl.col("volume_now").fill_null(0) - pl.col("volume").fill_null(0)
    )
    drawn = roads.filter(pl.col("kind") != 6, ground.holds()).join(moved, on=["from_node", "to_node"], how="left")
    w, h = 16 + ground.wide + 200, ground.top + ground.tall + 16
    out = head(w, h, title, f"{title}: a map of the roads around the bay, coloured by the change in vehicles a day")
    out.append(ground.lines(drawn.filter(pl.col("kind").is_in([1, 2, 3, 5, 8])), REST_SOFT, 1))
    steps = [(1_000, 3_000, 1.6), (3_000, 10_000, 3), (10_000, math.inf, 5.5)]
    for low, high, thick in steps:  # the largest on top
        for way, colour in ((-1, LESS), (1, MORE)):
            some = drawn.filter((pl.col("change") * way).is_between(low, high, closed="left"))
            if len(some):
                out.append(ground.lines(some, colour, thick, 0.9))
    out += ground.cities()
    x = 16 + ground.wide + 16
    out.append(text(x, 60, "Vehicles a day, one way", colour=INK))
    for k, (way, colour) in enumerate((("fewer", LESS), ("more", MORE))):
        for j, (said, (_, _, thick)) in enumerate(zip(("1,000 to 3,000", "3,000 to 10,000", "over 10,000"), steps)):
            y = 84 + 78 * k + 20 * j
            out.append(
                f'<line x1="{x}" x2="{x + 22}" y1="{y}" y2="{y}" stroke="{colour}" stroke-width="{thick}" stroke-linecap="round"/>'
            )
            out.append(text(x + 32, y + 4, f"{said} {way}"))
    return "\n".join([*out, "</svg>\n"])


def ways(rows: dict[str, tuple[dict[str, float], dict[str, float]]], title: str, now_is: str) -> str:
    """Two bars for each way to travel: thousand trips a day in the base run and in the case. rows: heading: (base, case)."""
    left, thick, w = 128, 13, 720
    most = max(v for pair in rows.values() for d in pair for v in d.values())
    long = w - left - 150
    out, y = [], 70
    for heading, (before, now) in rows.items():
        if len(rows) > 1:
            out.append(text(16, y + 6, heading, colour=INK, more=' font-weight="600"'))
            y += 20
        for name, said in WAYS.items():
            a, b = before.get(name, 0), now.get(name, 0)
            out.append(text(left - 12, y + thick + 4, said, "end", INK))
            for k, (v, colour) in enumerate(((a, REST), (b, FOCUS))):
                out.append(across_bar(left, y + k * (thick + 2), max(v / most * long, 1), thick, colour))
                extra = f"  ({signed((b - a) / 1e3, 0)})" if k else ""
                out.append(
                    text(
                        left + max(v / most * long, 1) + 7,
                        y + k * (thick + 2) + thick - 2,
                        thousand(v) + extra,
                        colour=INK if k else SOFT,
                    )
                )
            y += 2 * thick + 16
        y += 8
    start = head(w, y, title, title)
    return "\n".join([*start, key(16, 48, REST, "Base run"), key(110, 48, FOCUS, now_is), *out, "</svg>\n"])


def by_hour(base: dict[int, float], now: dict[int, float]) -> str:
    """Car trips into downtown by the hour they start, with the hours that pay."""
    w, h, left, floor, tall = 720, 330, 56, 282, 210
    hours = list(range(5, 24))
    most = max(*base.values(), *now.values())
    top = next(s for s in (400, 2e3, 4e3, 8e3, 1.2e4, 1.6e4, 2e4, 2.4e4, 3.2e4, 4e4, 6e4, 8e4) if s >= most * 1.02)
    x = lambda hour: left + (hour - 5) / 18 * (w - left - 24)
    y = lambda v: floor - v / top * tall
    out = head(
        w,
        h,
        "Thousand car trips into downtown San Francisco, by the hour they start",
        "Car trips into downtown by hour, base run and downtown charge",
    )
    out += [
        key(16, 48, REST, "Base run"),
        key(110, 48, FOCUS, "With the charge"),
        key(238, 48, FOCUS_SOFT, "Hours that pay"),
    ]
    out.append(
        f'<rect x="{x(6):.1f}" y="{floor - tall}" width="{x(19) - x(6):.1f}" height="{tall}" fill="{FOCUS_SOFT}" opacity="0.25"/>'
    )
    for k in range(5):
        v = top * k / 4
        out.append(f'<line x1="{left}" x2="{w - 16}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="{GRID}"/>')
        out.append(text(left - 8, y(v) + 4, f"{v / 1e3:g}", "end"))
    for run, colour in ((base, REST), (now, FOCUS)):
        # a trip that starts in an hour stands in the middle of it
        points = " ".join(f"{x(hour + 0.5 if hour < 23 else 23):.1f},{y(run.get(hour, 0)):.1f}" for hour in hours)
        out.append(
            f'<polyline points="{points}" fill="none" stroke="{colour}" stroke-width="2.5" stroke-linejoin="round"/>'
        )
    out += [text(x(hour), floor + 20, f"{hour}:00", "middle") for hour in range(5, 24, 3)]
    return "\n".join([*out, "</svg>\n"])


def boarded(base: dict[str, float], now: dict[str, float]) -> str:
    """How many more or fewer people board each group of lines, in thousands a day."""
    names = {
        "Geary": "Lines on Geary",
        "other Muni": "Muni's other lines",
        "BART": "BART",
        "other operators": "All other operators",
    }
    moved = {said: (now[k] - base[k]) / 1e3 for k, said in names.items()}
    moved["All together"] = sum(moved.values())
    w, left, thick, top = 720, 176, 22, 48
    low, high = min(0, *moved.values()), max(moved.values())
    k = (w - left - 130) / (high - low)
    zero = left + 50 - low * k
    h = top + len(moved) * (thick + 14) + 8
    out = head(
        w, h, "Change in boardings with the Geary rail line, thousand a day", "Change in boardings by group of lines"
    )
    for i, (said, v) in enumerate(moved.items()):
        y = top + i * (thick + 14)
        out.append(text(left - 12, y + 16, said, "end", INK, ' font-weight="600"' if said == "All together" else ""))
        out.append(
            across_bar(zero, y, v * k if abs(v * k) > 1 else math.copysign(1, v), thick, MORE if v > 0 else LESS)
        )
        out.append(text(zero + v * k + (8 if v > 0 else -8), y + 16, signed(v), "start" if v > 0 else "end", INK))
    out.append(f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="{top - 6}" y2="{h - 10}" stroke="{SOFT}"/>')
    return "\n".join([*out, "</svg>\n"])


def jobs_maps(found: dict[str, dict], work: Path) -> str:
    """Two maps: the change in how many people work in each zone, with more and with fewer jobs downtown."""
    roads, nodes = placed(work)
    wide, gap = 344, 16
    one = Ground(538_000, 4_124_000, 612_000, 4_206_000, wide, 76)
    w, h = 2 * wide + gap + 32, one.top + one.tall + 40
    out = head(
        w,
        h,
        "Where the workers move when downtown gains or loses jobs",
        "Two maps of the change in workers by zone",
    )
    names = (("downtown_jobs_up", "A quarter more jobs downtown"), ("downtown_jobs_down", "A quarter fewer"))
    highways = roads.filter(pl.col("kind").is_in([1, 2, 3, 5, 8]), one.holds())
    for i, (case, said) in enumerate(names):
        moved = (
            found["base"]["works"]
            .join(found[case]["works"], on="zone", how="full", coalesce=True, suffix="_now")
            .select(
                node=pl.col("zone").cast(pl.Int64),
                change=pl.col("weight_now").fill_null(0) - pl.col("weight").fill_null(0),
            )
            .join(nodes, on="node")
            .filter(pl.col("x").is_between(one.box[0], one.box[2]), pl.col("y").is_between(one.box[1], one.box[3]))
            .sort(pl.col("change").abs(), descending=True)
        )
        out.append(f'<g transform="translate({i * (wide + gap)},0)">')
        out.append(text(16, 56, said, colour=INK, more=' font-weight="600"'))
        out.append(one.lines(highways, REST_SOFT, 0.8))
        for change_, x, y in moved.filter(pl.col("change").abs() >= 25).select("change", "x", "y").iter_rows():
            px, py = one.at(x, y)
            r = math.sqrt(abs(change_)) * 0.19
            out.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r:.1f}" fill="{MORE if change_ > 0 else LESS}" opacity="0.65"/>'
            )
        out += [*one.cities(), "</g>"]
    y, r = h - 16, math.sqrt(1000) * 0.19
    out += [
        f'<circle cx="22" cy="{y - 4}" r="{r:.1f}" fill="{MORE}" opacity="0.65"/>',
        text(36, y, "1,000 more people work there"),
    ]
    out += [f'<circle cx="252" cy="{y - 4}" r="{r:.1f}" fill="{LESS}" opacity="0.65"/>', text(266, y, "1,000 fewer")]
    return "\n".join([*out, "</svg>\n"])


def shares(base: dict) -> str:
    """How people get about who live in the centres, and everyone else: the share of their trips."""
    w, left, wide, thick, top = 720, 176, 480, 40, 78
    colours = (REST, REST_SOFT, FOCUS, FOCUS_SOFT, GRID)
    out = head(
        w,
        top + 2 * (thick + 14) + 8,
        "How people travel, by where they live: share of their trips",
        "Mode shares by place of home",
    )
    x = 16
    for colour, said in zip(colours, WAYS.values()):
        out.append(key(x, 50, colour, said))
        x += 34 + 7.2 * len(said)
    for i, (group, said) in enumerate((("centre", "City centres"), ("else", "Everywhere else"))):
        trips = base["homes"][group]
        y, at, total = top + i * (thick + 14), left, sum(trips.values())
        out.append(text(left - 12, y + 18, said, "end", INK, ' font-weight="600"'))
        out.append(text(left - 12, y + 34, f"{total / base['people'][group]:.1f} trips a person", "end"))
        for colour, name in zip(colours, WAYS):
            share = trips.get(name, 0) / total
            out.append(
                f'<rect x="{at:.1f}" y="{y}" width="{max(share * wide - 2, 0.5):.1f}" height="{thick}" rx="3" fill="{colour}"/>'
            )
            if share > 0.045:
                out.append(
                    text(
                        at + share * wide / 2,
                        y + 25,
                        f"{share:.0%}",
                        "middle",
                        PAPER if colour in (REST, FOCUS) else INK,
                    )
                )
            at += share * wide
    return "\n".join([*out, "</svg>\n"])


def settling(found: dict[str, dict]) -> str:
    """How much of the demand still moved in each pass of each run."""
    runs = {n: found[n]["passes"] for n in ("base", *CASES) if found[n].get("passes")}
    w, h, left, floor, tall = 720, 350, 56, 300, 236
    most = max(v for p in runs.values() for v in p if v is not None)
    longest = max(len(p) for p in runs.values())
    top = math.ceil(most / 2) * 2
    x = lambda n: left + (n - 2) / max(longest - 2, 1) * (w - left - 190)
    y = lambda v: floor - v / top * tall
    out = head(
        w, h, "Share of the car trips that still moved in each pass, percent", "How each run settles, pass by pass"
    )
    for v in range(0, top + 1, 2):
        out.append(
            f'<line x1="{left}" x2="{x(longest):.1f}" y1="{y(v):.1f}" y2="{y(v):.1f}" stroke="{GRID}"/>'
            + text(left - 8, y(v) + 4, f"{v}", "end")
        )
    out.append(
        f'<line x1="{left}" x2="{x(longest):.1f}" y1="{y(1):.1f}" y2="{y(1):.1f}" stroke="{SOFT}" stroke-dasharray="4 4"/>'
    )
    out.append(text(x(longest) + 12, y(1) + 4, "settled below 1%"))
    lit = {"base": REST, "bay_bridge_closed": FOCUS, "downtown_charge": LESS}
    for name, passes in sorted(runs.items(), key=lambda r: r[0] in lit):
        colour = lit.get(name, REST_SOFT)
        points = [(x(n), y(v)) for n, v in enumerate(passes, 1) if v is not None]
        out.append(
            f'<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in points)}" fill="none" stroke="{colour}" stroke-width="2.5" stroke-linejoin="round"/>'
        )
        out.append("".join(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="4" fill="{colour}"/>' for a, b in points))
    out += [text(x(n), floor + 20, f"pass {n}", "middle") for n in range(2, longest + 1)]
    for i, (name, colour) in enumerate([*lit.items(), ("", REST_SOFT)]):
        said = {"base": "Base run", "": "The other cases"}.get(name) or CASES[name]
        out.append(key(x(longest) + 26, 70 + 22 * i, colour, said))
    return "\n".join([*out, "</svg>\n"])


def sizes(found: dict[str, dict], small: dict) -> str:
    """The figures that check_policies.py looks at, from a trial and from the whole region."""
    rows = []
    for case, said in CASES.items():
        for figure in EXPECTED[case]:
            now, base = found[case]["figures"], found["base"]["figures"]
            if figure in now and figure in small.get(case, {}):
                rows.append((said, figure, small[case][figure], change(now[figure], base[figure])))
    rows = [r for r in rows if max(abs(r[2]), abs(r[3])) >= 0.5 and abs(r[3]) < 99]
    w, left, top, tall = 720, 330, 74, 24
    low, high = min(0, *(min(r[2:]) for r in rows)), max(max(r[2:]) for r in rows)
    x = lambda v: left + 40 + (v - low) / (high - low) * (w - left - 150)
    h = top + tall * len(rows) + 12
    out = head(
        w,
        h,
        "The same cases on 50,000 households and on all of them, percent of the base run",
        "Results from a trial and from the whole region",
    )
    out += [
        f'<circle cx="22" cy="44" r="5" fill="{REST}"/>',
        text(34, 48, "50,000 households"),
        f'<circle cx="172" cy="44" r="5" fill="{FOCUS}"/>',
        text(184, 48, "all 2.9 million"),
    ]
    out.append(f'<line x1="{x(0):.1f}" x2="{x(0):.1f}" y1="{top - 8}" y2="{h - 8}" stroke="{GRID}"/>')
    out.append(text(w - 16, 48, "trial, whole region", "end"))
    last = ""
    for i, (case, figure, a, b) in enumerate(rows):
        y = top + tall * i + 8
        out.append(text(16, y + 4, case if case != last else "", colour=INK, more=' font-weight="600"'))
        out.append(text(left, y + 4, figure, "end"))
        out.append(f'<line x1="{x(a):.1f}" x2="{x(b):.1f}" y1="{y}" y2="{y}" stroke="{REST_SOFT}" stroke-width="3"/>')
        out.append(
            f'<circle cx="{x(a):.1f}" cy="{y}" r="5" fill="{REST}"/><circle cx="{x(b):.1f}" cy="{y}" r="5" fill="{FOCUS}"/>'
        )
        out.append(text(w - 16, y + 4, f"{signed(a)}, {signed(b)}", "end", INK))
        last = case
    return "\n".join([*out, "</svg>\n"])


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("work", type=Path, help="the folder that build.py built in")
    cli.add_argument("out", type=Path, help="where the charts go")
    cli.add_argument("--small", type=Path, help="results.json of a trial with fewer households")
    args = cli.parse_args()
    runs = args.work.resolve() / "project" / "runs"
    scale = region_scale(args.work)
    found = {name: results(runs / name, scale) for name in ("base", *CASES)}
    base = found["base"]
    charge, bridge, rail = (found[n] for n in ("downtown_charge", "bay_bridge_closed", "geary_rail"))
    charts = {
        "cases": table(found),
        "bridge-map": road_map(found, "bay_bridge_closed", "Where the cars go when the Bay Bridge closes", args.work),
        "bridge-ways": ways(
            {"": (base["across"], bridge["across"])},
            "Thousand trips a day between the two sides of the bay",
            "Bay Bridge closed",
        ),
        "charge-hours": by_hour(base["into by hour"], charge["into by hour"]),
        "charge-ways": ways(
            {"": (base["into"], charge["into"])}, "Thousand trips a day into downtown San Francisco", "With the charge"
        ),
        "geary": boarded(base["boardings"], rail["boardings"]),
        "jobs": jobs_maps(found, args.work),
        "homes": shares(base),
        "settling": settling(found),
    }
    moved = {
        n: {
            k: change(v, base["figures"][k])
            for k, v in found[n]["figures"].items()
            if k in base["figures"] and base["figures"][k]
        }
        for n in CASES
    }
    if args.small:
        charts["sizes"] = sizes(found, json.loads(args.small.read_text(encoding="utf-8"))["moved"])
    args.out.mkdir(parents=True, exist_ok=True)
    for name, svg in charts.items():
        (args.out / f"{name}.svg").write_text(svg, encoding="utf-8")
    plain = {n: {k: v for k, v in r.items() if not isinstance(v, pl.DataFrame)} for n, r in found.items()}
    said = json.dumps({"moved": moved, "runs": plain}, indent=1, default=float)
    (args.out / "results.json").write_text(said, encoding="utf-8")


if __name__ == "__main__":
    main()
