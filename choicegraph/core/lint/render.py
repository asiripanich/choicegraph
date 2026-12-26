"""Draw a SystemGraph: mermaid, dot, json, svg and the interactive html page."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

from .graph import Edge, Node, SystemGraph

_STEPS = ("model", "python")  # the kinds of node that are steps
GRAPH_PAGE = Path(__file__).parent / "graph_page"  # the interactive drawing, which `choicegraph ui` serves too


# ===================================================================== text formats
def as_dict(g: SystemGraph) -> dict:
    """The graph as plain values: what `-o graph.json` writes and what graph_page/graph.js draws."""
    return {
        "name": g.name,
        "run_order": g.run_order,
        "packages": g.packages_in_order,
        "planned": len(g.plan),  # the steps at positions below this are those a run runs
        "loops": [
            {"name": lp.name, "first": lp.first, "last": lp.last, "max_iterations": lp.max_iterations}
            for lp in g.plan.loops
        ],
        "nodes": [asdict(n) for n in g.nodes.values()],
        "edges": [asdict(e) for e in g.edges],
        "depends": [asdict(d) for d in g.depends],
        "problems": [str(p) for p in g.problems],
    }


def to_json(g: SystemGraph) -> str:
    return json.dumps(as_dict(g), indent=1)


def _mid(node_id: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in node_id)


def _mq(text: str) -> str:
    return text.replace('"', "'")


def to_mermaid(g: SystemGraph) -> str:
    out = ["flowchart LR", f"  %% {g.name}: {g.run_order}"]
    shape = {
        "entity": ('[("', '")]'),
        "model": ('(["', '"])'),
        "python": ('["', '"]'),
        "measure": ('{{"', '"}}'),
        "skims": ('[/"', '"/]'),
    }

    def node(n: Node) -> str:
        a, b = shape[n.kind]
        title = f"{n.order}. {n.label}" if n.order else n.label
        lines = [f"<b>{_mq(title)}</b>"] + [_mq(d) for d in n.detail[:2]]
        return f"    {_mid(n.id)}{a}{'<br/>'.join(lines)}{b}"

    out.append('  subgraph entities ["Entities"]')
    out += [node(n) for n in g.nodes.values() if n.kind == "entity"]
    out.append("  end")
    for k, pkg in enumerate(g.packages, 1):
        out.append(f'  subgraph pkg_{_mid(pkg)} ["{k}. {pkg}"]')
        out.append("    direction LR")
        out += [node(n) for n in g.nodes.values() if n.package == pkg and n.kind in _STEPS]
        out.append("  end")
    out += [node(n).strip().join(["  ", ""]) for n in g.nodes.values() if n.kind in ("measure", "skims")]
    arrows = {
        "link": "-->",
        "chooser": "-->",
        "alternatives": "-->",
        "writes": "-.->",
        "publishes": "==>",
        "reads": "-->",
        "uses": "-->",
        "skims": "-->",
        "next": "-->",
    }
    for e in g.edges:
        arrow = "-.->" if e.dashed else arrows[e.kind]
        label = f"|{_mq(e.label)}|" if e.label else ""
        out.append(f"  {_mid(e.src)} {arrow}{label} {_mid(e.dst)}")
    out += [
        "  classDef entity fill:#fdf3e1,stroke:#b7791f",
        "  classDef model fill:#e6f0fb,stroke:#2b6cb0",
        "  classDef python fill:#f1f1f1,stroke:#777",
        "  classDef measure fill:#f1e9fb,stroke:#6b46c1",
    ]
    for kind in ("entity", "model", "python", "measure"):
        ids = [_mid(n.id) for n in g.nodes.values() if n.kind == kind]
        if ids:
            out.append(f"  class {','.join(ids)} {kind}")
    return "\n".join(out) + "\n"


def _dq(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def to_dot(g: SystemGraph) -> str:
    out = [
        f'digraph "{_dq(g.name)}" {{',
        "  rankdir=LR; compound=true; fontname=Helvetica;",
        '  node [fontname=Helvetica fontsize=10 style="rounded,filled"];',
        "  edge [fontname=Helvetica fontsize=9];",
        f'  label="{_dq(g.name)}: {_dq(g.run_order)}"; labelloc=t;',
    ]
    style = {
        "entity": 'shape=box fillcolor="#fdf3e1" color="#b7791f"',
        "model": 'shape=box fillcolor="#e6f0fb" color="#2b6cb0"',
        "python": 'shape=box fillcolor="#f1f1f1" color="#777777"',
        "measure": 'shape=hexagon fillcolor="#f1e9fb" color="#6b46c1"',
        "skims": 'shape=parallelogram fillcolor="#eeeeee" color="#777777"',
    }

    def node(n: Node) -> str:
        title = f"{n.order}. {n.label}" if n.order else n.label
        label = "\\n".join([_dq(title)] + [_dq(d) for d in n.detail[:2]])
        return f'    "{_dq(n.id)}" [label="{label}" {style[n.kind]}];'

    out.append('  subgraph cluster_entities { label="Entities"; color="#cccccc";')
    out += [node(n) for n in g.nodes.values() if n.kind == "entity"]
    out.append("  }")
    for k, pkg in enumerate(g.packages, 1):
        out.append(f'  subgraph "cluster_{_dq(pkg)}" {{ label="{k}. {_dq(pkg)}"; color="#cccccc";')
        out += [node(n) for n in g.nodes.values() if n.package == pkg and n.kind in _STEPS]
        out.append("  }")
    out += [node(n).strip().join(["  ", ""]) for n in g.nodes.values() if n.kind in ("measure", "skims")]
    colour = {
        "link": "#b7791f",
        "chooser": "#2b6cb0",
        "alternatives": "#c05621",
        "writes": "#2f855a",
        "publishes": "#6b46c1",
        "reads": "#6b46c1",
        "uses": "#4a5568",
        "skims": "#777777",
        "next": "#333333",
    }
    for e in g.edges:
        attrs = [f'color="{colour[e.kind]}"']
        if e.label and e.kind != "next":
            attrs.append(f'label="{_dq(e.label)}"')
        if e.dashed:
            attrs.append("style=dashed")
        out.append(f'  "{_dq(e.src)}" -> "{_dq(e.dst)}" [{" ".join(attrs)}];')
    out.append("}")
    return "\n".join(out) + "\n"


# ===================================================================== SVG
_COLOURS = {  # (fill, stroke) light; dark mode swaps via CSS
    "entity": ("#fdf3e1", "#b7791f"),
    "model": ("#e6f0fb", "#2b6cb0"),
    "python": ("#f3f3f3", "#888888"),
    "measure": ("#f1e9fb", "#6b46c1"),
    "skims": ("#eeeeee", "#777777"),
}
_EDGE = {
    "link": "#b7791f",
    "chooser": "#2b6cb0",
    "alternatives": "#c05621",
    "writes": "#2f855a",
    "publishes": "#6b46c1",
    "reads": "#6b46c1",
    "uses": "#4a5568",
    "skims": "#888888",
    "next": "#555555",
}
_CHAR = 6.0  # average px per character at 11px
_BOLD = 7.4  # at 12.5px bold


def _fit(text: str, width: float) -> str:
    n = int(width / _CHAR)
    return text if len(text) <= n else text[: max(n - 1, 1)] + "…"


def _wrap(lines: list[str], width: float, most: int) -> list[str]:
    """Word-wrap detail lines into at most `most` lines of the box width."""
    n, out = int(width / _CHAR), []
    for line in lines:
        cur = ""
        for word in line.split(" "):
            if cur and len(cur) + 1 + len(word) > n:
                out.append(cur)
                cur = "  " + word
            else:
                cur = f"{cur} {word}" if cur else word
        out.append(cur)
    if len(out) > most:
        out = out[:most]
        last = out[-1].rstrip(" .…")
        out[-1] = last + " …" if len(last) + 2 <= n else _fit(last, width - 2 * _CHAR).rstrip(" .…") + " …"
    return [_fit(x, width) for x in out]


def to_svg(g: SystemGraph, io: bool = False) -> str:
    """Draw the system: inputs on the left, one lane per package with its steps
    in run order, entities and their links on the right.

    Lines between steps and the entities they choose, choose from or write
    cross the whole drawing, so by default each box lists them as text and only
    the run order, the inputs and the links are drawn. io=True draws them too.
    Lines to inputs run in right angles through the gaps below the lanes."""
    at = _layout(g, io)
    parts = [_head(g, at), _lanes(g, at), _feeds(g, at), _next_lines(g, at), _entity_lines(g, at) if io else ()]
    parts += [_links(at), _boxes(g, at), _legend(at, io)]  # a later part is drawn over an earlier one
    return "\n".join([line for part in parts for line in part] + ["</svg>"]) + "\n"


# --------------------------------------------------------------------------- where everything stands
_TOP = 70
_STEP_W, _STEP_H, _STEP_GAP = 236, 122, 34
_LANE_HEAD = 26
_LANE_H = _LANE_HEAD + 8 + _STEP_H + 12
_LANE_GAP = 34  # the channel below each lane, where the lines to the inputs run
_IN_X, _IN_W, _IN_H, _IN_GAP = 20, 200, 70, 16
_ENT_W, _ENT_H, _ENT_GAP = 236, 66, 18

_Point = tuple[float, float]


@dataclass(frozen=True)
class _Layout:
    """Where the boxes and the lanes stand, and the lines whose number or order the places depend on."""

    box: dict[str, tuple[int, int, int, int]]  # node id -> x, y, width, height
    lane_x: int
    lane_w: int
    lane_y: dict[str, int]  # package -> the top of its lane
    width: int
    height: int
    feeds: list[Edge]  # between a step and an input, those of the steps furthest right first
    links: list[Edge]  # between two entities, the shortest first

    def point(self, node: str, side: str, k: int = 0, n: int = 1) -> _Point:
        """Where the k-th of n lines meets one side of a box: l, r, t or b."""
        x, y, w, h = self.box[node]
        f = (k + 1) / (n + 1)
        return {"l": (x, y + h * f), "r": (x + w, y + h * f), "t": (x + w * f, y), "b": (x + w * f, y + h)}[side]


def _ends(e: Edge) -> tuple[str, str]:
    """An edge between a step and something else: the step, and the other."""
    return (e.src, e.dst) if e.kind in ("alternatives", "writes", "publishes") else (e.dst, e.src)


def _layout(g: SystemGraph, io: bool) -> _Layout:
    """Steps in one lane per package; the inputs left of the lanes and the entities right of them, each near the steps
    that use it."""
    steps = {p: [n.id for n in g.nodes.values() if n.package == p and n.kind in _STEPS] for p in g.packages}
    in_lane = {sid for lane in steps.values() for sid in lane}
    # a skims line can also end at an entity (derived columns that read skims); its box says so instead
    feeds = [e for e in g.edges if e.kind in ("reads", "skims", "publishes") and in_lane & {e.src, e.dst}]
    links = [e for e in g.edges if e.kind == "link"]
    lane_x = _IN_X + _IN_W + 40 + 9 * max(len(feeds), 1)
    lane_w = 24 + max([len(lane) for lane in steps.values()] + [1]) * (_STEP_W + _STEP_GAP) - _STEP_GAP + 24
    lane_y = {p: _TOP + k * (_LANE_H + _LANE_GAP) for k, p in enumerate(g.packages)}
    lanes_bottom = _TOP + len(g.packages) * (_LANE_H + _LANE_GAP)
    box: dict[str, tuple[int, int, int, int]] = {}
    for p, lane in steps.items():
        for j, sid in enumerate(lane):
            box[sid] = (lane_x + 24 + j * (_STEP_W + _STEP_GAP), lane_y[p] + _LANE_HEAD + 8, _STEP_W, _STEP_H)

    def levels(n: Node, edges: list[Edge]) -> list[int]:
        """How far down the steps are that the edges join a node to."""
        others = [e.src if e.dst == n.id else e.dst for e in edges if n.id in (e.src, e.dst)]
        return [box[o][1] for o in others if o in in_lane]

    def middle(n: Node) -> float:
        ys = levels(n, g.edges)
        return sum(ys) / len(ys) if ys else 1e9

    def first(n: Node) -> int:
        return min(levels(n, feeds), default=lanes_bottom)

    # entities in the order of the steps that use them, so lines cross less
    entities = sorted((n for n in g.nodes.values() if n.kind == "entity"), key=middle)
    ent_x = lane_x + lane_w + (130 if io else 60)
    for j, n in enumerate(entities):
        box[n.id] = (ent_x, _TOP + j * (_ENT_H + _ENT_GAP), _ENT_W, _ENT_H)
    # inputs level with the first lane that uses them
    free = _TOP
    for n in sorted((n for n in g.nodes.values() if n.kind in ("measure", "skims")), key=first):
        y = max(first(n) - 8, free)
        box[n.id] = (_IN_X, y, _IN_W, _IN_H)
        free = y + _IN_H + _IN_GAP
    return _Layout(
        box,
        lane_x,
        lane_w,
        lane_y,
        width=ent_x + _ENT_W + 60 + 30 * max(len(links), 1) + 30,
        height=max(lanes_bottom, _TOP + len(entities) * (_ENT_H + _ENT_GAP), free) + 80,
        feeds=sorted(feeds, key=lambda e: box[_ends(e)[0]][0], reverse=True),
        links=sorted(links, key=lambda e: abs(box[e.src][1] - box[e.dst][1])),
    )


# --------------------------------------------------------------------------- lines
def _dash(dashed: bool) -> str:
    return ' stroke-dasharray="5 4"' if dashed else ""


def _path(d: str, kind: str, dashed: bool = False, label: str = "", opacity: float = 0.85) -> str:
    return (
        f'<path d="{d}" fill="none" stroke="{_EDGE[kind]}" stroke-width="1.3" opacity="{opacity}"{_dash(dashed)} '
        f'marker-end="url(#a-{kind})"><title>{html.escape(kind + (": " + label if label else ""))}</title></path>'
    )


def _curve(start: _Point, end: _Point, e: Edge) -> str:
    (x1, y1), (x2, y2) = start, end
    dx = max(abs(x2 - x1) * 0.5, 40) * (1 if x2 >= x1 else -1)
    d = f"M{x1:.1f},{y1:.1f} C{x1 + dx:.1f},{y1:.1f} {x2 - dx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"
    return _path(d, e.kind, e.dashed, e.label, 0.7)


def _elbow(points: list[_Point], kind: str, label: str) -> str:
    """A right-angled line through the points, with rounded corners."""
    r, d = 6.0, [f"M{points[0][0]:.1f},{points[0][1]:.1f}"]
    for (ax, ay), (bx, by), (cx, cy) in zip(points, points[1:], points[2:]):
        r1 = min(r, abs(bx - ax) / 2 + abs(by - ay) / 2, abs(cx - bx) / 2 + abs(cy - by) / 2)
        ux, uy = (bx - ax, by - ay)
        vx, vy = (cx - bx, cy - by)
        lu, lv = max(abs(ux) + abs(uy), 1e-9), max(abs(vx) + abs(vy), 1e-9)
        d.append(
            f"L{bx - ux / lu * r1:.1f},{by - uy / lu * r1:.1f} Q{bx:.1f},{by:.1f} "
            f"{bx + vx / lv * r1:.1f},{by + vy / lv * r1:.1f}"
        )
    d.append(f"L{points[-1][0]:.1f},{points[-1][1]:.1f}")
    return _path(" ".join(d), kind, False, label)


# --------------------------------------------------------------------------- the parts of the drawing
def _head(g: SystemGraph, at: _Layout) -> list[str]:
    """The size, the styles, the arrow heads and the title."""
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {at.width} {at.height}" '
        f'width="{at.width}" height="{at.height}" font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
        "<style>",
        ".t{font-size:12.5px;font-weight:600;fill:var(--fg,#1a1a1a)} .d{font-size:11px;fill:var(--muted,#555)}",
        ".h{font-size:13px;font-weight:600;fill:var(--fg,#1a1a1a)} .el{font-size:10.5px}",
        ".lane{fill:var(--lane,#fafafa);stroke:var(--line,#dddddd)}",
        "@media (prefers-color-scheme: dark){svg{--fg:#eee;--muted:#bbb;--lane:#1f1f1f;--line:#444}"
        ".box{filter:brightness(.45) saturate(1.3)}}",
        "</style>",
        "<defs>"
        + "".join(
            f'<marker id="a-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
            for k, c in _EDGE.items()
        )
        + "</defs>",
        f'<text x="20" y="28" class="h">{html.escape(g.name)}</text>',
        f'<text x="20" y="46" class="d">Run order {html.escape(g.run_order)}</text>',
    ]


def _lanes(g: SystemGraph, at: _Layout) -> Iterator[str]:
    """A lane for each package, with its name and description."""
    for k, (p, y) in enumerate(at.lane_y.items(), 1):
        head = f"{k}. {p}"
        yield f'<rect class="lane" x="{at.lane_x}" y="{y}" width="{at.lane_w}" height="{_LANE_H}" rx="8"/>'
        yield f'<text x="{at.lane_x + 12}" y="{y + 18}" class="t">{html.escape(head)}</text>'
        if desc := g.descriptions.get(p, ""):
            x = at.lane_x + 12 + _BOLD * len(head) + 14
            desc = _fit(desc, at.lane_x + at.lane_w - 12 - x)
            yield f'<text x="{x:.0f}" y="{y + 18}" class="d">{html.escape(desc)}</text>'


def _feeds(g: SystemGraph, at: _Layout) -> Iterator[str]:
    """Steps to inputs: from the step's bottom down into the channel below its lane, left to the gutter beside the
    inputs, then along to the input; one track per line."""
    tracks = dict.fromkeys(at.lane_y, 0)  # lines so far in the channel below each lane
    for k, e in enumerate(at.feeds):
        step, inp = _ends(e)
        lane = g.nodes[step].package
        assert lane is not None  # a step has a package
        t = tracks[lane]
        tracks[lane] += 1
        x, y, w, h = at.box[step]
        x0 = x + w * (0.3 + 0.12 * (t % 4))
        cy = at.lane_y[lane] + _LANE_H + 10 + 6 * t
        gx = at.lane_x - 18 - 9 * k
        ix, iy, iw, ih = at.box[inp]
        ty = iy + ih * (0.3 + 0.13 * ((k + 1) % 4))
        points: list[_Point] = [(x0, y + h), (x0, cy), (gx, cy), (gx, ty), (ix + iw, ty)]
        yield _elbow(points if e.kind == "publishes" else points[::-1], e.kind, e.label)


def _next_lines(g: SystemGraph, at: _Layout) -> Iterator[str]:
    """Each step to the next one of its package."""
    for e in g.edges:
        if e.kind == "next":
            (x1, y1), (x2, y2) = at.point(e.src, "r"), at.point(e.dst, "l")
            yield _path(f"M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}", "next")


def _entity_lines(g: SystemGraph, at: _Layout) -> Iterator[str]:
    """Steps to entities, spread along the entity's left side."""
    slot = {"chooser": 0, "uses": 0, "alternatives": 1, "writes": 2}  # where a line meets the step's right side
    lines: dict[str, list[Edge]] = {}
    for e in g.edges:
        if e.kind in slot:
            lines.setdefault(_ends(e)[1], []).append(e)
    for entity, edges in lines.items():
        edges.sort(key=lambda e: at.box[_ends(e)[0]][1])
        for k, e in enumerate(edges):
            step, side = at.point(_ends(e)[0], "r", slot[e.kind], 3), at.point(entity, "l", k, len(edges))
            yield _curve(step, side, e) if e.dst == entity else _curve(side, step, e)


