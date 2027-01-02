"""Draw the feature grid of the README: one picture for each tile, light and dark, for a wide page and for a phone.

    uv run --with uharfbuzz --with "fonttools[woff]" --with pyyaml python docs/_readme_grid.py

It writes `_static/readme-grid/`, which the docs' front page shows too (`for_docs`), and the part of README.md
between its two comments. GitHub allows no style sheet, so each tile is a picture with a link of its own, its width a share of
the page, and the shares of a row add up to 100. No white space may stand between the tags: one space breaks a row. Letters are
drawn as shapes, as a picture in a README can't load a font. A tile that moves starts at its finished picture, and has a still
one for a reader who asks for less motion.

The run time and the memory are the Bay Area's of `_figures.yaml`, so a new benchmark needs the grid drawn again, which
tests/test_docs_readme_grid.py asks for. `_readme_grid.json` holds the map's streets, (c) OpenStreetMap contributors, the numbers
of the card on it, the steps and wires of the graph, and Brisbane's centre for the AI's tile, whose `what` says where it is from.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sys
from collections.abc import Callable, Iterator
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    import uharfbuzz as hb

DOCS = Path(__file__).resolve().parent
OUT = DOCS / "_static/readme-grid"
README = DOCS.parent / "README.md"
DATA = json.loads((DOCS / "_readme_grid.json").read_text(encoding="utf-8"))
_RUN = yaml.safe_load((DOCS / "_figures.yaml").read_text(encoding="utf-8"))["runs"]["release-bay-area"]
_SHOWN = {f["from"]: f["value"] for f in _RUN["figures"]}
TIME, TIME_IN_WORDS = _SHOWN["laptop.bay_area.seconds"]
MEMORY = _SHOWN["laptop.bay_area.own_gb"]
MEASURED = f"choicegraph {_RUN['version']} on an {_RUN['machine'].split(',')[0]}, memory without the skims"
Colours = dict[str, str]
Body = tuple[str, str]  # what a tile that moves draws, and the CSS that moves it
LIGHT = dict(
    tile="#f2effa",
    ink="#17141f",
    mid="#5e596b",
    line="#dcd6ea",
    rest="#9a96a6",
    soft="#cfc9de",
    focus="#6d28e8",
    fsoft="#bda6f6",
    second="#e8641b",
    third="#009a7d",
    sea="#dcdcf0",
    land="#f6f4fb",
    park="#e9ebf1",
    street="#e0dbec",
    major="#cfc8e0",
    paper="#ffffff",
    chip="#ffffff",
)
DARK = dict(
    tile="#1b1826",
    ink="#f1eef8",
    mid="#b0aac0",
    line="#383349",
    rest="#7f7a8f",
    soft="#4c4759",
    focus="#a384f7",
    fsoft="#6a50b5",
    second="#f0762f",
    third="#00b894",
    sea="#0d0b16",
    land="#1b1826",
    park="#1b2029",
    street="#2b2639",
    major="#3d3654",
    paper="#131416",
    chip="#2d2840",
)


# ---- letters
@cache
def face(font: str) -> hb.Face:
    import uharfbuzz as hb
    from fontTools.ttLib import TTFont

    f = TTFont(DOCS / f"_static/fonts/{font}.woff2")
    f.flavor = None
    b = io.BytesIO()
    f.save(b)
    return hb.Face(b.getvalue())


def glyph(f: hb.Font, code: int, x: float) -> str:
    """The outline of one letter as a path, its left at x, in thousandths of the letters' size."""
    import uharfbuzz as hb

    k, d, pen = 1000 / f.face.upem, [], hb.DrawFuncs()

    def add(what: str, *at: float) -> None:
        """`at`: the points of this piece, x and y in turn; y grows upwards in a font and downwards in a picture."""
        d.append(what + " ".join(str(round(-v * k if n % 2 else (x + v) * k)) for n, v in enumerate(at)))

    pen.set_move_to_func(lambda *a: add("M", *a[:-1]))
    pen.set_line_to_func(lambda *a: add("L", *a[:-1]))
    pen.set_quadratic_to_func(lambda *a: add("Q", *a[:-1]))
    pen.set_cubic_to_func(lambda *a: add("C", *a[:-1]))
    pen.set_close_path_func(lambda _: d.append("Z"))
    f.draw_glyph(code, pen, None)
    return "".join(d)


@cache
def shaped(said: str, font: str, weight: int) -> tuple[str, float]:
    """The words as one path, and their width as a share of the letters' size."""
    import uharfbuzz as hb

    f = hb.Font(face(font))
    f.set_variations({"wght": weight})
    b = hb.Buffer()
    b.add_str(said)
    b.guess_segment_properties()
    hb.shape(f, b, {"liga": False, "calt": False} if font == "jetbrains-mono" else {})
    d, x = "", 0
    for i, p in zip(b.glyph_infos, b.glyph_positions):
        d += glyph(f, i.codepoint, x + p.x_offset)
        x += p.x_advance
    return d, x / f.face.upem


def wide(said: str, size: float, font: str = "inter", weight: int = 450) -> float:
    return shaped(said, font, weight)[1] * size


def t(
    x: float,
    y: float,
    said: str,
    size: float,
    fill: str,
    font: str = "inter",
    weight: int = 450,
    anchor: str = "start",
    cls: str = "",
) -> str:
    d, w = shaped(said, font, weight)
    x -= {"start": 0, "middle": 0.5, "end": 1}[anchor] * w * size
    k = f"{size / 1000:.4f}".rstrip("0")
    return f'<path{f" class={chr(34)}{cls}{chr(34)}" if cls else ""} fill="{fill}" transform="translate({x:.1f} {y:.1f})scale({k})" d="{d}"/>'


