"""The page of a study, report.html: one file with its own styles and drawings, that needs no script and no network.

The functions here draw: they take words and numbers and give HTML, and know nothing of a study's files. What goes on
the page is chosen in core.study_results (`report`). Each chart is a row of small drawings beside its words, so that the
words stay text at any width; places in a drawing are percents of its width.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from html import escape

ROW = 30  # px, the height of a row's drawing

STYLE = """
:root { color-scheme: light dark; --page: #f9f9f9; --card: #ffffff; --ink: #191919; --soft: #666666; --grid: #e7e7e7; --axis: #a8a8a8;
  --edge: rgba(11,11,11,.10); --blue: #257de0; --red: #ec4647; --plain: #8a8a8a; }
@media (prefers-color-scheme: dark) { :root { --page: #0b0b0b; --card: #191919; --ink: #efefef; --soft: #9c9c9c;
  --grid: #303030; --axis: #6a6a6a; --edge: rgba(255,255,255,.10); --blue: #338ced; --red: #eb6263; --plain: #8f8f8f; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink); font: 16px/1.5 system-ui, -apple-system, "Segoe UI",
  sans-serif; overflow-wrap: anywhere; }
main { max-width: 60rem; margin: 0 auto; padding: 2rem 1rem 4rem; }
h1 { font-size: 1.75rem; line-height: 1.2; margin: 0 0 .5rem; }
h2 { font-size: 1.2rem; line-height: 1.3; margin: 2.5rem 0 .25rem; }
h3 { font-size: 1rem; margin: 0 0 .5rem; } h3.under { margin: 1.25rem 0 0; }
p { margin: 0 0 .75rem; max-width: 44rem; }
.lead { font-size: 1.15rem; }
.soft { color: var(--soft); font-size: .875rem; font-weight: 400; }
.card { background: var(--card); border: 1px solid var(--edge); border-radius: 8px; padding: 1rem; margin: .75rem 0; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 24rem), 1fr)); gap: .75rem; margin: .75rem 0; }
.cards .card { margin: 0; }
svg { display: block; width: 100%; height: 30px; }
.grid { stroke: var(--grid); stroke-width: 1; } .zero { stroke: var(--axis); stroke-width: 1; }
.own { stroke: var(--ink); stroke-width: 2; }
.range { fill: var(--blue); transform: translateY(-4px); } .up { fill: var(--blue); } .down { fill: var(--red); } .among { fill: var(--plain); }
.middle { fill: var(--blue); stroke: var(--card); stroke-width: 2; }
.span { display: grid; grid-template-columns: 12.5rem 5.5rem 1fr 18rem; column-gap: 1rem; align-items: center; min-height: 2.5rem; }
.span.head { min-height: 0; } .chart { position: relative; align-self: stretch; min-height: 30px; }
.chart svg { position: absolute; inset: 0; height: 100%; } .said { line-height: 1.35; padding: .3rem 0; } .tag { display: none; }
.span .number, .part .number { text-align: right; }
.number, td { font-variant-numeric: tabular-nums; }
.name { line-height: 1.3; padding: .15rem 0; }
.head { color: var(--soft); font-size: .875rem; border-bottom: 1px solid var(--grid); padding-bottom: .25rem; }
.chart.axis { min-height: 1.4rem; color: var(--soft); font-size: .8125rem; }
.axis span { position: absolute; transform: translateX(-50%); white-space: nowrap; }
.part { display: grid; grid-template-columns: minmax(5rem, 9rem) 1fr 4rem 3rem; column-gap: .75rem; align-items: center;
  font-size: .875rem; }
