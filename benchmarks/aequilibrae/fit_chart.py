"""Draw every target of a fitted project beside two of its runs, for docs/bay-area-fit.md.

    python benchmarks/aequilibrae/fit_chart.py BEFORE AFTER OUT.svg

BEFORE and AFTER are the folders of runs of a project with targets (examples/mtc_region/targets.py). Each target that is a share
is a dot, across by the target and up by the run, in one square for each run.
"""

import argparse
from pathlib import Path

import polars as pl
from count_charts import CARS, GRID, HEAD, INK, SOFT, TRUCKS

SHARES = ("commutes", "tour_modes", "kinds_of_transit", "trip_modes")
SIDE, LEFT, TOP, NEXT = 290, 46, 74, 64


def points(run: Path) -> pl.DataFrame:
    """The targets that are shares, and what the run has for each: columns target, model and inside."""
    tables = [pl.read_csv(run / "outputs" / "activitysim" / "targets" / f"{name}.csv") for name in SHARES]
    return pl.concat([t.select("target", "model", "inside") for t in tables])


def drawn(runs: dict[str, pl.DataFrame]) -> str:
    out = [
        HEAD.format(
            w=LEFT + 2 * SIDE + NEXT + 24,
            h=TOP + SIDE + 44,
            title="One dot a target: its share in the surveys, and in the model",
            label="The model's shares against their targets, before and after the fit",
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
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.write_text(drawn({"As shipped": points(args.before), "Fitted": points(args.after)}))