def title(x: float, y: float, said: str, size: float, fill: str, **k: str) -> str:
    return t(x, y, said, size, fill, "outfit", 600, **k)


def rect(x: float, y: float, w: float, h: float, fill: str, r: float = 0, extra: str = "") -> str:
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" fill="{fill}"{extra}/>'


def line(x0: float, y0: float, x1: float, y1: float, c: str, w: float = 1.5, extra: str = "") -> str:
    return f'<path d="M{x0:.1f} {y0:.1f}L{x1:.1f} {y1:.1f}" stroke="{c}" stroke-width="{w}" stroke-linecap="round" fill="none"{extra}/>'


def dot(x: float, y: float, r: float, fill: str, stroke: str = "none", w: float = 0) -> str:
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{w}"/>'


# ---- the tiles. Each draws into W x H (without the gap) and returns its body, in pixels of a README 840 wide (phone: 360)
HOME = (524, 672)
DAY = [  # who, and the way they take, in the order of the day: read off docs/ui-household-roads.png
    (2, [(526, 668), (540, 612), (684, 606), (673, 449), (795, 443), (856, 437), (861, 462)]),
    (2, [(861, 462), (864, 430), (918, 367), (790, 340), (733, 332), (729, 228), (686, 230), (686, 203), (657, 195)]),
    (2, [(657, 195), (608, 179), (581, 182), (588, 346), (640, 362), (662, 436), (678, 600), (535, 606), (526, 668)]),
    (1, [(524, 672), (505, 684), (473, 686), (444, 765)]),
    (1, [(444, 765), (524, 672)]),  # on foot
    (1, [(524, 672), (532, 611), (468, 615), (462, 590), (470, 506), (352, 517), (351, 502)]),
    (1, [(351, 502), (354, 512), (461, 511), (474, 608), (524, 605), (524, 672)]),
    (
        1,
        [
            (524, 672),
            (532, 603),
            (674, 596),
            (668, 440),
            (650, 360),
            (729, 338),
            (727, 288),
            (876, 282),
            (942, 272),
            (992, 256),
        ],
    ),
]


def poly(pts: list, f: Callable, close: bool = False) -> str:
    out = []
    last = None
    for p in pts:
        q = f(p)
        q = (round(q[0], 1), round(q[1], 1))
        if q != last:
            out.append(q)
        last = q
    if len(out) < 2:
        return ""
    s = "M%g %g" % out[0]
    c = out[0]
    for p in out[1:]:
        s += "l%g %g" % (round(p[0] - c[0], 1), round(p[1] - c[1], 1))
        c = p
    return (s + ("z" if close else "")).replace(" -", "-")


def street_map(
    c: Colours, W: float, H: float, k: float, bx: float, by: float, wide_: float = 1
) -> tuple[str, Callable]:
    f = lambda p: ((p[0] - bx) * k, (p[1] - by) * k)
    inside = lambda L: any(-20 < f(p)[0] < W + 20 and -20 < f(p)[1] < H + 20 for p in L)
    o = [rect(0, 0, W, H, c["land"])]

    def area(name: str, fill: str) -> str:
        d = "".join(poly(r, f, True) for g in DATA["streets"][name] for r in g if inside(r) or name == "sea")
        return f'<path fill="{fill}" fill-rule="evenodd" d="{d}"/>'

    o += [area("park", c["park"])]
    for n, w in (("minor", 0.7), ("major", 1.5)):
        o.append(
            f'<path fill="none" stroke="{c["street" if n == "minor" else "major"]}" stroke-width="{w * wide_}" stroke-linejoin="round" d="{"".join(poly(l, f) for l in DATA["streets"][n] if inside(l))}"/>'
        )
    o += [area("sea", c["sea"])]
    return "".join(o), f


def length(p: list) -> float:
    return sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in zip(p, p[1:]))


def household_day(c: Colours, W: float, H: float, phone: bool) -> tuple[list[str], list[str], Callable, float]:
    k = 0.44 if not phone else 0.365
    bx, by = (1085 - W / k, 128) if not phone else (1087 - W / k, 128)
    m, f = street_map(c, W, H, k, bx, by, 1 if not phone else 0.8)
    o = [m]
    css = []
    now = 0.6
    per = 430
    ends = lambda: sum(max(0.5, length(w) / per) + (0.9 if n in (0, 1) else 0.35) for n, (_, w) in enumerate(DAY)) + 0.6
    end = ends()
    T = round(end + 8, 1)
    LAG = round(end + 1.2, 1)
    for n, (who, way) in enumerate(DAY):
        col = c["focus"] if who == 2 else c["second"]
        p = [f(q) for q in way]
        L = length(p)
        dur = max(0.5, length(way) / per)
        foot = n == 4
        d = poly(way, f)
        o.append(
            f'<path class="w w{n}" d="{d}" fill="none" stroke="{col}" stroke-width="{3.2 if not phone else 2.6}" stroke-linejoin="round" stroke-linecap="round"{" stroke-dasharray=%s0.1 5%s" % (chr(34), chr(34)) if foot else ""}/>'
        )
        a, b = now / T * 100, (now + dur) / T * 100
        if foot:
            css.append(
                f"@keyframes w{n}{{0%,{a:.1f}%{{opacity:0}}{b:.1f}%,96%{{opacity:1}}100%{{opacity:0}}}}.w{n}{{animation:w{n} {T:g}s linear -{LAG:g}s infinite}}"
            )
        else:
            css.append(
                f"@keyframes w{n}{{0%,{a:.1f}%{{stroke-dashoffset:{L:.0f};opacity:0}}{a + 0.1:.1f}%{{opacity:1;stroke-dashoffset:{L:.0f}}}{b:.1f}%,96%{{stroke-dashoffset:0;opacity:1}}100%{{stroke-dashoffset:0;opacity:0}}}}.w{n}{{stroke-dasharray:{L:.0f};animation:w{n} {T:g}s linear -{LAG:g}s infinite}}"
            )
        now += dur + (0.9 if n in (0, 1) else 0.35)
    css.append(
        f"@keyframes y{{0%,{end / T * 100:.1f}%{{opacity:0;transform:translateY(8px)}}{(end + 0.6) / T * 100:.1f}%,96%{{opacity:1;transform:none}}100%{{opacity:0;transform:none}}}}.y{{animation:y {T:g}s ease-out -{LAG:g}s infinite}}"
    )
    return o, css, f, T


