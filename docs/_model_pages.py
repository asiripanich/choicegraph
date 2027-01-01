"""The figures of the help pages of the models, docs/extensions/activitysim/models/: one page for each, with the same parts in the same order.

What holds for every region comes first. Its words are in docs/_model_pages.yaml, and its tables of regions are read from the seven
specs in this repo. The example at the end of a page is the MTC starter: its coefficients, and one household of a saved run, which
docs/capture_model_pages.py keeps in docs/model_pages_output/. docs/_showcase.py calls `draw`; a page takes in
docs/_generated/showcase/model-MODEL-PART.html."""

from __future__ import annotations

import csv
import json
import math
import re
from collections.abc import Callable, Iterable, Sequence
from html import escape
from pathlib import Path

import yaml
from _look import over
from _svg import signed

ROOT = Path(__file__).resolve().parent.parent
WORDS = Path(__file__).with_name("_model_pages.yaml")
STARTERS = "choicegraph/extensions/activitysim/projects"
MODELS = "packages/activitysim/models"
REGIONS = {
    "Atlanta": "examples/activitysim/arc/model",
    "Bay Area": f"{STARTERS}/mtc",
    "Detroit": "examples/activitysim/semcog/model",
    "San Diego": f"{STARTERS}/sandag",
    "Seattle": "examples/activitysim/psrc/model",
    "Washington": "examples/activitysim/mwcog/model",
    "Brisbane": "examples/brisbane/project",
}


def draw(docs: Path, out: Path) -> None:
    words = yaml.safe_load(WORDS.read_text(encoding="utf-8"))["models"]
    for model, said in words.items():
        kept = json.loads((docs / "model_pages_output" / f"{model}.json").read_text(encoding="utf-8"))
        name = said["name"] = model.replace("_", " ").capitalize()
        specs = {
            r: yaml.safe_load((ROOT / d / MODELS / f"{model}.yaml").read_text(encoding="utf-8"))
            for r, d in REGIONS.items()
        }
        parts = {"facts": _facts(said["facts"]), "flow": _flow(name, said, kept["used"]), "regions": _rows(said, specs)}
        if "modes" in said:
            parts["modes"] = _modes(said["modes"], specs)
        for part, drawn in {**parts, **EXAMPLES[model](kept["example"])}.items():
            (out / f"model-{model.replace('_', '-')}-{part}.html").write_text(drawn + "\n", encoding="utf-8")


def _box(*inside: str) -> str:
    return f'<div class="cg-figure mp">{"".join(inside)}</div>'


# --------------------------------------------------------------------------- what holds for every region
def _facts(facts: dict[str, str]) -> str:
    return (
        '<div class="mp-facts">'
        + "".join(f"<div><span>{a}</span><b>{escape(b)}</b></div>" for a, b in facts.items())
        + "</div>"
    )


def _flow(name: str, said: dict, used: dict[str, list[str]]) -> str:
    reads = "".join(
        f'<div class="mp-box{" mp-dash" if some else ""}"><b>{escape(what)}</b><span>{escape(more)}</span></div>'
        for what, more, *some in said["reads"]
    )

    def chips(title: str, names: Iterable[str], style: str = "") -> str:
        listed = "".join(f"<li>{escape(n)}</li>" for n in names)
        return f'<h4>{title}</h4><ul class="mp-chips mp-wrap{style}">{listed}</ul>' if listed else ""

    after = chips("What uses it, in every region", used["every"]) + chips("In some regions", used["some"], " mp-some")
    if "logsum" in said:
        after += chips("What uses its logsum, in every region", said["logsum"])
    key = '<p class="mp-key">Dashed: in some regions.</p>' if "mp-dash" in reads else ""
    middle = f'<div class="mp-mid"><b>{escape(name)}</b><span>{escape(said["what"])}</span></div>'
    arrow = '<div class="mp-arrow"></div>'
    return _box(
        f'<div class="mp-flow"><div><h4>What goes in</h4>{reads}{key}</div>{arrow}{middle}{arrow}<div class="mp-after">{after}</div></div>'
    )


