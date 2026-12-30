"""Draw the benchmark charts (docs/_static/performance/v010-*.svg and region-memory.svg).

Usage: python v010_charts.py OUT_DIR. The v010 charts set choicegraph 0.1.0 against ActivitySim: the median runs of the benchmark at
commit bd2cfa4d (23 December 2026), except the whole region with shadow pricing off, which is the median of three runs with #579
(24 December 2026); the ActivitySim figures are the median runs of 17 and 18 December 2026. The whole region with shadow pricing
on is choicegraph 0.6 (30 December 2026).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "docs"))
from _look import FONT, alone, over, token

CG, ASIM, SOFT = token("focus"), token("rest"), token("rest-soft")
TEXT, LINE, PAPER = token("mid"), token("line"), token("paper")
TESTS = [  # label, (choicegraph, ActivitySim): seconds, GB (peak with skim files)
    ("MTC 100,000 households, 1 core", (65, 5.1), (437, 13.6)),
    ("MTC 100,000 households, 4 cores", (32, 7.1), (222, 14.3)),
    ("SANDAG 50,000 households, 1 core", (122, 2.5), (375, 11.8)),
]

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


def chart(path, title, idx, unit, fmt):
    w, left, plot = 720, 260, 300
    top = 40
    rows = len(TESTS) * 2
    h = top + rows * 26 + len(TESTS) * 14 + 8
    mx = max(v[idx] for _, a, b in TESTS for v in (a, b))
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'font-family="{FONT}" font-size="13" fill="{TEXT}">',
        f'<rect width="{w}" height="{h}" rx="6" fill="{PAPER}"/>',
        f'<text class="cg-title" x="16" y="24">{title}</text>',
    ]
    y = top
    for label, a, b in TESTS:
        for name, v, col in (("choicegraph", a, CG), ("ActivitySim", b, ASIM)):
            bw = plot * v[idx] / mx
            out.append(
                f'<text x="{left - 8}" y="{y + 13}" text-anchor="end">{label if name == "choicegraph" else ""}</text>'
            )
            out.append(f'<rect x="{left}" y="{y}" width="{bw:.1f}" height="18" rx="3" fill="{col}"/>')
            out.append(f'<text x="{left + bw + 6:.1f}" y="{y + 14}">{fmt(v[idx])} {unit} · {name}</text>')
            y += 26
        y += 14
    out.append("</svg>")
    path.write_text("\n".join(out) + "\n")


def region_vs(path):
    """Whole region on 8 cores (minutes). Shadow pricing on: choicegraph 0.6 measured, ActivitySim's published figure
    (24-core server, pre-release 1.3, spring 2024, sharrow on, 8 cores: 160.6 min). Shadow pricing off: both measured here
    (ActivitySim 1.6.0 is the sum of 10 runs of a tenth)."""
    left, plot, top = 300, 280, 44
    groups = [
        (
            "Ours with shadow pricing on, and ActivitySim's published run",
            [
                ("choicegraph 0.6", 4.8, CG, "4.8 min"),
                ("ActivitySim, published figure*", 160.6, SOFT, "2.7 hours"),
            ],
        ),
        (
            "Both measured here, shadow pricing off",
            [
                ("choicegraph 0.1", 6.3, CG, "6.3 min"),
                ("ActivitySim 1.6, in ten slices", 119.75, ASIM, "2 hours"),
            ],
        ),
    ]
    mx = 160.6
    h = top + len(groups) * (22 + 2 * 28 + 10) + 50
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 {h}" width="720" height="{h}" '
        f'font-family="{FONT}" font-size="13" fill="{TEXT}">',
        f'<rect width="720" height="{h}" rx="6" fill="{PAPER}"/>',
        '<text class="cg-title" x="16" y="24">Whole MTC region, 2.9 million households, 8 cores (shorter is faster)</text>',
    ]
    y = top
    for title, rows in groups:
        out.append(f'<text x="16" y="{y + 14}" font-weight="600" font-size="12">{title}</text>')
        y += 22
        for label, mins, col, text in rows:
            bw = plot * mins / mx
            out.append(f'<text x="{left - 8}" y="{y + 13}" text-anchor="end">{label}</text>')
            out.append(f'<rect x="{left}" y="{y}" width="{bw:.1f}" height="18" rx="3" fill="{col}"/>')
            out.append(f'<text x="{left + bw + 6:.1f}" y="{y + 14}">{text}</text>')
            y += 28
        y += 10
    out.append(
        f'<text x="16" y="{h - 30}" font-size="12">* ActivitySim\'s own published run: a pre-release of 1.3 with sharrow, spring 2024, on a 24-core,</text>'
    )
    out.append(
        f'<text x="16" y="{h - 14}" font-size="12">500 GB Windows server. Different machine and version from ours, so read it as a rough guide.</text>'
    )
    out.append("</svg>")
    path.write_text("\n".join(out) + "\n")


def readme(folder):
    """The README's chart: MTC, 100,000 households and the whole region, light and dark (the README has no style sheet)."""
    ink = token("ink")
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 330" width="760" height="330" '
        f'font-family="{FONT}" font-size="13" fill="{TEXT}">',
        f'<rect width="760" height="330" rx="8" fill="{PAPER}"/>',
        f'<rect x="20" y="16" width="11" height="11" rx="2" fill="{CG}"/><text x="37" y="26">choicegraph 0.1.0</text>',
        f'<rect x="164" y="16" width="11" height="11" rx="2" fill="{ASIM}"/><text x="181" y="26">ActivitySim 1.6.0 with sharrow</text>',
    ]

    def panel(x, y, title, rows, plot):
        """`rows` are (name, ours, theirs, what each bar says), in one unit."""
        out.append(f'<text x="{x}" y="{y}" font-size="15" font-weight="600" fill="{ink}">{title}</text>')
        most = max(max(ours, theirs) for _, ours, theirs, _ in rows)
        for i, (name, ours, theirs, said) in enumerate(rows):
            top = y + 16 + 62 * i
            out.append(f'<text x="{x}" y="{top + 26}">{name}</text>')
            for k, (v, fill, words) in enumerate(((ours, CG, said[0]), (theirs, ASIM, said[1]))):
                wide, high = max(plot * v / most, 3), top + 22 * k
                look = f'font-weight="600" fill="{ink}"' if k == 0 else ""
                out.append(f'<rect x="{x + 56}" y="{high}" width="{wide:.1f}" height="19" rx="3" fill="{fill}"/>')
                out.append(f'<text x="{x + 62 + wide:.1f}" y="{high + 14}" {look}>{words}</text>')

    (_, one, one_asim), (_, four, four_asim) = TESTS[:2]
    names = ("1 core", "4 cores")
    pairs = ((one, one_asim), (four, four_asim))
    time = [(n, a[0], b[0], (f"{a[0]:g} s", f"{b[0]:g} s")) for n, (a, b) in zip(names, pairs)]
    memory = [(n, a[1], b[1], (f"{a[1]:.1f} GB", f"{b[1]:.1f} GB")) for n, (a, b) in zip(names, pairs)]
    panel(20, 62, "Run time, 100,000 households", time, 230)
    panel(400, 62, "Peak memory, 100,000 households", memory, 210)
    whole = [("8 cores", 6.3, 119.75, ("6.3 minutes, all households in one run", "2 hours, ten runs of a tenth"))]
    panel(20, 226, "Run time, the whole region: 2.9 million households", whole, 430)
    said = "MTC, the San Francisco Bay Area. Shorter is better. Both on the same laptop, each held to 32 GB of memory."
    out.append(f'<text x="20" y="314" font-size="12">{said}</text>')
    out.append("</svg>")
    for name, dark in (("light", False), ("dark", True)):
        (folder / f"v010-readme-{name}.svg").write_text(alone("\n".join(out) + "\n", dark))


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


if __name__ == "__main__":
    d = Path(sys.argv[1])
    chart(d / "v010-time.svg", "Run time, middle of three runs (shorter is faster)", 0, "s", lambda v: f"{v:g}")
    chart(d / "v010-memory.svg", "Peak memory, with skim files (shorter is smaller)", 1, "GB", lambda v: f"{v:.1f}")
    region_vs(d / "v010-region-vs.svg")
    gaps(d / "v010-gaps.svg")
    region_memory(d / "region-memory.svg")
    readme(d)