# a tile: its share of a wide page and its height, the same on a phone, and what draws it
TILES: dict[str, tuple[float, float, float, float, Callable]] = {}


def tile(name: str, pct: float, h: float, ppct: float, ph: float) -> Callable:
    def put(fn: Callable) -> Callable:
        TILES[name] = (pct, h, ppct, ph, fn)
        return fn

    return put


def words(
    c: Colours,
    x: float,
    y: float,
    head: str,
    sub: str | list[str],
    size: float,
    ssize: float,
    ink: str | None = None,
    mid: str | None = None,
) -> str:
    """A title with its line under it, the last line at y."""
    o = []
    sub = [sub] if isinstance(sub, str) else sub
    for i, s in enumerate(reversed([s for s in sub if s])):
        o.append(t(x, y - i * ssize * 1.35, s, ssize, mid or c["mid"]))
    o.append(title(x, y - len([s for s in sub if s]) * ssize * 1.35 - (size * 0.12), head, size, ink or c["ink"]))
    return "".join(o)


GAP = 12


# ---- what each tile draws
def pill(
    c: Colours,
    x: float,
    y: float,
    said: str,
    size: float,
    fill: str,
    ink: str,
    anchor: str = "start",
    weight: int = 550,
    cls: str = "",
    pad: float = 9,
    high: float | None = None,
) -> str:
    w = wide(said, size, "inter", weight) + 2 * pad
    high = high or size * 1.9
    x -= {"start": 0, "middle": w / 2, "end": w}[anchor]
    return f"<g{f' class={chr(34)}{cls}{chr(34)}' if cls else ''}>{rect(x, y - high / 2, w, high, fill, high / 2)}{t(x + pad, y + size * 0.36, said, size, ink, 'inter', weight)}</g>"


def house(x: float, y: float, ink: str, paper: str, r: float = 10) -> str:
    s = r / 10
    return (
        dot(x, y, r, ink, paper, 1.6)
        + f'<path transform="translate({x:.1f} {y:.1f})scale({s:.2f})" fill="{paper}" d="M0-5.4L5.6-.4H4V4.6H1.3V1.4H-1.3V4.6H-4V-.4H-5.6Z"/>'
    )


@tile("why", 62, 312, 100, 380)
def _why(c: Colours, W: float, H: float, phone: bool, dark: bool) -> Body:
    o, css, f, T = household_day(c, W, H if not phone else 270, phone)
    # places: who, where, what for, and where the label goes
    marks = [
        (2, (657, 195), "Shopping", 9, 0),
        (2, (861, 462), "Leisure", 9, 10),
        (1, (444, 765), "Friends", 12, 3),
        (1, (351, 502), "Shopping", -9, -4),
        (1, (992, 256), "Friends", 0, 20),
    ]
    for who, at, said, dx, dy in marks:
        col = c["focus"] if who == 2 else c["second"]
        x, y = f(at)
        o.append(dot(x, y, 4.2, c["paper"] if not dark else c["tile"], col, 2.4))
        o.append(
            pill(
                c,
                x + dx,
                y + dy,
                said,
                11.5,
                c["chip"],
                c["ink"],
                "end" if dx < 0 else "middle" if dx == 0 else "start",
                pad=7,
            )
        )
    x, y = f(HOME)
    o.append(house(x, y, c["ink"], c["paper"] if not dark else c["tile"]))
    o.append(card(c, W, H if not phone else 270, phone))
    if phone:
        o.append(rect(0, 270, W, H, c["tile"]))
    m = 18 if phone else 24
    o.append(t(m - (4 if phone else 0), 18 if phone else 24, "© OpenStreetMap", 7.5 if phone else 9, c["mid"]))
    o.append(
        words(
            c,
            m,
            H - (20 if phone else 26),
            "Why?",
            WHY_SUB if not phone else ["Follow anyone's day, and see", "what tipped each choice"],
            46 if not phone else 32,
            15 if not phone else 13,
        )
    )
    return "".join(o), "".join(css)


def card(c: Colours, W: float, H: float, phone: bool) -> str:
    w, g = (160, 10) if not phone else (150, 9)
    rows = DATA["why"]["rows"]
    h = 28 + 14.6 * len(rows) + 6
    x, y = W - w - g, H - h - g
    fs = 11.5 if not phone else 11
    left = x + (86 if not phone else 82)
    lo = -min(v for _, v in rows)
    k = (x + w - 11 - left) / (lo + max(v for _, v in rows))
    mid = left + lo * k
    o = [
        rect(x, y, w, h, c["chip"], 12),
        t(x + 11, y + 18.5, DATA["why"]["head"], 11.6 if not phone else 11, c["ink"], "inter", 650),
    ]
    yy = y + 27
    for said, v in rows:
        col = c["rest"] if said == "Chance" else c["focus"] if v > 0 else c["second"]
        o.append(t(x + 11, yy + 9.5, said, fs, c["mid"]))
        a, b = sorted((mid, mid + v * k))
        o.append(rect(a, yy + 1.5, max(b - a, 1.5), 8.5, col, 2))
        yy += 14.6
    o.append(line(mid, y + 26, mid, yy + 1, c["rest"], 1.2))
    return f'<g class="y">{"".join(o)}</g>'