def _table(head: Sequence[str], rows: Iterable[tuple[str, str, Sequence[bool]]]) -> str:
    """head: of the columns before the regions. rows: what it is, a cell beside it ("" for none), and a dot for each region."""
    top = "".join(f"<th>{h}</th>" for h in head) + "".join(f'<th class="mp-r">{r}</th>' for r in REGIONS)
    body = ""
    for what, beside, has in rows:
        dots = "".join('<td class="y" title="yes">●</td>' if h else '<td class="n" title="no">–</td>' for h in has)
        body += f"<tr><th>{escape(what)}</th>{beside}{dots}</tr>"
    return _box(f'<table class="mp-grid mp-reg"><thead><tr>{top}</tr></thead><tbody>{body}</tbody></table>')


def _rows(said: dict, specs: dict[str, dict]) -> str:
    texts = [
        " ".join(f"{k}: {s[k]}" for k in ("utilities", "attributes", "shadow_pricing") if k in s)
        for s in specs.values()
    ]
    rows = []
    for what, way, pattern in said["rows"]:
        has = [re.search(pattern, t) is not None for t in texts]
        if not any(has):
            raise ValueError(f"{WORDS.name}: {what}: no region has it")
        first, _, rest = way.partition(", ")
        style = {"more": "mo", "fewer": "le", "less": "le"}.get(first, "")
        words = f"{first} {said['usually']}{', ' + rest if rest else ''}" if style else way
        rows.append((what, f'<td class="way {style}">{escape(words)}</td>', has))
    return _table(("In the utility", "Usually means"), rows)


def _modes(modes: list[list[str]], specs: dict[str, dict]) -> str:
    return _table(
        ("Mode",),
        [(what, "", [any(re.search(p, a) for a in s["alternatives"]) for s in specs.values()]) for what, p in modes],
    )


# --------------------------------------------------------------------------- the parts of an example
def _coefficients(model: str) -> dict[tuple[str, str], dict[str, float]]:
    """(name, index) -> column -> coefficient, of the MTC starter."""
    path = ROOT / REGIONS["Bay Area"] / MODELS / f"{model}.csv"
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if not line.startswith("#")]
    out: dict[tuple[str, str], dict[str, float]] = {}
    for row in csv.DictReader(lines):
        key = row.pop("name"), row.pop("index", "") or ""
        out[key] = {k: float(v) for k, v in row.items() if v}
    return out


def _grid(
    head: Sequence[str], rows: Iterable[tuple[str, Sequence[float]]], key: str, says: Callable[[float], str] = signed
) -> str:
    body = ""
    for what, values in rows:
        cells = ""
        for v in values:
            deep = 3 if abs(v) >= 1 else 2 if abs(v) >= 0.4 else 1
            style = "z" if abs(v) < 0.05 else f"{'m' if v > 0 else 'l'}{deep}"
            cells += f'<td class="{style}">{"0" if abs(v) < 0.005 else says(v)}</td>'
        body += f"<tr><th>{escape(what)}</th>{cells}</tr>"
    top = "".join(f"<th>{escape(h)}</th>" for h in head)
    return _box(
        f'<table class="mp-grid{" mp-many" if len(head) > 6 else ""}"><thead><tr>{top}</tr></thead><tbody>{body}</tbody></table><p class="mp-key">{key}</p>'
    )


LIKELIER = '<i class="m2"></i>makes it likelier <i class="l2"></i>makes it less likely. '


def _percent(p: float) -> str:
    return f"{100 * p:.0f}%" if p >= 0.01 else "under 1%"


def _reasons(parts: dict[str, float]) -> str:
    """Bars from the middle: what speaks for an alternative, and against it."""
    shown = sorted(((k, v) for k, v in parts.items() if abs(v) >= 0.005), key=lambda kv: -kv[1])
    most = max(abs(v) for _, v in shown)
    out = ""
    for what, v in shown:
        wide = abs(v) / most * 50
        at = 50 if v > 0 else 50 - wide
        bar = f'<i class="{"mo" if v > 0 else "le"}" style="left:{at:.1f}%;width:{wide:.1f}%"></i>'
        out += f'<div class="r"><span>{escape(what)}</span><div class="t">{bar}</div><b>{signed(v)}</b></div>'
    return f'<div class="mp-bars">{out}</div>'


