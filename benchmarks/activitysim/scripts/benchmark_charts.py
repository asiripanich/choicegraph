"""Draw the benchmark charts in docs/_static/performance.

Usage: python benchmark_charts.py OUT_DIR. choicegraph's figures are those of the release benchmark, as docs/_figures.yaml
holds them (benchmarks/release/figures.py). ActivitySim's figures are the best that its developers have published for the whole region, in
https://github.com/ActivitySim/activitysim-prototype-mtc/issues/12: the time of a run on 24 processes (30 April 2024) and the
peak memory of a run on one process (27 June 2024).
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "docs"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "release"))
from _look import FONT, alone, token
from figures import amount, ours

CG, ASIM, SOFT = token("focus"), token("rest"), token("rest-soft")
TEXT, LINE, PAPER = token("mid"), token("line"), token("paper")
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
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")


def region_vs():
    """The two whole regions: choicegraph beside ActivitySim's published time and memory. Returns the SVG.

    choicegraph's figures are those of docs/_figures.yaml that the release benchmark measured.
    """
    left, plot = 230, 290

    def cg(key):  # (bar, what it says), and the run
        written, run = ours(f"laptop.{key}")
        said = next((form for form in written if form.endswith(" minutes")), written[0])
        return (amount(said), said), run

    bay_time, bay = cg("bay_area.seconds")
    sd_time, sd = cg("san_diego.seconds")
    release = f"{bay['version']} in development" if bay.get("development") else bay["release"]
    cg_name = f"choicegraph {bay['version']}"
    machine = re.sub(r", \d+ cores|, macOS", "", bay["machine"])
    date = f"{bay['date'].day} {bay['date']:%B %Y}"
    panels = [  # title, rows: name, value, colour, what the bar says, the rest of the line
        (
            "Run time (shorter is faster)",
            [
                (f"Bay Area, {cg_name}", bay_time[0], CG, bay_time[1], ""),
                ("Bay Area, ActivitySim", 110, ASIM, "110 minutes", "24 processes"),
                (f"San Diego, {cg_name}", sd_time[0], CG, sd_time[1], ""),
                ("San Diego, ActivitySim", 141.1, ASIM, "141.1 minutes", "40 processes"),
            ],
        ),
        (
            "Peak memory (shorter is smaller)",
            [
                (
                    f"Bay Area, {cg_name}",
                    cg("bay_area.own_gb")[0][0],
                    CG,
                    cg("bay_area.own_gb")[0][1],
                    "without the skims",
                ),
                ("Bay Area, ActivitySim", 145, ASIM, "about 145 GB", "one process"),
                (
                    f"San Diego, {cg_name}",
                    cg("san_diego.own_gb")[0][0],
                    CG,
                    cg("san_diego.own_gb")[0][1],
                    "without the skims",
                ),
                ("San Diego, ActivitySim", 540, ASIM, "about 540 GB", "one process"),
            ],
        ),
    ]
    notes = [
        "The machines differ, so read this as a rough guide.",
        f"choicegraph {release}, {date}: {machine}, 8 workers. Bay Area: the middle of three runs.",
        f"Memory is without the skims. San Diego: one run; with the skims macOS kept cached, its highest sum was {cg('san_diego.total_gb')[0][1]}.",
        "ActivitySim's fastest published times: the Bay Area on 24 processes; San Diego on 40 processes, on 64 cores.",
        "ActivitySim's memory is from other runs, on one process.",
    ]
    if bay["limit"] != sd["limit"]:
        notes.insert(3, f"Memory limit (--memory): Bay Area {bay['limit']}, San Diego {sd['limit']}.")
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
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    d = Path(sys.argv[1])
    versus = region_vs()
    (d / "region-vs.svg").write_text(versus, encoding="utf-8", newline="\n")
    for name, dark in (("light", False), ("dark", True)):  # the README has no style sheet
        (d / f"readme-{name}.svg").write_text(alone(versus, dark), encoding="utf-8", newline="\n")
    gaps(d / "parity-gaps.svg")
    skims_vs_memory(d / "skims-vs-memory.svg")
