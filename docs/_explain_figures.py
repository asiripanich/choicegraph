"""The pictures of docs/explain.md, drawn from the answers that the page shows (docs/mtc_loop_output/explain-*.html,
docs/explain_output), so that a picture and the text beside it have the same numbers. docs/_showcase.py calls `draw`."""

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

from _svg import WIDE, bar, figure, rule, signed, svg, text  # beside this file


def draw(answers: Path, larger: Path, out: Path) -> None:
    """Every picture, from the folders of the answers into the folder a page takes them from."""
    detail = _Detail(_plain(answers / "explain-detail.html"))
    turn = re.search(r"if (.+) counted (\d+)% more", _plain(answers / "explain-what-if-tour.html"))
    assert turn, "the answer that docs/explain.md shows for --what-if has no part that counts for more"
    pictures = {
        "explain-for-against": _for_and_against(detail),
        "explain-draw": _with_the_draw(detail),
        "explain-what-if": _lines(detail, turn[1], 1 + int(turn[2]) / 100),
        "explain-switch": _switch(_plain(answers / "explain-parking.html")),
        "explain-household": _with_the_rest(_Detail(_plain(larger / "explain-day.html"))),
    }
    for name, drawn in pictures.items():
        figure(out, name, drawn)


REST = "the rest of the household"  # as `explain` calls it


def _plain(answer: Path) -> str:
    return unescape(re.sub(r"<[^>]+>", "", answer.read_text(encoding="utf-8")))


class _Detail:
    """What `explain --detail` printed for one choice."""

    def __init__(self, answer: str):
        rows = [re.split(r"\s{2,}", line.strip()) for line in answer.splitlines()]
        numbers = {row[0]: row[1:] for row in rows if len(row) == 4}
        at = next(i for i, row in enumerate(rows) if row and row[0] == "taken")
        self.options = rows[at + 1]
        value = lambda cell: 0.0 if cell == "-" else float(cell)
        self.chance = numbers.pop("probability")
        self.utility, self.random, self.total = (
            [value(v) for v in numbers.pop(name)] for name in ("utility", "random draw", "total, the highest wins")
        )
        self.parts = {label: [value(v) for v in row] for label, row in numbers.items()}


def _for_and_against(d: _Detail) -> str:
    """How much each part speaks for the option taken, beside the favourite: bars to the right, and against it: to the left."""
    took, other = d.options[:2]
    gaps = sorted(((v[0] - v[1], label) for label, v in d.parts.items()), key=lambda g: -g[0])
    gaps = [(gap, label) for gap, label in gaps if abs(gap) >= 0.1]
    middle, top, row = 440.0, 58, 27
    scale = 230 / max(abs(gap) for gap, _ in gaps)
    body = [
        text(0, 16, f"What each part of the utility says: {took} beside {other}", "cg-title"),
        text(middle - 12, 44, "against it", "cg-label cg-i-less", "end"),
        text(middle + 12, 44, "for it", "cg-label cg-i-more"),
    ]
    for i, (gap, label) in enumerate(gaps):
        y, end = top + i * row, middle + gap * scale
        body += [
            text(0, y + 13, label),
            bar(middle, end, y, "cg-i-more" if gap > 0 else "cg-i-less"),
            text(end + (8 if gap > 0 else -8), y + 13, signed(gap), "cg-value", "start" if gap > 0 else "end"),
        ]
    bottom = top + len(gaps) * row
    body.append(rule(middle, top - 6, middle, bottom, "cg-axis"))
    said = ", ".join(f"{label} {signed(gap)}" for gap, label in gaps)
    return svg(bottom + 6, f"Bars for what speaks for {took} and against it, beside {other}: {said}", body)