WHY_SUB = ["Follow anyone's day,", "and see what tipped", "each choice"]


def gumbel(x: float, y: float, size: float) -> str:
    """The mascot: the logo's mark with two eyes, as in choicegraph/ui/static/chat-note.js."""
    mark = (DOCS / "_static/logo/mark-light.svg").read_text(encoding="utf-8")
    mark = re.sub(r"<title>.*?</title>|</?svg[^>]*>", "", mark).strip()
    eyes = "".join(dot(at, 19, 5, "#fff") + dot(at + 1, 19.5, 2.5, "#2a1052") for at in (15, 28))
    return f'<g transform="translate({x:g} {y:g})scale({size / 64:g})">{mark}<g class="blink">{eyes}</g></g>'


def suburbs(x: float, y: float, w: float, h: float) -> str:
    """Brisbane's centre by suburb, the darker the more tours, in a window of w x h at x, y."""
    d, k = DATA["brisbane"], max(w / DATA["brisbane"]["size"][0], h / DATA["brisbane"]["size"][1])
    f = lambda p: (p[0] * k, p[1] * k)
    o = [rect(0, 0, w, h, "#eef0f4")]
    for _, tours, rings in d["suburbs"]:
        fill = ("#e4dcf7", "#c4b0ee", "#9a78e4", "#6431cf")[sum(tours >= n for n in (30, 40, 60))]
        o.append(
            f'<path fill="{fill}" stroke="#fff" stroke-width=".6" d="{"".join(poly(r, f, True) for r in rings)}"/>'
        )
    roads = "".join(poly(r, f) for r in d["roads"])
    o.append(f'<path fill="none" stroke="#2a1052" stroke-opacity=".17" stroke-width="1" d="{roads}"/>')
    o.append(f'<path fill="#c3d0dc" fill-rule="evenodd" d="{"".join(poly(r, f, True) for r in d["water"])}"/>')
    return f'<g transform="translate({x:g} {y:g})">{"".join(o)}</g>'


RING = 'stroke="#6d28e8" stroke-width="3"'
WAVE = [
    int(v) for v in "6 10 7 14 22 13 26 18 10 20 28 16 9 17 24 12 27 19 11 23 15 8 18 25 14 21 10 16 7 11 6".split()
]