def _links(at: _Layout) -> Iterator[str]:
    """Links between entities: arcs on the right of the entity column, short ones inside and long ones outside, so
    that arcs nest instead of crossing. Each label sits just outside its own arc."""
    lines = dict.fromkeys(at.box, 0)  # so far at each entity
    for k, e in enumerate(at.links):
        (x1, y1), (x2, y2) = at.point(e.src, "r"), at.point(e.dst, "r")
        y1 += 7 * lines[e.src] - 10
        y2 += 7 * lines[e.dst] - 10
        for end in {e.src, e.dst}:
            lines[end] += 1
        reach = 34 + 30 * k
        bx = x1 + reach / 0.75
        yield (
            f'<path d="M{x1:.1f},{y1:.1f} C{bx:.1f},{y1:.1f} {bx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}" fill="none" '
            f'stroke="{_EDGE["link"]}" stroke-width="1.3"{_dash(e.dashed)} marker-end="url(#a-link)">'
            f"<title>{html.escape(e.label)}</title></path>"
        )
        lx, my = x1 + reach + 13, (y1 + y2) / 2
        yield (
            f'<text x="{lx:.1f}" y="{my:.1f}" class="el" fill="{_EDGE["link"]}" '
            f'transform="rotate(-90 {lx:.1f} {my:.1f})" text-anchor="middle">{html.escape(e.label)}</text>'
        )


