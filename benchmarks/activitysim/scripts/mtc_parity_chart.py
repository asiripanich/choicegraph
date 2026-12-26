"""The docs' parity chart, drawn from results/mtc_full_parity.json.

python benchmarks/activitysim/scripts/mtc_parity_chart.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from xml.sax.saxutils import escape

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "docs"))
from _look import FONT, token

W = 720


def _svg(path: Path, h: float, body: list[str]) -> None:
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {h}" width="{W}" height="{h}" '
        f'font-family="{FONT}" font-size="13" fill="{token("mid")}">'
    )
    paper = f'<rect width="{W}" height="{h}" rx="6" fill="{token("paper")}"/>'
    path.write_text("\n".join([head, paper, *body, "</svg>\n"]))


def _title(s: str) -> str:
    return f'<text class="cg-title" x="16" y="24">{escape(s)}</text>'


def _text(x: float, y: float, s: str, anchor: str = "start") -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{escape(s)}</text>'


def draw(path: Path) -> None:
    """Every MTC parity cell by how far its two means are apart, from mtc_full_parity.json."""
    models = json.loads((REPO / "benchmarks/activitysim/results/mtc_full_parity.json").read_text())["models"]
    top = max(m["cells"] for m in models.values())
    bands = [
        ("within 2 standard errors", token("rest-soft")),
        ("2 to 3", token("focus-soft")),
        ("over 3", token("focus")),
    ]
    body = [_title("ActivitySim parity: summaries compared in each model, 40 seeds a side")]
    for i, (name, fill) in enumerate(bands):
        body.append(f'<rect x="{16 + i * 220}" y="40" width="12" height="12" rx="2" fill="{fill}"/>')
        body.append(_text(34 + i * 220, 51, name))
    for i, (name, m) in enumerate(models.items()):
        y, x = 70 + i * 24, 390.0
        name = name.replace(" (frequency, destination, scheduling, mode)", "")
        body.append(_text(382, y + 13, name, "end"))
        counts = [m["cells"] - m["over_2_se"], m["over_2_se"] - m["over_3_se"], m["over_3_se"]]
        for n, (_, fill) in zip(counts, bands):
            if n:
                width = max(2.0, n / top * (W - 500))
                body.append(f'<rect x="{x:.1f}" y="{y + 2}" width="{width:.1f}" height="14" fill="{fill}"/>')
                x += width + 1
        off = m["over_2_se"]
        body.append(_text(x + 6, y + 13, f"{m['cells']}" + (f" ({off} over 2)" if off else "")))
    _svg(path, 82 + len(models) * 24, body)


if __name__ == "__main__":
    draw(REPO / "docs/_static/performance/parity.svg")
