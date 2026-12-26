"""Draw the v0.1.0 benchmark bar charts (docs/_static/performance/v010-*.svg).

Usage: python v010_charts.py OUT_DIR. The choicegraph figures are the median runs of the benchmark at commit bd2cfa4d (23 December 2026), except the whole region with shadow pricing off, which is the median of three runs with #579 (24 December 2026); the ActivitySim figures are the
median runs of 17 and 18 December 2026.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "docs"))
from _look import FONT, alone, token

CG, ASIM, SOFT = token("focus"), token("rest"), token("rest-soft")
TEXT, LINE, PAPER = token("mid"), token("line"), token("paper")
TESTS = [  # label, (choicegraph, ActivitySim): seconds, GB (peak with skim files)
    ("MTC 100,000 households, 1 core", (65, 5.1), (437, 13.6)),
    ("MTC 100,000 households, 4 cores", (32, 7.1), (222, 14.3)),
    ("SANDAG 50,000 households, 1 core", (122, 2.5), (375, 11.8)),
]

# Memory sampled during the whole-region runs with shadow pricing on (commit bd2cfa4d, 23 December 2026), in GB.
# 8 cores (run B2d, the middle of three): processes and whole container, one value per 4 s from 0 s.
CORES8_PROC = [
    0.3,
    3.7,
    4.7,
    5.5,
    5.5,
    5.5,
    5.5,
    5.5,
    5.7,
    6.1,
    5.0,
    4.2,
    6.1,
    7.3,
    8.0,
    8.6,
    8.8,
    8.2,
    9.8,
    9.4,
    9.5,
    9.5,
    9.6,
    9.5,
    9.1,
    8.5,
    8.5,
    9.9,
    10.9,
    10.0,
    9.6,
    11.4,
    11.8,
    13.6,
    11.8,
    13.5,
    13.4,
    13.4,
    13.5,
    12.9,
    12.2,
    12.4,
    12.3,
    12.8,
    13.3,
    13.1,
    13.1,
    12.9,
    14.0,
    12.5,
    12.8,
    14.5,
    14.6,
    14.6,
    15.7,
    17.9,
    19.3,
    14.6,
    15.5,
    14.8,
    14.7,
    14.7,
    14.7,
    14.7,
    14.7,
    14.8,
    14.9,
    14.0,
    13.5,
    14.5,
    14.8,
    14.2,
    13.9,
    14.9,
    14.8,
    13.6,
    13.6,
    13.6,
    13.6,
    14.9,
    15.5,
    14.5,
    13.2,
    13.9,
    14.3,
    14.1,
    13.8,
    14.0,
    15.5,
    15.7,
    13.3,
    1.5,
    2.5,
    4.1,
    3.0,
]
CORES8_TOTAL = [
    3.6,
    7.4,
    9.0,
    9.9,
    9.9,
    10.0,
    9.9,
    9.8,
    10.1,
    10.5,
    9.4,
    8.6,
    9.9,
    11.4,
    12.2,
    13.0,
    13.3,
    12.8,
    14.5,
    14.2,
    14.3,
    14.2,
    14.4,
    14.2,
    13.8,
    13.3,
    13.3,
    14.8,
    15.9,
    15.0,
    14.6,
    16.5,
    16.9,
    19.0,
    17.0,
    18.9,
    18.9,
    18.9,
    19.0,
    18.4,
    17.7,
    17.8,
    17.8,
    18.3,
    18.9,
    18.7,
    18.8,
    18.6,
    19.9,
    18.4,
    18.8,
    20.7,
    20.9,
    20.9,
    22.2,
    24.5,
    25.9,
    21.0,
    21.9,
    21.2,
    21.2,
    21.2,
    21.2,
    21.2,
    21.2,
    21.2,
    21.4,
    20.5,
    19.9,
    21.0,
    21.2,
    20.6,
    20.4,
    21.4,
    21.4,
    20.1,
    20.1,
    20.1,
    20.1,
    21.8,
    22.5,
    21.6,
    20.7,
    21.9,
    22.7,
    22.9,
    22.8,
    23.1,
    24.6,
    24.8,
    23.5,
    12.7,
    14.1,
    16.1,
    16.1,
]
PHASES8 = [("Shared steps", 0, 44.1), ("8 blocks at once", 44.1, 359.3), ("Combine", 359.3, 379.6)]
# 1 core (run A1b): processes only, one value per 20 s from 0 s.
CORE1_PROC = [
    2.3,
    2.2,
    2.4,
    2.8,
    1.6,
    1.6,
    1.7,
    1.7,
    1.9,
    3.8,
    3.7,
    4.1,
    4.8,
    5.3,
    3.9,
    4.5,
    3.3,
    3.4,
    3.3,
    3.3,
    3.7,
    3.3,
    3.3,
    5.3,
    5.2,
    5.4,
    5.1,
    6.5,
    6.5,
    7.6,
    9.8,
    7.8,
    9.3,
    8.6,
    9.0,
    9.0,
    8.7,
    9.1,
    9.3,
    7.3,
    5.9,
    5.9,
    5.9,
    6.8,
    8.2,
    7.9,
    8.0,
    7.9,
    8.3,
    9.8,
    6.6,
    8.4,
    10.4,
    11.7,
    13.8,
    14.3,
    12.7,
    11.6,
    11.9,
    9.5,
    9.5,
    9.5,
    9.5,
    9.5,
    9.5,
    9.5,
    9.5,
    9.5,
    10.2,
    8.3,
    8.9,
    10.4,
    11.3,
    9.4,
    9.4,
    9.6,
    12.0,
    8.2,
    8.2,
    8.2,
    8.4,
    11.0,
    11.8,
    11.5,
    7.3,
    7.3,
    7.3,
    7.2,
    7.3,
    6.7,
    7.7,
    10.3,
    10.4,
    10.3,
]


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


def region(path):
    h, left, plot = 150, 260, 300
    rows = [("1 core", 31, 19.4), ("8 cores", 6.3, 25.4)]
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 {h}" width="720" height="{h}" '
        f'font-family="{FONT}" font-size="13" fill="{TEXT}">',
        f'<rect width="720" height="{h}" rx="6" fill="{PAPER}"/>',
        '<text class="cg-title" x="16" y="24">Whole MTC region, 2.9 million households (choicegraph)</text>',
    ]
    y = 44
    for label, mins, gb in rows:
        out.append(f'<text x="{left - 8}" y="{y + 13}" text-anchor="end">{label}</text>')
        out.append(f'<rect x="{left}" y="{y}" width="{plot * mins / 31:.1f}" height="18" rx="3" fill="{CG}"/>')
        out.append(f'<text x="{left + plot * mins / 31 + 6:.1f}" y="{y + 14}">{mins:g} min · peak {gb:.0f} GB</text>')
        y += 30
    out.append(f'<text x="16" y="{h - 14}" font-size="12">Bars show time. Peak memory includes the skim files.</text>')
    out.append("</svg>")
    path.write_text("\n".join(out) + "\n")


def region_vs(path):
    """Whole region on 8 cores (minutes). Shadow pricing on: choicegraph measured, ActivitySim's published figure
    (24-core server, pre-release 1.3, spring 2024, sharrow on, 8 cores: 160.6 min). Shadow pricing off: both measured here
    (ActivitySim 1.6.0 is the sum of 10 runs of a tenth)."""
    left, plot, top = 300, 280, 44
    groups = [
        (
            "Ours with shadow pricing on, and ActivitySim's published run",
            [
                ("choicegraph 0.1", 6.3, CG, "6.3 min"),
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


def _lines(path, title, sub, series, tmax, xticks, bands=(), fill=None, notes=()):
    """Memory over time: series = (label, colour, [(seconds, GB)], label of the peak), GB axis 0 to 32 with the limit drawn."""
    w, h, x0, pw, yb, ph = 720, 400, 56, 640, 340, 240
    xs = lambda t: x0 + t / tmax * pw
    ys = lambda v: yb - v / 34 * ph
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'font-family="{FONT}" font-size="12" fill="{TEXT}">',
        f'<rect width="{w}" height="{h}" rx="6" fill="{PAPER}"/>',
        f'<text class="cg-title" x="16" y="24">{title}</text>',
        f'<text x="16" y="44">{sub}</text>',
    ]
    x = 16
    for name, col, *_ in series:
        out.append(
            f'<rect x="{x}" y="56" width="12" height="12" rx="2" fill="{col}"/><text x="{x + 18}" y="66">{name}</text>'
        )
        x += 30 + 7 * len(name)
    for i, (name, a, b) in enumerate(bands):
        out.append(
            f'<rect x="{xs(a):.1f}" y="78" width="{xs(b) - xs(a):.1f}" height="{yb - 78}" fill="{LINE}" fill-opacity="{0.9 if i % 2 == 0 else 0.4}"/>'
        )
        if i < len(bands) - 1:
            out.append(f'<text x="{xs(a) + 4:.1f}" y="92" font-size="11">{name}</text>')
        else:  # the last band is narrower than its name
            out.append(f'<text x="{xs(b) - 4:.1f}" y="92" font-size="11" text-anchor="end">{name}</text>')
    for v in (0, 8, 16, 24, 32):
        out.append(f'<line x1="{x0}" x2="{x0 + pw}" y1="{ys(v):.1f}" y2="{ys(v):.1f}" stroke="{LINE}"/>')
        out.append(f'<text x="{x0 - 8}" y="{ys(v) + 4:.1f}" text-anchor="end">{v} GB</text>')
    for t in xticks:
        out.append(f'<text x="{xs(t * 60):.1f}" y="{yb + 18}" text-anchor="middle">{t} min</text>')
    out.append(
        f'<line x1="{x0}" x2="{x0 + pw}" y1="{ys(32):.1f}" y2="{ys(32):.1f}" stroke="{ASIM}" stroke-dasharray="5 4"/>'
    )
    out.append(f'<text x="{x0 + pw / 2:.1f}" y="{ys(32) - 6:.1f}" text-anchor="middle">32 GB limit</text>')
    halo = f'stroke="{PAPER}" stroke-width="4" paint-order="stroke"'  # a label stays readable over a line
    peaks = []
    for k, (name, col, pts, peak_label) in enumerate(series):
        d = " ".join(f"{'ML'[i > 0]}{xs(t):.1f} {ys(v):.1f}" for i, (t, v) in enumerate(pts))
        if fill == k:
            out.append(
                f'<path d="{d} L{xs(pts[-1][0]):.1f} {yb} L{xs(pts[0][0]):.1f} {yb} Z" fill="{col}" fill-opacity="0.25"/>'
            )
        out.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2"/>')
        t, v = max(pts, key=lambda p: p[1])
        out.append(f'<circle cx="{xs(t):.1f}" cy="{ys(v):.1f}" r="4" fill="{col}"/>')
        peaks.append(f'<text x="{min(xs(t) + 8, x0 + pw - 150):.1f}" y="{ys(v) - 8:.1f}" {halo}>{peak_label}</text>')
    out += peaks
    for i, line in enumerate(notes):
        out.append(f'<text x="16" y="{yb + 40 + 15 * i}" font-size="11">{line}</text>')
    out.append("</svg>")
    path.write_text("\n".join(out) + "\n")


def memory_profile(path):
    """Run B2d, 8 cores: processes and the whole container, with the phases."""
    p8 = [(4 * i, v) for i, v in enumerate(CORES8_PROC)]
    tot = [(4 * i, v) for i, v in enumerate(CORES8_TOTAL)]
    _lines(
        path,
        f"choicegraph's processes peak at {max(CORES8_PROC):.1f} GB on the whole region, under the 32 GB limit",
        "8 cores, 2,875,192 households, shadow pricing on. The container adds file cache: skims (3.2 GB) and output files.",
        [
            ("Processes", CG, p8, f"{max(CORES8_PROC):.1f} GB"),
            ("Whole container, with file cache", ASIM, tot, f"{max(CORES8_TOTAL):.1f} GB"),
        ],
        380,
        range(7),
        bands=PHASES8,
        fill=0,
        notes=["Memory read every second, highest value in each 4 s. Run B2d at commit bd2cfa4d, Docker on a Mac."],
    )


def memory_1v8(path):
    """1 core against 8 cores, processes only."""
    one = [(20 * i, v) for i, v in enumerate(CORE1_PROC)]
    eight = [(4 * i, v) for i, v in enumerate(CORES8_PROC)]
    _lines(
        path,
        f"8 cores finish 4.9 times faster and peak {max(CORES8_PROC) - max(CORE1_PROC):.1f} GB higher than 1 core",
        "Processes' memory over time, whole region, shadow pricing on.",
        [
            ("1 core", ASIM, one, f"1 core: {max(CORE1_PROC):.1f} GB peak, ends at 31 min"),
            ("8 cores", CG, eight, f"8 cores: {max(CORES8_PROC):.1f} GB peak, ends at 6 min"),
        ],
        1865,
        range(0, 35, 5),
        notes=[
            "1 core: highest value in each 20 s (run A1b). 8 cores: highest in each 4 s (run B2d). Commit bd2cfa4d."
        ],
    )


if __name__ == "__main__":
    d = Path(sys.argv[1])
    chart(d / "v010-time.svg", "Run time, middle of three runs (shorter is faster)", 0, "s", lambda v: f"{v:g}")
    chart(d / "v010-memory.svg", "Peak memory, with skim files (shorter is smaller)", 1, "GB", lambda v: f"{v:.1f}")
    region(d / "v010-region.svg")
    region_vs(d / "v010-region-vs.svg")
    gaps(d / "v010-gaps.svg")
    memory_profile(d / "v010-memory-profile.svg")
    memory_1v8(d / "v010-memory-1v8.svg")
    readme(d)
