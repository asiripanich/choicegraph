"""Draw the benchmark charts in docs/_static/performance.

Usage: python benchmark_charts.py OUT_DIR. choicegraph's figures are those of the release benchmark, as docs/_figures.yaml
holds them (benchmarks/release/figures.py). Those on GitHub's runners are from the benchmark workflow. ActivitySim's figures are the best that its developers have published for the whole region, in
https://github.com/ActivitySim/activitysim-prototype-mtc/issues/12: the time of a run on 24 processes (30 April 2024) and the
peak memory of a run on one process (27 June 2024).
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "docs"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "release"))
from _look import FONT, alone, token
from figures import amount, forms, ours, runs_of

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
    """The two whole regions: choicegraph on a laptop and on GitHub's runner, beside ActivitySim's published time and
    memory. Returns the SVG.

    choicegraph's figures are those of docs/_figures.yaml: the laptop's are measured by the release benchmark, GitHub's by
    the benchmark workflow (.github/workflows/benchmark.yml).
    """
    left, plot = 250, 290

    def cg(key):  # (bar, what it says), and the run
        written, run = ours(f"laptop.{key}")
        said = next((form for form in written if form.endswith(" minutes")), written[0])
        return (amount(said), said), run

    bay_time, bay = cg("bay_area.seconds")
    sd_time, sd = cg("san_diego.seconds")
    github = runs_of(Path(__file__).resolve().parents[3])["release-github"]
    on_github = {figure["measure"]: forms(figure["value"])[0] for figure in github["figures"]}

    def gh(measure):
        return amount(on_github[measure]), on_github[measure]

    low, high = (float(x) for x in re.findall(r"[\d.]+", on_github["Bay Area time, lowest and highest, on GitHub"]))
    release = bay["release"]
    date = f"{bay['date'].day} {bay['date']:%B %Y}"

    def rows(laptop, runner, asim, rest):  # the three bars of one region
        return [
            ("choicegraph, laptop", *laptop, CG, 1, rest[0], None),
            ("choicegraph, GitHub", *runner[:2], CG, 0.5, rest[1], runner[2]),
            ("ActivitySim", *asim, ASIM, 1, rest[2], None),
        ]

    panels = [  # title, then by region: name, value, what the bar says, colour, opacity, the rest of the line, range
        (
            "Run time (shorter is faster)",
            [
                (
                    "Bay Area",
                    rows(
                        bay_time,
                        (*gh("Bay Area time on GitHub"), (low, high)),
                        (110, "110 minutes"),
                        ("", f"{low:g} to {high:g} on three runners", "24 processes"),
                    ),
                ),
                (
                    "San Diego",
                    rows(
                        sd_time,
                        (*gh("San Diego time on GitHub"), None),
                        (141.1, "141.1 minutes"),
                        ("", "", "40 processes, 64 cores"),
                    ),
                ),
            ],
        ),
        (
            "Peak memory (shorter is smaller)",
            [
                (
                    "Bay Area",
                    rows(
                        cg("bay_area.own_gb")[0],
                        (*gh("Bay Area peak memory without the skims on GitHub"), None),
                        (145, "about 145 GB"),
                        ("", "", "one process"),
                    ),
                ),
                (
                    "San Diego",
                    rows(
                        cg("san_diego.own_gb")[0],
                        (*gh("San Diego peak memory without the skims on GitHub"), None),
                        (540, "about 540 GB"),
                        ("", "", "one process"),
                    ),
                ),
            ],
        ),
    ]
    limit = re.search(r"--memory (\d+)", bay["source"])[1]
    runner_limit = re.search(r"--memory (\d+)", github["source"])[1]
    chip = re.search(r"Apple \w+(?: Pro| Max| Ultra)?", bay["machine"])[0]
    cores, held = re.search(r"(\d+) cores, (\d+ GB)", bay["machine"]).groups()
    columns = (38, 330, 420, 520)  # the machine, its cores, its memory, what choicegraph was allowed of it
    heads = ("choicegraph ran on", "Cores", "Memory", "Allowed to use")
    machines = [  # opacity of its bars, then a cell under each head
        (1, (f"a laptop, {chip}", cores, held, f"{limit} GB")),
        (0.5, ("GitHub's free Linux runner", "4", "16 GB", f"{runner_limit} GB")),
    ]
    notes = [
        f"choicegraph {release}, {date}. Memory leaves out the skims. San Diego is one run, Bay Area the middle of three.",
        "The machines differ, so read this as a rough guide. ActivitySim's figures are its best published ones.",
    ]
    table = 30 + 20 * len(machines) + 12  # the head, its rows, and the space below
    step, gap, between = 24, 10, 26  # from bar to bar, between regions, between panels
    panel = 14 + 2 * 3 * step + gap + between
    h = 56 + 2 * panel + table + 18 * len(notes) + 12
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {h}" width="760" height="{h}" '
        f'font-family="{FONT}" font-size="13" fill="{TEXT}">',
        f'<rect width="760" height="{h}" rx="8" fill="{PAPER}"/>',
        '<text class="cg-title" x="20" y="28" font-size="15" font-weight="600">Two whole regions, choicegraph beside ActivitySim</text>',
    ]
    top = 56
    for title, regions in panels:
        out.append(f'<text x="20" y="{top}" font-weight="600">{title}</text>')
        most = max(row[1] for _, bars in regions for row in bars)
        y = top + 14
        for region, bars in regions:
            out.append(f'<text x="20" y="{y + 14}">{region}</text>')
            for name, value, said, colour, opacity, rest, spread in bars:
                wide = plot * value / most
                tail = f" · {rest}" if rest else ""
                faded = f' fill-opacity="{opacity}"' if opacity != 1 else ""
                out.append(f'<text x="{left - 10}" y="{y + 14}" text-anchor="end">{name}</text>')
                out.append(f'<rect x="{left}" y="{y}" width="{wide:.1f}" height="19" rx="4" fill="{colour}"{faded}/>')
                end = wide
                if spread:  # a line from the lowest to the highest
                    a, b = (left + plot * v / most for v in spread)
                    out.append(
                        f'<path d="M{a:.1f} {y + 9.5}H{b:.1f}M{a:.1f} {y + 4}v11M{b:.1f} {y + 4}v11" '
                        f'stroke="{TEXT}" stroke-width="1.5" fill="none"/>'
                    )
                    end = max(wide, b - left)
                out.append(
                    f'<text x="{left + end + 10:.1f}" y="{y + 14}"><tspan font-weight="600" font-size="14">{said}</tspan>{tail}</text>'
                )
                y += step
            y += gap
        top += panel
    out.append(f'<path d="M20 {top - 12}H740" stroke="{LINE}" fill="none"/>')
    for x, head in zip(columns, heads):
        out.append(f'<text x="{x if x != 38 else 20}" y="{top + 8}" font-size="12" font-weight="600">{head}</text>')
    for i, (opacity, cells) in enumerate(machines):
        y = top + 30 + 20 * i
        faded = f' fill-opacity="{opacity}"' if opacity != 1 else ""
        out.append(f'<rect x="20" y="{y - 10}" width="11" height="11" rx="2" fill="{CG}"{faded}/>')
        for x, cell in zip(columns, cells):
            out.append(f'<text x="{x}" y="{y}" font-size="12">{cell}</text>')
    base = top + table
    for i, line in enumerate(notes):
        out.append(f'<text x="20" y="{base + 18 * i}" font-size="12">{line}</text>')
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
        "While the 0.7.0 run went, the Mac read about 988 GB from disk. The Bay Area's skims fit in memory.",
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