def _boxes(g: SystemGraph, at: _Layout) -> Iterator[str]:
    """Every node: its name, and as much of its detail as fits. The tip has all of it."""
    writes: dict[str, dict[str, None]] = {}  # step -> the names of what it writes, each once
    for e in g.edges:
        if e.kind == "writes":
            writes.setdefault(e.src, {})[g.nodes[e.dst].label] = None
    for n in g.nodes.values():
        x, y, w, h = at.box[n.id]
        fill, stroke = _COLOURS[n.kind]
        rx = 14 if n.kind == "model" else 6
        detail = [*n.detail, *(["writes " + ", ".join(writes[n.id])] if n.id in writes else [])]
        tip = html.escape("\n".join([n.label, *detail]))
        yield (
            f'<g><title>{tip}</title><rect class="box" x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>'
        )
        title = f"{n.order}. {n.label}" if n.order else n.label
        yield f'<text x="{x + 10}" y="{y + 18}" class="t">{html.escape(_fit(title, w - 16))}</text>'
        for j, d in enumerate(_wrap(detail, w - 18, 7 if n.kind in _STEPS else 3)):
            yield f'<text x="{x + 10}" y="{y + 34 + 13 * j}" class="d" xml:space="preserve">{html.escape(d)}</text>'
        yield "</g>"


