"""The pictures of docs/studies.md and docs/how-sure.md, drawn from what the studies printed (docs/study_output/), so that a picture and the
table beside it have the same numbers. docs/_showcase.py calls `draw`."""

from __future__ import annotations

import re
from pathlib import Path

from _svg import WIDE, figure, rule, svg, text  # beside this file

from choicegraph.core.reporting.colour import plain

NUMBER = r"[+-]?[\d,]+(?:\.\d+)?"
ROW = re.compile(rf"^ *(\S+) +({NUMBER}) +({NUMBER}) and ({NUMBER}) +(?:\w+ in .*? runs +)?(\S+) (\d+)%", re.M)
INPUTS = (
    "costPerMile",
    "fares",
    "coef_ivt",
)  # as the study names them; their colours are those of docs/_static/study-flow.svg
SHOWN = {
    "total_vmt": "vehicle miles",
    "trips_count": "trips",
    "DRIVEALONEFREE": "trips, driving alone",
    "SHARED2FREE": "trips, two in a car",
    "WALK": "trips, walking",
    "WALK_LOC": "trips, local bus",
    "TNC_SINGLE": "trips, ride-hail alone",
}


def draw(printed: Path, out: Path) -> None:
    """Every picture, from the folder of the printed results into the folder a page takes them from."""
    own, change = plain((printed / "results.txt").read_text(encoding="utf-8")).split("free_transit beside the base")
    figure(out, "study-ranges", _ranges(_rows(own)))
    figure(out, "study-pairs", _pairs(_rows(own)["total_vmt"], _rows(change)["total_vmt"]))
    own, change = plain((printed / "brisbane.txt").read_text(encoding="utf-8")).split("faster_transit beside the base")
    figure(out, "study-brisbane", _level_and_change(*(_points(part, "WALK_TRANSIT") for part in (own, change))))


def _points(printed: str, name: str) -> list[float]:
    """A share, or its change, and the ends of its range, in points."""
    found = re.search(rf"^ *{name} +({NUMBER}) +({NUMBER}) and ({NUMBER})", printed, re.M)
    return [100 * float(x) for x in found.groups()]


def _level_and_change(level: list[float], change: list[float]) -> str:
    """A share of the trips as it is and what the scenario adds to it, on one scale: how much surer the second is."""
    left, right, top, row = 190, WIDE - 150, 66, 44
    x = lambda v: left + (right - left) * v / 5
    bottom = top + 2 * row
    title = "Trips by bus, train or ferry in Brisbane: the change is surer than the share"
    body = [text(0, 16, title, "cg-title")]
    for v in range(6):
        body += [rule(x(v), top - 22, x(v), bottom - 14), text(x(v), bottom + 4, str(v), "cg-tick", "middle")]
    said = []
    for i, (name, (own, low, high), sign, unit) in enumerate(
        (("their share now", level, "", "%"), ("faster transit adds", change, "+", " points"))
    ):
        y, words = top + i * row, f"{sign}{low:.1f} to {sign}{high:.1f}{unit}"
        body += [
            text(0, y + 4, name),
            f'<path class="cg-line cg-s1" style="stroke-width:5" d="M{x(low):.1f},{y} L{x(high):.1f},{y}"/>',
            f'<circle class="cg-s1" cx="{x(own):.1f}" cy="{y}" r="7"/>',
            text(right + 20, y + 4, words, "cg-value"),
        ]
        said.append(f"{name}: {sign}{own:.1f}{unit}, from {words}")
    body.append(text((left + right) / 2, bottom + 24, "points of the share of all trips", "cg-tick", "middle"))
    return svg(bottom + 30, f"{title}. {'; '.join(said)}", body)


def _rows(printed: str) -> dict[str, tuple[float, float, float, str, int]]:
    """name -> the project's own value, the ends of the range, what moves it most and its share. The first of each name."""
    found: dict[str, tuple[float, float, float, str, int]] = {}
    for name, own, low, high, mover, share in ROW.findall(printed):
        value, a, b = (float(cell.replace(",", "")) for cell in (own, low, high))
        found.setdefault(name, (value, a, b, mover, int(share)))
    return found


