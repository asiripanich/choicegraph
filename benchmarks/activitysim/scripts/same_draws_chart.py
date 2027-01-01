"""Draw docs/_static/performance/parity-same-draws.svg from results/mtc_same_draws.csv: a tile for each model of the MTC
starter, with the choices that differ from ActivitySim's under the same random draws. The CSV is the table that
`choicegraph compare activitysim` prints."""

import csv
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
OUT = HERE.parents[1] / "docs" / "_static" / "performance" / "parity-same-draws.svg"
INK, MID = "var(--cg-ink, #1f1a2e)", "var(--cg-mid, #5e596b)"
COLUMNS, WIDE, HIGH, GAP = 4, 172, 48, 8


def main() -> None:
    with (HERE / "results" / "mtc_same_draws.csv").open(encoding="utf-8") as f:
        rows = [(r["model"], int(r["choices"]), int(r["differ"])) for r in csv.DictReader(f)]
    height = 74 + -(-len(rows) // COLUMNS) * (HIGH + GAP) + 8
    body = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 744 {height}" width="744" height="{height}" '
        f'font-family="Inter, system-ui, sans-serif" font-size="12" fill="{MID}">',
        f'<rect width="744" height="{height}" rx="6" fill="var(--cg-paper, #ffffff)"/>',
        '<text class="cg-title" x="16" y="24">Same random draws: does each model choose what ActivitySim chose?</text>',
        '<rect x="16" y="40" width="12" height="12" rx="2" fill="var(--cg-rest-soft, #d0ccd9)"/>',
        '<text x="34" y="51">every choice is the same</text>',
        '<rect x="236" y="40" width="12" height="12" rx="2" fill="var(--cg-focus, #6d28e8)"/>',
        '<text x="254" y="51">some differ, by a fault of ActivitySim\'s</text>',
    ]
    for i, (model, choices, differ) in enumerate(rows):
        x, y = 16 + i % COLUMNS * (WIDE + GAP), 66 + i // COLUMNS * (HIGH + GAP)
        said = f"{differ:,} of {choices:,} differ" if differ else f"{choices:,} the same"
        colour = "var(--cg-focus, #6d28e8)" if differ else "var(--cg-rest-soft, #d0ccd9)"
        name = model.replace("_simulate", "").replace("non_mandatory", "other").replace("_", " ")
        body += [
            f'<rect x="{x}" y="{y}" width="4" height="{HIGH}" rx="2" fill="{colour}"/>',
            f'<text x="{x + 12}" y="{y + 19}" fill="{INK}">{name}</text>',
            f'<text x="{x + 12}" y="{y + 37}">{said}</text>',
        ]
    OUT.write_text("\n".join([*body, "</svg>"]) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
