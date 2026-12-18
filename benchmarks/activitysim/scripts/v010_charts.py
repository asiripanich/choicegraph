"""Draw the v0.1.0 benchmark bar charts (docs/_static/performance/v010-*.svg).

Usage: python v010_charts.py OUT_DIR. The figures are the median runs of the v0.1.0 benchmark.
"""

import sys
from pathlib import Path

CG, ASIM = "#257de0", "#f47230"
TESTS = [  # label, (choicegraph, ActivitySim): seconds, GB (peak with skim files)
    ("MTC 100,000 households, 1 core", (72, 4.9), (437, 13.6)),
    ("MTC 100,000 households, 4 cores", (42, 7.3), (222, 14.3)),
    ("SANDAG 50,000 households, 1 core", (151, 2.0), (375, 11.8)),
]


def chart(path, title, idx, unit, fmt):
    w, left, plot = 720, 260, 300
    top = 40
    rows = len(TESTS) * 2
    h = top + rows * 26 + len(TESTS) * 14 + 8
    mx = max(v[idx] for _, a, b in TESTS for v in (a, b))
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif" font-size="13" fill="#444">',
        f'<rect width="{w}" height="{h}" rx="6" fill="#fff"/>',
        f'<text x="16" y="24" font-weight="600">{title}</text>',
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
    rows = [("1 core", 33, 19.3), ("8 cores", 7, 24.1)]
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 {h}" width="720" height="{h}" '
        'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif" font-size="13" fill="#444">',
        f'<rect width="720" height="{h}" rx="6" fill="#fff"/>',
        '<text x="16" y="24" font-weight="600">Whole MTC region, 2.9 million households (choicegraph)</text>',
    ]
    y = 44
    for label, mins, gb in rows:
        out.append(f'<text x="{left - 8}" y="{y + 13}" text-anchor="end">{label}</text>')
        out.append(f'<rect x="{left}" y="{y}" width="{plot * mins / 33:.1f}" height="18" rx="3" fill="{CG}"/>')
        out.append(f'<text x="{left + plot * mins / 33 + 6:.1f}" y="{y + 14}">{mins} min · peak {gb:.0f} GB</text>')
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
        ("Ours with shadow pricing on, and ActivitySim\'s published run", [
            ("choicegraph 0.1", 7.0, CG, "7 min"),
            ("ActivitySim, published figure*", 160.6, "#f9b48f", "2.7 hours"),
        ]),
        ("Both measured here, shadow pricing off", [
            ("choicegraph 0.1", 6.4, CG, "6.4 min"),
            ("ActivitySim 1.6, in ten slices", 119.75, ASIM, "2 hours"),
        ]),
    ]
    mx = 160.6
    h = top + len(groups) * (22 + 2 * 28 + 10) + 50
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 {h}" width="720" height="{h}" '
        'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif" font-size="13" fill="#444">',
        f'<rect width="720" height="{h}" rx="6" fill="#fff"/>',
        '<text x="16" y="24" font-weight="600">Whole MTC region, 2.9 million households, 8 cores (shorter is faster)</text>',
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


GAPS = [  # gap in standard errors, expected by chance, seen as run, seen with the four causes removed
    ("over 3", 56, 99, 57),
    ("over 4", 12, 50, 13),
    ("over 5", 3, 36, 3),
    ("over 8", 0, 21, 0),
]


def gaps(path):
    """Figures (of about 3,780) that differ by more than N standard errors, full region."""
    w, left, plot = 720, 120, 360
    cols = [("expected by chance", "#9aa4b2"), ("as run", ASIM), ("four causes removed", CG)]
    h = 70 + len(GAPS) * 4 * 20 + 16
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif" font-size="13" fill="#444">',
        f'<rect width="{w}" height="{h}" rx="6" fill="#fff"/>',
        '<text x="16" y="24" font-weight="600">Whole region: figures that differ from ActivitySim by more than N standard errors</text>',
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


if __name__ == "__main__":
    d = Path(sys.argv[1])
    chart(d / "v010-time.svg", "Run time, middle of three runs (shorter is faster)", 0, "s", lambda v: f"{v:g}")
    chart(d / "v010-memory.svg", "Peak memory, with skim files (shorter is smaller)", 1, "GB", lambda v: f"{v:.1f}")
    region(d / "v010-region.svg")
    region_vs(d / "v010-region-vs.svg")
    gaps(d / "v010-gaps.svg")