@tile("ai-chat", 38, 312, 100, 312)
def _chat(c: Colours, W: float, H: float, phone: bool, dark: bool) -> Body:
    # a call with Gumbel, then what it shows. The numbers are of real runs: half the fares in docs/ai-chat.md, the bars of a bus tour in
    # the film of the AI's note in docs/ai-chat-guide.md, and the answer of the film there of how the chat moves the app
    a, b = ("#7a35f0", "#5a1ed0") if not dark else ("#6a2be0", "#4316a8")
    m = 24 if not phone else 18
    T = 18.0  # seconds of one round, which starts in its finished picture
    css: list[str] = [".l,.f,.b{transform-box:fill-box;transform-origin:center}"]

    def moves(cls: str, *at: tuple[float, str]) -> None:
        """The CSS of `cls` over a round: at each second, how it looks."""
        steps = "".join(f"{s / T * 100:.1f}%{{{look}}}" for s, look in at)
        css.append(f"@keyframes {cls}{{{steps}}}.{cls}{{animation:{cls} {T:g}s ease-in-out -10.5s infinite}}")

    o = [
        f'<defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient></defs>',
        rect(0, 0, W, H, "url(#g)"),
    ]
    # the voice, which rests once the cards are there
    gap = (W - 2 * m - 6) / (len(WAVE) - 1)
    for n, v in enumerate(WAVE):
        fill = ("#ffffff", "#ffd9ec", "#ff9cc6", "#ffb46b", "#ffcf66")[n * 5 // len(WAVE)]
        o.append(rect(m + 1 + n * gap, 212 - v / 2, 4, v, fill, 2, f' class="b b{n * 5 % 7}"'))
    for n in range(7):
        beats = [(i * 0.4, f"transform:scaleY({0.35 + 0.65 * ((i * 3 + n * 2) % 7) / 6:.2f})") for i in range(17)]
        moves(f"b{n}", *beats, (7, "transform:none"), (18, "transform:none"))
    # what is said
    lines = (
        ("Hi, I\u2019m Gumbel", 142, 15, 600, "#fff", 0.5, 2.4),
        ("\u201cWhy does he work at Main Beach?\u201d", 142, 14, 500, "#e6dcff", 2.8, 6.4),
        ("Mostly as there are many jobs.", 166, 15, 600, "#fff", 4.1, 6.4),
    )
    for n, (said, y, size, weight, ink, since, until) in enumerate(lines):
        o.append(f'<g class="s{n}" opacity="0">{t(W / 2, y, said, size, ink, "inter", weight, "middle")}</g>')
        off, on = "opacity:0", "opacity:1"
        moves(f"s{n}", (0, off), (since, off), (since + 0.3, on), (until, on), (until + 0.3, off), (18, off))
    # what it shows: a map, why, a result, and where to change it
    w, h, r = (W - 2 * m - 8) / 2, 80, 14
    x1, y1, y2 = m + w + 8, 18, 106
    o.append(f'<clipPath id="m"><rect x="{m}" y="{y1}" width="{w:g}" height="{h}" rx="{r}"/></clipPath>')
    cards = [
        [f'<g clip-path="url(#m)">{suburbs(m, y1, w, h)}'],
        *([rect(x, y, w, h, "#fff", r)] for x, y in ((x1, y1), (m, y2), (x1, y2))),
    ]
    cards[0] += [
        rect(
            m + 5,
            y1 + h - 17,
            8 + wide("\u00a9 OpenStreetMap", 7.6, "inter", 500),
            13,
            "#fff",
            3,
            ' fill-opacity=".88"',
        )
    ]
    cards[0] += [t(m + 9, y1 + h - 7.6, "\u00a9 OpenStreetMap", 7.6, "#4a4656", "inter", 500), "</g>"]
    mid = x1 + w * 0.57
    for n, v in enumerate((-3.76, -2.91, -2.08, 3.08)):
        long = abs(v) * w / 10.2
        fill = "#e8641b" if v < 0 else "#6d28e8"
        cards[1].append(rect(mid - long if v < 0 else mid, y1 + 13 + n * 15, long, 9, fill, 2))
    cards[1].append(line(mid, y1 + 8, mid, y1 + h - 8, "#9a96a6", 1.2))
    cards[2].append(title(m + 12, y2 + 43, "\u22125.9%", 32, "#6d28e8"))
    cards[2].append(t(m + 13, y2 + 62, "vehicle miles", 11.5, "#5e596b", "inter", 500))
    at = x1 + w / 2 + 8
    cards[3].append(t(at, y2 + 22, "Fares, times", 11, "#5e596b", "inter", 500, "middle"))
    cards[3].append(f'<g class="f">{rect(at - 38, y2 + 34, 76, 31, "#f2effa", 9, chr(32) + RING)}</g>')
    cards[3].append(t(at, y2 + 55, "0.5", 15, "#17141f", "inter", 600, "middle"))
    for n, card in enumerate(cards):
        o.append(f'<g class="l l{n}">{"".join(card)}</g>')
        gone, here = "opacity:0;transform:scale(.6)", "opacity:1;transform:none"
        since = 6.9 + n * 0.6
        moves(f"l{n}", (0, gone), (since, gone), (since + 0.5, here), (17.4, here), (18, gone))
    moves(
        "f",
        (0, "transform:scale(1.4);opacity:0"),
        (9.2, "transform:scale(1.4);opacity:0"),
        (9.8, "transform:none;opacity:1"),
    )
    size = 56
    gx, gy = W / 2, (y1 + y2 + h) / 2
    big = lambda lean: f"transform:translate({gx:g}px,{gy - 26:g}px) scale(1.35) rotate({lean}deg)"
    rest = f"transform:translate({gx:g}px,{gy:g}px)"
    o.append(
        f'<g class="gum" transform="translate({gx:g} {gy:g})"><g opacity=".18">{rect(-27, -24, 54, 54, "#2a1052", 14)}</g>{gumbel(-size / 2, -size / 2, size)}</g>'
    )
    leans = [(0.6 + i * 0.8, big((4, -4)[i % 2])) for i in range(7)]
    moves("gum", (0, big(0)), *leans, (6.3, big(0)), (7.1, rest), (17.4, rest), (18, big(0)))
    css.append(
        "@keyframes blink{0%,96%,100%{transform:none}98%{transform:scaleY(.1)}}.blink{transform-box:fill-box;transform-origin:center;animation:blink 4s -1s infinite}"
    )
    sub = "Meet Gumbel, your AI in the app"
    o.append(words(c, m, H - (26 if not phone else 22), "Talk to your model", sub, 27, 15, "#fff", "#e6dcff"))
    return "".join(o), "".join(css)


@tile("fast", 62, 190, 100, 210)
def _fast(c: Colours, W: float, H: float, phone: bool, dark: bool) -> str:
    m = 24 if not phone else 18
    size = 66 if not phone else 52
    o = [rect(0, 0, W, H, c["tile"])]
    x: float = m - 2
    for said in (TIME, MEMORY):
        number, unit = said.split(" ")
        o.append(title(x, m + size * 0.78, number, size, c["focus"]))
        x += wide(number, size, "outfit", 600) + size * 0.14
        o.append(title(x, m + size * 0.78, unit, size * 0.45, c["focus"]))
        x += wide(unit, size * 0.45, "outfit", 600) + (60 if not phone else 28)
    sub = "The whole Bay Area, 2.9 million households, on a laptop"
    lines = [sub] if not phone else ["The whole Bay Area, 2.9 million households,", "on a laptop"]
    o.append(words(c, m, H - 38, "Fast, and light on memory", lines, 25, 14 if not phone else 13))
    o.append(t(m, H - 18, MEASURED, 10.5 if not phone else 9.2, c["mid"]))
    return "".join(o)


@tile("scenarios", 38, 190, 100, 188)
def _scenarios(c: Colours, W: float, H: float, phone: bool, dark: bool) -> str:
    m = 20
    o = [rect(0, 0, W, H, c["tile"])]
    xs = (m, m + 86, m + 168)
    fs = 11.5

    def node(x: float, y: float, said: str, kind: int = 0) -> None:
        w = wide(said, fs, "inter", 550) + 18
        fill = {0: c["chip"], 1: c["focus"], 2: c["ink"]}[kind]
        ink = {0: c["ink"], 1: "#fff" if not dark else "#17141f", 2: c["tile"]}[kind]
        o.append(rect(x, y - 10.5, w, 21, fill, 10.5))
        o.append(t(x + 9, y + 4.1, said, fs, ink, "inter", 550))

    def arm(x0: float, y0: float, x1: float, y1: float) -> str:
        h = (x1 - x0) / 2
        return f'<path d="M{x0:.1f} {y0}C{x0 + h:.1f} {y0} {x1 - h:.1f} {y1} {x1:.1f} {y1}" fill="none" stroke="{c["rest"]}" stroke-width="1.5"/>'

    a = m + wide("Today", fs, "inter", 550) + 18
    b = xs[1] + wide("2050", fs, "inter", 550) + 18
    o += [
        arm(a, 54, xs[1], 26),
        arm(a, 54, xs[1], 82),
        arm(b, 82, xs[2], 56),
        arm(b, 82, xs[2], 82),
        arm(b, 82, xs[2], 108),
    ]
    node(m, 54, "Today", 2)
    node(xs[1], 26, "Dearer driving")
    node(xs[1], 82, "2050", 1)
    node(xs[2], 56, "Faster transit")
    node(xs[2], 82, "Road pricing")
    node(xs[2], 108, "Both")
    o.append(words(c, m, H - 20, "Many scenarios", "Each holds only what it changes", 25, 14 if not phone else 13))
    return "".join(o)


@tile("who-gains", 31, 190, 50, 176)
def _gains(c: Colours, W: float, H: float, phone: bool, dark: bool) -> str:
    # docs/ai-chat.md: half the fares and driving a tenth dearer, dollars a day by income
    m = 20 if not phone else 16
    o = [rect(0, 0, W, H, c["tile"])]
    mid = W * 0.56
    k = (W - m - mid) / 0.27
    y = m + 2
    for i, v in enumerate((0.26, 0.12, -0.04, -0.17, -0.19)):
        x0, x1 = sorted((mid, mid + v * k))
        o.append(rect(x0, y, x1 - x0, 12, c["focus"] if v > 0 else c["second"], 2))
        y += 15.6
    o.append(line(mid, m - 3, mid, y + 1, c["rest"], 1.4))
    if not phone:
        o += [
            t(mid - 9, m + 12, "Under $20,000", 11.5, c["mid"], anchor="end"),
            t(mid + 9, y - 5.2, "Over $110,000", 11.5, c["mid"]),
        ]
    o.append(
        words(
            c,
            m,
            H - 20,
            "Who gains",
            "By income or by place" if not phone else "By income or place",
            25 if not phone else 21,
            14 if not phone else 12.5,
        )
    )
    return "".join(o)


@tile("how-sure", 31, 190, 50, 176)
def _sure(c: Colours, W: float, H: float, phone: bool, dark: bool) -> str:
    # docs/ai-chat.md: half_fares beside base, 5,000 households, in points: bus, walking, heavy rail; the last could be chance
    m = 20 if not phone else 16
    o = [rect(0, 0, W, H, c["tile"])]
    mid = W * 0.5
    k = (W - 2 * m) / 8.2
    y = m + 9
    top = y - 9
    o.append(line(mid, top, mid, top + 74, c["rest"], 1.4, ' stroke-dasharray="1 4"'))
    for lo, v, hi, sure in ((2.8, 3.2, 3.7, 1), (-3.3, -2.9, -2.4, 1), (0.4, 0.6, 0.8, 1), (-0.35, 0.2, 0.75, 0)):
        # the lines are drawn 1.6 times as wide as they are, to be seen at this size
        a, b = mid + (v - (v - lo) * 1.6) * k, mid + (v + (hi - v) * 1.6) * k
        o.append(line(a, y, b, y, c["fsoft"], 5))
        o.append(dot(mid + v * k, y, 5.6, c["focus"] if sure else c["tile"], c["focus"], 0 if sure else 2.4))
        y += 18.6
    if not phone:
        o.append(t(mid + 0.75 * k + 16, y - 14.6, "by chance?", 11.5, c["mid"]))
    o.append(
        words(
            c,
            m,
            H - 20,
            "How sure",
            "A range on every change" if not phone else "A range on each change",
            25 if not phone else 21,
            14 if not phone else 12.5,
        )
    )
    return "".join(o)


@tile("graph", 38, 190, 100, 188)
def _graph(c: Colours, W: float, H: float, phone: bool, dark: bool) -> str:
    # every step of a model as a dot, in run order, with a wire from each to the ones it feeds; one step is picked, as in the app
    m, y = 22, 94
    steps, pick, wires = (DATA["graph"][k] for k in ("steps", "pick", "wires"))
    gap = (W - 2 * m) / (steps - 1)
    at = lambda n: m + n * gap

    def arcs(some: list, colour: str, width: float, high: float = 76) -> str:
        d = "".join(
            f"M{at(a):.1f} {y}A{(b - a) * gap / 2:.1f} {max(3, high * ((b - a) / steps) ** 0.6):.1f} 0 0 1 {at(b):.1f} {y}"
            for a, b in some
        )
        return f'<path d="{d}" fill="none" stroke="{colour}" stroke-width="{width}"/>'

    into, out = [w for w in wires if w[1] == pick], [w for w in wires if w[0] == pick]
    o = [rect(0, 0, W, H, c["tile"]), arcs(wires, c["line"], 0.6)]
    o += [arcs(into, c["focus"], 1.3), arcs(out, c["second"], 1.3)]
    fed = {a: c["focus"] for a, _ in into} | {b: c["second"] for _, b in out}
    o += [dot(at(n), y, 2.3, fed.get(n, c["rest"])) for n in range(steps) if n != pick]
    o.append(dot(at(pick), y, 5, c["tile"], c["ink"], 2.4))
    o.append(t(at(pick), y + 18, "Tour mode choice", 11.5, c["ink"], weight=550, anchor="middle"))
    o.append(
        words(c, 20, H - 20, "See the whole model", "What feeds each step, in one graph", 25, 14 if not phone else 13)
    )
    return "".join(o)


@tile("validate", 31, 150, 50, 150)
def _val(c: Colours, W: float, H: float, phone: bool, dark: bool) -> str:
    m = 20 if not phone else 16
    o = [rect(0, 0, W, H, c["tile"])]
    y = m
    lim = m + (W - 2 * m) * 0.62
    o.append(rect(m, y - 3, lim - m, 46, c["third"], 4, ' fill-opacity=".14"'))
    for v in (0.34, 0.5, 0.86):
        out = v > 0.62
        o.append(rect(m, y + 2, (W - 2 * m) * v, 8, c["second"] if out else c["third"], 2))
        y += 14.5
    o.append(line(lim, m - 3, lim, m + 43, c["third"], 2))
    o.append(
        words(
            c,
            m,
            H - 18,
            "Validate",
            "On data it has not seen" if not phone else "On unseen data",
            22 if not phone else 20,
            14 if not phone else 12.5,
        )
    )
    return "".join(o)


@tile("no-install", 31, 150, 50, 150)
def _app(c: Colours, W: float, H: float, phone: bool, dark: bool) -> str:
    m = 20 if not phone else 16
    o = [
        '<defs><linearGradient id="g" x1="0" y1="1" x2="1" y2="0"><stop stop-color="#6a26e6"/><stop offset=".5" stop-color="#b41fb0"/><stop offset=".78" stop-color="#ff2e7e"/><stop offset="1" stop-color="#ffb21e"/></linearGradient></defs>',
        rect(0, 0, W, H, "url(#g)"),
    ]
    # a browser's bar with the address
    o.append(rect(m, m - 2, W - 2 * m, 30, '#fff" fill-opacity=".94', 15))
    o.append(
        f'<path transform="translate({m + 15} {m + 13})" d="M-4-1V4.5H4V-1ZM-2.4-1V-3a2.4 2.4 0 0 1 4.8 0V-1" fill="none" stroke="#5e596b" stroke-width="1.5" stroke-linejoin="round"/>'
    )
    o.append(t(m + 27, m + 17.5, "cg.amarin.dev/app", 13 if not phone else 11.5, "#17141f", "inter", 500))
    o.append(
        words(
            c,
            m,
            H - 18,
            "Nothing to install" if not phone else "No install",
            "Try it in your browser" if not phone else "In your browser",
            22 if not phone else 20,
            14 if not phone else 12.5,
            "#fff",
            "#fff",
        )
    )
    return "".join(o)


@tile("import", 38, 150, 100, 140)
def _imp(c: Colours, W: float, H: float, phone: bool, dark: bool) -> str:
    m = 20 if not phone else 18
    o = [rect(0, 0, W, H, c["tile"])]
    fs = 12.4 if not phone else 13
    o.append(rect(m, m - 2, W - 2 * m, 32, c["ink"] if not dark else "#0d0b16", 8))
    x = m + 12
    for s, col in (("$ ", "#9a96a6"), ("choicegraph ", "#bda6f6"), ("import activitysim", "#ffffff")):
        o.append(t(x, m + 18.3, s, fs, col, "jetbrains-mono", 500))
        x += wide(s, fs, "jetbrains-mono", 500)
    o.append(
        words(c, m, H - 18, "Import from ActivitySim", "Your configs, in one command", 22, 14 if not phone else 13)
    )
    return "".join(o)


def small(name: str, said: str, draw: Callable[[Colours], str]) -> None:
    @tile(name, 25, 92, 50, 86)
    def _s(c: Colours, W: float, H: float, phone: bool, dark: bool) -> str:
        o = [
            rect(0, 0, W, H, c["tile"]),
            f'<g transform="translate({W / 2:.1f} {36 if not phone else 33})" fill="none" stroke="{c["focus"]}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">{draw(c)}</g>',
        ]
        o.append(
            title(
                W / 2,
                H - 17,
                said,
                16 if not phone else 15,
                c["ink"],
                anchor="middle",
            )
        )
        return "".join(o)


small(
    "calibrate",
    "Calibrate",
    lambda c: (
        f'<g stroke="{c["rest"]}"><path d="M-20-9H20M-20 0H20M-20 9H20"/></g><g fill="{c["tile"]}"><circle cx="7" cy="-9" r="4"/><circle cx="-8" cy="0" r="4"/><circle cx="12" cy="9" r="4"/></g>'
    ),
)
small(
    "estimate",
    "Estimate",
    lambda c: (
        f'<path stroke="{c["rest"]}" d="M-21 11L21-11"/><g fill="{c["focus"]}" stroke="none"><circle cx="-16" cy="2" r="3"/><circle cx="-8" cy="11" r="3"/><circle cx="-3" cy="-5" r="3"/><circle cx="6" cy="4" r="3"/><circle cx="9" cy="-11" r="3"/><circle cx="18" cy="-3" r="3"/></g>'
    ),
)
small(
    "goal-seek",
    "Goal seek",
    lambda c: (
        f'<path stroke="{c["rest"]}" stroke-dasharray="1 5" d="M-22 1H22"/><path d="M-20-12C-8-9 4-1 20 12"/><circle cx="1.5" cy="1" r="5" fill="{c["tile"]}"/>'
    ),
)
small(
    "aequilibrae",
    "AequilibraE loop",
    lambda c: (
        f'<path stroke="{c["rest"]}" d="M12 3A12.4 12.4 0 0 1-10.5 6.6M-11 12.5V6H-4.5"/>'
        '<path d="M-12-3A12.4 12.4 0 0 1 10.5-6.6M11-12.5V-6H4.5"/>'
    ),
)


def svg(name: str, dark: bool, phone: bool, still: bool = False) -> str:
    pct, h, ppct, ph, fn = TILES[name]
    c = DARK if dark else LIGHT
    full, g = (360, 10) if phone else (840, 12)
    w = full * (ppct if phone else pct) / 100
    h = ph if phone else h
    W, H = w - g, h
    got = fn(c, W, H, phone, dark)
    body, css = got if isinstance(got, tuple) else (got, "")
    if still:
        css = ""
    r = 20 if not phone else 16
    if h < 100:
        r = 16 if not phone else 14
    style = f"<style>{css}</style>" if css else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:g} {h + g:g}" width="{w:g}" height="{h + g:g}">{style}'
        f'<defs><clipPath id="c"><rect width="{W:g}" height="{H:g}" rx="{r}"/></clipPath></defs><g transform="translate({g / 2} {g / 2})"><g clip-path="url(#c)">{body}</g></g></svg>'
    )


