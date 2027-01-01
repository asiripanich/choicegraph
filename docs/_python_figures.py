"""The picture of docs/api/compare.md, drawn from the table beside it (docs/python_output/compare.txt, which docs/capture_python.py
makes). docs/_showcase.py calls `draw`."""

from __future__ import annotations

from pathlib import Path

from _svg import WIDE, figure, rule, signed, svg, text  # beside this file

MODES = {"WALK": "walking", "WALK_LOC": "local bus", "WALK_LRF": "light rail, ferry", "BIKE": "bike"}
RUNS = {"free_transit": "cg-s1", "dearer_driving": "cg-s2"}


def draw(printed: Path, out: Path) -> None:
    figure(out, "python-compare", _changes(_rows((printed / "compare.txt").read_text(encoding="utf-8"))))


def _rows(table: str) -> dict[tuple[str, str], tuple[float, float, float]]:
    """(run, mode) -> the change of its trips, and the ends of its range."""
    cells = [[c.strip() for c in line.strip("│\n ").split("┆")] for line in table.splitlines() if line.startswith("│")]
    head, *rows = cells
    each = (dict(zip(head, row, strict=True)) for row in rows)
    return {(r["run"], r["trip_mode"]): tuple(float(r[f"sum_{c}"]) for c in ("change", "low", "high")) for r in each}


def _changes(rows: dict[tuple[str, str], tuple[float, float, float]]) -> str:
    low, high = -2000, 2500
    left, right, top, step = 170, WIDE - 90, 74, 52
    x = lambda v: left + (right - left) * (v - low) / (high - low)
    bottom = top + step * len(MODES)
    title = "Trips gained and lost by mode, with the range of chance"
    body = [text(0, 16, title, "cg-title")]
    for i, (run, style) in enumerate(RUNS.items()):
        at = i * 190
        body += [f'<circle class="{style}" cx="{at + 7}" cy="40" r="6"/>', text(at + 20, 44, run.replace("_", " "))]
    for v in range(low, high + 1, 1000):
        style = "cg-axis" if v == 0 else "cg-grid"
        body += [rule(x(v), top - 12, x(v), bottom - 12, style), text(x(v), bottom + 6, signed(v, 0) if v else "0", "cg-tick", "middle")]  # fmt: skip
    said = []
    for i, (mode, name) in enumerate(MODES.items()):
        body.append(text(0, top + i * step + 18, name))
        for k, (run, style) in enumerate(RUNS.items()):
            change, a, b = rows[run, mode]
            y = top + i * step + 4 + 20 * k
            body += [
                f'<path class="cg-line {style}" style="stroke-width:5" d="M{x(a):.1f},{y} L{x(b):.1f},{y}"/>',
                f'<circle class="{style}" cx="{x(change):.1f}" cy="{y}" r="6"/>',
                text(x(b) + 12, y + 4, signed(change, 0), "cg-value"),
            ]
            said.append(f"{run}, {name}: {signed(change, 0)}")
    return svg(bottom + 14, f"{title}. {'; '.join(said)}", body)