def _legend(at: _Layout, io: bool) -> Iterator[str]:
    x: float = 20
    y = at.height - 34
    lines = [("reads", "reads / publishes", False), ("next", "next step", False), ("link", "link", False)]
    if io:
        lines = [
            ("chooser", "chooses", False),
            ("uses", "step reads", False),
            ("alternatives", "from", False),
            ("writes", "writes", True),
            *lines,
        ]
    for kind, text, dashed in lines:
        yield (
            f'<path d="M{x},{y} L{x + 30},{y}" stroke="{_EDGE[kind]}" stroke-width="1.5"{_dash(dashed)} '
            f'marker-end="url(#a-{kind})"/>'
        )
        yield f'<text x="{x + 38}" y="{y + 4}" class="d">{text}</text>'
        x += 50 + _CHAR * len(text) + 20
    for kind, text in (("model", "model"), ("python", "python step"), ("entity", "entity"), ("measure", "measure")):
        fill, stroke = _COLOURS[kind]
        yield f'<rect class="box" x="{x}" y="{y - 8}" width="16" height="16" rx="3" fill="{fill}" stroke="{stroke}"/>'
        yield f'<text x="{x + 22}" y="{y + 4}" class="d">{text}</text>'
        x += 40 + _CHAR * len(text)
    if not io:
        yield (
            f'<text x="{x + 10}" y="{y + 4}" class="d">Boxes list what each step chooses, reads and writes; '
            f"--io draws those lines too.</text>"
        )


