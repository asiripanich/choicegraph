"""Draw a SystemGraph: mermaid, dot, json, svg and the interactive html page."""

from __future__ import annotations

import html
import json
import re
from dataclasses import asdict
from pathlib import Path


from .graph import Edge, Node, SystemGraph


# ===================================================================== text formats
def to_json(g: SystemGraph) -> str:
    return json.dumps(
        {
            "name": g.name,
            "run_order": g.run_order,
            "packages": g.packages_in_order,
            "nodes": [asdict(n) for n in g.nodes.values()],
            "edges": [asdict(e) for e in g.edges],
            "depends": [asdict(d) for d in g.depends],
            "problems": g.problems,
        },
        indent=1,
    )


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
        out += [node(n) for n in g.nodes.values() if n.package == pkg and n.kind in ("model", "python")]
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
        out += [node(n) for n in g.nodes.values() if n.package == pkg and n.kind in ("model", "python")]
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


# ===================================================================== SVG layout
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
    SW, SH, GAP = 236, 122, 34  # step box
    LANE_HEAD, PAD, CH = 26, 12, 34  # lane header, padding, channel below each lane
    LANE_H = LANE_HEAD + 8 + SH + PAD
    TOP = 70
    IN_X, IN_W, IN_H = 20, 200, 70  # inputs column
    in_lane = {n.id for n in g.nodes.values() if n.kind in ("model", "python")}
    # a skims line can also end at an entity (derived columns that read skims); its box says so instead
    feeds = [e for e in g.edges if e.kind in ("reads", "skims", "publishes") and in_lane & {e.src, e.dst}]
    LANE_X = IN_X + IN_W + 40 + 9 * max(len(feeds), 1)
    steps = {p: [n for n in g.nodes.values() if n.package == p and n.kind in ("model", "python")] for p in g.packages}
    n_max = max([len(v) for v in steps.values()] + [1])
    lane_w = 24 + n_max * (SW + GAP) - GAP + 24
    EW, EH, EGAP = 236, 66, 18
    ENT_X = LANE_X + lane_w + (130 if io else 60)
    pos: dict[str, tuple[float, float, float, float]] = {}
    lane_y: dict[str, float] = {}

    for k, p in enumerate(g.packages):
        y0: float = TOP + k * (LANE_H + CH)
        lane_y[p] = y0
        for j, n in enumerate(steps[p]):
            pos[n.id] = (LANE_X + 24 + j * (SW + GAP), y0 + LANE_HEAD + 8, SW, SH)
    lanes_bottom = TOP + len(g.packages) * (LANE_H + CH)

    ents = [n for n in g.nodes.values() if n.kind == "entity"]

    def touch(n: Node) -> float:  # entities sit level with the steps that use them, so lines cross less
        ys = [
            pos[e.src][1] if e.dst == n.id else pos[e.dst][1]
            for e in g.edges
            if n.id in (e.src, e.dst) and (e.src in pos or e.dst in pos)
        ]
        return sum(ys) / len(ys) if ys else 1e9

    ents.sort(key=touch)
    for j, n in enumerate(ents):
        pos[n.id] = (ENT_X, TOP + j * (EH + EGAP), EW, EH)

    # inputs sit level with the first lane that uses them
    ins = [n for n in g.nodes.values() if n.kind in ("measure", "skims")]

    def first_lane(n: Node) -> float:
        ys = [
            pos[e.dst if e.src == n.id else e.src][1]
            for e in feeds
            if n.id in (e.src, e.dst) and (e.dst if e.src == n.id else e.src) in pos
        ]
        return min(ys) if ys else lanes_bottom

    ins.sort(key=first_lane)
    y_free: float = TOP
    for n in ins:
        y = max(first_lane(n) - 8, y_free)
        pos[n.id] = (IN_X, y, IN_W, IN_H)
        y_free = y + IN_H + 16

    link_edges = [e for e in g.edges if e.kind == "link"]
    width = ENT_X + EW + 60 + 30 * max(len(link_edges), 1) + 30
    height = max(lanes_bottom, TOP + len(ents) * (EH + EGAP), y_free) + 80

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height:.0f}" '
        f'width="{width:.0f}" height="{height:.0f}" font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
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

    for k, p in enumerate(g.packages):
        y0 = lane_y[p]
        head = f"{k + 1}. {p}"
        desc = g.descriptions.get(p, "")
        out.append(f'<rect class="lane" x="{LANE_X}" y="{y0}" width="{lane_w}" height="{LANE_H}" rx="8"/>')
        out.append(f'<text x="{LANE_X + 12}" y="{y0 + 18}" class="t">{html.escape(head)}</text>')
        if desc:
            dx = LANE_X + 12 + _BOLD * len(head) + 14
            out.append(
                f'<text x="{dx:.0f}" y="{y0 + 18}" class="d">'
                f"{html.escape(_fit(desc, LANE_X + lane_w - 12 - dx))}</text>"
            )

    def anchor(nid: str, side: str, k: int = 0, n: int = 1):
        x, y, w, h = pos[nid]
        f = (k + 1) / (n + 1)
        return {"l": (x, y + h * f), "r": (x + w, y + h * f), "t": (x + w * f, y), "b": (x + w * f, y + h)}[side]

    def path(d: str, kind: str, dashed: bool, label: str = "", opacity: float = 0.85):
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        out.append(
            f'<path d="{d}" fill="none" stroke="{_EDGE[kind]}" stroke-width="1.3" opacity="{opacity}"{dash} '
            f'marker-end="url(#a-{kind})"><title>{html.escape(kind + (": " + label if label else ""))}</title></path>'
        )

    def curve(p, q, kind, dashed, label="", bend=0.5):
        (x1, y1), (x2, y2) = p, q
        dx = max(abs(x2 - x1) * bend, 40)
        s1 = 1 if x2 >= x1 else -1
        path(
            f"M{x1:.1f},{y1:.1f} C{x1 + s1 * dx:.1f},{y1:.1f} {x2 - s1 * dx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}",
            kind,
            dashed,
            label,
            0.7,
        )

    def elbow(points, kind, label=""):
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
        path(" ".join(d), kind, False, label)

    # inputs: from the step's bottom down into the channel below its lane, left to
    # the gutter beside the inputs, then along to the input; one track per line
    by_lane: dict[str, int] = {}
    gutter = 0
    for e in sorted(feeds, key=lambda e: pos.get(e.dst if e.kind != "publishes" else e.src, (0, 0))[0], reverse=True):
        step, inp = (e.src, e.dst) if e.kind == "publishes" else (e.dst, e.src)
        if step not in pos or inp not in pos:
            continue
        pkg = g.nodes[step].package
        assert pkg is not None
        t = by_lane.get(pkg, 0)
        by_lane[pkg] = t + 1
        sx, sy, sw, sh = pos[step]
        x0 = sx + sw * (0.3 + 0.12 * (t % 4))
        cy = lane_y[pkg] + LANE_H + 10 + 6 * t
        gx = LANE_X - 18 - 9 * gutter
        gutter += 1
        ix, iy, iw, ih = pos[inp]
        ty = iy + ih * (0.3 + 0.13 * (gutter % 4))
        pts = [(x0, sy + sh), (x0, cy), (gx, cy), (gx, ty), (ix + iw, ty)]
        elbow(pts if e.kind == "publishes" else pts[::-1], e.kind, e.label)

    for e in g.edges:
        if e.kind == "next":
            (x1, y1), (x2, y2) = anchor(e.src, "r"), anchor(e.dst, "l")
            path(f"M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}", "next", False)

    if io:  # steps to entities, spread along the entity's left side
        per_ent: dict[str, list[Edge]] = {}
        for e in g.edges:
            if e.kind in ("chooser", "uses", "alternatives", "writes") and e.src in pos and e.dst in pos:
                per_ent.setdefault(e.src if e.kind in ("chooser", "uses") else e.dst, []).append(e)
        for ent, es in per_ent.items():
            es.sort(key=lambda e: pos[e.dst if e.kind in ("chooser", "uses") else e.src][1])
            for k, e in enumerate(es):
                if e.kind in ("chooser", "uses"):
                    curve(anchor(ent, "l", k, len(es)), anchor(e.dst, "r", 0, 3), e.kind, False, e.label)
                else:
                    slot = 1 if e.kind == "alternatives" else 2
                    curve(anchor(e.src, "r", slot, 3), anchor(ent, "l", k, len(es)), e.kind, e.dashed, e.label)

    # links between entities: arcs on the right of the entity column
    # short links inside, long ones outside, so arcs nest instead of crossing;
    # each label sits just outside its own arc
    link_edges.sort(key=lambda e: abs(pos[e.src][1] - pos[e.dst][1]))
    ends: dict[str, int] = {}
    for k, e in enumerate(link_edges):
        (x1, y1), (x2, y2) = anchor(e.src, "r"), anchor(e.dst, "r")
        y1 += 7 * ends.get(e.src, 0) - 10
        y2 += 7 * ends.get(e.dst, 0) - 10
        ends[e.src], ends[e.dst] = ends.get(e.src, 0) + 1, ends.get(e.dst, 0) + 1
        reach = 34 + 30 * k
        bx = x1 + reach / 0.75
        dash = ' stroke-dasharray="5 4"' if e.dashed else ""
        out.append(
            f'<path d="M{x1:.1f},{y1:.1f} C{bx:.1f},{y1:.1f} {bx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}" fill="none" '
            f'stroke="{_EDGE["link"]}" stroke-width="1.3"{dash} marker-end="url(#a-link)">'
            f"<title>{html.escape(e.label)}</title></path>"
        )
        lx, my = x1 + reach + 13, (y1 + y2) / 2
        out.append(
            f'<text x="{lx:.1f}" y="{my:.1f}" class="el" fill="{_EDGE["link"]}" '
            f'transform="rotate(-90 {lx:.1f} {my:.1f})" text-anchor="middle">{html.escape(e.label)}</text>'
        )

    writes: dict[str, list[str]] = {}
    for e in g.edges:
        if e.kind == "writes" and e.dst in g.nodes:
            writes.setdefault(e.src, [])
            if g.nodes[e.dst].label not in writes[e.src]:
                writes[e.src].append(g.nodes[e.dst].label)
    for n in g.nodes.values():
        if n.id not in pos:
            continue
        x, y, w, h = pos[n.id]
        fill, stroke = _COLOURS[n.kind]
        rx = 14 if n.kind == "model" else 6
        detail = list(n.detail)
        if n.id in writes:
            detail.append("writes " + ", ".join(writes[n.id]))
        tip = html.escape("\n".join([n.label] + detail))
        out.append(
            f'<g><title>{tip}</title><rect class="box" x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>'
        )
        title = f"{n.order}. {n.label}" if n.order else n.label
        out.append(f'<text x="{x + 10}" y="{y + 18}" class="t">{html.escape(_fit(title, w - 16))}</text>')
        most = 7 if n.kind in ("model", "python") else 3
        for j, d in enumerate(_wrap(detail, w - 18, most)):
            out.append(
                f'<text x="{x + 10}" y="{y + 34 + 13 * j}" class="d" xml:space="preserve">{html.escape(d)}</text>'
            )
        out.append("</g>")

    # legend
    ly = height - 34
    items = (
        [("chooser", "chooses", False), ("uses", "step reads", False), ("alternatives", "from", False)]
        + [("writes", "writes", True)]
        if io
        else []
    )
    items += [
        ("reads", "reads / publishes", False),
        ("next", "next step", False),
        ("link", "link", False),
    ]
    x = 20
    for kind, text, dashed in items:
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        out.append(
            f'<path d="M{x},{ly} L{x + 30},{ly}" stroke="{_EDGE[kind]}" stroke-width="1.5"{dash} '
            f'marker-end="url(#a-{kind})"/>'
        )
        out.append(f'<text x="{x + 38}" y="{ly + 4}" class="d">{text}</text>')
        x += 50 + _CHAR * len(text) + 20
    for kind, text in (("model", "model"), ("python", "python step"), ("entity", "entity"), ("measure", "measure")):
        fill, stroke = _COLOURS[kind]
        out.append(
            f'<rect class="box" x="{x}" y="{ly - 8}" width="16" height="16" rx="3" fill="{fill}" stroke="{stroke}"/>'
        )
        out.append(f'<text x="{x + 22}" y="{ly + 4}" class="d">{text}</text>')
        x += 40 + _CHAR * len(text)
    if not io:
        out.append(
            f'<text x="{x + 10}" y="{ly + 4}" class="d">Boxes list what each step chooses, reads and writes; '
            f"--io draws those lines too.</text>"
        )
    out.append("</svg>")
    return "\n".join(out) + "\n"


