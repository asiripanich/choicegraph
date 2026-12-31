"""Draw the benchmark charts in docs/_static/performance.

Usage: python benchmark_charts.py OUT_DIR. choicegraph 0.6 ran the whole MTC region natively on an M3 Pro on 30 December 2026
(the middle of three runs). ActivitySim's figures are the best that its developers have published for the whole region, in
https://github.com/ActivitySim/activitysim-prototype-mtc/issues/12: the time of a run on 24 processes (30 April 2024) and the
peak memory of a run on one process (27 June 2024).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "docs"))
from _look import FONT, alone, over, token

CG, ASIM, SOFT = token("focus"), token("rest"), token("rest-soft")
TEXT, LINE, PAPER = token("mid"), token("line"), token("paper")
# Memory of choicegraph 0.6 (commit 438adb2a, 30 December 2026), whole region on 8 cores of an M3 Pro: the physical footprint of
# all processes together, without the skims, sampled from outside; highest value in each 2 s. The middle of three runs.
REGION_MEMORY = [
    0.1,
    0.6,
    4.4,
    7.5,
    7.6,
    9.2,
    9.3,
    9.7,
    9.8,
    10.0,
    10.1,
    10.0,
    10.4,
    10.4,
    10.3,
    10.4,
    0.8,
    4.3,
    5.2,
    6.1,
    8.3,
    9.7,
    10.7,
    11.4,
    11.4,
    11.4,
    11.0,
    9.2,
    9.7,
    9.7,
    9.9,
    9.8,
    10.2,
    10.3,
    10.5,
    10.6,
    10.5,
    9.3,
    10.1,
    11.1,
    11.3,
    11.0,
    8.8,
    8.8,
    8.8,
    8.7,
    8.4,
    7.7,
    7.9,
    7.8,
    8.2,
    8.4,
    8.9,
    9.7,
    9.6,
    9.3,
    7.1,
    4.9,
    4.6,
    5.3,
    7.2,
    8.3,
    9.8,
    10.7,
    11.1,
    11.2,
    11.1,
    10.3,
    9.7,
    9.6,
    10.0,
    10.3,
    9.8,
    10.1,
    10.2,
    10.4,
    10.5,
    10.1,
    9.7,
    10.0,
    10.5,
    10.6,
    10.1,
    8.9,
    8.4,
    8.5,
    8.5,
    8.1,
    7.8,
    7.5,
    7.8,
    7.9,
    7.8,
    8.4,
    8.0,
    7.9,
    5.8,
    5.3,
    4.6,
    5.7,
    7.5,
    8.6,
    10.0,
    10.7,
    11.3,
    11.1,
    10.9,
    10.3,
    9.8,
    9.8,
    10.0,
    10.0,
    10.1,
    10.2,
    10.3,
    10.4,
    10.4,
    10.5,
    10.9,
    11.6,
    12.0,
    12.2,
    12.2,
    12.2,
    12.1,
    11.7,
    11.4,
    11.2,
    10.2,
    10.1,
    10.4,
    10.6,
    9.7,
    9.6,
    9.6,
    8.5,
    6.1,
    3.8,
    1.3,
    1.1,
    2.5,
    2.4,
    3.0,
    4.6,
    3.3,
]
REGION_PHASES = [("shared", 0, 33), ("24 blocks, 8 at once", 33, 277), ("combine", 277, 290)]


GAPS = [  # gap in standard errors, expected by chance, seen as run, seen with the four causes removed
    ("over 3", 56, 99, 57),
    ("over 4", 12, 50, 13),
    ("over 5", 3, 36, 3),
    ("over 8", 0, 21, 0),
]


def gaps(path):
    """Figures (of about 3,780) that differ by more than N standard errors, full region."""
    w, left, plot = 720, 120, 360
    cols = [("expected by chance", SOFT), ("as run", ASIM), ("four causes removed", CG)]
    h = 70 + len(GAPS) * 4 * 20 + 16
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'font-family="{FONT}" font-size="13" fill="{TEXT}">',
        f'<rect width="{w}" height="{h}" rx="6" fill="{PAPER}"/>',
        '<text class="cg-title" x="16" y="24">Whole region: figures that differ from ActivitySim by more than N standard errors</text>',
    ]
    x = 16
    for name, col in cols:
        out.append(f'<rect x="{x}" y="38" width="12" height="12" rx="2" fill="{col}"/>')
        out.append(f'<text x="{x + 18}" y="49">{name}</text>')
        x += 220
    y = 66
    for label, *vals in GAPS:
        out.append(f'<text x="{left - 8}" y="{y + 28}" text-anchor="end">{label}</text>')
        for v, (_, col) in zip(vals, cols):
            bw = plot * v / 99
            out.append(f'<rect x="{left}" y="{y}" width="{max(bw, 1.5):.1f}" height="14" fill="{col}"/>')
            out.append(f'<text x="{left + max(bw, 1.5) + 6:.1f}" y="{y + 12}">{v}</text>')
            y += 20
        y += 20
    out.append("</svg>")
    path.write_text("\n".join(out) + "\n")


def region_vs():
    """The two whole regions: choicegraph 0.6 beside ActivitySim's published time and memory. Returns the SVG."""
    left, plot = 230, 290
    panels = [  # title, rows: name, value, colour, what the bar says, the rest of the line
        (
            "Run time (shorter is faster)",
            [
                ("Bay Area, choicegraph 0.6", 5.1, CG, "5.1 minutes", ""),
                ("Bay Area, ActivitySim", 110, ASIM, "110 minutes", "24 processes"),
                ("San Diego, choicegraph 0.6", 109, CG, "109 minutes", ""),
                ("San Diego, ActivitySim", 141.1, ASIM, "141.1 minutes", "40 processes"),
            ],
        ),
        (
            "Peak memory (shorter is smaller)",
            [
                ("Bay Area, choicegraph 0.6", 12.0, CG, "12.0 GB", "without the skims"),
                ("Bay Area, ActivitySim", 145, ASIM, "about 145 GB", "one process"),
                ("San Diego, choicegraph 0.6", 17.1, CG, "17.1 GB", "without the skims"),
                ("San Diego, ActivitySim", 540, ASIM, "about 540 GB", "one process"),
            ],
        ),
    ]
    notes = [
        "The machines differ, so read this as a rough guide.",
        "choicegraph 0.6.0, 31 December 2026: Apple M3 Pro laptop, 36 GB, 8 workers. Bay Area: the middle of three runs.",
        "Memory is without the skims. San Diego: one run; with the skims macOS kept cached, its highest sum was 37.9 GB.",
        "ActivitySim's fastest published times: the Bay Area on 24 processes; San Diego on 40 processes, on 64 cores.",
        "ActivitySim's memory is from other runs, on one process.",
    ]
    h = 56 + 2 * (14 + 30 * 4 + 30) + 4 + 18 * len(notes) + 12
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {h}" width="760" height="{h}" '
        f'font-family="{FONT}" font-size="13" fill="{TEXT}">',
        f'<rect width="760" height="{h}" rx="8" fill="{PAPER}"/>',
        '<text class="cg-title" x="20" y="28" font-size="15" font-weight="600">Two whole regions, choicegraph beside ActivitySim</text>',
    ]
    top = 56
    for title, rows in panels:
        out.append(f'<text x="20" y="{top}" font-weight="600">{title}</text>')
        most = max(value for _, value, *_ in rows)
        for i, (name, value, colour, said, rest) in enumerate(rows):
            y = top + 14 + 30 * i + (16 if i >= 2 else 0)
            wide = plot * value / most
            tail = f" · {rest}" if rest else ""
            out.append(f'<text x="{left - 10}" y="{y + 16}" text-anchor="end">{name}</text>')
            out.append(f'<rect x="{left}" y="{y}" width="{wide:.1f}" height="22" rx="4" fill="{colour}"/>')
            out.append(
                f'<text x="{left + wide + 10:.1f}" y="{y + 16}"><tspan font-weight="600" font-size="14">{said}</tspan>{tail}</text>'
            )
        top += 14 + 30 * len(rows) + 30
    base = top + 4
    for i, line in enumerate(notes):
        weight = ' font-weight="600"' if i == 0 else ""
        out.append(f'<text x="20" y="{base + 18 * i}" font-size="12"{weight}>{line}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def region_memory(path):
    """Memory over time of one whole-region run, with its phases."""
    w, h, x0, pw, yb, ph = 720, 340, 56, 640, 280, 200
    end = 2 * len(REGION_MEMORY)
    xs = lambda t: x0 + t / end * pw
    ys = lambda v: yb - v / 22 * ph
    peak = max(REGION_MEMORY)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'font-family="{FONT}" font-size="12" fill="{TEXT}">',
        f'<rect width="{w}" height="{h}" rx="6" fill="{PAPER}"/>',
        f'<text class="cg-title" x="16" y="24">The whole region takes 4.8 minutes and peaks at {peak:.1f} GB</text>',
        '<text x="16" y="44">8 cores, 2,875,192 households, shadow pricing on. All processes together, without the skims.</text>',
    ]
    for i, (name, a, b) in enumerate(REGION_PHASES):
        out.append(
            f'<rect x="{xs(a):.1f}" y="56" width="{xs(b) - xs(a):.1f}" height="{yb - 56}" fill="{LINE}" fill-opacity="{0.9 if i % 2 == 0 else 0.4}"/>'
        )
        if i < len(REGION_PHASES) - 1:
            out.append(f'<text x="{xs(a) + 4:.1f}" y="70" font-size="11">{name}</text>')
        else:  # the last band is narrower than its name
            out.append(f'<text x="{xs(b):.1f}" y="70" font-size="11" text-anchor="end">{name}</text>')
    for v in (0, 4, 8, 12, 16, 20):
        out.append(f'<line x1="{x0}" x2="{x0 + pw}" y1="{ys(v):.1f}" y2="{ys(v):.1f}" stroke="{LINE}"/>')
        out.append(f'<text x="{x0 - 8}" y="{ys(v) + 4:.1f}" text-anchor="end">{v} GB</text>')
    for t in range(5):
        out.append(f'<text x="{xs(t * 60):.1f}" y="{yb + 18}" text-anchor="middle">{t} min</text>')
    out.append(
        f'<line x1="{x0}" x2="{x0 + pw}" y1="{ys(20):.1f}" y2="{ys(20):.1f}" stroke="{ASIM}" stroke-dasharray="5 4"/>'
    )
    out.append(f'<text x="{x0 + pw / 2:.1f}" y="{ys(20) - 6:.1f}" text-anchor="middle">20 GB allowed</text>')
    d = " ".join(f"{'ML'[i > 0]}{xs(2 * i):.1f} {ys(v):.1f}" for i, v in enumerate(REGION_MEMORY))
    out.append(f'<path d="{d} L{xs(end - 2):.1f} {yb} L{xs(0):.1f} {yb} Z" fill="{CG}" fill-opacity="0.25"/>')
    out.append(f'<path d="{d}" fill="none" stroke="{CG}" stroke-width="2"/>')
    t = 2 * REGION_MEMORY.index(peak)
    out.append(f'<circle cx="{xs(t):.1f}" cy="{ys(peak):.1f}" r="4" fill="{CG}"/>')
    out.append(over(f'<text x="{min(xs(t) + 8, x0 + pw - 80):.1f}" y="{ys(peak) - 8:.1f}">{peak:.1f} GB</text>'))
    out.append(
        f'<text x="16" y="{h - 14}" font-size="11">Memory read about every half second, highest value in each 2 s.</text>'
    )
    out.append("</svg>")
    path.write_text("\n".join(out) + "\n")