def _shares(probability: dict[str, float], chosen: str, says: Callable[[float], str] = _percent) -> str:
    most = max(1.0, *probability.values())
    out = ""
    for what, p in probability.items():
        bar = f'<i style="left:0;width:{100 * p / most:.1f}%"></i>'
        out += f'<div class="r{" on" if what == chosen else ""}"><span>{escape(what)}</span><div class="t">{bar}</div><b>{says(p)}</b></div>'
    return f'<div class="mp-bars mp-prob">{out}</div>'


def _who(name: str, about: str) -> str:
    return f'<div class="mp-who"><b>{escape(name)}</b><span>{escape(about)}</span></div>'


def _two(*columns: str) -> str:
    return '<div class="mp-two">' + "".join(f"<div>{c}</div>" for c in columns) + "</div>"


def _curve(
    title: str, below: str, x: Sequence[float], lines: dict[str, Sequence[float]], ticks: dict[float, str],
    now: tuple[float, str] | None = None, low: float = 0.0, high: float = 1.0, says: Callable[[float], str] = lambda v: f"{v:.0%}",
) -> str:  # fmt: skip
    left, top, wide, tall = 42, 12, 345, 176
    right, bottom = wide - 76, tall - 30

    def X(v: float) -> float:
        return left + (v - x[0]) / (x[-1] - x[0]) * (right - left)

    def Y(v: float) -> float:
        return top + (high - v) / (high - low) * (bottom - top)

    s = f'<svg class="cg-chart mp-svg" viewBox="0 0 {wide} {tall}" role="img" aria-label="{escape(title)}">'
    for v in (low, (low + high) / 2, high):
        s += f'<line class="cg-grid" x1="{left}" x2="{right}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>'
        s += f'<text class="cg-tick" x="{left - 5}" y="{Y(v) + 4:.1f}" text-anchor="end">{says(v)}</text>'
    for v, said in ticks.items():
        s += f'<text class="cg-tick" x="{X(v):.1f}" y="{tall - 12}" text-anchor="middle">{said}</text>'
    ends = []
    for (name, ys), style in zip(lines.items(), ("cg-s1", "cg-s2", "cg-s3")):
        points = "L".join(f"{X(a):.1f},{Y(b):.1f}" for a, b in zip(x, ys))
        s += f'<path class="cg-line {style}" d="M{points}"/>'
        ends.append([Y(ys[-1]), name])
    ends.sort(key=lambda e: e[0])
    for above, its in zip(ends, ends[1:]):
        its[0] = max(its[0], above[0] + 14)
    for below_it, its in zip(ends[::-1], ends[-2::-1]):  # the lowest stays over the axis, and pushes the others up
        below_it[0] = min(below_it[0], bottom)
        its[0] = min(its[0], below_it[0] - 14)
    for y, name in ends:
        s += f'<text class="cg-label" x="{right + 6}" y="{y + 4:.1f}">{escape(name)}</text>'
    if now is not None:
        s += f'<line class="cg-rule" x1="{X(now[0]):.1f}" x2="{X(now[0]):.1f}" y1="{top}" y2="{bottom}"/>'
        end = now[0] > (x[0] + x[-1]) * 0.7
        at, anchor = X(now[0]) + (-4 if end else 4), "end" if end else "start"
        s += over(f'<text class="cg-tick" x="{at:.1f}" y="{top + 9}" text-anchor="{anchor}">{escape(now[1])}</text>')
    return f'<h4>{escape(title)}</h4>{s}</svg><p class="mp-key">{escape(below)}</p>'


