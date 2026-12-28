"""The pictures of docs/scenarios.md, docs/future-years.md and docs/segments.md, drawn from what `choicegraph compare` printed (docs/compare_output/), so
that a picture and the table beside it have the same numbers. docs/_showcase.py calls `draw`."""

from __future__ import annotations

import re
from pathlib import Path

from _svg import WIDE, bar, figure, rule, svg, text  # beside this file

from choicegraph.core.reporting.colour import plain

NESTS = ("AUTO", "NONMOTORIZED", "TRANSIT", "RIDEHAIL")


def draw(printed: Path, out: Path) -> None:
    """Every picture, from the folder of the printed tables into the folder a page takes them from."""
    everyone, segment = (_Table(printed / f"{name}.txt", "trip_mode_choice") for name in ("runs", "segment"))
    figure(out, "compare-runs", _runs(everyone))
    figure(
        out,
        "compare-one",
        _ranges(
            everyone, "Faster transit, one run of each side: which changes could be chance?", "trips", "fast_transit"
        ),
    )
    figure(out, "compare-segment", _segment(everyone, segment))
    figure(out, "compare-years", _years((printed / "future.txt").read_text(encoding="utf-8")))
    figure(
        out,
        "compare-seeds",
        _ranges(
            _Table(printed / "seeds.txt", "tour_mode_choice"), "Four seeds: which changes could be chance?", "tours"
        ),
    )


class _Table:
    """One model's table of a printed comparison: the cells of each row, by its name, under the names of the columns."""

    def __init__(self, file: Path, model: str):
        lines = plain(file.read_text(encoding="utf-8")).splitlines()
        heads = next(line for line in lines[2:] if line.startswith("   ") and "base" in line)
        self.columns = re.split(r"\s{2,}", heads.strip())
        at = next(i for i, line in enumerate(lines) if line.startswith(f"{model} ("))
        rows = [re.split(r"\s{2,}", line.strip()) for line in lines[at + 1 : lines.index("", at)]]
        self.rows = {row[0]: dict(zip(self.columns, row[1:])) for row in rows}

    def points(self, row: str, column: str) -> float:
        return float(self.rows[row][column].split()[0])

    def range(self, row: str, column: str) -> tuple[float, float]:
        """From one run a change says `±` itself; over several seeds the column after it has the range."""
        if beside := re.search(r"±([\d.]+)", self.rows[row][column]):
            return self.points(row, column) - float(beside[1]), self.points(row, column) + float(beside[1])
        low, high = re.findall(r"[+-]?\d+\.\d+", self.rows[row]["range"])
        return float(low), float(high)

    def unsure(self, row: str, column: str) -> bool:
        return self.rows[row]["range" if "range" in self.columns else column].endswith("?")


def _swatches(x: float, y: float, names: list[tuple[str, str]]) -> list[str]:
    """What each colour is: (class, name)."""
    body = []
    for style, name in names:
        body += [f'<rect class="{style}" x="{x}" y="{y - 10}" width="12" height="12" rx="2"/>', text(x + 18, y, name)]
        x += 34 + 7.2 * len(name)
    return body


def _bars(
    title: str,
    names: list[tuple[str, str]],
    values: dict[str, list[float]],
    ranges: dict[str, list[tuple[float, float]]],
    label: str,
) -> str:
    """Bars to both sides of zero, each with its range, a group for each nest and a colour for each name."""
    left, middle, top, thick = 130, 400.0, 66, 16
    scale = 290 / max(abs(v) for row in ranges.values() for each in row for v in each)
    body = [text(0, 16, title, "cg-title"), *_swatches(0, 42, names)]
    y = float(top)
    for row, each in values.items():
        body.append(text(0, y + thick * len(each) / 2 + 4, row))
        for (style, _), v, (low, high) in zip(names, each, ranges[row]):
            end = max(high, 0) if v >= 0 else min(low, 0)  # of the range, where its number stands
            body += [
                bar(middle, middle + v * scale, y, style, thick - 3),
                rule(middle + low * scale, y + 6.5, middle + high * scale, y + 6.5, "cg-range"),
                text(
                    middle + end * scale + (7 if v >= 0 else -7),
                    y + 11,
                    _points(v),
                    "cg-value",
                    "start" if v >= 0 else "end",
                ),
            ]
            y += thick
        y += 12
        body.append(rule(left, y - 7, WIDE, y - 7))
    body.append(rule(middle, top - 6, middle, y - 7, "cg-axis"))
    body.append(
        text(
            middle,
            y + 10,
            "points of the share of trips, beside the base; the line over a bar is its range",
            "cg-tick",
            "middle",
        )
    )
    return svg(y + 16, label, body)


def _points(v: float) -> str:
    return "0" if v == 0 else f"{v:+.1f}".replace("-", "−") if abs(v) >= 0.05 else f"{v:+.2f}".replace("-", "−")


