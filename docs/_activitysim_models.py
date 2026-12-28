"""The figures and the table of docs/activitysim-models.md, one row for each model, and the figure at the top of each model's own
page (docs/activitysim-models/). They are drawn from docs/activitysim_models_output/, which docs/capture_activitysim_model.py
makes. docs/_showcase.py calls `draw`."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from _svg import WIDE, bar, figure, rule, svg, text  # beside this file

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "activitysim"))
from build import MODELS

KINDS = {  # the class of its colour, its name
    "car": ("cg-f1", "by car"),
    "transit": ("cg-f2", "by transit"),
    "foot": ("cg-f-rest", "on foot or by bike"),
    "other": ("cg-within", "taxi, ride hail or school bus"),
}
FEWEST = 0.005  # a mode with less of the trips has no bar of its own


def draw(docs: Path, out: Path) -> None:
    facts = {
        name: json.loads((docs / "activitysim_models_output" / f"{name}.json").read_text(encoding="utf-8"))
        for name in MODELS
    }
    figure(out, "asim-models", _all(facts))
    for name, said in facts.items():
        figure(out, f"asim-model-{name}", _one(name, said))
    (out / "asim-models.md").write_text(_table(docs, facts), encoding="utf-8")


def _shares(said: dict[str, Any]) -> dict[str, float]:
    return {kind: sum(m["trips"] for m in said["modes"] if m["kind"] == kind) / said["trips"] for kind in KINDS}


def _zones(said: dict[str, Any]) -> str:
    small, large = said["zones"], said["large_zones"]
    return f"{small:,} small in {large:,} large" if large else f"{small:,}"


def _table(docs: Path, facts: dict[str, dict[str, Any]]) -> str:
    """The table, and the menu under the page. A model links to its page once the page is there."""
    there = [name for name in MODELS if (docs / "activitysim-models" / f"{name}.md").exists()]
    rows = [
        "| `NAME` | Model | Place | Zones | Households | Steps | Seconds |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for name, model in MODELS.items():
        said = facts[name]
        title = f"[{model.title}](/activitysim-models/{name}.md)" if name in there else model.title
        rows.append(
            f"| `{name}` | {title} | {model.place} | {_zones(said)} | {said['households']:,} | {said['steps']} "
            f"| {said['seconds']:.0f} |"
        )
    menu = [f"{MODELS[name].title} <activitysim-models/{name}>" for name in there]
    if menu:
        rows += ["", "```{toctree}", ":hidden:", "", *menu, "```"]
    return "\n".join(rows) + "\n"


def _all(facts: dict[str, dict[str, Any]]) -> str:
    body = [text(10, 20, "How people travel in each model", "cg-title")]
    at = 10.0
    for style, name in KINDS.values():
        body += [f'<rect class="{style}" x="{at:.0f}" y="34" width="12" height="12" rx="2"/>', text(at + 18, 45, name)]
        at += 44 + 6.6 * len(name)
    left, wide, y = 196.0, WIDE - 206.0, 64.0
    told = []
    for name, model in MODELS.items():
        body += [
            text(10, y + 11, model.title, "cg-name"),
            text(10, y + 27, model.place, "cg-value"),
        ]
        x, shares = left, _shares(facts[name])
        for kind, share in shares.items():
            if not share:
                continue
            style, said = KINDS[kind]
            body.append(
                f'<rect class="{style}" x="{x:.1f}" y="{y:.1f}" width="{share * wide:.1f}" height="16">'
                f"<title>{model.title}, {said}: {share:.1%}</title></rect>"
            )
            if share >= 0.05:
                body.append(text(x, y + 31, f"{share:.0%}", "cg-value"))
            x += share * wide
        told.append(f"{model.title}: " + ", ".join(f"{v:.0%} {KINDS[k][1]}" for k, v in shares.items()))
        y += 46
    return svg(y, "Share of the trips in each model. " + ". ".join(told) + ".", body)


def _one(name: str, said: dict[str, Any]) -> str:
    model, body = MODELS[name], []
    body.append(
        text(10, 20, f"{model.title}, {model.place}: 2,000 households in {said['seconds']:.0f} seconds", "cg-title")
    )
    tiles = (
        (f"{said['zones']:,}", f"small zones in {said['large_zones']:,} large" if said["large_zones"] else "zones"),
        (f"{said['households']:,}", "households in the data"),
        (f"{said['steps']}", "steps in a run"),
        (f"{said['trips']:,}", "trips made"),
        (f"{said['peak_gb']:.1f} GB", "of memory at most"),
    )
    step = (WIDE - 20) / len(tiles)
    for i, (number, what) in enumerate(tiles):
        body += [text(10 + i * step, 56, number, "cg-title"), text(10 + i * step, 73, what, "cg-value")]
    body += [rule(10, 90, WIDE - 10, 90), text(10, 116, "Its trips by mode", "cg-title")]
    at = 160.0
    kinds = {m["kind"] for m in said["modes"] if m["trips"] / said["trips"] >= FEWEST}
    for kind, (style, what) in KINDS.items():
        if kind in kinds:
            body += [
                f'<rect class="{style}" x="{at:.0f}" y="105" width="12" height="12" rx="2"/>',
                text(at + 18, 116, what),
            ]
            at += 44 + 6.6 * len(what)
    left, y = 160.0, 132.0
    shown = [m for m in said["modes"] if m["trips"] / said["trips"] >= FEWEST]
    most = max(m["trips"] for m in shown)
    for m in shown:
        end = left + m["trips"] / most * (WIDE - left - 70)
        body += [
            text(left - 10, y + 13, m["mode"], "cg-label", "end"),
            bar(left, end, y, KINDS[m["kind"]][0], 16),
            text(end + 8, y + 13, f"{m['trips'] / said['trips']:.1%}", "cg-value"),
        ]
        y += 24
    rest = [m for m in said["modes"] if m not in shown]
    if rest:
        share = sum(m["trips"] for m in rest) / said["trips"]
        others = f"{len(rest)} more modes have" if len(rest) > 1 else f"{rest[0]['mode']} has"
        body.append(text(left, y + 12, f"{others} {share:.1%} of the trips", "cg-value"))
        y += 24
    told = ", ".join(f"{m['mode']} {m['trips'] / said['trips']:.1%}" for m in shown)
    label = f"{model.title}: " + ", ".join(f"{number} {what}" for number, what in tiles) + f". Trips by mode: {told}."
    return svg(y + 4, label, body)