.legend { display: flex; flex-wrap: wrap; gap: .25rem 1.25rem; margin: .5rem 0; font-size: .875rem; color: var(--soft); }
.legend svg { display: inline-block; width: 18px; height: 12px; margin-right: .4rem; vertical-align: -1px; }
details { background: var(--card); border: 1px solid var(--edge); border-radius: 8px; margin: .5rem 0; }
summary { cursor: pointer; padding: .6rem 1rem; font-weight: 600; }
details > div { padding: 0 1rem 1rem; }
details details > summary { font-weight: 400; }
.card > p:last-child, details p:last-child { margin-bottom: 0; }
.wide { overflow-x: auto; margin: .5rem 0 1rem; }
table { border-collapse: collapse; font-size: .875rem; }
th, td { text-align: left; padding: .25rem 1rem .25rem 0; border-bottom: 1px solid var(--grid); vertical-align: top; }
th { color: var(--soft); font-weight: 400; white-space: nowrap; } th.number, td.number { text-align: right; }
td { overflow-wrap: normal; white-space: nowrap; } td:first-child { white-space: normal; }
@media (max-width: 46rem) {
  .span { grid-template-columns: 1fr auto; padding: .6rem 0; border-bottom: 1px solid var(--grid); }
  .span:last-of-type { border: 0; padding-top: .2rem; } .tag { display: inline; color: var(--soft); font-size: .875rem; }
  .span.head { display: none; }
  .span > .chart { grid-column: 1 / -1; grid-row: 2; }
  .span > .said { grid-column: 1 / -1; padding: 0; }
  th, td { padding-right: .7rem; }
  .part { grid-template-columns: minmax(4.5rem, 7rem) 1fr 3.5rem 2.5rem; column-gap: .5rem; }
}
@media print { body { background: none; } }
"""


@dataclass(frozen=True)
class Span:
    """A row of a range chart. low, middle, high and own (the project as it is) are places on the chart's axis; None
    draws nothing."""

    name: str
    own_said: str
    said: str  # the range in words
    low: float | None
    middle: float | None
    high: float | None
    own: float | None
    more: tuple[str, ...] = ()  # more lines of words


@dataclass(frozen=True)
class Part:
    """One input's bar in the chart of what moves a result."""

    name: str
    said: str
    share: str
    size: float  # what the result changes by, on the chart's axis
    kind: str  # up or down: with the input; among: between the names of a choice


def _place(x: float, low: float, high: float) -> str:
    return f"{100 * (x - low) / (high - low):.2f}%"


def _ticks(low: float, high: float) -> list[float]:
    """Round numbers between low and high, 0 among them when it lies there: three to six."""
    rough = (high - low) / 5
    unit = 10.0 ** math.floor(math.log10(rough))
    step = next(unit * k for k in (1, 2, 2.5, 5, 10) if unit * k >= rough)
    return [k * step for k in range(math.ceil(low / step), math.floor(high / step) + 1)]


def percent(x: float, step: float = 0.0) -> str:
    """+4%, −0.5%, 0%: with the decimals that a step of the axis needs, or else two figures."""
    if step:
        decimals = next((d for d in range(12) if math.isclose(round(step, d), step)), 12)
    else:
        decimals = max(1 - math.floor(math.log10(abs(x) or 1)), 0)
    said = f"{abs(x):.{decimals}f}%"
    return "0%" if not float(said[:-1]) else f"{'+' if x > 0 else '−'}{said}"


def _name(words: str) -> str:
    """A name that may go to the next line after an underscore."""
    return escape(words).replace("_", "_<wbr>")


def spans(rows: Sequence[Span], own_head: str, said_head: str, foot: str) -> str:
    """Range bars on one axis in percent. foot: what 0 on the axis is."""
    ends = [0.0, *(x for r in rows for x in (r.low, r.high, r.own) if x is not None)]
    low, high = min(ends), max(ends)
    pad = 0.09 * (high - low) or 1.0
    low, high = low - pad, high + pad
    ticks = _ticks(low + pad / 2, high - pad / 2) if any(ends) else []  # with nothing to draw, no axis
    grid = "".join(
        f'<line class="{"grid" if t else "zero"}" x1="{(p := _place(t, low, high))}" x2="{p}" y1="0" y2="100%"/>'
        for t in ticks
    )
    out = [
        f'<div class="span head"><span></span><span class="number">{escape(own_head)}</span>'
        f"<span></span><span>{escape(said_head)}</span></div>"
    ]
    for r in rows:
        marks = ""
        if r.low is not None and r.middle is not None and r.high is not None:
            wide = max(100 * (r.high - r.low) / (high - low), 0.5)
            marks = (
                f'<rect class="range" x="{_place(r.low, low, high)}" y="50%" width="{wide:.2f}%" height="8" rx="4"/>'
            )
        if r.own is not None:
            own = _place(r.own, low, high)
            marks += f'<line class="own" x1="{own}" x2="{own}" y1="12%" y2="88%"/>'
        if r.middle is not None:
            marks += f'<circle class="middle" cx="{_place(r.middle, low, high)}" cy="50%" r="6"/>'
        told = escape(f"{r.name}: {r.own_said} {own_head}; {said_head} {r.said}. {'; '.join(r.more)}", quote=True)
        more = "".join(f'<br><span class="soft">{escape(line)}</span>' for line in r.more)
        out.append(
            f'<div class="span"><span class="name">{_name(r.name)}</span>'
            f'<span class="number"><span class="tag">{escape(own_head)} </span>{escape(r.own_said)}</span>'
            f'<div class="chart"><svg role="img" aria-label="{told}"><title>{told}</title>{grid}{marks}</svg></div>'
            f'<span class="said">{escape(r.said)}{more}</span></div>'
        )
    step = ticks[1] - ticks[0] if len(ticks) > 1 else 0.0
    axis = "".join(f'<span style="left:{_place(t, low, high)}">{percent(t, step)}</span>' for t in ticks)
    out.append(f'<div class="span"><span></span><span></span><div class="chart axis">{axis}</div><span></span></div>')
    return f'<div class="card">{"".join(out)}{text(foot, "soft")}</div>'