# ===================================================================== the page to explore
def to_html(g: SystemGraph) -> str:
    """One self-contained page to explore: the steps in run order, what each reads from and feeds, the problems lint
    found and the Mermaid text (GitHub renders it in a ```mermaid block)."""
    kinds = [("entity", "table"), ("model", "model"), ("python", "python step"), ("measure", "published measure")]
    found = [(sum(n.kind == kind for n in g.nodes.values()), name) for kind, name in kinds]
    page, drawing, style = (
        (GRAPH_PAGE / name).read_text(encoding="utf-8") for name in ("page.html", "graph.js", "graph.css")
    )
    slots = {
        "name": html.escape(g.name),
        "counts": ", ".join(f"{n} {name}{'' if n == 1 else 's'}" for n, name in found if n),
        "run_order": html.escape(g.run_order),
        "lint_count": f"{len(g.problems) or 'No'} lint problem{'' if len(g.problems) == 1 else 's'}",
        "problems": "".join(f"<li>{html.escape(p)}</li>" for p in g.problems) or "<li>none</li>",
        "mermaid": html.escape(to_mermaid(g)),
        "data": to_json(g).replace("<", "\\u003c"),  # so no text in it can end the script
        "drawing": drawing,
        "style": style,
    }
    return re.sub(r"\{\{(\w+)\}\}", lambda m: slots[m[1]], page)


FORMATS = {"mermaid": to_mermaid, "dot": to_dot, "json": to_json, "svg": to_svg, "html": to_html}
SUFFIX = {
    ".mmd": "mermaid",
    ".md": "mermaid",
    ".dot": "dot",
    ".gv": "dot",
    ".json": "json",
    ".svg": "svg",
    ".html": "html",
    ".htm": "html",
}
