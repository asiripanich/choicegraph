"""Draw the charts of docs/brisbane*.md, from what examples/brisbane/build.py makes.

    python docs/capture_brisbane.py [WORK]
    python docs/capture_brisbane.py --forecast     # only what docs/how-sure.md prints: 125 runs, 15 minutes on 4 cores

WORK is the build's folder, examples/brisbane/work unless said, with its estimates (`build.py --estimate`). The last 15 charts are of
the runs named `base` of `project`, `calibrated` and `tasha`, once examples/brisbane/check.py and tasha/compare.py have compared them, and
of the scenarios `walk_to_school` and `high_schools_later` of `calibrated`.
The docs build has none of it, so the charts are kept in docs/_static/brisbane/ and drawn again with this script when the data or the estimates change. What
the commands print about faster transit is kept in docs/compare_output/ and docs/study_output/.
"""

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import openmatrix
import polars as pl
from _look import FONT, over, token

from choicegraph.core.estimation.bundle import Bundle
from choicegraph.engine import load_coefficients

ROOT = Path(__file__).resolve().parents[1]
CITY = ROOT / "examples/brisbane"
OUT = ROOT / "docs/_static/brisbane"
sys.path.insert(0, str(CITY))
from lights import ARROW, GREEN, PHASE, QUICK, wait

SEEN, MODEL = token("rest"), token("focus")  # what the survey says, and what the model does
NEAR = token("focus-soft")
ALTERNATIVES = CITY / "project/packages/activitysim/models/tour_departure_and_duration_alternatives.csv"
WIDE = 720
CAR = "DRIVEALONE", "SHARED2", "SHARED3"
TRANSIT = "WALK_TRANSIT", "PARK_RIDE", "KISS_RIDE"


def picture(name: str, height: float, title: str, said: str, body: list[str]) -> None:
    """A figure of the docs: its title, then `body`. said: the same for who cannot see it."""
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDE} {height:.0f}" width="{WIDE}" height="{height:.0f}" '
        f'role="img" aria-label="{said}" font-family="{FONT}" font-size="13" fill="{token("mid")}">\n'
        f'<rect width="{WIDE}" height="{height:.0f}" rx="6" fill="{token("paper")}"/>\n'
        f'<text class="cg-title" x="16" y="24">{title}</text>'
    )
    (OUT / f"{name}.svg").write_text("\n".join([head, *body, "</svg>\n"]), encoding="utf-8")


def text(x: float, y: float, said: str, anchor: str = "start", more: str = "") -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}"{more}>{said}</text>'


def bar(x: float, y: float, width: float, base: float, colour: str) -> str:
    """A bar from `y` down to `base`, its top corners rounded."""
    r = max(min(3, base - y), 0)
    top = f"M{x:.1f},{base:.1f}V{y + r:.1f}q0,-{r:.1f},{r:.1f},-{r:.1f}h{width - 2 * r:.1f}q{r:.1f},0,{r:.1f},{r:.1f}V{base:.1f}Z"
    return f'<path d="{top}" fill="{colour}"/>'


def legend(names: dict[str, str], y: float = 48) -> list[str]:
    out, x = [], 16.0
    for name, colour in names.items():
        out += [
            f'<rect x="{x:.0f}" y="{y - 10}" width="11" height="11" rx="2" fill="{colour}"/>',
            text(x + 17, y, name),
        ]
        x += 36 + 6.6 * len(name)
    return out


def pairs(
    x: float, width: float, top: float, base: float, rows: dict[str, tuple[float, ...]], most: float, say, small=False,
    colours: tuple[str, ...] = (SEEN, MODEL),
) -> list[str]:  # fmt: skip
    """For each name a bar for each colour side by side, the survey and the model, with their numbers."""
    step, n = width / len(rows), len(colours)
    thick = min(60.0 / n, step / n - 4)
    out = [f'<path d="M{x:.0f},{base}h{width:.0f}" stroke="{token("edge")}"/>']
    for i, (name, values) in enumerate(rows.items()):
        middle = x + step * (i + 0.5)
        for k, (value, colour) in enumerate(zip(values, colours, strict=True)):
            at = middle + (k - n / 2) * (thick + 2) + 1
            y = base - (base - top) * value / most
            out += [
                bar(at, y, thick, base, colour),
                text(at + thick / 2, y - 4, say(value), "middle", ' font-size="10.5"'),
            ]
        out.append(text(middle, base + 16, name, "middle", ' font-size="11"' if small else ""))
    return out


def years(work: Path) -> None:
    """How many households a year answered, and which years a model is fitted on."""
    days = pl.concat(
        [pl.read_parquet(p / "households.parquet").select("day") for p in (CITY / "survey/inputs", work / "base_year")]
    )
    count = dict(days.group_by(pl.col("day").dt.year()).len().sort("day").iter_rows())
    left, step, base, tall, most = 24, 67, 220, 130, max(count.values())
    out = legend({"Models are fitted on these": MODEL, "Kept for the calibration and the test": SEEN})
    out.append(f'<path d="M{left},{base}h{step * len(count)}" stroke="{token("edge")}"/>')
    for i, (year, n) in enumerate(count.items()):
        y = base - tall * n / most
        out += [bar(left + step * i + 8, y, step - 16, base, SEEN if year >= 2025 else MODEL)]
        out += [
            text(left + step * (i + 0.5), y - 6, f"{n:,}", "middle", ' font-size="12"'),
            text(left + step * (i + 0.5), base + 18, str(year), "middle"),
        ]
    for k, (start, end, name) in enumerate(
        [(0, 8, "tours, trips, stops, places, modes, times"), (3.5, 8, "work from home, days teleworked")]
    ):
        y, x0, x1 = base + 40 + 26 * k, left + step * start + 8, left + step * end - 8
        out.append(
            f'<rect x="{x0:.0f}" y="{y}" width="{x1 - x0:.0f}" height="20" rx="4" fill="{token("wash")}" stroke="{NEAR}"/>'
        )
        out.append(text((x0 + x1) / 2, y + 14.5, name, "middle", f' font-size="12" fill="{token("ink")}"'))
    picture(
        "survey-years",
        base + 104,
        "Households that answered, by year",
        "Households a year, 2017 to 2026, and which years each model is fitted on",
        out,
    )


def maps(zones: pl.DataFrame, skims) -> None:
    """A dot for each zone, three times: the places in it, and how long to the city centre by car and by transit."""
    centre = int(zones["km_to_city"].arg_min())
    parts = [skims[f"TRANSIT_{k}__AM"][:][:, centre] for k in ("RIDE", "WAIT", "WALK")]
    ride = np.where(parts[0] > 0, sum(parts), np.nan)
    car = skims["CAR_TIME__AM"][:][:, centre]
    ramp = [token(f"ramp-{i}") for i in range(6, 0, -1)]
    limits, names = (
        [20, 40, 60, 90, 120],
        ["under 20", "20 to 40", "40 to 60", "60 to 90", "90 to 120", "over 120 minutes"],
    )
    x, y, scale = zones["x"].to_numpy(), zones["y"].to_numpy(), 1.92
    out = []
    for i, (name, minutes) in enumerate([("By car", car), ("By train, bus, tram or ferry", ride)]):
        left = 16 + 250 * i
        out.append(text(left, 50, name, more=f' fill="{token("ink")}" font-weight="600"'))
        for at in np.argsort(-np.nan_to_num(minutes, nan=1e9)):  # the near ones on top
            m = minutes[at]
            colour = token("rest-soft") if np.isnan(m) else ramp[int(np.searchsorted(limits, m, side="right"))]
            px, py = left + 6 + (x[at] - x.min()) / 1000 * scale, 66 + (y.max() - y[at]) / 1000 * scale
            out.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="2" fill="{colour}"/>')
    for name, east, north in (
        ("Sunshine Coast", 512, 7052),
        ("Brisbane", 520, 6966),
        ("Gold Coast", 541, 6904),
        ("Ipswich", 452, 6925),
    ):
        px, py = 16 + 6 + (east - x.min() / 1000) * scale, 66 + (y.max() / 1000 - north) * scale
        out.append(over(text(px + 28, py, name, more=f' fill="{token("ink")}" font-size="12"'), 3))
    for i, (name, colour) in enumerate([*zip(names, ramp, strict=True), ("no transit in reach", token("rest-soft"))]):
        out += [f'<circle cx="532" cy="{150 + 24 * i}" r="5.5" fill="{colour}"/>', text(546, 154 + 24 * i, name)]
    height = 66 + (y.max() - y.min()) / 1000 * scale + 16
    picture(
        "to-the-city",
        height,
        "Minutes to the centre of Brisbane in the morning peak",
        "Two maps of the zones, shaded by minutes to the city centre, by car and by transit",
        out,
    )


