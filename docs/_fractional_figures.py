"""The picture of docs/concepts/micro-fractional.md: one segment's probabilities, and what every segment's add up to in
each zone, drawn from docs/fractional_output/ (docs/capture_fractional.py makes it). docs/_showcase.py calls `draw`."""

from __future__ import annotations

from pathlib import Path

import polars as pl
from _svg import WIDE, figure, rule, svg, text  # beside this file

# (the class of its colour, its name, the numbers of cars it takes in)
KINDS = (("cg-f2", "no car", (0,)), ("cg-f-rest", "1 car", (1,)), ("cg-f1", "2 cars or more", (2, 3, 4)))


def draw(captured: Path, out: Path) -> None:
    figure(out, "fractional-cars", _cars(captured))


def _rect(style: str, x: float, y: float, wide: float, high: float, said: str) -> str:
    return f'<rect class="{style}" x="{x:.1f}" y="{y:.1f}" width="{wide:.1f}" height="{high:.1f}"><title>{said}</title></rect>'


def _cars(captured: Path) -> str:
    segment = pl.read_csv(captured / "segment.csv")
    zone, size, workers, ages = segment.select("zone", "households", "workers", "ages").row(0)
    body = [
        text(10, 20, f"One row of the run: a segment of {size} households in zone {zone}", "cg-title"),
        text(10, 39, f"{workers} workers, aged {ages}. It gets the probability of every number of cars:", "cg-value"),
    ]
    # the bar of its probabilities, and under it the households they make
    x, wide = 10.0, WIDE - 20
    for k, (style, name, cars) in enumerate(KINDS):
        p = segment.filter(pl.col("cars").is_in(cars))["prob"].sum()
        said = f"{name}: {p:.1%}"
        body.append(_rect(style, x, 50, p * wide, 22, said))
        at, anchor = (WIDE - 10, "end") if k == 2 else (x, "start")
        body.append(text(at, 89, f"{name} {p:.0%}", "cg-label", anchor))
        body.append(text(at, 106, f"× {size} = {p * size:.1f} households", "cg-value", anchor))
        x += p * wide

    by_zone = pl.read_csv(captured / "cars_by_zone.csv")
    zones = sorted(by_zone["zone"].unique())
    held = {
        z: [by_zone.filter((pl.col("zone") == z) & pl.col("cars").is_in(cars))["count"].sum() for _, _, cars in KINDS]
        for z in zones
    }
    totals = [sum(held[z][k] for z in zones) for k in range(len(KINDS))]
    body += [
        rule(10, 124, WIDE - 10, 124),
        text(10, 150, "Added up over every segment: the expected households in each zone", "cg-title"),
    ]
    at = 10.0
    for (style, name, _), total in zip(KINDS, totals, strict=True):
        said = f"{name}: {total:,.0f}"
        body += [
            f'<rect class="{style}" x="{at:.0f}" y="163" width="12" height="12" rx="2"/>',
            text(at + 18, 174, said),
        ]
        at += 46 + 7.0 * len(said)
    left, base, top = 46.0, 390.0, 196.0
    step = (WIDE - 10 - left) / len(zones)
    tick = 100
    most = tick * (int(max(sum(held[z]) for z in zones) // tick) + 1)
    high = (base - top) / most
    for households in range(0, most + 1, tick):
        y = base - households * high
        body += [rule(left, y, WIDE - 10, y), text(left - 6, y + 4, f"{households:,}", "cg-tick", "end")]
    for i, z in enumerate(zones):
        x, y = left + i * step + step * 0.14, base
        for (style, name, _), count in zip(KINDS, held[z], strict=True):
            y -= count * high
            body.append(_rect(style, x, y, step * 0.72, count * high, f"zone {z}, {name}: {count:.1f}"))
        label = "cg-label cg-i-strong" if z == zone else "cg-tick"
        body.append(text(x + step * 0.36, base + 16, str(z), label, "middle"))
    body.append(
        text(
            left + (WIDE - 10 - left) / 2,
            base + 36,
            f"home zone (the segment above is in zone {zone})",
            "cg-value",
            "middle",
        )
    )
    said = (
        f"A segment of {size} households gets the probability of no car, one car and two or more, which times {size} are "
        f"its expected households. Added up over every segment, a bar for each of {len(zones)} zones shows the expected "
        f"households with each number of cars: {totals[0]:,.0f} with none, {totals[1]:,.0f} with one and "
        f"{totals[2]:,.0f} with two or more."
    )
    return svg(base + 46, said, body)
