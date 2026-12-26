"""The colours of these docs for a script that draws a figure, read from _static/style.css, where their meaning is told.

`token("focus")` is `var(--cg-focus, #6d28e8)`: light or dark with the page, and the light one where the picture stands alone.
"""

from __future__ import annotations

import re
from pathlib import Path

FONT = "Inter, system-ui, sans-serif"
_light = (Path(__file__).parent / "_static/style.css").read_text(encoding="utf-8").split("@media")[0]
_VALUES = dict(re.findall(r"--cg-([\w-]+): (#[0-9a-f]{6});", _light))


def token(name: str) -> str:
    return f"var(--cg-{name}, {_VALUES[name]})"