# ---- the part of the README
SITE = "https://cg.amarin.dev/dev/"
START, END = "<!-- feature grid -->\n", "<!-- end of the feature grid -->\n"
# tile, its page, and what it says to who can't see it
LINKS = [
    ("why", "explain.html", "Why? Follow anyone's day on the map, and see what tipped each choice."),
    (
        "ai-chat",
        "ai-chat.html",
        "Talk to your model: meet Gumbel, your AI in the app. Ask by voice or in writing, and it zooms the map, charts why somebody chose as they did, runs the model (half the fares: 5.9% fewer vehicle miles) and points at what to change.",
    ),
    (
        "fast",
        "performance.html",
        f"Fast, and light on memory: the whole Bay Area, 2.9 million households, in {TIME_IN_WORDS} and {MEMORY} on a laptop ({MEASURED}).",
    ),
    (
        "scenarios",
        "scenarios.html",
        "Many scenarios: each holds only what it changes. From today to 2050, and from 2050 to each of its policies.",
    ),
    ("who-gains", "who-gains.html", "Who gains, by income or by place."),
    ("how-sure", "how-sure.html", "How sure: a range on every change."),
    ("graph", "ui-run.html#the-graph", "See the whole model: every step in one graph, and what feeds each."),
    ("validate", "validation.html", "Validate the model on data it has not seen."),
    ("no-install", "https://cg.amarin.dev/app/", "Nothing to install: try it in your browser, at cg.amarin.dev/app."),
    (
        "import",
        "import-activitysim.html",
        "Import from ActivitySim: your configs, in one command, choicegraph import activitysim.",
    ),
    ("calibrate", "calibration.html", "Calibrate to what was observed."),
    ("estimate", "estimation.html", "Estimate coefficients from a survey."),
    ("goal-seek", "find-a-value.html", "Goal seek."),
    (
        "aequilibrae",
        "extensions/aequilibrae.html",
        "AequilibraE loop: it assigns the trips to roads and transit, and its travel times come back.",
    ),
]