def car_times(zones: pl.DataFrame, skims) -> None:
    """What people say a trip took beside the network's time, by how far they went."""
    place = {z: i for i, z in enumerate(zones["zone_id"])}
    trips = pl.read_parquet(CITY / "survey/inputs/trips.parquet").filter(
        pl.col("mode_seen").is_in(CAR),
        pl.col("origin") != pl.col("destination"),
        pl.col("destination_seen").is_not_null(),
        pl.col("minutes") > 0,
    )
    a, b = (trips[c].replace_strict(place).to_numpy() for c in ("origin", "destination"))
    period = np.searchsorted([12, 18, 30, 38], trips["depart"].to_numpy(), side="right")
    took = np.zeros(len(trips))
    for i, p in enumerate(("EA", "AM", "MD", "PM", "EV")):
        took[period == i] = skims[f"CAR_TIME__{p}"][:][a[period == i], b[period == i]]
    table = trips.with_columns(km_road=pl.Series(skims["CAR_DIST"][:][a, b]), model=pl.Series(took) + 3)
    rows = {}
    for low, high, name in (
        (0, 2, "under 2"),
        (2, 5, "2 to 5"),
        (5, 10, "5 to 10"),
        (10, 20, "10 to 20"),
        (20, 40, "20 to 40"),
        (40, 999, "over 40 km"),
    ):
        here = table.filter(pl.col("km_road") > low, pl.col("km_road") <= high)
        rows[name] = (here["minutes"].mean(), here["model"].mean())
    out = legend({"What people said": SEEN, "The network, with 3 minutes to get in and out": MODEL})
    out += pairs(16, 688, 80, 250, rows, max(max(r) for r in rows.values()), lambda v: f"{v:.0f}")
    picture(
        "car-times",
        284,
        f"Minutes of a car trip, by how far it goes ({len(trips):,} trips)",
        "Minutes of a car trip said and on the network, by distance",
        out,
    )


def lights() -> None:
    """How long one waits at a junction where two main roads cross, straight on and to the right, and how long a round of the lights is."""
    straight, right = (wait(4 * PHASE, green) for green in (GREEN[True], ARROW))
    road, line = token("edge"), token("paper")
    heading = f' fill="{token("ink")}" font-weight="600"'
    x, y, half, reach = 190, 192, 34, 118
    out = [
        text(16, 52, "Two main roads, in the middle of the day", more=heading),
        f'<path d="M{x - reach - 50},{y - half}H{x + reach + 50}V{y + half}H{x - reach - 50}Z M{x - half},{y - reach}H{x + half}V{y + reach}H{x - half}Z" fill="{road}"/>',
    ]
    for ends in ((x - reach - 50, y, x - half, y), (x + half, y, x + reach + 50, y), (x, y - reach, x, y - half), (x, y + half, x, y + reach)):  # fmt: skip
        out.append('<path d="M{},{}L{},{}" stroke="{}" stroke-width="2" stroke-dasharray="7 6"/>'.format(*ends, line))
    # cars keep to the left: from below, straight on and to the right
    for way, colour, head in (
        (f"M{x - 22},{y + reach}V{y - reach + 12}", SEEN, (x - 22, y - reach + 2, 0)),
        (f"M{x - 9},{y + reach}V{y - 5}Q{x - 9},{y - 17},{x + 3},{y - 17}H{x + 128}", MODEL, (x + 138, y - 17, 90)),
    ):
        out.append(f'<path d="{way}" fill="none" stroke="{colour}" stroke-width="4"/>')
        out.append(
            f'<path d="M-7,10L0,0L7,10Z" fill="{colour}" transform="translate({head[0]},{head[1]}) rotate({head[2]})"/>'
        )
    out += [
        text(x - half - 8, y - 70, f"{straight:.0f} seconds", "end", heading),
        text(x - half - 8, y - 53, "straight on", "end"),
        text(x + half + 8, y + 62, f"{right:.0f} seconds", more=heading),
        text(x + half + 8, y + 79, "to the right, which waits"),
        text(x + half + 8, y + 96, "for its own arrow"),
        text(400, 52, "How long the lights take to go round once", more=heading),
    ]
    kinds = {"Two main roads": 4, "A main road and a smaller one": 3, "Two smaller roads": 2}
    rows = [(name, n * PHASE) for name, n in kinds.items()] + [("Any of them, from 19:00 to 6:00", QUICK)]
    for i, (name, seconds) in enumerate(rows):
        at = 84 + i * 54
        out.append(text(400, at, name))
        out.append(f'<rect x="400" y="{at + 8}" width="{seconds * 1.9:.0f}" height="16" rx="3" fill="{SEEN}"/>')
        out.append(text(408 + seconds * 1.9, at + 21, f"{seconds} s", more=heading))
    said = f"Where two main roads cross, a car waits {straight:.0f} seconds on average to go straight on and {right:.0f} to turn right. The lights go round once in "
    said += ", ".join(f"{seconds} seconds ({name.lower()})" for name, seconds in rows)
    picture("lights", 322, "What a car waits at traffic lights with nobody in front of it", said, out)


def own_times(check: pl.DataFrame) -> None:
    """The survey's car trips on the roads as the run left them: how much slower than at night, and the minutes by distance."""
    names = {"EA": "to 6:00", "AM": "6 to 9", "MD": "9 to 15", "PM": "15 to 19", "EV": "from 19:00"}
    of = lambda measure: check.filter(pl.col("measure") == measure).select("group", "seen", "model").iter_rows()
    slower = {names[p]: tuple(v) for p, *v in of("times as long as at night")}
    minutes = {g.replace(" to ", "–").removesuffix(" km"): tuple(v) for g, *v in of("minutes of a car trip")}
    out = legend({"What people said": SEEN, "The run, with its own cars on the roads": MODEL})
    heading = f' fill="{token("ink")}" font-weight="600"'
    out.append(text(16, 80, "Times as long as at night", more=heading))
    out += pairs(16, 330, 104, 250, slower, 1.45, lambda v: f"{v:.2f}", small=True)
    out.append(text(374, 80, "Minutes of a trip, by its kilometres", more=heading))
    out += pairs(374, 330, 104, 250, minutes, max(max(v) for v in minutes.values()), lambda v: f"{v:.0f}", small=True)
    said = "How many times as long as at night a car trip takes, by part of the day, and its minutes by distance"
    picture("own-times", 280, "How long a car trip takes, as people said and in the run", said, out)


def riders(check: pl.DataFrame) -> None:
    """How often people board each kind of line on a weekday, by the tickets and in the run."""
    rows = check.filter(pl.col("measure") == "boardings by kind of line").select("group", "seen", "model").iter_rows()
    both = {kind.capitalize(): (seen / 1000, model / 1000) for kind, seen, model in rows}
    out = legend({"Tickets of October 2025": SEEN, "The run": MODEL})
    out += pairs(16, 688, 84, 236, both, max(max(v) for v in both.values()), lambda v: f"{v:.0f}")
    said = "How often people board on a weekday, in thousands, by the kind of line: " + ", ".join(
        f"{kind} {seen:.0f} by the tickets and {model:.0f} in the run" for kind, (seen, model) in both.items()
    )
    picture("riders", 268, "Boardings on a weekday, in thousands", said, out)


