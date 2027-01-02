"""Draw docs/_static/performance/region-cloud.svg: two whole regions on GitHub's runner of 4 cores, beside the figures
that ActivitySim's developers have published. When and how each was run: docs/performance.md.

Usage: python cloud_chart.py OUT_DIR
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "docs"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "release"))
from _look import FONT, token
from figures import amount, ours

CG, SOFT, TEXT, PAPER = token("focus"), token("rest-soft"), token("mid"), token("paper")
OURS, THEIRS_TIME, THEIRS_MEMORY = "choicegraph", "ActivitySim, published¹", "ActivitySim, published²"


def cg(key: str) -> tuple:
    """choicegraph's row: the figure of the release benchmark, as docs/_figures.yaml holds it."""
    written = ours(f"four_cores.{key}")[0]
    said = next((form for form in written if form.endswith(" min")), written[0])
    return (OURS, amount(said), CG, said)


REGIONS = [  # each panel has a scale of its own
    ("The Bay Area (MTC), 2.9 million households", [
        ("Run time, 4 cores", [cg("bay_area.seconds"), (THEIRS_TIME, 253.8, SOFT, "4 h 14 min")]),
        ("Peak memory", [cg("bay_area.total_gb"), (THEIRS_MEMORY, 145, SOFT, "about 145 GB")]),
    ]),
    ("San Diego (SANDAG), 1.3 million households", [
        ("Run time, 4 cores", [cg("san_diego.seconds"), (THEIRS_TIME, 309.5, SOFT, "5 h 10 min")]),
        ("Peak memory", [cg("san_diego.total_gb"), (THEIRS_MEMORY, 540, SOFT, "about 540 GB")]),
    ]),
]  # fmt: skip
RUN = ours("four_cores.bay_area.seconds")[1]
NOTES = [
    f"choicegraph {RUN['release']} on GitHub's free Linux runner, 4 cores, 16 GB. "
    f"Bay Area on three runners: {ours('four_cores.bay_area.seconds.range')[0][0]}.",
    "¹ A pre-release of 1.3 with sharrow, spring 2024, on 4 cores of a Windows server with 500 GB.",
    "² One process, on a server with 1 TB: another run than the one timed. MTC with sharrow, SANDAG without.",
    "ActivitySim was not run by us: other machines and an older version, so read this as a rough guide.",
]


def main(folder: Path) -> None:
    left, plot, h = 316, 276, 413
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 720 {h}" width="720" height="{h}" '
        f'font-family="{FONT}" font-size="13" fill="{TEXT}">',
        f'<rect width="720" height="{h}" rx="6" fill="{PAPER}"/>',
    ]
    y = 10
    for region, panels in REGIONS:
        out.append(f'<text class="cg-title" x="16" y="{y + 14}">{region}</text>')
        y += 26
        for title, rows in panels:
            out.append(f'<text x="16" y="{y + 14}" font-weight="600" font-size="12">{title}</text>')
            for label, value, colour, text in rows:
                width = plot * value / max(r[1] for r in rows)
                out.append(f'<text x="{left - 8}" y="{y + 14}" text-anchor="end">{label}</text>')
                out.append(f'<rect x="{left}" y="{y}" width="{width:.1f}" height="18" rx="3" fill="{colour}"/>')
                out.append(f'<text x="{left + 6 + width:.1f}" y="{y + 14}">{text}</text>')
                y += 24
            y += 10
        y += 16
    for i, note in enumerate(NOTES):
        out.append(f'<text x="16" y="{h - 63 + 17 * i}" font-size="12">{note}</text>')
    out.append("</svg>")
    (folder / "region-cloud.svg").write_text("\n".join(out) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