def _percent(v: float) -> str:
    return f"{v:+.0f}%".replace("-", "−") if abs(v) >= 0.95 else f"{v:+.1f}%".replace("-", "−")


def _ranges(rows: dict[str, tuple[float, float, float, str, int]]) -> str:
    """How far each result lies from the project's own value in 90 of 100 runs, in the colour of what moves it most."""
    shown = {said: rows[name] for name, said in SHOWN.items()}
    ends = {said: (100 * (a / own - 1), 100 * (b / own - 1)) for said, (own, a, b, _, _) in shown.items()}
    low, high = min(a for a, _ in ends.values()), max(b for _, b in ends.values())
    left, right, top, row = 200, WIDE - 190, 76, 30
    x = lambda v: left + (right - left) * (v - low) / (high - low)
    bottom = top + len(shown) * row
    body = [
        text(0, 16, "How far each result can move, and what moves it most", "cg-title"),
        rule(x(0), top - 14, x(0), bottom - 4, "cg-axis"),
        text(x(0), top - 20, "the project as it is", "cg-tick", "middle"),
        text(WIDE, top - 20, "moved most by", "cg-tick", "end"),
    ]
    for i, (said, (_, _, _, mover, share)) in enumerate(shown.items()):
        y, (a, b), n = top + i * row, ends[said], INPUTS.index(mover) + 1
        body += [
            text(0, y + 12, said),
            f'<rect class="cg-f{n}" x="{x(a):.1f}" y="{y + 1}" width="{max(x(b) - x(a), 3):.1f}" height="14" rx="7"/>',
            f'<circle class="cg-i-cross" cx="{x(0):.1f}" cy="{y + 8}" r="4.5"/>',
            text(x(a) - 7, y + 12, _percent(a), "cg-value", "end"),
            text(x(b) + 7, y + 12, _percent(b), "cg-value"),
            f'<circle class="cg-s{n}" cx="{WIDE - 24 - 7.4 * len(f"{mover} {share}%"):.1f}" cy="{y + 8}" r="4.5"/>',
            text(WIDE, y + 12, f"{mover} {share}%", "cg-label", "end"),
        ]
    said = "; ".join(
        f"{k} from {_percent(a)} to {_percent(b)}, moved most by {shown[k][3]}" for k, (a, b) in ends.items()
    )
    return svg(bottom + 4, f"The range of 90 in 100 runs beside the project's own value. {said}", body)


def _pairs(own: tuple[float, float, float, str, int], change: tuple[float, float, float, str, int]) -> str:
    """The range of a result beside the range of what a scenario changes in it, on one scale."""
    rows = [
        ("vehicle miles, with 100 draws", own[1] - own[0], own[2] - own[0], own[3]),
        ("what free transit changes", change[1], change[2], change[3]),
    ]
    low, high = min(a for _, a, _, _ in rows), max(b for _, _, b, _ in rows)
    left, right, top, row = 250, WIDE - 70, 66, 38
    x = lambda v: left + (right - left) * (v - low) / (high - low)
    bottom = top + len(rows) * row
    said = lambda v: f"{round(v, -2):+,.0f}".replace("-", "−")  # the printed ends are rounded
    body = [
        text(0, 16, "The total is uncertain. That free transit lowers it is not", "cg-title"),
        rule(x(0), top - 14, x(0), bottom - 10, "cg-axis"),
        text(x(0), top - 20, "the project as it is", "cg-tick", "middle"),
    ]
    for i, (name, a, b, mover) in enumerate(rows):
        y = top + i * row
        body += [
            text(0, y + 12, name),
            f'<rect class="cg-f{INPUTS.index(mover) + 1}" x="{x(a):.1f}" y="{y + 1}" width="{x(b) - x(a):.1f}" height="14" rx="7"/>',
            text(x(a) - 7, y + 12, said(a), "cg-value", "end"),
            text(x(b) + 7, y + 12, said(b), "cg-value"),
        ]
    label = "; ".join(f"{name}: from {said(a)} to {said(b)}" for name, a, b, _ in rows)
    return svg(bottom - 4, f"Vehicle miles more or less than in the project as it is. {label}", body)