MOVES = ("why", "ai-chat")


PHONE, STILL = "(max-width: 600px)", "(prefers-reduced-motion: reduce)"


def picture(at: str, name: str, alt: str, looks: tuple, width: bool = True) -> str:
    """A tile's <picture>, its files under the address `at`. `looks`: light or dark, each with when it is shown, the last one else."""
    wide_, _, narrow, _, _ = TILES[name]
    sources = ""
    for calm in (True, False) if name in MOVES else (False,):
        for phone in (True, False):
            for when, look in looks:
                media = " and ".join(m for m in (calm and STILL, phone and PHONE, when) if m)
                if media:
                    file = f"{at}/{name}{'-phone' if phone else ''}-{look}{'-still' if calm else ''}.svg"
                    share = f' width="{narrow if phone else wide_}%"' if width else ""
                    sources += f'<source\n  media="{media}" srcset="{file}"{share}>'
    share = f' width="{wide_}%" align="top"' if width else ' loading="lazy"'
    return f'<picture>{sources}<img\n  src="{at}/{name}-{looks[-1][1]}.svg" alt="{alt}"{share}></picture>'


def part(ref: str = "main") -> str:
    """The grid in the README, with the pictures of the branch or commit `ref`."""
    at = f"https://raw.githubusercontent.com/asiripanich/choicegraph/{ref}/docs/_static/readme-grid"
    looks = (("(prefers-color-scheme: dark)", "dark"), (None, "light"))
    tiles = (
        f'<a href="{page if page.startswith("http") else SITE + page}">{picture(at, name, alt, looks)}</a>'
        for name, page, alt in LINKS
    )
    return f'<p align="center">{"".join(tiles)}</p>\n'


