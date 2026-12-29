"""The pictures of docs/calibration.md on targets from few observations, from a survey and counted from each rerun, and
on a calibration that was stopped, drawn from what the calibrations gave (docs/calibration_output/, made with docs/capture_calibration.py and
docs/capture_calibration_survey.py). docs/_showcase.py calls `draw`."""

from __future__ import annotations

import csv
import re
from pathlib import Path

from _look import over  # both beside this file
from _svg import WIDE, bar, figure, rule, svg, text

LEVELS = (0.25, 0.5)  # the errors calibrate warns of, and warns of strongly
MODES = {
    "DRIVEALONEFREE": "drive alone",
    "SHARED2FREE": "shared ride, 2",
    "SHARED3FREE": "shared ride, 3 or more",
    "WALK": "walk",
    "BIKE": "bike",
    "WALK_LOC": "walk to local bus",
    "WALK_LRF": "walk to light rail or ferry",
    "WALK_HVY": "walk to BART",
    "TNC_SINGLE": "ride hail",
}


def draw(kept: Path, out: Path) -> None:
    """Every picture, from the folder of the kept results into the folder a page takes them from."""
    with (kept / "survey.csv").open(encoding="utf-8", newline="") as f:
        figure(out, "calibration-sure", _sure(list(csv.DictReader(f))))
    with (kept / "shifts.csv").open(encoding="utf-8", newline="") as f:
        figure(out, "calibration-surveys", _surveys(list(csv.DictReader(f))))
    with (kept / "from_survey.csv").open(encoding="utf-8", newline="") as f:
        figure(out, "calibration-from-survey", _from_survey(list(csv.DictReader(f))))
    figure(out, "calibration-counted", _counted((kept / "counted.txt").read_text(encoding="utf-8")))
    figure(out, "calibration-roads-how", _roads_how())
    with (kept / "roads.csv").open(encoding="utf-8", newline="") as f:
        figure(out, "calibration-roads", _roads(list(csv.DictReader(f))))
    whole, resumed = ((kept / f"{name}.txt").read_text(encoding="utf-8") for name in ("from_survey", "resumed"))
    figure(out, "calibration-resume", _resumed(whole, *resumed.split("$ choicegraph calibrate work_modes --resume\n")))


def _sure(rows: list[dict[str, str]]) -> str:
    """The error of each share of one survey, by car group, with the levels that are warned of."""
    left, right, top, line = 150, WIDE - 60, 84, 21
    most = max(float(r["error"]) for r in rows if r["error"])
    x = lambda v: left + (right - left) * v / most
    groups = list(dict.fromkeys(r["car_group"] for r in rows))
    bottom = top + line * (len(rows) + 1.4 * len(groups))
    body = [
        text(0, 16, "How sure is each share of a survey of 400 work tours?", "cg-title"),
        text(0, 36, "The bar is the sampling error, as a percentage of the share: shorter is surer", "cg-value"),
    ]
    for level, said in zip(LEVELS, ("few observations", "far too few")):
        body += [
            rule(x(level), top - 10, x(level), bottom - 4, "cg-rule"),
            text(x(level), top - 16, f"{100 * level:.0f}%: {said}", "cg-tick", "middle"),
        ]
    y = float(top)
    for group in groups:
        of = [r for r in rows if r["car_group"] == group]
        body.append(text(0, y + 13, f"{group}: {float(of[0]['n']):,.0f} tours", "cg-title"))
        y += 1.2 * line
        for r in sorted(of, key=lambda r: float(r["error"] or "inf")):
            body.append(text(12, y + 12, f"{r['way']}, {100 * float(r['target']):.0f}%"))
            if r["error"]:
                error = float(r["error"])
                kind = "f-rest" if error < LEVELS[0] else "f-soft" if error <= LEVELS[1] else "f1"
                body.append(bar(left, x(error), y + 2, f"cg-{kind}", 13))
                body.append(over(text(x(error) + 7, y + 13, f"{100 * error:.0f}%", "cg-value")))
            else:
                body.append(over(text(left, y + 13, "nobody seen: not known", "cg-value")))
            y += line
        y += 0.2 * line
    few = sum(float(r["error"] or 0) >= LEVELS[0] for r in rows)
    label = f"The sampling error of each of {len(rows)} shares, as a percentage of the share. {few} are 25% or more."
    return svg(y, label, body)


def off(rows: list[dict[str, str]], survey: str, widen: str) -> float:
    """How far a calibration's shifts ended from the right ones: the root of the mean square."""
    gaps = [float(r["found"]) - float(r["right"]) for r in rows if (r["survey"], r["widen"]) == (survey, widen)]
    return (sum(g * g for g in gaps) / len(gaps)) ** 0.5


