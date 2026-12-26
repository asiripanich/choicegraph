"""The docs' run time and memory charts, drawn from results/mtc_time_memory.json.

python benchmarks/activitysim/scripts/mtc_time_memory_chart.py
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from mtc_parity_chart import REPO, W, _svg, _text, _title, token

NAMES = {
    "choicegraph": ("choicegraph", token("focus")),
    "activitysim": ("ActivitySim", token("rest")),
    "activitysim_sharrow": ("ActivitySim with sharrow", token("rest-soft")),
}
DASH = {"ActivitySim with sharrow": ' stroke-dasharray="4 3"'}  # the two greys are told apart by more than their shade


def totals(path: Path, setups: dict, metric: str, unit: str, places: int, title: str) -> None:
    top = max(s[metric]["max"] for s in setups.values())

    def x(v: float) -> float:
        return 230 + v / top * (W - 310)

    body = [_title(title)]
    for i, (key, (name, fill)) in enumerate(NAMES.items()):
        d, y = setups[key][metric], 40 + i * 30
        body += [
            _text(222, y + 15, name, "end"),
            f'<rect x="230" y="{y + 3}" width="{x(d["med"]) - 230:.1f}" height="17" rx="3" fill="{fill}"/>',
            f'<path d="M{x(d["min"]):.1f} {y + 11.5}H{x(d["max"]):.1f}" stroke="{token("ink")}" stroke-width="1.5"/>',
            _text(x(d["max"]) + 7, y + 16, f"{d['med']:.{places}f} {unit}"),
        ]
    _svg(path, 52 + len(NAMES) * 30, body)


def memory(path: Path, setups: dict) -> None:
    # The last sample can be taken as the process exits, and reads 0.
    samples = {k: [s for s in setups[k]["memory_gb_over_median_run"] if s[1] > 0] for k in NAMES}
    seconds = max(s[-1][0] for s in samples.values())
    top = math.ceil(max(gb for s in samples.values() for _, gb in s))
    h, left, head, foot = 340, 60, 62, 34

    def x(v: float) -> float:
        return left + v / seconds * (W - left - 16)

    def y(v: float) -> float:
        return head + (1 - v / top) * (h - head - foot)

    body = [_title("Resident memory over one run (GB)")]
    for i, (name, fill) in enumerate(NAMES.values()):
        body.append(f'<path d="M{16 + i * 210} 46h22" stroke="{fill}" stroke-width="3"{DASH.get(name, "")}/>')
        body.append(_text(46 + i * 210, 50, name))
    for g in range(top + 1):
        body.append(f'<path d="M{left} {y(g):.1f}H{W - 16}" stroke="{token("line")}"/>')
        body.append(_text(left - 8, y(g) + 4, str(g), "end"))
    body += [_text(x(g), h - 12, f"{g} s", "middle") for g in range(0, int(seconds) + 1, 20)]
    for key, (name, fill) in NAMES.items():
        line = "L".join(f"{x(t):.1f} {y(gb):.1f}" for t, gb in samples[key])
        body.append(f'<path d="M{line}" fill="none" stroke="{fill}" stroke-width="1.5"{DASH.get(name, "")}/>')
    _svg(path, h, body)


def stages(path: Path, setups: dict) -> None:
    names = list(setups["choicegraph"]["stage_s"])
    top = max(v for s in setups.values() for v in s["stage_s"].values())
    row, head = len(NAMES) * 14 + 12, 70
    body = [_title("Seconds by model stage")]
    for i, (name, fill) in enumerate(NAMES.values()):
        body.append(f'<rect x="{16 + i * 210}" y="40" width="12" height="12" rx="2" fill="{fill}"/>')
        body.append(_text(34 + i * 210, 51, name))
    for i, stage in enumerate(names):
        body.append(_text(232, head + i * row + row / 2, stage, "end"))
        for j, (key, (_, fill)) in enumerate(NAMES.items()):
            v, y = setups[key]["stage_s"][stage], head + i * row + 4 + j * 14
            width = v / top * (W - 300)
            body.append(f'<rect x="240" y="{y}" width="{max(1, width):.1f}" height="12" rx="2" fill="{fill}"/>')
            body.append(f'<text x="{246 + width:.1f}" y="{y + 10}" font-size="11">{v:.1f}</text>')
    _svg(path, head + len(names) * row + 12, body)


def main() -> None:
    setups = json.loads((REPO / "benchmarks/activitysim/results/mtc_time_memory.json").read_text())["setups"]
    out = REPO / "docs/_static/performance"
    totals(out / "total-time.svg", setups, "wall_s", "s", 1, "Total run time, whole process")
    totals(out / "peak-memory.svg", setups, "peak_rss_gb", "GB", 2, "Peak resident memory")
    memory(out / "memory-over-time.svg", setups)
    stages(out / "time-by-stage.svg", setups)


if __name__ == "__main__":
    main()