# --------------------------------------------------------------------------- auto ownership
def _auto_ownership(kept: dict) -> dict[str, str]:
    coefficients = _coefficients("auto_ownership")
    rows = (  # what differs between two households, and by how much of each coefficient
        ("Two people of driving age, not one", {"coef_drivers_2": 1}),
        ("Income of $30,000, not $10,000", {"coef_hh_income_0_30k": 20}),
        ("Income of $75,000, not $30,000", {"coef_hh_income_30_up": 45}),
        ("One more worker", {"coef_num_workers_clip_3": 1}),
        ("A child under 5", {"coef_presence_children_0_4": 1}),
        ("A car saves each worker 30 minutes a day", {"coef_auto_time_saving_per_worker": 0.25}),
        ("Twice as many shops within reach by transit", {"coef_retail_transit_workers": math.log(2)}),
        ("Someone aged 18 to 24", {"coef_persons_18_24": 1}),
        (
            "A dense neighbourhood (index 30, not 10)",
            {"coef_density_10_up_no_workers": 20, "coef_cars1_density_10_up_workers": 20},
        ),
    )
    grid = [
        (say, [0.0, *(sum(coefficients[k, ""].get(a, 0) * x for k, x in its.items()) for a in "1234")])
        for say, its in rows
    ]
    names = ["No car", "1 car", "2 cars", "3 cars", "4+ cars"]
    says = {
        "income": f"Income of ${kept['income']:,.0f}", "drivers": "People who can drive", "workers": "Workers", "young people": "A child aged 5",
        "county": "Lives in San Francisco", "shops by car": "Shops easy to reach by car", "shops by transit": "Shops easy to reach by transit",
        "shops on foot": "Shops easy to reach on foot", "time a car saves to work": "A car makes the commute quicker", "density": "Dense neighbourhood",
        "constant": "Constant",
    }  # fmt: skip
    its = kept["chosen"]
    parts = {says[label]: values[its] for label, values in kept["parts"].items()}
    chances = dict(zip(names, kept["probability"]))

    def curve(title: str, below: str, by: str, ticks: dict[float, str], now: float) -> str:
        found = kept[by]
        lines = {names[a]: [p[a] for p in found["probability"]] for a in (1, 0, 2)}
        return _curve(title, f"{below} 3 or more cars are not drawn.", found["x"], lines, ticks, (now, "they"))

    return {
        "counts": _grid(("If a household has…", "No car", "1", "2", "3", "4+"), grid, f"{LIKELIER}Added to the utility of each number of cars, beside owning none."),
        "example": _box(
            _who("A couple with a five-year-old", f"Both work full time. They earn ${kept['income']:,.0f} a year and live in a dense part of San Francisco."),
            _two(
                f"<h4>What speaks for 1 car, and against it</h4>{_reasons(parts)}<p class='mp-key'>Together: utility {signed(sum(parts.values()))}, beside 0 for no car.</p>",
                f"<h4>So the model gives</h4>{_shares(chances, names[its])}<p class='mp-key'>The draw gave them <b>{names[its]}</b>.</p>",
            ),
        ),
        "curves": _box(_two(
            curve("If they earned more or less", "Household income a year.", "by income", {0: "$0k", 50_000: "$50k", 100_000: "$100k", 150_000: "$150k"}, kept["income"]),
            curve("If they lived somewhere less dense", "Density index of the home zone.", "by density", {0: "0", 20: "20", 40: "40", 60: "60"}, kept["density"]),
        )),
    }  # fmt: skip


