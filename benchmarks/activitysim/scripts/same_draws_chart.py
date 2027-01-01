"""Draw a tile for each model of a starter, with the choices that differ from ActivitySim's under the same random draws:
docs/_static/performance/parity-same-draws.svg from results/mtc_same_draws.csv (the table that `choicegraph compare
activitysim` prints) and parity-same-draws-sandag.svg from results/sandag_same_draws.csv (what sandag_replay.py prints;
models where only a logsum differs count as the same)."""

import csv
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
OUT = HERE.parents[1] / "docs" / "_static" / "performance"
INK, MID = "var(--cg-ink, #1f1a2e)", "var(--cg-mid, #5e596b)"
COLUMNS, WIDE, HIGH, GAP = 4, 172, 48, 8


def draw(results: str, svg: str, title: str, differs: str) -> None:
    with (HERE / "results" / results).open(encoding="utf-8") as f:
        rows = [(r["model"], int(r["choices"]), int(r["differ"])) for r in csv.DictReader(f)]
    height = 74 + -(-len(rows) // COLUMNS) * (HIGH + GAP) + 8
    body = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 744 {height}" width="744" height="{height}" '
        f'font-family="Inter, system-ui, sans-serif" font-size="12" fill="{MID}">',
        f'<rect width="744" height="{height}" rx="6" fill="var(--cg-paper, #ffffff)"/>',
        f'<text class="cg-title" x="16" y="24">{title}</text>',
        '<rect x="16" y="40" width="12" height="12" rx="2" fill="var(--cg-rest-soft, #d0ccd9)"/>',
        '<text x="34" y="51">every choice is the same</text>',
        '<rect x="236" y="40" width="12" height="12" rx="2" fill="var(--cg-focus, #6d28e8)"/>',
        f'<text x="254" y="51">{differs}</text>',
    ]
    for i, (model, choices, differ) in enumerate(rows):
        x, y = 16 + i % COLUMNS * (WIDE + GAP), 66 + i // COLUMNS * (HIGH + GAP)
        said = f"{differ:,} of {choices:,} differ" if differ else f"{choices:,} the same"
        colour = "var(--cg-focus, #6d28e8)" if differ else "var(--cg-rest-soft, #d0ccd9)"
        name = (
            model.replace("_simulate", "")
            .replace("_composition", "")
            .replace("non_mandatory", "other")
            .replace("_", " ")
        )
        body += [
            f'<rect x="{x}" y="{y}" width="4" height="{HIGH}" rx="2" fill="{colour}"/>',
            f'<text x="{x + 12}" y="{y + 19}" fill="{INK}">{name}</text>',
            f'<text x="{x + 12}" y="{y + 37}">{said}</text>',
        ]
    (OUT / svg).write_text("\n".join([*body, "</svg>"]) + "\n", encoding="utf-8")


if __name__ == "__main__":
    asked = "Same random draws: does each model choose what ActivitySim chose?"
    draw("mtc_same_draws.csv", "parity-same-draws.svg", asked, "some differ, by a fault of ActivitySim's")
    draw("sandag_same_draws.csv", "parity-same-draws-sandag.svg", asked, "a few differ: the table says why")