def _surveys(rows: list[dict[str, str]]) -> str:
    """For each survey, how far the shifts ended from the right ones, with the sample size used and without."""
    surveys = sorted({r["survey"] for r in rows}, key=int)
    ends = {s: (off(rows, s, "true"), off(rows, s, "false")) for s in surveys}
    left, right, top, line = 90, WIDE - 40, 84, 26
    most = max(max(pair) for pair in ends.values())
    x = lambda v: left + (right - left) * v / most
    bottom = top + line * len(surveys)
    body = [
        text(0, 16, "How far the shifts end from the right ones, in eight small surveys", "cg-title"),
        f'<circle class="cg-s1" cx="{left + 6}" cy="38" r="5.5"/>',
        text(left + 17, 42, "held no tighter than the survey can say"),
        f'<circle class="cg-f-rest" cx="{left + 296}" cy="38" r="5.5"/>',
        text(left + 307, 42, "every row held to 1 percentage point (widen: false)"),
        rule(x(0), top - 8, x(0), bottom, "cg-axis"),
        text(x(0), top - 14, "0: exactly right", "cg-tick"),
    ]
    for i, (survey, (yes, no)) in enumerate(ends.items()):
        y = top + line * i + 12
        body += [
            text(0, y + 4, f"survey {survey}"),
            rule(x(min(yes, no)), y, x(max(yes, no)), y, "cg-leader"),
            f'<circle class="cg-s1" cx="{x(yes):.1f}" cy="{y}" r="5.5"/>',
            f'<circle class="cg-f-rest" cx="{x(no):.1f}" cy="{y}" r="5.5"/>',
        ]
        for v, other in ((yes, no), (no, yes)):
            before = v < other
            body.append(
                text(x(v) + (-10 if before else 10), y + 4, f"{v:.2f}", "cg-value", "end" if before else "start")
            )
    label = "; ".join(f"survey {s}: {yes:.2f} against {no:.2f}" for s, (yes, no) in ends.items())
    return svg(bottom + 6, f"The distance of the shifts from the right ones, with n used and without. {label}", body)


def _from_survey(rows: list[dict[str, str]]) -> str:
    """The share of each mode in the survey, with the band a row is inside of, and what the model says before and after."""
    rows = sorted((r for r in rows if float(r["target"]) >= 0.01), key=lambda r: -float(r["target"]))
    left, right, top, line = 190, WIDE - 30, 84, 30
    most = max(float(r[c]) for r in rows for c in ("target", "before", "after")) * 1.08
    x = lambda v: left + (right - left) * v / most
    bottom = top + line * len(rows)
    body = [
        text(0, 16, "Work tours by mode: the survey, and the model before and after", "cg-title"),
        bar(0, 26, 32, "cg-within", 14),
        text(34, 43, "the survey, give or take the tolerance"),
        '<circle class="cg-hollow" cx="312" cy="39" r="5"/>',
        text(323, 43, "before"),
        '<circle class="cg-s1" cx="396" cy="39" r="5.5"/>',
        text(407, 43, "after"),
    ]
    for tick in range(0, int(100 * most) + 1, 10):
        body += [
            rule(x(tick / 100), top - 6, x(tick / 100), bottom),
            text(x(tick / 100), top - 12, f"{tick}%", "cg-tick", "middle"),
        ]
    for i, r in enumerate(rows):
        y = top + line * i + 14
        target, tolerance, before, after = (float(r[c]) for c in ("target", "tolerance", "before", "after"))
        body += [
            text(0, y + 4, MODES.get(r["row"], r["row"])),
            bar(x(max(target - tolerance, 0)), x(target + tolerance), y - 9, "cg-within", 18),
            rule(x(before), y, x(after), y, "cg-leader"),
            f'<circle class="cg-hollow" cx="{x(before):.1f}" cy="{y}" r="5"/>',
            f'<circle class="cg-s1" cx="{x(after):.1f}" cy="{y}" r="5.5"/>',
        ]
    said = "; ".join(
        f"{MODES.get(r['row'], r['row'])}: {100 * float(r['target']):.1f}% in the survey, "
        f"{100 * float(r['before']):.1f}% before, {100 * float(r['after']):.1f}% after"
        for r in rows
    )
    return svg(bottom + 6, said, body)


