"""The colours of these docs for a script that draws a figure, read from _static/style.css, where their meaning is told.

`token("focus")` is `var(--cg-focus, #6d28e8)`: light or dark with the page, and the light one where the picture stands alone.
"""

from __future__ import annotations

import re
from pathlib import Path

FONT = "Inter, system-ui, sans-serif"
_CSS = (Path(__file__).parent / "_static/style.css").read_text(encoding="utf-8")


def _colours(css: str) -> dict[str, str]:
    return dict(re.findall(r"--cg-([\w-]+): (#[0-9a-f]{6});", css))


_VALUES, _DARK = _colours(_CSS.split("@media")[0]), _colours(_CSS.split('body[data-theme="dark"]')[1])


def token(name: str) -> str:
    return f"var(--cg-{name}, {_VALUES[name]})"


def alone(svg: str, dark: bool = False) -> str:
    """A picture for a page without style.css, such as the README: its colours written out, light or dark."""
    values = _DARK if dark else _VALUES
    return re.sub(r"var\(--cg-([\w-]+), #[0-9a-f]{6}\)", lambda m: values[m[1]], svg)


def over(label: str, wide: float = 4, paper: str = "") -> str:
    """A <text> that stays readable over lines: its outline in the colour of the page, and the text itself on top.

    Two texts, not one with paint-order="stroke": Safari draws such a text letter by letter, so the outline of each letter
    covers a part of the one before it.
    """
    paper = paper or token("paper")
    style = f"fill: {paper}; stroke: {paper}; stroke-width: {wide:g}px; stroke-linejoin: round"
    return label.replace("<text ", f'<text aria-hidden="true" style="{style}" ', 1) + label
