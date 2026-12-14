"""The docs' parity chart, drawn from results/mtc_full_parity.json.

python benchmarks/activitysim/scripts/mtc_parity_chart.py
"""

from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import escape

REPO = Path(__file__).resolve().parents[3]
W = 720


def _svg(path: Path, h: float, body: list[str]) -> None:
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {h}" width="{W}" height="{h}" '
        'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif" font-size="13" fill="#444">'
    )
    path.write_text("\n".join([head, f'<rect width="{W}" height="{h}" rx="6" fill="#fff"/>', *body, "</svg>\n"]))


def _text(x: float, y: float, s: str, anchor: str = "start", weight: int = 400) -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-weight="{weight}">{escape(s)}</text>'


def draw(path: Path) -> None:
    """Every MTC parity cell by how far its two means are apart, from mtc_full_parity.json."""
    models = json.loads((REPO / "benchmarks/activitysim/results/mtc_full_parity.json").read_text())["models"]
    top = max(m["cells"] for m in models.values())
    bands = [("within 2 standard errors", "#9aa4b2"), ("2 to 3", "#f2a600"), ("over 3", "#d92d20")]
    body = [_text(16, 24, "ActivitySim parity: summaries compared in each model, 40 seeds a side", weight=600)]
    for i, (name, colour) in enumerate(bands):
        body.append(f'<rect x="{16 + i * 220}" y="40" width="12" height="12" rx="2" fill="{colour}"/>')
        body.append(_text(34 + i * 220, 51, name))
    for i, (name, m) in enumerate(models.items()):
        y, x = 70 + i * 24, 390.0
        name = name.replace(" (frequency, destination, scheduling, mode)", "")
        body.append(_text(382, y + 13, name, "end"))
        counts = [m["cells"] - m["over_2_se"], m["over_2_se"] - m["over_3_se"], m["over_3_se"]]
        for n, (_, colour) in zip(counts, bands):
            if n:
                width = max(2.0, n / top * (W - 500))
                body.append(f'<rect x="{x:.1f}" y="{y + 2}" width="{width:.1f}" height="14" fill="{colour}"/>')
                x += width + 1
        off = m["over_2_se"]
        body.append(_text(x + 6, y + 13, f"{m['cells']}" + (f" ({off} over 2)" if off else "")))
    _svg(path, 82 + len(models) * 24, body)


if __name__ == "__main__":
    draw(REPO / "docs/_static/performance/parity.svg")