def _with_the_draw(d: _Detail) -> str:
    """Each option's utility, the random draw added to it, and the total: the option furthest to the right wins."""
    low, high = min(*d.utility, *d.total) - 0.35, max(*d.utility, *d.total) + 0.35
    left, right, top, row = 170, WIDE - 70, 62, 48
    x = lambda v: left + (right - left) * (v - low) / (high - low)
    won = max(d.total)
    bottom = top + len(d.options) * row
    body = [
        '<defs><marker id="cg-draw" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">'
        '<path class="cg-i-chance" d="M0,0 L10,5 L0,10 z"/></marker></defs>',
        text(0, 16, "The utility, plus a random draw: the option furthest right wins", "cg-title"),
        f'<circle class="cg-i-dot" cx="{left + 6}" cy="38" r="5"/>',
        text(left + 18, 42, "utility"),
        f'<path class="cg-i-draw" d="M{left + 84},38 h34" marker-end="url(#cg-draw)"/>',
        text(left + 128, 42, "random draw"),
        text(WIDE, 42, "total", anchor="end"),
        rule(x(won), top - 8, x(won), bottom - 6, "cg-rule"),
    ]
    for i, (option, u, total) in enumerate(zip(d.options, d.utility, d.total)):
        y = top + i * row + 20
        style = "cg-i-taken" if i == 0 else "cg-i-other"
        body += [
            text(0, y + 4, option, f"cg-label {style}"),
            rule(left, y, right, y),
            f'<path class="cg-i-draw" d="M{x(u):.1f},{y} L{x(total):.1f},{y}" marker-end="url(#cg-draw)"/>',
            f'<circle class="cg-i-dot" cx="{x(u):.1f}" cy="{y}" r="5"/>',
            text(x(u), y - 11, signed(u), "cg-value", "middle"),
            text(WIDE, y + 4, signed(total), f"cg-value {style}", "end"),
        ]
    said = "; ".join(f"{o}: utility {signed(u)}, total {signed(t)}" for o, u, t in zip(d.options, d.utility, d.total))
    return svg(bottom, f"The utility of each option and its total with the random draw. {said}", body)


def _with_the_rest(d: _Detail) -> str:
    """What a person gets from each kind of day alone, what the rest of the household adds to it, and the total."""
    rest = d.parts[REST]
    adds = [v - min(rest) for v in rest]  # above the day they add least to: only differences count
    own = [u - v for u, v in zip(d.utility, rest)]
    total = [a + b for a, b in zip(own, adds)]
    low, high = min(*own, *total) - 0.35, max(*own, *total) + 0.35
    left, right, top, row = 170, WIDE - 70, 62, 48
    x = lambda v: left + (right - left) * (v - low) / (high - low)
    won, alone, bottom = max(total), d.options[own.index(max(own))], top + len(own) * row
    days = {"M": "work or school", "N": "other places", "H": "at home"}
    body = [
        '<defs><marker id="cg-rest" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">'
        '<path class="cg-i-more" d="M0,0 L10,5 L0,10 z"/></marker></defs>',
        text(0, 16, f"Alone this person would take {alone}. With the household, {d.options[0]} is ahead", "cg-title"),
        f'<circle class="cg-i-dot" cx="{left + 6}" cy="38" r="5"/>',
        text(left + 18, 42, "alone"),
        f'<path class="cg-i-rest" d="M{left + 74},38 h34" marker-end="url(#cg-rest)"/>',
        text(left + 118, 42, REST),
        text(WIDE, 42, "together", anchor="end"),
        rule(x(won), top - 8, x(won), bottom - 6, "cg-rule"),
    ]
    for i, option in enumerate(d.options):
        y, style = top + i * row + 20, "cg-i-taken" if i == 0 else "cg-i-other"
        body += [
            text(0, y - 3, option, f"cg-label {style}"),
            text(0, y + 13, days[option], "cg-tick"),
            rule(left, y, right, y),
            f'<circle class="cg-i-dot" cx="{x(own[i]):.1f}" cy="{y}" r="5"/>',
            text(x(own[i]), y - 11, signed(own[i]), "cg-value", "middle"),
            text(WIDE, y + 4, signed(total[i]), f"cg-value {style}", "end"),
        ]
        if adds[i] > 0.05:
            line = (
                f'<path class="cg-i-rest" d="M{x(own[i]):.1f},{y} L{x(total[i]):.1f},{y}" marker-end="url(#cg-rest)"/>'
            )
            body.insert(-2, line)
    said = "; ".join(f"{o}: alone {signed(a)}, together {signed(t)}" for o, a, t in zip(d.options, own, total))
    return svg(bottom, f"The utility of each kind of day, alone and with the rest of the household. {said}", body)