def for_docs() -> str:
    """The grid on the docs' front page. Light or dark is the reader's choice there, so a tile has both, and furo shows one;
    the widths are in _static/showcase.css."""
    out = []
    for name, page, alt in LINKS:
        both = (
            picture("_static/readme-grid", name, alt, ((None, look),), width=False).replace(
                "<picture>", f'<picture class="only-{look}">'
            )
            for look in ("light", "dark")
        )
        wide_, _, narrow, _, _ = TILES[name]
        out.append(f'<a href="{page}" style="--wide: {wide_}%; --phone: {narrow}%">{"".join(both)}</a>')
    return "\n".join(['<div class="cg-grid">', *out, "</div>\n"])


def in_readme(text: str) -> str:
    return text[text.index(START) + len(START) : text.index(END)]


def drawn_from() -> str:
    """A fingerprint of this program, its data and the figures it shows, kept beside the pictures: a test tells when they were not drawn again."""
    files = [(DOCS / f"_readme_grid.{e}").read_text(encoding="utf-8") for e in ("py", "json")]
    return hashlib.sha256("".join([*files, TIME, MEMORY, MEASURED]).encode()).hexdigest()


def pictures() -> Iterator[tuple[str, tuple[str, bool, bool, bool]]]:
    for name in TILES:
        for dark in (False, True):
            for phone in (False, True):
                for still in (False, True) if name in MOVES else (False,):
                    yield (
                        f"{name}{'-phone' if phone else ''}-{'dark' if dark else 'light'}{'-still' if still else ''}.svg",
                        (name, dark, phone, still),
                    )


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for old in OUT.iterdir():
        old.unlink()
    for file, how in pictures():
        (OUT / file).write_text(svg(*how), encoding="utf-8", newline="\n")
    (OUT / "drawn-from.txt").write_text(drawn_from() + "\n", encoding="utf-8", newline="\n")
    text = README.read_text(encoding="utf-8")
    README.write_text(text.replace(in_readme(text), part(*sys.argv[1:])), encoding="utf-8", newline="\n")
