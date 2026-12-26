"""Small helpers for the pictures of the docs: those drawn from printed output (docs/_explain_figures.py,
docs/_compare_figures.py, docs/_study_figures.py), whose classes are those of docs/_static/showcase.css, and those that a page
names as an image, which `inline` puts into the page."""

from __future__ import annotations

import re
from html import escape
from pathlib import Path
from typing import Any

WIDE = 760


def figure(out: Path, name: str, drawn: str) -> None:
    """A picture as the page takes it in: with a border, and the colours of the theme."""
    (out / f"{name}.html").write_text(f'<div class="cg-figure">\n{drawn}</div>\n', encoding="utf-8")


def svg(height: float, label: str, body: list[str]) -> str:
    head = f'<svg class="cg-chart" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDE} {height:.0f}" role="img" aria-label="{escape(label)}">'
    return "\n".join([head, *body, "</svg>"]) + "\n"


def text(x: float, y: float, said: str, style: str = "cg-label", anchor: str = "start") -> str:
    return f'<text class="{style}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{escape(said)}</text>'


def bar(x0: float, x1: float, y: float, style: str, high: float = 18) -> str:
    left = min(x0, x1)
    return f'<rect class="{style}" x="{left:.1f}" y="{y:.1f}" width="{max(abs(x1 - x0), 1.5):.1f}" height="{high}" rx="2"/>'


def rule(x0: float, y0: float, x1: float, y1: float, style: str = "cg-grid") -> str:
    return f'<line class="{style}" x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}"/>'


def signed(v: float, digits: int = 2) -> str:
    return f"{v:+,.{digits}f}".replace("-", "−")


def inline(app: Any, doctree: Any, docname: str) -> None:
    """Put each SVG picture of a page into the page itself, with its description, so that it takes the letters and colours of
    docs/_static/style.css, in light and in dark. Sphinx calls this for every page (conf.py)."""
    from docutils import nodes  # here, because the scripts that draw figures run without Sphinx

    if app.builder.format != "html":
        return
    for image in list(doctree.findall(nodes.image)):
        path = Path(app.srcdir) / image["uri"]
        if path.suffix != ".svg" or "--cg-" not in (drawn := path.read_text(encoding="utf-8")):
            continue
        drawn = re.sub(r'(?<=id=")|(?<=url\(#)|(?<=href="#)', f"{path.stem}-", drawn)  # names of its own in the page
        said = f'<svg role="img" aria-label="{escape(image.get("alt", ""), quote=True)}" '
        drawn = (
            said
            + re.sub(r'^<svg |\s(role|aria-label|width|height)="[^"]*"', "", drawn[: drawn.index(">")])
            + drawn[drawn.index(">") :]
        )
        alone = isinstance(image.parent, nodes.paragraph) and len(image.parent) == 1
        figure = nodes.raw("", f'<div class="cg-figure">\n{drawn}</div>\n', format="html")
        (image.parent if alone else image).replace_self(figure)