def skims_vs_memory(path):
    """The skims of each region beside the memory of the Mac. Writes the SVG."""
    left, plot = 230, 290
    rows = [
        ("Bay Area skims", 3.0, CG, "about 3 GB", ""),
        ("San Diego skims", 57.9, ASIM, "57.9 GB", "the whole store"),
        ("Mac memory", 36.0, SOFT, "36 GB", "the Mac's whole memory"),
    ]
    most = max(v for _, v, *_ in rows)
    h = 120 + 34 * len(rows) + 40
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {h}" width="760" height="{h}" '
        f'font-family="{FONT}" font-size="13" fill="{TEXT}">',
        f'<rect width="760" height="{h}" rx="8" fill="{PAPER}"/>',
        '<text class="cg-title" x="20" y="28" font-size="15" font-weight="600">The skims of San Diego do not fit in the Mac\'s memory</text>',
    ]
    for i, (name, value, colour, said, rest) in enumerate(rows):
        y = 60 + 34 * i
        wide = plot * value / most
        tail = f" · {rest}" if rest else ""
        out.append(f'<text x="{left - 10}" y="{y + 16}" text-anchor="end">{name}</text>')
        out.append(f'<rect x="{left}" y="{y}" width="{wide:.1f}" height="22" rx="4" fill="{colour}"/>')
        out.append(
            f'<text x="{left + wide + 10:.1f}" y="{y + 16}"><tspan font-weight="600" font-size="14">{said}</tspan>{tail}</text>'
        )
    notes = [
        "When the skims do not fit in memory, the run has to read them from disk.",
        "The 0.6.0 run on the Mac read 2,559 GB from disk. The Bay Area's skims fit in memory.",
    ]
    for i, line in enumerate(notes):
        out.append(f'<text x="20" y="{60 + 34 * len(rows) + 16 + 20 * i}" font-size="12">{line}</text>')
    out.append("</svg>")
    path.write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    d = Path(sys.argv[1])
    versus = region_vs()
    (d / "region-vs.svg").write_text(versus)
    for name, dark in (("light", False), ("dark", True)):  # the README has no style sheet
        (d / f"readme-{name}.svg").write_text(alone(versus, dark))
    gaps(d / "parity-gaps.svg")
    region_memory(d / "region-memory.svg")
    skims_vs_memory(d / "skims-vs-memory.svg")
