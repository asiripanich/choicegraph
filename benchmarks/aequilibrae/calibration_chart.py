"""Draw every target of a calibrated project beside two of its runs, for docs/bay-area-targets.md and docs/bay-area-calibration.md.

    python benchmarks/aequilibrae/calibration_chart.py BEFORE AFTER CHARTS

BEFORE and AFTER are the folders of runs of a project with targets (examples/mtc/loop-region/targets.py). CHARTS gets two pictures:

- targets.svg: a square for each target, by what it is about, coloured by the run that first met it.
- calibrated-targets.svg: a dot for each target that is a share, across by the target and up by the run, in one plot for each run.
"""

import argparse
import math
from pathlib import Path

import polars as pl
from count_charts import CARS, GRID, HEAD, INK, SOFT, TRUCKS

SHARES = ("commutes", "tour_modes", "kinds_of_transit", "trip_modes")
SIDE, LEFT, TOP, NEXT = 290, 46, 74, 64
KINDS = {
    "commutes": "Where people work",
    "distance_to_school": "How far they go to school",
    "tour_modes": "How they travel",
    "kinds_of_transit": "Which transit they take",
    "trip_modes": "The trips on the way",
}
CELL, GAP, ROW = 14, 4, 25  # a square, the space after it, and the squares in a row


def table(run: Path, name: str) -> pl.DataFrame:
    return pl.read_csv(run / "outputs" / "activitysim" / "targets" / f"{name}.csv")


def met(before: Path, after: Path) -> dict[str, list[int]]:
    """For each kind of target, how many the first run meets, how many more the second one does, and how many neither or
    only the first one."""
    out = {}
    for name in KINDS:
        then, now = (table(run, name)["inside"] for run in (before, after))
        out[name] = [int((then & now).sum()), int((~then & now).sum()), int((~now).sum())]
    return out


def squares(counts: dict[str, list[int]]) -> str:
    """A square a target, a block of rows a kind."""
    left, step, rows = 246, CELL + GAP, [math.ceil(sum(n) / ROW) for n in counts.values()]
    height = 92 + sum(max(r * step, 34) + 14 for r in rows)
    out = [
        HEAD.format(
            w=left + ROW * step + 24,
            h=height,
            title="One square a target",
            label="The targets by what they are about, and which of them the models met before and after the calibration",
        )
    ]
    looks = [
        ("met as shipped", f'fill="{TRUCKS}" stroke="{CARS}"'),
        ("met after the calibration", f'fill="{CARS}" stroke="{CARS}"'),
        ("not met", f'fill="none" stroke="{SOFT}"'),
    ]
    if not any(n[2] for n in counts.values()):
        looks = looks[:2]
    for i, (what, look) in enumerate(looks):
        out.append(f'<rect x="{left + i * 150}" y="45" width="{CELL}" height="{CELL}" rx="3" {look}/>')
        out.append(f'<text x="{left + i * 150 + 21}" y="57">{what}</text>')
    y = 80
    for (name, n), high in zip(counts.items(), rows, strict=True):
        out.append(f'<text x="16" y="{y + 12}" fill="{INK}" font-weight="600">{KINDS[name]}</text>')
        out.append(f'<text x="16" y="{y + 30}">{sum(n)} targets, {n[0] or "none"} met as shipped</text>')
        for i, look in enumerate(look for (_, look), k in zip(looks, n, strict=False) for _ in range(k)):
            x, down = left + i % ROW * step, y + i // ROW * step
            out.append(f'<rect x="{x}" y="{down}" width="{CELL}" height="{CELL}" rx="3" {look}/>')
        y += max(high * step, 34) + 14
    return "\n".join([*out, "</svg>\n"])


def points(run: Path) -> pl.DataFrame:
    """The targets that are shares, and what the run has for each: columns target, model and inside."""
    return pl.concat([table(run, name).select("target", "model", "inside") for name in SHARES])


def drawn(runs: dict[str, pl.DataFrame]) -> str:
    out = [
        HEAD.format(
            w=LEFT + 2 * SIDE + NEXT + 24,
            h=TOP + SIDE + 44,
            title="One dot a target: its share in the surveys, and in the model",
            label="The model's shares against their targets, before and after the calibration",
        )
    ]
    at = lambda v: v * SIDE
    for i, ((name, shares), colour) in enumerate(zip(runs.items(), (TRUCKS, CARS), strict=True)):
        x, base = LEFT + i * (SIDE + NEXT), TOP + SIDE
        inside = shares["inside"].sum()
        out.append(
            f'<text x="{x}" y="{TOP - 16}" fill="{INK}"><tspan font-weight="600">{name}</tspan>: '
            f"{inside} of {shares.height} inside their tolerance</text>"
        )
        for tick in (0, 0.25, 0.5, 0.75, 1):
            y = base - at(tick)
            out.append(f'<line x1="{x}" x2="{x + SIDE}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>')
            out.append(f'<text x="{x - 6}" y="{y + 4:.1f}" text-anchor="end">{tick:.0%}</text>')
            out.append(f'<text x="{x + at(tick):.1f}" y="{base + 17}" text-anchor="middle">{tick:.0%}</text>')
        out.append(f'<line x1="{x}" y1="{base}" x2="{x + SIDE}" y2="{TOP}" stroke="{SOFT}" stroke-dasharray="4 4"/>')
        for target, model, _ in shares.iter_rows():
            out.append(
                f'<circle cx="{x + at(target):.1f}" cy="{base - at(model):.1f}" r="3.5" fill="{colour}" '
                f'stroke="{CARS}" stroke-width="0.7" fill-opacity="0.7"/>'
            )
        out.append(f'<text x="{x + SIDE / 2}" y="{base + 36}" text-anchor="middle">Surveys</text>')
        out.append(f'<text x="{x + 10}" y="{TOP + 18}">Dashed: model equals survey</text>')
    return "\n".join([*out, "</svg>\n"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("charts", type=Path)
    args = parser.parse_args()
    args.charts.mkdir(parents=True, exist_ok=True)
    (args.charts / "targets.svg").write_text(squares(met(args.before, args.after)), encoding="utf-8")
    dots = drawn({"As shipped": points(args.before), "Calibrated": points(args.after)})
    (args.charts / "calibrated-targets.svg").write_text(dots, encoding="utf-8")