_PAGE = Path(__file__).parent / "graph_page"


def to_html(g: SystemGraph) -> str:
    """One self-contained page to explore: stages that open into steps, what each step
    reads from and feeds, the problems lint found and the Mermaid text (GitHub renders
    it in a ```mermaid block)."""
    kinds = [("entity", "table"), ("model", "model"), ("python", "python step"), ("measure", "published measure")]
    found = [(sum(n.kind == kind for n in g.nodes.values()), name) for kind, name in kinds]
    read = {name: (_PAGE / name).read_text(encoding="utf-8") for name in ("page.html", "page.js", "vis-network.min.js")}
    slots = {
        "name": html.escape(g.name),
        "counts": ", ".join(f"{n} {name}{'' if n == 1 else 's'}" for n, name in found if n),
        "run_order": html.escape(g.run_order),
        "lint_count": f"{len(g.problems) or 'No'} lint problem{'' if len(g.problems) == 1 else 's'}",
        "problems": "".join(f"<li>{html.escape(p)}</li>" for p in g.problems) or "<li>none</li>",
        "mermaid": html.escape(to_mermaid(g)),
        "data": to_json(g).replace("<", "\\u003c"),  # so no text in it can end the script
        "vis": read["vis-network.min.js"].replace("//# sourceMappingURL=vis-network.min.js.map", ""),
        "page": read["page.js"],
    }
    return re.sub(r"\{\{(\w+)\}\}", lambda m: slots[m[1]], read["page.html"])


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
