"""The pictures of docs/explain.md, drawn from the answers that the page shows (docs/mtc_loop_output/explain-*.html), so that a
picture and the text beside it have the same numbers. docs/_showcase.py calls `draw`."""

from __future__ import annotations

import re
from html import escape, unescape
from pathlib import Path

WIDE = 760


def draw(answers: Path, out: Path) -> None:
    """Every picture, from the folder of the answers into the folder a page takes them from."""
    detail = _Detail(_plain(answers / "explain-detail.html"))
    turn = re.search(r"if (.+) counted (\d+)% more", _plain(answers / "explain-what-if-tour.html"))
    assert turn, "the answer that docs/explain.md shows for --what-if has no part that counts for more"
    pictures = {
        "explain-for-against": _for_and_against(detail),
        "explain-draw": _with_the_draw(detail),
        "explain-what-if": _lines(detail, turn[1], 1 + int(turn[2]) / 100),
        "explain-switch": _switch(_plain(answers / "explain-parking.html")),
    }
    for name, svg in pictures.items():
        (out / f"{name}.html").write_text(f'<div class="cg-figure">\n{svg}</div>\n', encoding="utf-8")


def _plain(answer: Path) -> str:
    return unescape(re.sub(r"<[^>]+>", "", answer.read_text(encoding="utf-8")))


class _Detail:
    """What `explain --detail` printed for one choice."""

    def __init__(self, text: str):
        rows = [re.split(r"\s{2,}", line.strip()) for line in text.splitlines()]
        numbers = {row[0]: row[1:] for row in rows if len(row) == 4}
        at = next(i for i, row in enumerate(rows) if row and row[0] == "taken")
        self.options = rows[at + 1]
        value = lambda cell: 0.0 if cell == "-" else float(cell)
        self.chance = numbers.pop("probability")
        self.utility, self.random, self.total = (
            [value(v) for v in numbers.pop(name)] for name in ("utility", "random draw", "total, the highest wins")
        )
        self.parts = {label: [value(v) for v in row] for label, row in numbers.items()}


def _svg(height: float, label: str, body: list[str]) -> str:
    head = f'<svg class="cg-chart" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDE} {height:.0f}" role="img" aria-label="{escape(label)}">'
    return "\n".join([head, *body, "</svg>"]) + "\n"


def _text(x: float, y: float, said: str, style: str = "cg-label", anchor: str = "start") -> str:
    return f'<text class="{style}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{escape(said)}</text>'


def _bar(x0: float, x1: float, y: float, style: str, high: float = 18) -> str:
    left = min(x0, x1)
    return f'<rect class="{style}" x="{left:.1f}" y="{y:.1f}" width="{max(abs(x1 - x0), 1.5):.1f}" height="{high}" rx="2"/>'


def _rule(x0: float, y0: float, x1: float, y1: float, style: str = "cg-grid") -> str:
    return f'<line class="{style}" x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}"/>'


def _signed(v: float, digits: int = 2) -> str:
    return f"{v:+,.{digits}f}".replace("-", "−")


def _for_and_against(d: _Detail) -> str:
    """How much each part speaks for the option taken, beside the favourite: bars to the right, and against it: to the left."""
    took, other = d.options[:2]
    gaps = sorted(((v[0] - v[1], label) for label, v in d.parts.items()), key=lambda g: -g[0])
    gaps = [(gap, label) for gap, label in gaps if abs(gap) >= 0.1]
    middle, top, row = 440.0, 58, 27
    scale = 230 / max(abs(gap) for gap, _ in gaps)
    body = [
        _text(0, 16, f"What each part of the utility says: {took} beside {other}", "cg-title"),
        _text(middle - 12, 44, "against it", "cg-label cg-i-less", "end"),
        _text(middle + 12, 44, "for it", "cg-label cg-i-more"),
    ]
    for i, (gap, label) in enumerate(gaps):
        y, end = top + i * row, middle + gap * scale
        body += [
            _text(0, y + 13, label),
            _bar(middle, end, y, "cg-i-more" if gap > 0 else "cg-i-less"),
            _text(end + (8 if gap > 0 else -8), y + 13, _signed(gap), "cg-value", "start" if gap > 0 else "end"),
        ]
    bottom = top + len(gaps) * row
    body.append(_rule(middle, top - 6, middle, bottom, "cg-axis"))
    said = ", ".join(f"{label} {_signed(gap)}" for gap, label in gaps)
    return _svg(bottom + 6, f"Bars for what speaks for {took} and against it, beside {other}: {said}", body)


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
        _text(0, 16, "The utility, plus a random draw: the option furthest right wins", "cg-title"),
        f'<circle class="cg-i-dot" cx="{left + 6}" cy="38" r="5"/>',
        _text(left + 18, 42, "utility"),
        f'<path class="cg-i-draw" d="M{left + 84},38 h34" marker-end="url(#cg-draw)"/>',
        _text(left + 128, 42, "random draw"),
        _text(WIDE, 42, "total", anchor="end"),
        _rule(x(won), top - 8, x(won), bottom - 6, "cg-rule"),
    ]
    for i, (option, u, total) in enumerate(zip(d.options, d.utility, d.total)):
        y = top + i * row + 20
        style = "cg-i-taken" if i == 0 else "cg-i-other"
        body += [
            _text(0, y + 4, option, f"cg-label {style}"),
            _rule(left, y, right, y),
            f'<path class="cg-i-draw" d="M{x(u):.1f},{y} L{x(total):.1f},{y}" marker-end="url(#cg-draw)"/>',
            f'<circle class="cg-i-dot" cx="{x(u):.1f}" cy="{y}" r="5"/>',
            _text(x(u), y - 11, _signed(u), "cg-value", "middle"),
            _text(WIDE, y + 4, _signed(total), f"cg-value {style}", "end"),
        ]
    said = "; ".join(f"{o}: utility {_signed(u)}, total {_signed(t)}" for o, u, t in zip(d.options, d.utility, d.total))
    return _svg(bottom, f"The utility of each option and its total with the random draw. {said}", body)