def _runs(table: _Table) -> str:
    runs = table.columns[1:]
    values = {row: [table.points(row, run) for run in runs] for row in NESTS}
    said = "; ".join(f"{row}: " + ", ".join(f"{r} {_points(v)}" for r, v in zip(runs, values[row])) for row in values)
    names = [(f"cg-f{i}", run) for i, run in enumerate(runs, 1)]
    title = "Three scenarios, and where each one moves the trips"
    ranges = {row: [table.range(row, run) for run in runs] for row in NESTS}
    return _bars(title, names, values, ranges, f"The change of each mode's share of trips, in points. {said}")


def _segment(everyone: _Table, segment: _Table) -> str:
    run = "free_transit"
    values = {row: [t.points(row, run) for t in (everyone, segment)] for row in NESTS}
    said = "; ".join(
        f"{row}: {_points(a)} for everyone, {_points(b)} for the segment" for row, (a, b) in values.items()
    )
    names = [("cg-bar-all", "everyone"), ("cg-f1", "low_income_east_bay")]
    title = "Free transit moves poorer households of the East Bay more than the average one"
    ranges = {row: [t.range(row, run) for t in (everyone, segment)] for row in NESTS}
    label = f"The change of each mode's share of trips with free transit, in points. {said}"
    return _bars(title, names, values, ranges, label)


def _ranges(table: _Table, title: str, of: str, run: str = "change") -> str:
    """The change of each nest with its range: filled where the range leaves out zero, else hollow."""
    left, right, top, row = 150, WIDE - 190, 62, 34
    ranges = {}
    for name in NESTS:
        low, high = table.range(name, run)
        ranges[name] = (low, table.points(name, run), high)
    most = max(abs(v) for each in ranges.values() for v in each) * 1.08
    x = lambda v: left + (right - left) * (v + most) / (2 * most)
    bottom = top + len(ranges) * row
    body = [
        text(0, 16, title, "cg-title"),
        rule(x(0), top - 12, x(0), bottom - 6, "cg-axis"),
        text(x(0), top - 18, "no change", "cg-tick", "middle"),
    ]
    for i, (name, (low, change, high)) in enumerate(ranges.items()):
        y, hollow = top + i * row + 10, table.unsure(name, run)
        body += [
            text(0, y + 4, name),
            f'<path class="cg-line cg-s1" d="M{x(low):.1f},{y} L{x(high):.1f},{y}"/>',
            f'<circle class="{"cg-hollow" if hollow else "cg-s1"}" cx="{x(change):.1f}" cy="{y}" r="6"/>',
            text(right + 24, y + 4, "may be chance  ?" if hollow else "clear", "cg-label" if hollow else "cg-value"),
        ]
    body.append(text((left + right) / 2, bottom + 12, f"points of the share of {of}", "cg-tick", "middle"))
    said = "; ".join(
        f"{name} {_points(c)}, from {_points(a)} to {_points(b)}{', may be chance' if table.unsure(name, run) else ''}"
        for name, (a, c, b) in ranges.items()
    )
    return svg(bottom + 18, f"{title} The change of each mode's share of {of} with its range. {said}", body)


def _years(printed: str) -> str:
    """Vehicle miles today, in 2050 and with a policy in 2050, each with its change beside the run before it, and the policy's
    beside today too. printed: 2050 beside today, the policy beside 2050, then the policy beside today."""
    rows = [re.split(r"\s{2,}", line.strip())[1:4] for line in printed.splitlines() if line.startswith("total_vmt")]
    years, policy, both = ((float(a.replace(",", "")), float(b.replace(",", "")), change) for a, b, change in rows)
    share = lambda change: re.search(r"\((.+)%\)", change)[1].replace("-", "−")  # type: ignore[index]  # of `+1 (+0.1%)`
    left, wide, top, high = 178, 262, 34, 22
    notes = {
        "Today": [],
        "2050": [("cg-label", f"{share(years[2])}% beside today: the years")],
        "2050, driving dearer": [
            ("cg-label", f"{share(policy[2])}% beside 2050: the policy"),
            ("cg-value", f"{share(both[2])}% beside today: both"),
        ],
    }
    body, y = [text(0, 16, "Vehicle miles: what the years bring, and what the policy does", "cg-title")], float(top)
    for (name, said), miles, style in zip(
        notes.items(), (years[0], years[1], policy[1]), ("cg-f-rest", "cg-f-rest", "cg-bar")
    ):
        end = left + wide * miles / years[1]
        body += [
            text(0, y + 15, name),
            bar(left, end, y, style, high),
            text(end + 8, y + 15, f"{miles / 1e6:.2f} million", "cg-value"),
            *(text(546, y + 15 + 18 * i, line, looks) for i, (looks, line) in enumerate(said)),
        ]
        y += high + 14
    label = "Vehicle miles of a weekday. " + "; ".join(
        f"{name}: {miles / 1e6:.2f} million" + "".join(f", {line}" for _, line in said)
        for (name, said), miles in zip(notes.items(), (years[0], years[1], policy[1]))
    )
    return svg(y + 10, label, body)