# --------------------------------------------------------------------------- tour mode choice
def _tour_mode_choice(kept: dict) -> dict[str, str]:
    coefficients = _coefficients("tour_mode_choice")
    minutes = (  # how many minutes on board a minute counts as: the numbers in the attributes `ivt` of the spec
        ("On a commuter train", 0.7), ("On a bus or in a car", 1.0), ("Waiting for a taxi or ride-hail", 1.5), ("Waiting for the first bus, up to 10 minutes", 2.0),
        ("Waiting between two buses", 2.0), ("Walking to a stop, or all the way", 2.0), ("Cycling, up to 6 miles each way", 4.0),
        ("Walking, past 1.5 miles each way", 10.0),
    )  # fmt: skip
    bars = "".join(
        f'<div class="r"><span>{what}</span><div class="t"><i class="le" style="left:0;width:{10 * v:.0f}%"></i></div><b>{v:g}</b></div>'
        for what, v in minutes
    )
    modes = {
        "Shared ride, 2": "SHARED2FREE",
        "Shared ride, 3+": "SHARED3FREE",
        "Walk": "WALK",
        "Bike": "BIKE",
        "Walk to transit": "WALK_LOC",
        "Ride-hail": "TNC_SINGLE",
    }
    owned = {
        "No car": "ASC_no_auto",
        "Fewer cars than workers": "ASC_auto_deficient",
        "A car for each worker": "ASC_auto_sufficient",
    }
    grid = [
        (say, [coefficients[name, "work"].get(mode, 0.0) for mode in modes.values()]) for say, name in owned.items()
    ]
    at = {name: i for i, name in enumerate(kept["options"])}
    ways = {way: [at[m] for m in its] for way, its in kept["ways"].items()}
    chances = {way: sum(kept["probability"][i] for i in its) for way, its in ways.items()}
    chosen = kept["chosen"]
    says = {
        "parking": "Parking", "fare": "Fare", "walking and access": "Walking to the stop and from it", "waiting": "Waiting", "travel time": "Minutes on board",
        "density and terrain": "Density and hills", "cars owned": "Fewer cars than workers", "downtown destination": "Downtown destination",
        "light rail or ferry": "It is light rail", "mode constant": "Constant",
    }  # fmt: skip
    parts = {says.get(label, label): values[chosen] for label, values in kept["parts"].items()}

    def lines(by: str, shown: Sequence[str]) -> dict[str, list[float]]:
        return {way: [sum(p[i] for i in ways[way]) for p in kept[by]["probability"]] for way in shown}

    fare, parking = ([x * 100 for x in kept[by]["x"]] for by in ("by fare", "by parking"))
    return {
        "minutes": _box("<h4>One minute of this counts like so many minutes on a bus</h4>", f'<div class="mp-bars mp-long">{bars}</div>',
                        '<p class="mp-key">A transfer counts like 10 minutes more. A dollar counts like 6 minutes, for someone whose time is worth $10 an hour.</p>'),
        "counts": _grid(("If a worker’s household has…", *modes), grid, f"{LIKELIER}Added to the utility of a tour to work, beside driving alone, or beside a shared ride of 2 where there is no car."),
        "example": _box(
            _who("A mother’s tour to work", "She is 37 and goes 1.4 miles to downtown San Francisco, from 6 in the morning until 8 in the evening. The household has 1 car for 2 workers."),
            _two(
                f"<h4>What speaks for light rail, and against it</h4>{_reasons(parts)}<p class='mp-key'>Together: utility {signed(sum(parts.values()))}.</p>",
                f"<h4>So the model gives</h4>{_shares(chances, 'Transit')}<p class='mp-key'>The draw gave her <b>light rail</b>, with {_percent(kept['probability'][chosen])}.</p>",
            ),
        ),
        "curves": _box(_two(
            _curve("If fares were lower or higher", "Fares of transit, in % of their price. Bike and ride-hail are not drawn.", fare, lines("by fare", ("Walk", "Transit", "Car")), {0: "free", 100: "100%", 200: "200%", 300: "300%"}, (100, "now")),
            _curve("If parking cost less", "Parking downtown, in % of its price. Bike and ride-hail are not drawn.", parking, lines("by parking", ("Walk", "Transit", "Car")), {0: "free", 50: "50%", 100: "100%"}, (100, "now")),
        )),
    }  # fmt: skip