def _lines(d: _Detail, part: str, turn: float) -> str:
    """The totals of the options as one part counts for more or less: the choice changes where the lines cross."""
    left, right, top, bottom, most = 60, WIDE - 150, 82, 310, 2.0
    each = [(total - v, v) for total, v in zip(d.total, d.parts[part])]  # the total at nothing, and what the part adds
    ends = [a + b * f for a, b in each for f in (0, most)]
    low, high = min(ends) - 0.2, max(ends) + 0.2
    x = lambda f: left + (right - left) * f / most
    y = lambda v: top + (bottom - top) * (high - v) / (high - low)
    body = [
        text(0, 16, f"What if {part} counted for more or less?", "cg-title"),
        text(0, 40, "utility plus the same random draw"),
        f'<rect class="cg-i-band" x="{left}" y="{top}" width="{x(turn) - left:.1f}" height="{bottom - top}"/>',
        text(left, top - 10, f"takes {d.options[0]}", "cg-label cg-i-taken"),
        text(right, top - 10, f"takes {d.options[1]}", "cg-label cg-i-other", "end"),
    ]
    for f, said in ((0.0, "nothing"), (0.5, "half"), (1.0, "as it is"), (1.5, "1.5 times"), (2.0, "double")):
        body += [rule(x(f), top, x(f), bottom), text(x(f), bottom + 18, said, "cg-tick", "middle")]
    for i, ((a, b), option) in enumerate(zip(each, d.options)):
        style = "cg-i-taken" if i == 0 else "cg-i-other"
        body.append(
            f'<path class="cg-i-line {style}{" cg-i-far" if i > 1 else ""}" d="M{x(0):.1f},{y(a):.1f} L{x(most):.1f},{y(a + b * most):.1f}"/>'
        )
        body.append(text(right + 8, y(a + b * most) + 4, option, f"cg-label {style}"))
    a, b = each[0]
    at = a + b * turn
    body += [
        f'<circle class="cg-i-cross" cx="{x(turn):.1f}" cy="{y(at):.1f}" r="6"/>',
        text(x(turn) + 12, y(at) - 12, f"{round(100 * (turn - 1))}% more: the choice changes", "cg-label cg-i-strong"),
    ]
    label = f"As {part} counts for more, {d.options[0]} falls and {d.options[1]} stays; at {round(100 * (turn - 1))}% more they cross."
    return svg(bottom + 30, label, body)


def _switch(answer: str) -> str:
    """Who gains and who loses when a part counts double."""
    found = re.findall(r"^  (\S+) +([\d,]+) +([\d,]+) +([+-][\d,]+)$", answer, re.M)
    rows = sorted(((int(by.replace(",", "")), option) for option, _, _, by in found), reverse=True)
    middle, top, row = 420.0, 40, 26
    scale = 230 / max(abs(by) for by, _ in rows)
    body = [text(0, 16, "If parking counted double: more and fewer tours by mode", "cg-title")]
    for i, (by, option) in enumerate(rows):
        y, end = top + i * row, middle + by * scale
        body += [
            text(0, y + 13, option),
            bar(middle, end, y, "cg-i-more" if by > 0 else "cg-i-less"),
            text(end + (8 if by > 0 else -8), y + 13, signed(by, 0), "cg-value", "start" if by > 0 else "end"),
        ]
    bottom = top + len(rows) * row
    body.append(rule(middle, top - 6, middle, bottom, "cg-axis"))
    said = ", ".join(f"{option} {signed(by, 0)}" for by, option in rows)
    return svg(bottom + 6, f"The change in tours by mode if parking counted double: {said}", body)