def full_roads(work: Path, run: Path, zones: pl.DataFrame) -> None:
    """The main roads within 30 km of the city centre in the morning, by how many of the cars that they can take are on them."""
    roads = next((run / "outputs").rglob("links.parquet"))
    full = pl.read_parquet(roads).filter(pl.col("period") == "AM").select(part_of="link_id", full="volume_to_capacity")
    nodes = pl.read_parquet(work / "network/nodes.parquet")
    main = pl.col("class").is_in(["motorway", "trunk", "primary"])
    links = (
        pl.read_parquet(work / "network/links.parquet").filter(main).select("link_id", "class", "from_node", "to_node")
    )
    links = links.join(pl.read_parquet(work / "network/part_of.parquet"), on="link_id").join(full, on="part_of")
    for end in ("from", "to"):
        links = links.join(nodes.rename({"node": f"{end}_node", "x": f"x_{end}", "y": f"y_{end}"}), on=f"{end}_node")
    middle = zones.sort("km_to_city").row(0, named=True)
    scale, high = WIDE / 60_000, 470
    at = lambda end: (
        (WIDE / 2 + (pl.col(f"x_{end}") - middle["x"]) * scale).round(1),
        (70 + (high - 70) / 2 - (pl.col(f"y_{end}") - middle["y"]) * scale).round(1),
    )
    (x1, y1), (x2, y2) = at("from"), at("to")
    links = links.with_columns(a=x1, b=y1, c=x2, d=y2)
    lines = []
    for _, road in links.group_by("part_of", maintain_order=True):
        after = {a: (b, xy) for a, b, *xy in road.select("from_node", "to_node", "c", "d").iter_rows()}
        node = next(iter(set(after) - {b for b, _ in after.values()}), road["from_node"][0])
        points = [list(road.filter(pl.col("from_node") == node).select("a", "b").row(0))]
        while node in after:
            node, xy = after.pop(node)
            if node not in after or max(abs(xy[0] - points[-1][0]), abs(xy[1] - points[-1][1])) >= 2:
                points.append(xy)
        if any(0 < x < WIDE and 70 < y < high for x, y in points):
            lines.append((road["class"][0], road["full"][0], "M" + "L".join(f"{x:g},{y:g}" for x, y in points)))
    drawn = pl.DataFrame(lines, schema=["class", "full", "path"], orient="row")
    # both ways of a road lie on the same line: the fuller one is drawn last
    kinds = (0, 0.8, token("edge"), "less than 80% of what it can take"), (0.8, 1.0, token("focus-soft"), "80 to 100%"), (1.0, 99, MODEL, "more")  # fmt: skip
    out = legend({name: colour for *_, colour, name in kinds})
    out.append(
        f'<clipPath id="city"><rect y="64" width="{WIDE}" height="{high - 64}"/></clipPath><g clip-path="url(#city)">'
    )
    for low, up, colour, _ in kinds:
        for wide, classes in ((1.4, ["primary", "trunk"]), (2.8, ["motorway"])):
            here = drawn.filter(pl.col("full") >= low, pl.col("full") < up, pl.col("class").is_in(classes))
            path = "".join(here["path"].unique(maintain_order=True))
            out.append(f'<path d="{path}" fill="none" stroke="{colour}" stroke-width="{wide}"/>')
    out.append("</g>")
    out.append(text(WIDE / 2 + 8, 70 + (high - 70) / 2 - 8, "City", more=f' font-weight="600" fill="{token("ink")}"'))
    said = "Map of the main roads around Brisbane from 6 to 9 in the morning. Those with more cars than they can take are violet"
    picture("full-roads", high + 10, "Main roads around the city from 6:00 to 9:00, in the run", said, out)


def shares(bundle: Bundle, values: np.ndarray) -> pl.DataFrame:
    """key, alternative, chosen, share: how likely each person is to choose each alternative, with these values."""
    made = bundle.utilities(values).with_columns(
        pl.col("alternative").cast(pl.String), scale=pl.lit(1.0), nest="alternative"
    )
    for nest in bundle.about["nests"]:  # none is in another
        row = (pl.col("name") == "mu") & (pl.col("index") == nest["name"])
        scale = values[bundle.coefficients.select(row.fill_null(False).arg_true()).item()]
        inside = pl.when(pl.col("alternative").is_in(nest["members"]))
        made = made.with_columns(
            scale=inside.then(scale).otherwise("scale"), nest=inside.then(pl.lit(nest["name"])).otherwise("nest")
        )
    made = made.with_columns(own=pl.col("utility") / pl.col("scale"))
    of = [bundle.key, "nest"]
    made = made.with_columns(own=(pl.col("own") - pl.col("own").max().over(of)).exp(), top=pl.col("own").max().over(of))
    made = made.with_columns(
        within=pl.col("own") / pl.col("own").sum().over(of), all=pl.col("own").sum().over(of).log()
    )
    made = made.with_columns(all=(pl.col("top") + pl.col("all")) * pl.col("scale"))
    made = made.with_columns(all=(pl.col("all") - pl.col("all").max().over(bundle.key)).exp())
    whole = (pl.col("all") * pl.col("within")).sum().over(bundle.key)  # each nest once
    made = made.with_columns(share=pl.col("all") * pl.col("within") / whole)
    return made.drop("scale", "nest", "own", "top", "within", "all")


def fitted(work: Path, estimation: str, model: str) -> tuple[Bundle, np.ndarray]:
    """A model's bundle, and its values after the fit in the order the bundle has them."""
    bundle = Bundle(work / "estimate/project/runs" / estimation / "estimation" / model)
    new = load_coefficients(work / "estimate/project/packages/activitysim/models" / f"{model}.csv")
    old = bundle.coefficients.with_columns(pl.col("index", "alt").fill_null(""))
    both = old.join(new, on=["name", "index", "alt"], how="left", maintain_order="left", suffix="_new")
    return bundle, both.select(pl.coalesce("value_new", "value")).to_series().to_numpy()


def to_work(work: Path, zones: pl.DataFrame, skims) -> None:
    """How far from home people work: the survey and the model."""
    bundle, values = fitted(work, "destinations", "workplace_location")
    place = {z: i for i, z in enumerate(zones["zone_id"])}
    made = shares(bundle, values).join(bundle.choosers.select(bundle.key, "home_zone_id", "weight"), on=bundle.key)
    at = [made[c].cast(pl.Int64).replace_strict(place).to_numpy() for c in ("home_zone_id", "alternative")]
    made = made.with_columns(km=pl.Series(skims["CAR_DIST"][:][at[0], at[1]]))
    rows, total = {}, len(bundle.choosers)
    for low, high, name in (
        (-1, 2, "under 2"),
        (2, 5, "2 to 5"),
        (5, 10, "5 to 10"),
        (10, 15, "10 to 15"),
        (15, 20, "15 to 20"),
        (20, 30, "20 to 30"),
        (30, 50, "30 to 50"),
        (50, 999, "over 50 km"),
    ):
        here = made.filter(pl.col("km") > low, pl.col("km") <= high)
        rows[name] = (100 * here["chosen"].cast(pl.Float64).sum() / total, 100 * here["share"].sum() / total)
    out = legend({"Survey, 2017 to 2024": SEEN, "Model": MODEL})
    out += pairs(16, 688, 80, 250, rows, max(max(r) for r in rows.values()), lambda v: f"{v:.0f}%")
    picture(
        "to-work",
        284,
        f"How far from home people work ({total:,} workers)",
        "Share of workers by distance to work, survey and model",
        out,
    )