# --------------------------------------------------------------------------- workplace location
def _workplace_location(kept: dict) -> dict[str, str]:
    c = {name: its["value"] for (name, index), its in _coefficients("workplace_location").items() if not index}
    size = {key: its["value"] for key, its in _coefficients("workplace_location").items() if key[1]}

    def distance(miles: float, high: bool) -> float:
        bands = (
            ("dist_0_1", 0, 1),
            ("dist_1_2", 1, 2),
            ("dist_2_5", 2, 5),
            ("dist_5_15", 5, 15),
            ("dist_15_up", 15, math.inf),
        )
        out = sum(c[name] * max(min(miles, end) - start, 0) for name, start, end in bands)
        return out + (c["dist_0_5_high"] * min(miles, 5) + c["dist_5_up_high"] * max(miles - 5, 0) if high else 0)

    miles = [i / 4 for i in range(81)]
    lines = {say: [math.exp(distance(m, high)) for m in miles] for say, high in (("Higher", True), ("Lower", False))}
    rows = (
        ("It is 1 mile away, not next door", distance(1, False)),
        ("It is 5 miles away, not 1", distance(5, False) - distance(1, False)),
        ("It is 15 miles away, not 5", distance(15, False) - distance(5, False)),
        ("The same 15 miles, with a higher income", distance(15, True) - distance(5, True)),
        ("It has twice as many jobs", math.log(2)),
        ("Its mode choice logsum is 1 higher", c["mode_logsum"]),
    )
    counts = "".join(
        f'<tr><th>{say}</th><td class="{"m" if v > 0 else "l"}{3 if abs(v) >= 1 else 2 if abs(v) >= 0.4 else 1}">{signed(v)}</td><td class="z">× {math.exp(v):.2g}</td></tr>'
        for say, v in rows
    )
    kinds = {"RETEMPN": "Shops", "FPSEMPN": "Finance and professional", "HEREMPN": "Health, education, leisure", "MWTEMPN": "Manufacturing, trade, transport", "OTHEMPN": "Other", "AGREMPN": "Farming, mining"}  # fmt: skip
    jobs = "".join(
        f"<tr><th>{say}</th>" + "".join(_share(size[f"size_{kind}", str(segment)]) for segment in range(1, 5)) + "</tr>"
        for kind, say in kinds.items()
    )
    best = sorted(range(len(kept["options"])), key=lambda i: -_unpriced(kept)[i])[:5]
    chance = _unpriced(kept)
    zones = "".join(
        f'<tr><th>Zone {kept["options"][i]}</th><td class="z">{kept["jobs"][i]:,}</td>'
        + "".join(
            f'<td class="z">{signed(kept["parts"][label][i])}</td>'
            for label in ("jobs", "distance", "mode choice logsum")
        )
        + f'<td class="y">{chance[i]:.0%}</td></tr>'
        for i in best
    )
    return {
        "sample": _box('<div class="mp-steps"><div class="mp-box"><b>Every zone</b><span>that has a job</span></div><div class="mp-arrow"></div>'
                       '<div class="mp-box"><b>30 zones drawn</b><span>by a simpler utility, without the logsum</span></div><div class="mp-arrow"></div>'
                       '<div class="mp-box"><b>The full utility</b><span>with the mode choice logsum, for these only</span></div><div class="mp-arrow"></div>'
                       '<div class="mp-mid"><b>1 workplace</b><span>for each worker</span></div></div>'),
        "counts": _box(f'<table class="mp-grid"><thead><tr><th>One zone, beside another</th><th>Utility</th><th>As likely</th></tr></thead><tbody>{counts}</tbody></table>'
                       f'<p class="mp-key">{LIKELIER}“× 0.5” means half as likely as the other zone.</p>'),
        "curves": _box(_two(
            _curve("The farther, the less likely", "Miles from home, for a higher and a lower income. A zone next door is 100%, all else the same.", miles, lines, {0: "0", 5: "5", 10: "10", 15: "15", 20: "20"}),
            f'<h4>Which jobs count for whom</h4><table class="mp-grid mp-jobs"><thead><tr><th>Income</th><th>Low</th><th>Mid</th><th>High</th><th>Very high</th></tr></thead><tbody>{jobs}</tbody></table><p class="mp-key">Weight of one job of each kind.</p>',
        )),
        "example": _box(
            _who("Where a mother in San Francisco might work", f"She is 37, works full time, and lives in zone {kept['home']} with her husband and child. These are her five likeliest zones of 25, before shadow prices."),
            f'<table class="mp-grid mp-zones"><thead><tr><th></th><th>Jobs</th><th>From jobs</th><th>From distance</th><th>From logsum</th><th>Probability</th></tr></thead><tbody>{zones}</tbody></table>'
            '<p class="mp-key">“From” is what each part adds to the utility. '
            f"With shadow prices, when other zones had filled up, she took zone {kept['chosen']}.</p>",
        ),
    }  # fmt: skip


def _share(v: float) -> str:
    return f'<td class="{"m3" if v >= 0.3 else "m2" if v >= 0.2 else "m1" if v >= 0.1 else "z"}">{v:.0%}</td>'


def _unpriced(kept: dict) -> list[float]:
    """The probability of each zone, without the shadow price."""
    each = [
        math.exp(sum(v[i] for label, v in kept["parts"].items() if label != "shadow price"))
        for i in range(len(kept["options"]))
    ]
    return [v / sum(each) for v in each]


EXAMPLES = {
    "auto_ownership": _auto_ownership,
    "tour_mode_choice": _tour_mode_choice,
    "workplace_location": _workplace_location,
}