def _counted(printed: str) -> str:
    """The share of households at home in each pass, one line for each of the calibrations printed, with its target."""
    ends: dict[float, list[float]] = {}
    for value, target in re.findall(r"counted: home_all_day is (\S+) against (\S+)", printed):
        ends.setdefault(float(target), []).append(float(value))
    left, right, top, bottom = 44, WIDE - 210, 60, 290
    most, passes = max(max(v) for v in ends.values()), max(len(v) for v in ends.values())
    x = lambda i: left + 14 + (right - left - 28) * i / (passes - 1)
    y = lambda v: bottom - (bottom - top) * v / (0.01 * (int(100 * most) + 1))
    body = [text(0, 16, "Households where everybody stays at home, pass by pass", "cg-title")]
    for tick in range(0, int(100 * most) + 2, 2):
        body += [
            rule(left, y(tick / 100), right, y(tick / 100)),
            text(left - 8, y(tick / 100) + 4, f"{tick}%", "cg-tick", "end"),
        ]
    body += [text(x(i), bottom + 20, f"pass {i + 1}", "cg-tick", "middle") for i in range(passes)]
    said = []
    for k, (target, values) in enumerate(sorted(ends.items(), reverse=True)):
        style = f"cg-s{(2, 1, 3)[k % 3]}"
        met = abs(values[-1] - target) <= 0.005
        points = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(values))
        body += [
            rule(left, y(target), right, y(target), "cg-rule"),
            f'<polyline class="cg-line {style}" points="{points}"/>',
            *(f'<circle class="{style}" cx="{x(i):.1f}" cy="{y(v):.1f}" r="4.5"/>' for i, v in enumerate(values)),
            f'<circle class="{style}" cx="{right + 14}" cy="{y(target):.1f}" r="4.5"/>',
            text(right + 24, y(target) + 4, f"target {100 * target:.0f}%: " + ("met" if met else "out of reach")),
        ]
        shown = ", ".join(f"{100 * v:.1f}%" for v in values)
        said.append(f"for a target of {100 * target:.0f}%: {shown}")
    return svg(bottom + 26, f"The share in each pass, {'; '.join(said)}", body)


def _roads_how() -> str:
    """What a pass of a calibration to traffic counts does, from the constants to the counts and back."""
    boxes = [
        ("Constants", "the few that may move", "cg-cmd"),
        ("Choices", "how, where and when", "cg-box"),
        ("Roads", "AequilibraE assigns", "cg-box"),
        ("Counts", "the gap at each line", "cg-cmd"),
    ]
    wide, gap, top, high = 152.0, (WIDE - 4 * 152.0) / 3, 14.0, 62.0
    body = []
    for k, (name, about, style) in enumerate(boxes):
        x = k * (wide + gap)
        body += [
            f'<rect class="{style}" x="{x + 1:.1f}" y="{top}" width="{wide - 2:.1f}" height="{high}" rx="8"/>',
            text(x + wide / 2, top + 27, name, "cg-name", "middle"),
            text(x + wide / 2, top + 46, about, "cg-sub", "middle"),
        ]
        if k:
            body.append(_arrow(x - gap + 5, top + high / 2, x - 5))
    x0, x1, y = wide / 2, WIDE - wide / 2, top + high + 34
    body += [
        f'<path class="cg-arrow" d="M{x1:.1f} {top + high + 4} V{y - 8:.1f} Q{x1:.1f} {y:.1f} {x1 - 8:.1f} {y:.1f} H{x0 + 8:.1f} '
        f'Q{x0:.1f} {y:.1f} {x0:.1f} {y - 8:.1f} V{top + high + 11}"/>',
        f'<path class="cg-head" d="M{x0 - 5:.1f} {top + high + 12} h10 l-5 -8 z"/>',
        text(WIDE / 2, y + 20, "again, until each gap is inside its tolerance", "cg-sub", "middle"),
    ]
    said = "The constants that may move change the choices, these the traffic on the roads, and that the gap to the counts, which moves the constants again"
    return svg(y + 30, said, body).replace("cg-chart", "cg-flow")


def _arrow(x0: float, y: float, x1: float) -> str:
    return (
        f'<path class="cg-arrow" d="M{x0:.1f} {y:.1f} H{x1 - 7:.1f}"/>'
        f'<path class="cg-head" d="M{x1 - 8:.1f} {y - 5:.1f} v10 l8 -5 z"/>'
    )


HOURS = {"AM": "morning", "MD": "midday", "PM": "evening"}