def modes(work: Path, zones: pl.DataFrame, skims) -> None:
    """The share of each way to travel by how far a tour goes: the survey and the model."""
    bundle, values = fitted(work, "modes", "tour_mode_choice")
    place = {z: i for i, z in enumerate(zones["zone_id"])}
    tours = bundle.choosers.select(bundle.key, "origin", "destination")
    a, b = (tours[c].cast(pl.Int64).replace_strict(place).to_numpy() for c in ("origin", "destination"))
    tours = tours.with_columns(km=pl.Series(skims["CAR_DIST"][:][a, b]))
    groups = {"By car": (*CAR, "RIDE"), "On foot": ("WALK",), "By bike": ("BIKE",), "By transit": TRANSIT}
    made = shares(bundle, values).join(tours.select(bundle.key, "km"), on=bundle.key)
    out = legend({"Survey, 2017 to 2024": SEEN, "Model": MODEL})
    for i, (name, members) in enumerate(groups.items()):
        x, y = 16 + 356 * (i % 2), 66 + 176 * (i // 2)
        rows = {}
        for low, high, said in (
            (-1, 2, "under 2"),
            (2, 5, "2 to 5"),
            (5, 10, "5 to 10"),
            (10, 20, "10 to 20"),
            (20, 999, "over 20 km"),
        ):
            here = made.filter(pl.col("km") > low, pl.col("km") <= high)
            total = here[bundle.key].n_unique()
            mine = here.filter(pl.col("alternative").cast(pl.String).is_in(members))
            rows[said] = (100 * mine["chosen"].cast(pl.Float64).sum() / total, 100 * mine["share"].sum() / total)
        out.append(text(x, y + 14, name, more=f' fill="{token("ink")}" font-weight="600"'))
        out += pairs(
            x,
            332,
            y + 40,
            y + 140,
            rows,
            max(max(r) for r in rows.values()),
            lambda v: f"{v:.0f}%" if v >= 9.5 else f"{v:.1f}%",
            small=True,
        )
    picture(
        "modes-by-distance",
        426,
        f"Share of tours by how far they go ({len(tours):,} tours)",
        "Share of car, walk, bike and transit tours by distance, survey and model",
        out,
    )


def nest(work: Path) -> None:
    """Where tours go when driving alone gets a little worse: the ways by car are in one nest, so most of them stay in a car."""
    bundle, values = fitted(work, "modes", "tour_mode_choice")
    kept = bundle.utilities
    before = shares(bundle, values).group_by(pl.col("alternative").cast(pl.String)).agg(pl.col("share").sum())
    alone = pl.when(pl.col("alternative").cast(pl.String) == "DRIVEALONE").then(0.1).otherwise(0.0)
    bundle.utilities = lambda x: kept(x).with_columns(pl.col("utility") - alone)  # type: ignore[method-assign]
    after = shares(bundle, values).group_by(pl.col("alternative").cast(pl.String)).agg(now=pl.col("share").sum())
    more = {a: now - was for a, was, now in before.join(after, on="alternative").iter_rows()}
    ways = {"drive with others": CAR[1:], "ride along": ("RIDE",), "walk": ("WALK",), "go by transit": TRANSIT,
            "cycle": ("BIKE",), "taxi, school bus": ("RIDEHAIL", "SCHOOL_BUS")}  # fmt: skip
    exact = {name: 100 * sum(more[a] for a in members) / -more["DRIVEALONE"] for name, members in ways.items()}
    whole = {
        name: int(v) for name, v in exact.items()
    }  # whole tours that add up to 100: the rest goes to the largest parts left
    for name in sorted(exact, key=lambda name: whole[name] - exact[name])[: 100 - sum(whole.values())]:
        whole[name] += 1
    rows = {name: (float(v),) for name, v in whole.items()}
    stay = whole["drive with others"] + whole["ride along"]
    out = [f'<rect x="20" y="44" width="230" height="188" rx="8" fill="{token("wash")}"/>']
    out.append(text(135, 64, f"{stay} stay in a car", "middle", f' font-weight="600" fill="{token("ink")}"'))
    most = max(v for (v,) in rows.values())
    out += pairs(20, 690, 90, 206, rows, most, lambda v: f"{v:.0f}", True, (MODEL,))
    said = f"Of 100 tours that stop driving alone {stay} go on in a car: " + ", ".join(
        f"{v:.0f} {name}" for name, (v,) in rows.items()
    )
    picture("by-car-nest", 246, "Driving alone gets a little worse, and 100 tours stop: how do they go now?", said, out)


LINES = {  # of work
    "Offices": ("financial", "it", "professional", "publicAdmin", "admin"),
    "Health": ("health",),
    "Trades": ("construction", "transport", "manufacturing", "utilities", "mining", "agriculture", "wholesale"),
    "Shops, food": ("retail", "accom"),
    "Education": ("education",),
}


def who_has_what(zones: pl.DataFrame) -> None:
    """What the survey says of two things that the models read: cars by kind of dwelling, and who works in the city."""
    homes, people = (pl.read_parquet(CITY / f"survey/inputs/{name}.parquet") for name in ("households", "persons"))
    cars = dict(homes.group_by("dwelling").agg(pl.col("auto_ownership").mean()).iter_rows())
    seen = people.filter(pl.col("pemploy") < 3, pl.col("workplace_seen").is_not_null())
    seen = seen.join(zones.select(workplace_seen="zone_id", near=pl.col("km_to_city") < 2), on="workplace_seen")
    near = {name: (100 * seen.filter(pl.col("industry").is_in(of))["near"].mean(),) for name, of in LINES.items()}
    own = {name: (cars[kind],) for name, kind in (("House", "house"), ("Townhouse", "townhouse"), ("Flat", "flat"))}
    strong = f' fill="{token("ink")}" font-weight="600"'
    out = [text(16, 56, "Cars of a home", more=strong), text(300, 56, "Works within 2 km of the centre", more=strong)]
    out += pairs(16, 240, 84, 196, own, 1.8, lambda v: f"{v:.2f}", colours=(SEEN,))
    out += pairs(300, 404, 84, 196, near, 36, lambda v: f"{v:.0f}%", colours=(SEEN,))
    said = "In the survey, cars of a home: " + ", ".join(f"{name.lower()} {v:.2f}" for name, (v,) in own.items())
    said += ". People who work within 2 km of the centre: " + ", ".join(
        f"{n.lower()} {v:.0f}%" for n, (v,) in near.items()
    )
    picture("who-has-what", 226, "Homes in flats have fewer cars, and office workers are in the city centre", said, out)


def who_when_where(skims) -> None:
    """What the survey says of two more: who is off to work before seven, and how far other tours go on a day of work."""
    inputs = CITY / "survey/inputs"
    homes = pl.read_parquet(inputs / "households.parquet").filter(~pl.col("base_year"))
    people = pl.read_parquet(inputs / "persons.parquet").join(homes, on="household_id")
    tours = pl.read_parquet(inputs / "tours.parquet").join(people, on="person_id")
    work = tours.filter(pl.col("tour_type") == "work")
    early = {
        name: (100 * (work.filter(pl.col("industry").is_in(of))["start"] < 14).mean(),) for name, of in LINES.items()
    }
    rest = tours.filter(pl.col("tour_category") == "non_mandatory", pl.col("destination_seen") > 0)
    at = [rest[name].to_numpy() - 1 for name in ("home_zone_id", "destination_seen")]
    rest = rest.with_columns(km=pl.Series(skims["CAR_DIST"][:][at[0], at[1]]), busy=pl.col("cdap_activity") == "M")
    km = dict(rest.group_by("busy").agg(pl.col("km").mean()).iter_rows())
    far = {"Work or school": (km[True],), "Neither": (km[False],)}
    strong = f' fill="{token("ink")}" font-weight="600"'
    out = [text(16, 56, "Km to other places, on a day of", more=strong)]
    out += [text(300, 56, "Leaves for work before 7:00", more=strong)]
    out += pairs(16, 240, 84, 196, far, 8, lambda v: f"{v:.1f}", colours=(SEEN,))
    out += pairs(300, 404, 84, 196, early, 70, lambda v: f"{v:.0f}%", colours=(SEEN,))
    said = f"In the survey, other tours go {km[True]:.1f} km on a day of work or school and {km[False]:.1f} on others. "
    said += "Leave for work before 7:00: " + ", ".join(f"{n.lower()} {v:.0f}%" for n, (v,) in early.items())
    picture("who-when-where", 226, "A day of work keeps other tours near home, and trades start early", said, out)


def half_hours(work: Path) -> None:
    """When workers leave home and when children leave school, by the half hour: the survey and the model."""
    out = legend({"Survey, 2017 to 2024": SEEN, "Model": MODEL})
    top, base, wide = 104, 224, 336
    for k, (title, estimation, model, end, halves) in enumerate(
        (
            ("Workers leave home", "work_times", "mandatory_tour_scheduling_work", "start", range(10, 20)),
            ("Pupils leave school", "times", "mandatory_tour_scheduling_school", "end", range(28, 38)),
        )
    ):
        bundle, values = fitted(work, estimation, model)
        at = pl.read_csv(ALTERNATIVES).select(pl.int_range(pl.len()).alias("alternative"), half=end)
        made = shares(bundle, values).with_columns(pl.col("alternative").cast(pl.Int64)).join(at, on="alternative")
        if model.endswith("school"):  # up to 17: who studies later comes and goes at any time
            made = made.join(bundle.choosers.filter(pl.col("segment") < 3), on=bundle.key, how="semi")
        found = made.group_by("half").agg(pl.col("chosen").cast(pl.Float64).sum(), pl.col("share").sum())
        rows = {half: (chosen, share) for half, chosen, share in found.iter_rows()}
        total = sum(chosen for chosen, _ in rows.values())
        most, x0, step = max(max(rows[h]) for h in halves), 16 + 352 * k, wide / len(halves)
        out.append(text(x0, 78, title, more=f' fill="{token("ink")}" font-weight="600"'))
        out.append(f'<path d="M{x0},{base}h{wide}" stroke="{token("edge")}"/>')
        for i, half in enumerate(halves):
            x, (seen, said) = x0 + step * i, (base - (base - top) * v / most for v in rows[half])
            out += [bar(x + 2, seen, step - 4, base, SEEN), bar(x + 9, said, step - 18, base, MODEL)]
            share = f"{100 * rows[half][0] / total:.0f}%"
            out.append(text(x + step / 2, min(seen, said) - 5, share, "middle", ' font-size="11"'))
            out.append(text(x + step / 2, base + 16, clock(half / 2), "middle", ' font-size="11"'))
    said = (
        "Share of workers who leave home, and of pupils who leave school, in each half hour: the survey and the model"
    )
    picture("half-hours", 252, "Two half hours of the same hour can be very different", said, out)


GROUPS = {
    "Drive alone": ("DRIVEALONE",),
    "Drive with others": ("SHARED2", "SHARED3"),
    "Passenger": ("RIDE",),
    "Walk": ("WALK",),
    "Bike": ("BIKE",),
    "Transit": TRANSIT,
    "Other": ("SCHOOL_BUS", "RIDEHAIL"),
}
KINDS = {"work": "Work", "school": "School", "together": "Together", "escort": "Bring someone", "othdiscr": "Leisure",
         "shopping": "Shopping", "othmaint": "Errands", "social": "Visits", "eatout": "Eat out", "from work": "From work"}  # fmt: skip


def first_run(check: pl.DataFrame) -> None:
    """The run beside the survey that no model was fitted on: modes, and tours by what they are for."""
    of = lambda name: check.filter(pl.col("measure") == name)
    out = legend({"Survey, 2025 and 2026": SEEN, "Model": MODEL})
    out.append(text(16, 80, "Share of tours by mode", more=f' fill="{token("ink")}" font-weight="600"'))
    mode = of("tour mode")
    rows = {}
    for name, members in GROUPS.items():
        here = mode.filter(pl.col("group").is_in(members)).select(pl.col("seen", "model").sum() * 100)
        rows[name] = here.row(0)
    say = lambda v: f"{v:.0f}%" if v >= 9.5 else f"{v:.1f}%"
    out += pairs(16, 688, 106, 210, rows, max(max(r) for r in rows.values()), say, small=True)
    out.append(text(16, 262, "Tours for each 100 people a day", more=f' fill="{token("ink")}" font-weight="600"'))
    seen = {g: (a * 100, b * 100) for g, a, b in of("tours a person a day").drop("measure").iter_rows()}
    rows = {said: seen[g] for g, said in KINDS.items()}
    out += pairs(
        16,
        688,
        288,
        392,
        rows,
        max(max(r) for r in rows.values()),
        lambda v: f"{v:.0f}" if v >= 9.5 else f"{v:.1f}",
        small=True,
    )
    picture(
        "first-run",
        426,
        "The first run beside a survey that it has not seen",
        "Share of tours by mode and tours for each 100 people, in the survey of 2025 and 2026 and in the run",
        out,
    )


HOW = {
    "DRIVEALONE": "drives", "SHARED2": "drives", "SHARED3": "drives", "RIDE": "somebody drives", "WALK": "on foot", "BIKE": "by bike",
    "WALK_TRANSIT": "by transit", "PARK_RIDE": "park and ride", "KISS_RIDE": "dropped at a station", "RIDEHAIL": "by taxi",
}  # fmt: skip


def home_with_one_car(run: Path, km: np.ndarray) -> pl.DataFrame:
    """The day of a home of two drivers and one car: one leaves it at a station to go to work, the other wants it meanwhile, and has it
    later. Of the homes where neither driver makes a stop, and no way of theirs is shorter than a kilometre, the first."""
    made = lambda name: pl.read_parquet(run / f"outputs/activitysim/synthetic_{name}.parquet")
    people = made("persons").select("person_id", "household_id", "sex", "age", "licence")
    drivers = people.filter("licence").group_by("household_id").agg(pl.len(), pl.col("sex").n_unique())
    homes = made("households").filter(auto_ownership=1).join(drivers.filter(len=2, sex=2), on="household_id")
    tours = made("tours").filter(pl.col("tour_category") != "atwork").join(people, on="person_id")
    tours = tours.join(homes.select("household_id", "home_zone_id"), on="household_id").sort("household_id", "start")
    drive = tours.filter(pl.col("licence"), (pl.col("stop_frequency") == "0out_0in").all().over("person_id"))
    index = lambda t, name: (
        t[name].cast(pl.Int64).to_numpy() - 1
    )  # a station is a float in the tables, as not every tour has one
    between = lambda t, a, b: pl.Series(km[index(t, a), index(t, b)])
    parked = drive.filter(tour_mode="PARK_RIDE", tour_type="work")
    near, far = between(parked, "home_zone_id", "station"), between(parked, "station", "destination_id")
    parked = parked.filter(near > 1, far > 1)
    others = drive.join(parked.select("household_id", gone="sex", left="start", back="end"), on="household_id")
    others = others.filter(pl.col("sex") != pl.col("gone"))
    without = others.filter(~pl.col("car_available"), pl.col("start").is_between("left", "back", closed="left"))
    later = others.filter(pl.col("car") > 0, pl.col("start") >= pl.col("back"), pl.col("tour_category") != "joint")
    later = later.filter(between(later, "home_zone_id", "destination_id") > 1)
    without = without.filter(
        pl.col("tour_mode") != "RIDE", pl.col("household_id").is_in(later["household_id"].implode())
    )
    return tours.filter(pl.col("household_id") == without["household_id"].min())


Row = list[
    tuple[float, float, list[str], bool]
]  # of each time out: the hours from and to, what to call it, the longest first, and whether with the car


def out_from(tour: dict) -> tuple[float, float]:
    """The hours from and to which a tour is out. The model counts in half hours: 17 is 8:30."""
    return tour["start"] / 2, max(tour["end"], tour["start"] + 1) / 2


def clock(hour: float) -> str:
    return f"{int(hour)}:{int(hour % 1 * 60):02d}"


def day(name: str, title: str, said: list[str], rows: dict[str, Row], lifts: list[tuple[str, str, float]]) -> None:
    """The hours of a home: who is out when, and where the car is. lifts: who drives whom, and when."""
    x = lambda hour: 96 + (hour - 5) * 33.5  # from 5:00 to 23:00
    high = 86 + 52 * len(rows)
    out = legend({"out with the car": MODEL, "out without it": NEAR, "at home": token("wash")})
    out += [text(x(h), 78, f"{h}:00", "middle", ' font-size="11"') for h in range(6, 23, 2)]
    out += [f'<path d="M{x(h):.1f},86V{high}" stroke="{token("line")}"/>' for h in range(6, 23, 2)]
    beside = f' font-size="12" fill="{token("ink")}"'
    top = {of: 96 + 52 * i for i, of in enumerate(rows)}
    last = max((top[child] for _, child, _ in lifts), default=0)  # the lines of the lifts go down to this bar
    for of, times in rows.items():
        y = top[of]
        out.append(text(16, y + 14, of, more=f' font-weight="600" fill="{token("ink")}"'))
        out.append(
            f'<rect x="{x(5):.1f}" y="{y}" width="{x(23) - x(5):.1f}" height="18" rx="4" fill="{token("wash")}"/>'
        )
        for (start, end, words, taken), after in zip(times, [*(t[0] for t in times[1:]), 23.5], strict=True):
            colour = MODEL if taken else NEAR
            out.append(
                f'<rect x="{x(start):.1f}" y="{y}" width="{x(end) - x(start) - 1:.1f}" height="18" rx="4" fill="{colour}"/>'
            )
            lines = [x(hour) for *_, hour in lifts if y < last and start <= hour <= end]
            left = min(lines) + 7 if lines else x(start)
            right = max(lines) if len(set(lines)) > 1 else x(after)
            fits = [said for said in words if 6.3 * len(said) < right - left]
            out.append(over(text(left, y + 33, (fits or words)[0], more=beside), 5))
    for driver, child, hour in lifts:  # a line from the one's bar to the other's, with a dot in each
        at = x(hour)
        out.append(
            f'<path d="M{at:.1f},{top[driver] + 9}V{top[child] + 9}" stroke="{token("ink")}" stroke-width="1.5"/>'
        )
        out += [f'<circle cx="{at:.1f}" cy="{top[of] + 9}" r="4" fill="{token("ink")}"/>' for of in (driver, child)]
    picture(name, high + 8, title, ". ".join(said), out)


def one_car(run: Path, zones: pl.DataFrame, km: np.ndarray) -> None:
    """Who of that home is out when, and where the car is."""
    made = home_with_one_car(run, km)
    suburb = suburbs(zones)
    rows: dict[str, Row] = {"Ann": [], "Ben": []}  # the drivers, by their sex
    said, car = [], []
    for tour in made.iter_rows(named=True):
        name = ("Ann" if tour["sex"] == 2 else "Ben") if tour["licence"] else f"Aged {tour['age']}"
        hours, taken = out_from(tour), tour["car"] > 0
        what, how, where = KINDS[tour["tour_type"]].lower(), HOW[tour["tour_mode"]], suburb[tour["destination_id"]]
        rows.setdefault(name, []).append((*hours, [f"{what}, {how}, {where}", f"{what}, {how}", what], taken))
        place = f"at {suburb[int(tour['station'])]} station" if tour["station"] else f"with {name}"
        said.append(
            f"{name}, from {clock(hours[0])} to {clock(hours[1])}: {what}, {how}, {where}"
            + f". The car is {place}" * taken
        )
        if taken:
            car.append((*hours, [place], True))
    home = suburb[made["home_zone_id"][0]]
    print(f"one-car.svg: household {made['household_id'][0]} of {run.name}, in {home}")
    day("one-car", f"One car and two drivers, a home in {home}", said, {**rows, "Their car": car}, [])


def suburbs(zones: pl.DataFrame) -> dict[int, str]:
    return {zone: name.removesuffix(" (Qld)") for zone, name in zones.select("zone_id", "suburb").iter_rows()}


def home_with_a_school_run(run: Path, km: np.ndarray, walk: np.ndarray) -> int:
    """A home with one car, two parents who work and two children, who live within 2 km of their school. One parent takes both there from
    8:00 or 8:30, on the way to work, and home again on the way back. The other found no car left, and goes by transit. Nobody does anything else.
    Of these homes, the one nearest to its school and its places of work."""
    made = lambda name: pl.read_parquet(run / f"outputs/activitysim/synthetic_{name}.parquet")
    homes = made("households").filter(auto_ownership=1, hhsize=4).drop_nulls("chauf2_id")
    children = made("persons").filter(pl.col("age").is_between(5, 12), pl.col("run_rank") > 0).group_by("household_id")
    children = children.agg(pl.len(), pl.col("age").n_unique()).filter(len=2, age=2)
    people = made("persons").select("person_id", "household_id")
    tours = made("tours").join(people, on="person_id").with_columns(tours=pl.len().over("household_id"))
    tours = tours.filter(tours=4).join(children, on="household_id", how="semi")
    tours = tours.join(homes.select("household_id", "home_zone_id"), on="household_id")
    school = tours.filter(tour_type="school").unique("household_id").select("household_id", school="destination_id")
    drives = tours.filter(num_escortees=2, stop_frequency="1out_1in", tour_mode="SHARED3").filter(
        pl.col("start").is_in([16, 17]), school_esc_outbound="ride_share", school_esc_inbound="ride_share"
    )
    rides = made("trips").filter(pl.col("trip_mode") != "WALK_TRANSIT")["tour_id"].implode()
    others = tours.filter(tour_type="work", tour_mode="WALK_TRANSIT", car_available=False)
    others = others.filter(~pl.col("tour_id").is_in(rides)).select("household_id", other="destination_id")
    found = drives.join(others, on="household_id").join(school, on="household_id")
    between = lambda way, a, b: way[found[a].to_numpy() - 1, found[b].to_numpy() - 1]
    far = between(km, "school", "destination_id") + between(km, "home_zone_id", "other")
    found = found.with_columns(far=far, near=between(walk, "home_zone_id", "school")).filter(pl.col("near") < 2)
    return found.sort("far", "household_id")["household_id"][0]


def school_run(runs: Path, zones: pl.DataFrame, km: np.ndarray, walk: np.ndarray) -> None:
    """Who of that home is out when, who drives the children, and where the car is: today, and when pupils near their school walk."""
    home = home_with_a_school_run(runs / "base", km, walk)
    suburb = suburbs(zones)
    for run, name, when in (("base", "school-run", ""), ("walk_to_school", "school-run-walk", ", when the children walk to school")):  # fmt: skip
        made = lambda table, run=run: pl.read_parquet(runs / run / f"outputs/activitysim/synthetic_{table}.parquet")
        people = made("persons").filter(household_id=home).select("person_id", "sex", "age")
        tours = made("tours").join(people, on="person_id").sort("start", "tour_id")
        names = {
            person: ("Ann" if sex == 2 else "Ben") if age > 17 else f"Aged {age}"
            for person, sex, age in people.iter_rows()
        }
        rows: dict[str, Row] = {of: [] for of in ("Ann", *sorted(set(names.values()) - {"Ann", "Ben"}, key=len), "Ben")}
        said, car, lifts = [], [], []
        for tour in tours.iter_rows(named=True):
            of, where = names[tour["person_id"]], suburb[tour["destination_id"]]
            hours, taken = out_from(tour), tour["car"] > 0
            what, how = KINDS[tour["tour_type"]].lower(), HOW[tour["tour_mode"]]
            if tour["num_escortees"]:
                how, driver = "by way of the school", of
            elif tour["school_esc_outbound"]:
                how = f"{driver} drives"
                lifts += [(driver, of, hours[0] + 0.25), (driver, of, hours[1] - 0.25)]
            rows[of].append((*hours, [f"{what}, {how}, {where}", f"{what}, {how}", what], taken))
            said.append(
                f"{of}, from {clock(hours[0])} to {clock(hours[1])}: {what}, {how}, {where}"
                + f". The car is with {of}" * taken
            )
            if taken:
                car.append((*hours, [f"with {of}", of], True))
        lives = suburb[made("households").filter(household_id=home)["home_zone_id"][0]]
        print(f"{name}.svg: household {home} of {run}, in {lives}")
        title = f"One car, two parents who work, and two children: a home in {lives}{when}"
        day(name, title, said, {**rows, "Their car": car}, lifts)


def takes_the_car(check: pl.DataFrame) -> None:
    """Which tours take a car where a home has fewer of them than drivers, in the survey and in the run."""
    found = check.filter(pl.col("measure") == "takes a car, where a home has too few").sort("seen", descending=True)
    rows = {KINDS[g]: (seen * 100, model * 100) for g, seen, model in found.drop("measure").iter_rows()}
    out = legend({"Survey, 2017 to 2026": SEEN, "Model": MODEL})
    out += pairs(16, 688, 78, 190, rows, 100, lambda v: f"{v:.0f}%", small=True)
    picture(
        "takes-the-car",
        224,
        "Who takes the car, where a home has fewer cars than drivers",
        "Share of the drivers' tours that take a car of the home, by what the tour is for, in the survey and in the run",
        out,
    )


def rides(check: pl.DataFrame) -> None:
    """Who drives the children to school, and home again, in the survey and in the run."""
    ways = {"who drives a child to school": "To school", "who drives a child home from school": "Home from school"}
    out = legend({"Survey, 2025 and 2026": SEEN, "Model": MODEL})
    of = lambda way: check.filter(pl.col("measure") == way).sort("group")
    most = max(of(way).select(pl.max_horizontal("seen", "model").max()).item() for way in ways) * 100
    for k, (way, title) in enumerate(ways.items()):
        rows = {
            g[0].upper() + g[1:]: (seen * 100, model * 100) for g, seen, model in of(way).drop("measure").iter_rows()
        }
        out.append(text(16 + 352 * k, 80, title, more=f' fill="{token("ink")}" font-weight="600"'))
        out += pairs(16 + 352 * k, 336, 106, 200, rows, most, lambda v: f"{v:.0f}%", small=True)
    picture(
        "rides",
        234,
        "Who drives the children, of 100 under 18 who go to school",
        "Share of the children who are driven by a parent on the way to or from work, by a parent only for it, and by nobody of the home, "
        "to school and home, in the survey and in the run",
        out,
    )


def school_policies(runs: Path) -> None:
    """The cars that set out in each half hour of the day, as it is and with each of two policies for schools. Who is only driven adds none."""
    policies = {"walk_to_school": "Pupils near their school walk or cycle", "high_schools_later": "High schools 30 minutes later"}  # fmt: skip
    # the half hours that change most, and how each number stands over its bar: 16 is 8:00
    told = {
        "walk_to_school": {16: "middle", 29: "end", 30: "start"},
        "high_schools_later": {15: "end", 17: "start", 29: "end", 31: "start"},
    }

    def by_half_hour(run: str) -> dict[int, int]:
        made = lambda name: pl.scan_parquet(runs / run / f"outputs/activitysim/synthetic_{name}.parquet")
        drives = pl.all_horizontal(pl.col("tour_mode", "trip_mode").is_in([*CAR, "PARK_RIDE"]))
        trips = (
            made("trips")
            .select("tour_id", "trip_mode", "depart")
            .join(made("tours").select("tour_id", "tour_mode"), on="tour_id")
        )
        trips = trips.filter(drives, pl.col("depart").is_between(11, 39))  # from 5:30 to 20:00
        return dict(trips.group_by("depart").len().sort("depart").collect().iter_rows())

    today, then = by_half_hour("base"), {name: by_half_hour(name) for name in policies}
    top, base, wide, most = 104, 224, 336, max(max(of.values()) for of in (today, *then.values()))
    out = legend({"Today": SEEN, "With the policy": MODEL})
    for k, (name, title) in enumerate(policies.items()):
        x0, step = 16 + 352 * k, wide / len(today)
        up = lambda cars: base - (base - top) * cars / most
        out.append(text(x0, 78, title, more=f' fill="{token("ink")}" font-weight="600"'))
        out.append(f'<path d="M{x0},{base}h{wide}" stroke="{token("edge")}"/>')
        for i, (half, cars) in enumerate(today.items()):
            x, new = x0 + step * i, then[name][half]
            out += [bar(x + 1, up(cars), step - 2, base, SEEN), bar(x + 3.5, up(new), step - 7, base, MODEL)]
            if anchor := told[name].get(half):
                change = f"{(new / cars - 1) * 100:+.0f}%".replace("-", "\u2212")
                look = f' font-size="11" fill="{MODEL}" font-weight="600"'
                at = {"end": x + step - 2, "middle": x + step / 2, "start": x + 2}[anchor]
                out.append(text(at, min(up(cars), up(new)) - 5, change, anchor, look))
            if half % 6 == 0:
                out.append(text(x + step / 2, base + 16, clock(half / 2), "middle", ' font-size="11"'))
    said = "Cars that set out in each half hour of a school day, today and when pupils near their school walk or cycle, and today and when high schools start 30 minutes later"
    picture("school-policies", 252, "Cars that set out in each half hour, with two policies for schools", said, out)


def through_the_day(check: pl.DataFrame) -> None:
    """The share of trips that leave in each half hour."""
    rows = check.filter(pl.col("measure") == "half hour a trip leaves").sort(pl.col("group").cast(pl.Int64))
    left, wide, top, base = 40, 664, 70, 220
    hours = rows["group"].cast(pl.Int64).to_list()
    most = max(rows["seen"].max(), rows["model"].max())
    px = lambda h: left + wide * (h - hours[0]) / (hours[-1] - hours[0])
    py = lambda v: base - (base - top) * v / most
    out = legend({"Survey, 2025 and 2026": SEEN, "Model": MODEL})
    for share in (0.02, 0.04, 0.06, 0.08):
        if share > most:
            break
        out.append(f'<path d="M{left},{py(share):.1f}h{wide}" stroke="{token("edge")}" stroke-dasharray="2 4"/>')
        out.append(text(left - 6, py(share) + 4, f"{share:.0%}", "end", ' font-size="11"'))
    out.append(f'<path d="M{left},{base}h{wide}" stroke="{token("edge")}"/>')
    for side, colour in (("seen", SEEN), ("model", MODEL)):
        line = "L".join(f"{px(h):.1f},{py(v):.1f}" for h, v in zip(hours, rows[side], strict=True))
        out.append(f'<path d="M{line}" fill="none" stroke="{colour}" stroke-width="2.5" stroke-linejoin="round"/>')
    for h in range(12, 48, 6):
        out.append(text(px(h), base + 17, clock(h / 2), "middle", ' font-size="11"'))
    picture(
        "through-the-day",
        254,
        "When trips leave, by the half hour",
        "Share of trips by half hour of departure, in the survey and in the run",
        out,
    )


MEASURES = {  # not the cars of a household, which are calibrated to the census
    "days_at_home": "days a week at home",
    "km_to_work": "distance to work",
    "km_to_school": "distance to school",
    "kind_of_day": "work, other or home",
    "mandatory": "tours to work and school",
    "own_tours_for": "what other tours are for",
    "tours_together": "tours made together",
    "km_of_tours": "distance of other tours",
    "starts": "when a tour leaves",
    "ends": "when a tour ends",
    "modes": "mode of a tour",
    "stops": "stops on the way",
    "trip_modes": "mode of a trip",
    "trip_hours": "when a trip leaves",
}


def nearer(before: pl.DataFrame, after: pl.DataFrame) -> None:
    """How far the run is from the households that no model has seen, before and after the calibration, by what is counted."""
    rows = before.join(after, on="summary", suffix="_after")
    left, wide, top, line = 220, 470, 92, 23
    most = max(rows["model"].max(), rows["model_after"].max(), 0.2)
    px = lambda v: left + wide * v / most
    out = legend({"As estimated": SEEN, "Calibrated": MODEL})
    out += [
        f'<path d="M254,38v14" stroke="{token("ink")}" stroke-width="2.5"/>',
        text(263, 48, "The other survey households"),
    ]
    foot = top + line * len(MEASURES)
    for k in range(0, int(most * 100) + 1, 10):
        out.append(f'<path d="M{px(k / 100):.0f},{top - 10}V{foot}" stroke="{token("edge")}" stroke-dasharray="2 4"/>')
        out.append(text(px(k / 100), foot + 16, f"{k}%", "middle", ' font-size="11"'))
    for i, (name, said) in enumerate(MEASURES.items()):
        row, y = rows.row(by_predicate=pl.col("summary") == name, named=True), top + line * (i + 0.5) - 4
        a, b, own = px(row["model"]), px(row["model_after"]), px(row["survey"])
        out.append(text(16, y + 4, said))
        out.append(f'<path d="M{a:.1f},{y}L{b:.1f},{y}" stroke="{NEAR}" stroke-width="3"/>')
        out += [f'<circle cx="{x:.1f}" cy="{y}" r="5" fill="{c}"/>' for x, c in ((a, SEEN), (b, MODEL))]
        out.append(f'<path d="M{own:.1f},{y - 8}v16" stroke="{token("ink")}" stroke-width="2.5"/>')
    picture(
        "nearer",
        foot + 32,
        "How far from 1,500 households that no model has seen",
        "For fourteen things that are counted, how much of the run differs from the households kept aside, before and after the calibration",
        out,
    )


def hours(before: pl.DataFrame, after: pl.DataFrame) -> None:
    """The share of trips that leave in each half hour: the households kept aside, and the run before and after."""
    rows = before.join(after.select("group", "measure", after="model"), on=["measure", "group"])
    rows = rows.filter(pl.col("measure") == "half hour a trip leaves").sort(pl.col("group").cast(pl.Int64))
    left, wide, top, base, at = 40, 664, 70, 220, rows["group"].cast(pl.Int64).to_list()
    most = max(rows["seen"].max(), rows["model"].max(), rows["after"].max())
    px, py = lambda h: left + wide * (h - at[0]) / (at[-1] - at[0]), lambda v: base - (base - top) * v / most
    colours = {"Survey, kept aside": token("ink"), "As estimated": SEEN, "Calibrated": MODEL}
    out = legend(colours)
    for share in (0.02, 0.04, 0.06, 0.08):
        if share > most:
            break
        out.append(f'<path d="M{left},{py(share):.1f}h{wide}" stroke="{token("edge")}" stroke-dasharray="2 4"/>')
        out.append(text(left - 6, py(share) + 4, f"{share:.0%}", "end", ' font-size="11"'))
    out.append(f'<path d="M{left},{base}h{wide}" stroke="{token("edge")}"/>')
    for side, colour, dash in zip(
        ("model", "after", "seen"), (SEEN, MODEL, token("ink")), ("", "", "2 5"), strict=True
    ):
        line = "L".join(f"{px(h):.1f},{py(v):.1f}" for h, v in zip(at, rows[side], strict=True))
        style = f'stroke="{colour}" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"'
        out.append(
            f'<path d="M{line}" fill="none" {style}{f" stroke-dasharray={chr(34)}{dash}{chr(34)}" if dash else ""}/>'
        )
    for h in range(12, 48, 6):
        out.append(text(px(h), base + 17, clock(h / 2), "middle", ' font-size="11"'))
    said = "Share of trips by half hour of departure, in the survey kept aside and in the run before and after the calibration"
    picture("calibrated-hours", 254, "When trips leave, by the half hour", said, out)


def boardings(before: pl.DataFrame, after: pl.DataFrame) -> None:
    """How often people board a line on a weekday, by the part of the day: the tickets, and the run before and after."""
    rows = before.join(after.select("group", "measure", after="model"), on=["measure", "group"], maintain_order="left")
    rows = rows.filter(pl.col("measure") == "boardings a weekday")
    whole = rows.select(pl.col("seen", "model", "after").sum())
    names = {
        "to 8:30": "To 8:30",
        "8:30 to 15:00": "8:30 to 15:00",
        "15:00 to 19:00": "15:00 to 19:00",
        "from 19:00": "From 19:00",
    }
    table = {
        names[r["group"]]: (r["seen"] / 1e3, r["model"] / 1e3, r["after"] / 1e3) for r in rows.iter_rows(named=True)
    }
    table["The whole day"] = tuple(whole[c].item() / 1e3 for c in ("seen", "model", "after"))
    colours = token("ink"), SEEN, MODEL
    out = legend(dict(zip(("Tickets, October 2025", "As estimated", "Calibrated"), colours, strict=True)))
    out += pairs(16, 688, 80, 240, table, max(max(r) for r in table.values()), lambda v: f"{v:.0f}", colours=colours)
    said = "Boardings of buses, trains, trams and ferries on a weekday, in thousands, by tickets and in the run before and after"
    picture("boardings", 274, "Boardings on a weekday, in thousands", said, out)


def commutes(check: pl.DataFrame) -> None:
    """For each of the region's areas, how many of those who live there also work there, and in the inner city."""
    rows = check.filter(pl.col("measure") == "commutes").with_columns(
        home=pl.col("group").str.split(" > ").list.first(), work=pl.col("group").str.split(" > ").list.last()
    )
    rows = rows.with_columns(pl.col("seen", "model") / pl.col("seen", "model").sum().over("home") * 100)
    centre, line, top = "Brisbane Inner City", 24, 92
    areas = [a for a in rows["home"].unique(maintain_order=True) if a != centre]
    out = legend({"Census, 2021": SEEN, "Model": MODEL})
    for k, (name, to) in enumerate([("work in the area they live in", None), ("work in the inner city", centre)]):
        x, wide = 180 + 285 * k, 225
        out.append(text(x, 76, name, more=f' fill="{token("ink")}" font-weight="600"'))
        for share in (0, 50, 100):
            px = x + wide * share / 100
            out.append(
                f'<path d="M{px:.0f},{top - 6}V{top + line * len(areas)}" stroke="{token("edge")}" stroke-dasharray="2 4"/>'
            )
            out.append(text(px, top + line * len(areas) + 16, f"{share}%", "middle", ' font-size="11"'))
        for i, area in enumerate(areas):
            y = top + line * (i + 0.5)
            here = rows.filter(pl.col("home") == area, pl.col("work") == (to or area))
            a, b = (x + wide * here[side].item() / 100 for side in ("seen", "model"))
            out.append(f'<path d="M{a:.1f},{y}L{b:.1f},{y}" stroke="{NEAR}" stroke-width="3"/>')
            out += [f'<circle cx="{px:.1f}" cy="{y}" r="5" fill="{colour}"/>' for px, colour in ((a, SEEN), (b, MODEL))]
            if not k:
                out.append(text(16, y + 4, area))
    picture(
        "commutes",
        top + line * len(areas) + 32,
        "Where the people of each area work",
        "For ten areas, the share of workers who work in their own area and in the inner city, in the census and in the run",
        out,
    )


def cars(before: pl.DataFrame, after: pl.DataFrame) -> None:
    """The cars of the region's households in the census and in both runs, and a dot for each suburb: its homes with two or more."""
    rows = before.join(after.select("group", "measure", after="model"), on=["measure", "group"])
    rows = rows.filter(pl.col("measure") == "cars by suburb").with_columns(
        suburb=pl.col("group").str.head(9), cars=pl.col("group").str.slice(-1).cast(pl.Int64)
    )
    rows = rows.with_columns(homes=pl.col("seen").sum().over("suburb"))
    rows = rows.with_columns(pl.col(c) / pl.col(c).sum().over("suburb") for c in ("seen", "model", "after"))
    every = ((pl.col(c) * pl.col("homes")).sum() / pl.col("homes").sum() for c in ("seen", "model", "after"))
    total = {n: shares for n, *shares in rows.group_by("cars", maintain_order=True).agg(*every).iter_rows()}
    colours = {"Census 2021": token("ink"), "As estimated": SEEN, "Calibrated": MODEL}
    top, size, x0, out = 100, 210, 488, legend(colours)
    out.append(text(16, 78, "Homes by number of cars", more=f' fill="{token("ink")}" font-weight="600"'))
    named = {name: total[n] for n, name in enumerate(("0", "1", "2", "3", "4 or more"))}
    out += pairs(16, 410, top, top + size, named, 0.45, lambda v: f"{100 * v:.0f}%", colours=tuple(colours.values()))
    out.append(text(x0, 78, "Two cars or more", more=f' fill="{token("ink")}" font-weight="600"'))
    px, py = lambda v: x0 + size * v, lambda v: top + size * (1 - v)
    for share in (0, 0.5, 1):
        out.append(f'<path d="M{x0},{py(share):.0f}h{size}" stroke="{token("edge")}" stroke-dasharray="2 4"/>')
        out.append(text(x0 - 6, py(share) + 4, f"{share:.0%}", "end", ' font-size="11"'))
        out.append(text(px(share), top + size + 16, f"{share:.0%}", "middle", ' font-size="11"'))
    out.append(f'<path d="M{px(0)},{py(0)}L{px(1)},{py(1)}" stroke="{token("ink")}" stroke-width="1.5"/>')
    many = rows.filter(pl.col("cars") >= 2).group_by("suburb").agg(pl.col("seen", "after").sum()).sort("suburb")
    for _, seen, run in many.iter_rows():
        out.append(f'<circle cx="{px(seen):.1f}" cy="{py(run):.1f}" r="3" fill="{MODEL}" fill-opacity="0.55"/>')
    out.append(text(x0 + size / 2, top + size + 34, "each suburb in the census", "middle"))
    side = top + size / 2
    out.append(f'<text x="450" y="{side}" text-anchor="middle" transform="rotate(-90 450 {side})">calibrated</text>')
    said = (
        "Homes with no car to four or more, in the census of 2021 and in the run before and after the calibration; "
        "and for each suburb the share with two or more, in the census and in the calibrated run"
    )
    picture("cars-by-suburb", top + size + 48, "Cars of the households, in all and in each suburb", said, out)


def tasha(rows: pl.DataFrame) -> None:
    """What a home that plans together gets right, and where it falls short: the children driven to other places than school while someone
    of the home drives, and the tours that people make only to take someone somewhere."""
    sides = {"Survey": ("survey", SEEN), "Calibrated": ("calibrated", NEAR), "This example": ("tasha", MODEL)}
    panels = (
        ("children's rides while someone of the home drives", "elsewhere", 100, "Of 100 rides of children, not to school,", "those while someone of the home drives"),
        ("tours a person a day", "escort", 1000, "For every 1,000 people a day, the tours", "only to take someone somewhere"),
    )  # fmt: skip
    out, line, top = [], 30, 92
    for k, (measure, group, per, *title) in enumerate(panels):
        x, start, wide = 16 + 352 * k, 122 + 352 * k, 180
        row = rows.filter(pl.col("measure") == measure, pl.col("group") == group).row(0, named=True)
        most = max(row[side] for side, _ in sides.values())
        out += [
            text(x, 52 + 18 * i, said, more=f' fill="{token("ink")}" font-weight="600"') for i, said in enumerate(title)
        ]
        for i, (name, (side, colour)) in enumerate(sides.items()):
            y, value = top + line * i, row[side] * per
            long = wide * row[side] / most
            out += [
                text(x, y + 15, name),
                f'<rect x="{start}" y="{y}" width="{long:.1f}" height="21" rx="3" fill="{colour}"/>',
                text(start + long + 7, y + 15, f"{value:.0f}", more=f' fill="{token("ink")}"'),
            ]
    said = (
        "Children driven to other places than school while someone of the home drives, and tours only to take someone somewhere, "
        "in the survey, in the calibrated model, and in this example"
    )
    picture("tasha", top + 3 * line + 12, "Who drives whom", said, out)


def forecast() -> None:
    """What `compare` and `study` print of faster transit, with their colours: its range of chance, and that of the study."""

    def command(*args: str) -> str:
        env = {**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color"}
        real = [sys.executable, "-m", "choicegraph", *args]
        done = subprocess.run(
            real, cwd=CITY / "calibrated", env=env, stdout=subprocess.PIPE, encoding="utf-8", check=True
        )
        return done.stdout

    few = "--sample", "20000", "--flow", "models"  # without the loop with the roads
    command("run", *few)
    command("run", "--scenario", "faster_transit", *few)
    lines = command("compare", "faster_transit.models").splitlines()
    first = next(i for i, line in enumerate(lines) if "trips_by_mode" in line)
    kept = [*lines[:3], "", *lines[first : lines.index("", first)]]
    typed = "$ choicegraph compare faster_transit.models\n"
    (ROOT / "docs/compare_output/brisbane.txt").write_text(typed + "\n".join(kept) + "\n", encoding="utf-8")
    lines = command("study", "how_sure", *few).splitlines()
    first = next(i for i, line in enumerate(lines) if "90 in 100 runs lie between" in line)
    said = "\n".join(lines[first:]).replace(f"{ROOT}/", "")  # as from the repository's folder
    (ROOT / "docs/study_output/brisbane.txt").write_text(said + "\n", encoding="utf-8")


def main(work: Path) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    zones = pl.read_parquet(CITY / "project/inputs/zones.parquet")
    skims = openmatrix.open_file(str(CITY / "project/inputs/skims.omx"), "r")
    years(work)
    maps(zones, skims)
    car_times(zones, skims)
    to_work(work, zones, skims)
    modes(work, zones, skims)
    nest(work)
    who_has_what(zones)
    who_when_where(skims)
    half_hours(work)
    check = pl.read_csv(CITY / "project/runs/base/check.csv", schema_overrides={"group": pl.String})
    first_run(check)
    through_the_day(check)
    commutes(check)
    after = pl.read_csv(CITY / "calibrated/runs/base/check.csv", schema_overrides={"group": pl.String})
    nearer(*(pl.read_csv(CITY / f"{name}/runs/base/gaps.csv") for name in ("project", "calibrated")))
    hours(check, after)
    boardings(check, after)
    cars(check, after)
    takes_the_car(after)
    one_car(CITY / "calibrated/runs/base", zones, skims["CAR_DIST"][:])
    rides(after)
    school_run(CITY / "calibrated/runs", zones, skims["CAR_DIST"][:], skims["WALK_DIST"][:])
    school_policies(CITY / "calibrated/runs")
    lights()
    own_times(after)
    riders(after)
    full_roads(work, CITY / "calibrated/runs/base", zones)
    tasha(pl.read_csv(CITY / "tasha/runs/base/compare.csv"))


if __name__ == "__main__":
    if "--forecast" in sys.argv:
        forecast()
    else:
        main(Path(sys.argv[1]) if len(sys.argv) > 1 else CITY / "work")