def spans_legend(runs: str) -> str:
    """runs: which runs a bar holds."""
    return legend(
        ('<rect class="range" y="50%" width="18" height="8" rx="4"/>', f"where {runs} lie"),
        ('<circle class="middle" cx="9" cy="6" r="6"/>', "the middle run"),
        ('<line class="own" x1="9" x2="9" y1="0" y2="12"/>', "the project as it is"),
    )


def legend(*keys: tuple[str, str]) -> str:
    items = "".join(f'<span><svg aria-hidden="true">{mark}</svg>{escape(text)}</span>' for mark, text in keys)
    return f'<div class="legend">{items}</div>'


def parts(title: str, said: str, rows: Sequence[Part], note: str, low: float, high: float) -> str:
    """What moves one result: a bar for each input, from 0 to the right when the result rises and to the left when it
    falls. low, high: the ends of the axis, the same for every result beside it."""
    zero = _place(0, low, high)
    out = []
    for r in rows:
        x, wide = _place(min(r.size, 0.0), low, high), max(100 * abs(r.size) / (high - low), 0.5)
        told = escape(f"{r.name}: {r.said}, {r.share} of the ups and downs", quote=True)
        out.append(
            f'<div class="part"><span class="name">{_name(r.name)}</span><svg role="img" aria-label="{told}"><title>{told}</title>'
            f'<rect class="{r.kind}" x="{x}" y="{ROW / 2 - 6}" width="{wide:.2f}%" height="12" rx="3"/>'
            f'<line class="own" x1="{zero}" x2="{zero}" y1="0" y2="{ROW}" style="stroke-width:1"/></svg>'
            f'<span class="number">{escape(r.said)}</span><span class="number">{escape(r.share)}</span></div>'
        )
    head = '<div class="part head"><span></span><span></span><span class="number">effect</span><span class="number">share</span></div>'
    head = head if rows else ""
    foot = f'<p class="soft" style="margin:.5rem 0 0">{escape(note)}</p>' if note else ""
    return f'<div class="card"><h3>{_name(title)}<br><span class="soft">{escape(said)}</span></h3>{head}{"".join(out)}{foot}</div>'


def table(head: Sequence[str], rows: Iterable[Sequence[str]], words: Iterable[int] = (0,)) -> str:
    """words: the columns of text; the others are numbers, set to the right."""
    left = set(words)

    def line(cells: Sequence[str], tag: str) -> str:
        kind = [f"<{tag}>" if i in left else f'<{tag} class="number">' for i in range(len(cells))]
        return "<tr>" + "".join(f"{k}{_name(c)}</{tag}>" for k, c in zip(kind, cells, strict=True)) + "</tr>"

    body = "".join(line(r, "td") for r in rows)
    return f'<div class="wide"><table><thead>{line(head, "th")}</thead><tbody>{body}</tbody></table></div>'


def folded(title: str, body: str) -> str:
    return f"<details><summary>{_name(title)}</summary><div>{body}</div></details>"


def text(words: str, kind: str = "") -> str:
    return f"<p{f' class={kind}' if kind else ''}>{escape(words)}</p>" if words else ""


def section(title: str, words: str, body: str) -> str:
    return f"<section><h2>{_name(title)}</h2>{text(words)}{body}</section>"


def under(title: str) -> str:
    return f'<h3 class="under">{_name(title)}</h3>'


def whole(title: str, body: Iterable[str]) -> str:
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, '
        f'initial-scale=1"><title>{escape(title)}</title><style>{STYLE}</style></head>\n<body><main><h1>{escape(title)}</h1>\n'
        + "\n".join(body)
        + "\n</main></body></html>\n"
    )