def _roads(rows: list[dict[str, str]]) -> str:
    """How far the model's cars are from the counts at each line and period, before and after, for the counts that it was calibrated to and
    for those kept back."""
    off = lambda r, c: float(r[c]) / float(r["target"]) - 1
    left, right, top, line = 190, WIDE - 30, 84, 26
    low = min(0.0, *(off(r, c) for r in rows for c in ("before", "after"))) - 0.08
    most = max(off(r, c) for r in rows for c in ("before", "after")) + 0.05
    x = lambda v: left + (right - left) * (v - low) / (most - low)
    kinds = {"lines": "Counts that it was calibrated to", "kept_back": "Counts that were kept back"}
    bottom = top + line * len(rows) + 34 * len(kinds)
    body = [
        text(0, 16, "Cars across each line, against the counts", "cg-title"),
        bar(0, 26, 32, "cg-within", 14),
        text(34, 43, "as counted, give or take the tolerance"),
        '<circle class="cg-hollow" cx="312" cy="39" r="5"/>',
        text(323, 43, "before"),
        '<circle class="cg-s1" cx="396" cy="39" r="5.5"/>',
        text(407, 43, "after"),
    ]
    for tick in range(int(100 * low) // 20 * 20 + 20, int(100 * most) + 1, 20):
        said = f"{tick:+d}%".replace("-", "\u2212") if tick else "as counted"
        body += [
            rule(x(tick / 100), top - 6, x(tick / 100), bottom),
            text(x(tick / 100), top - 12, said, "cg-tick", "middle"),
        ]
    y, told = float(top), []
    for kind, title in kinds.items():
        body.append(text(0, y + 20, title, "cg-name"))
        y += 34
        for r in (r for r in rows if r["summary"] == kind):
            name, period = r["row"].split(", ")
            within, before, after = float(r["tolerance"]) / float(r["target"]), off(r, "before"), off(r, "after")
            body += [
                text(12, y + 13, f"{name} line, {HOURS[period]}"),
                bar(x(-within), x(within), y, "cg-within", 18),
                rule(x(before), y + 9, x(after), y + 9, "cg-leader"),
                f'<circle class="cg-hollow" cx="{x(before):.1f}" cy="{y + 9:.1f}" r="5"/>',
                f'<circle class="cg-s1" cx="{x(after):.1f}" cy="{y + 9:.1f}" r="5.5"/>',
            ]
            told.append(f"{name} line, {HOURS[period]}: {100 * before:+.0f}% before, {100 * after:+.0f}% after")
            y += line
    return svg(bottom + 6, "; ".join(told), body)


def _resumed(whole: str, stopped: str, resumed: str) -> str:
    """The passes of a calibration that never stopped, above those of one that was stopped and then carried on."""
    lanes = [("never stopped", whole), ("stopped in pass 3", stopped), ("then --resume", resumed)]
    done = [re.findall(r"^pass (\d+): (\d+ of \d+) target rows inside", printed, re.M) for _, printed in lanes]
    left, wide, tall, gap, top = 150, 112, 40, 10, 62
    x = lambda n: left + (wide + gap) * (n - 1)
    body = [text(0, 16, "Stopped after two passes, and carried on: the same end", "cg-title")]
    last = max(int(n) for n, _ in done[0])
    body += [text(x(n) + wide / 2, top - 14, f"pass {n}", "cg-tick", "middle") for n in range(1, last + 1)]
    for k, ((name, _), passes) in enumerate(zip(lanes, done)):
        y = top + k * (tall + 18)
        body.append(text(0, y + tall / 2 + 4, name))
        for n, inside in passes:
            again = k == 2 and (n, inside) in done[1]
            body += [
                f'<rect class="{"cg-again" if again else "cg-f-soft" if k == 2 else "cg-within"}" x="{x(int(n))}" y="{y}" width="{wide}" '
                f'height="{tall}" rx="6"/>',
                text(
                    x(int(n)) + wide / 2,
                    y + tall / 2 + 4,
                    "once more" if again else f"{inside} inside",
                    "cg-label",
                    "middle",
                ),
            ]
        if k == 1:
            at = x(int(passes[-1][0]) + 1)
            body += [
                f'<rect class="cg-cut" x="{at}" y="{y}" width="{wide / 2}" height="{tall}" rx="6"/>',
                text(at + wide / 2 + 10, y + tall / 2 + 4, "Ctrl-C"),
            ]
        else:
            body.append(text(x(last) + wide + 14, y + tall / 2 + 4, "done", "cg-value"))
    said = (
        f"A calibration that never stopped takes {last} passes. The same one stopped in pass 3 and carried on runs pass 2 "
        f"once more, then passes 3 and 4, and gives the same numbers"
    )
    return svg(top + 3 * (tall + 18), said, body)