def _lines(d: _Detail, part: str, turn: float) -> str:
    """The totals of the options as one part counts for more or less: the choice changes where the lines cross."""
    left, right, top, bottom, most = 60, WIDE - 150, 82, 310, 2.0
    each = [(total - v, v) for total, v in zip(d.total, d.parts[part])]  # the total at nothing, and what the part adds
    ends = [a + b * f for a, b in each for f in (0, most)]
    low, high = min(ends) - 0.2, max(ends) + 0.2
    x = lambda f: left + (right - left) * f / most
    y = lambda v: top + (bottom - top) * (high - v) / (high - low)
    body = [
        _text(0, 16, f"What if {part} counted for more or less?", "cg-title"),
        _text(0, 40, "utility plus the same random draw"),
        f'<rect class="cg-i-band" x="{left}" y="{top}" width="{x(turn) - left:.1f}" height="{bottom - top}"/>',
        _text(left, top - 10, f"takes {d.options[0]}", "cg-label cg-i-taken"),
        _text(right, top - 10, f"takes {d.options[1]}", "cg-label cg-i-other", "end"),
    ]
    for f, said in ((0.0, "nothing"), (0.5, "half"), (1.0, "as it is"), (1.5, "1.5 times"), (2.0, "double")):
        body += [_rule(x(f), top, x(f), bottom), _text(x(f), bottom + 18, said, "cg-tick", "middle")]
    for i, ((a, b), option) in enumerate(zip(each, d.options)):
        style = "cg-i-taken" if i == 0 else "cg-i-other"
        body.append(
            f'<path class="cg-i-line {style}{" cg-i-far" if i > 1 else ""}" d="M{x(0):.1f},{y(a):.1f} L{x(most):.1f},{y(a + b * most):.1f}"/>'
        )
        body.append(_text(right + 8, y(a + b * most) + 4, option, f"cg-label {style}"))
    a, b = each[0]
    at = a + b * turn
    body += [
        f'<circle class="cg-i-cross" cx="{x(turn):.1f}" cy="{y(at):.1f}" r="6"/>',
        _text(x(turn) + 12, y(at) - 12, f"{round(100 * (turn - 1))}% more: the choice changes", "cg-label cg-i-strong"),
    ]
    label = f"As {part} counts for more, {d.options[0]} falls and {d.options[1]} stays; at {round(100 * (turn - 1))}% more they cross."
    return _svg(bottom + 30, label, body)


def _switch(text: str) -> str:
    """Who gains and who loses when a part counts double."""
    found = re.findall(r"^  (\S+) +([\d,]+) +([\d,]+) +([+-][\d,]+)$", text, re.M)
    rows = sorted(((int(by.replace(",", "")), option) for option, _, _, by in found), reverse=True)
    middle, top, row = 420.0, 40, 26
    scale = 230 / max(abs(by) for by, _ in rows)
    body = [_text(0, 16, "If parking counted double: more and fewer tours by mode", "cg-title")]
    for i, (by, option) in enumerate(rows):
        y, end = top + i * row, middle + by * scale
        body += [
            _text(0, y + 13, option),
            _bar(middle, end, y, "cg-i-more" if by > 0 else "cg-i-less"),
            _text(end + (8 if by > 0 else -8), y + 13, _signed(by, 0), "cg-value", "start" if by > 0 else "end"),
        ]
    bottom = top + len(rows) * row
    body.append(_rule(middle, top - 6, middle, bottom, "cg-axis"))
    said = ", ".join(f"{option} {_signed(by, 0)}" for by, option in rows)
    return _svg(bottom + 6, f"The change in tours by mode if parking counted double: {said}", body)
