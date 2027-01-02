"""The chart in a note of the AI chat (static/chat-figure.js draws it): the numbers that the AI gives as bars, or the parts of the
utility of a choice that choicegraph told of. The charts of results, who_gains and what_did_what are drawn as they are."""

from __future__ import annotations

import math
from collections.abc import Mapping

import polars as pl

from ..errors import SpecError
from ..ui.plain_names import plain_name
from . import privacy_limits

MOST = 20  # bars that an AI may give
LABEL = 60  # characters beside one bar
GROUPS = 6  # of a survey beside the model that are drawn
PARTS = 8  # of a utility that have a bar of their own, those that weigh most


def bars(given: Mapping[str, float]) -> dict:
    """Numbers of the AI itself, which the note says."""
    if len(given) > MOST:
        raise SpecError(f"a note has room for {MOST} bars, and these are {len(given)}: give those that matter most")
    if bad := [name for name, x in given.items() if not math.isfinite(x)]:
        raise SpecError(f"a bar needs a number, and {bad[0][:LABEL]!r} has none")
    rows = [_bar(name.strip()[:LABEL], x, f"{x:,.6g}") for name, x in given.items()]
    return {"by": "ai", "parts": [{"title": "", "kind": "bars", "rows": rows}]}


def beside(rows: pl.DataFrame, title: str, everyone: pl.DataFrame | None = None, left: bool = False) -> dict | None:
    """How far the model is from a survey (before_fitting.look), for each group and choice: a dot for the gap in percentage points,
    hollow where chance could make it. Of many groups the furthest apart, after everyone. left: some shares are not in rows, to protect
    privacy, which the chart then says."""
    groups = [(str(name), its) for (name,), its in rows.group_by(["group"], maintain_order=True)]
    far = sorted(groups, key=lambda g: max(map(abs, g[1]["gap"].to_list()), default=0.0), reverse=True)[:GROUPS]
    drawn = [(name, its) for name, its in groups if any(name == other for other, _ in far)]
    if everyone is not None and everyone.height:
        drawn.insert(0, ("Everyone", everyone))
    parts = [
        {
            "title": name if len(drawn) > 1 else "",
            "kind": "changes",
            "rows": [
                {
                    "label": plain_name(r["choice"]),
                    "x": 100 * r["gap"],
                    "by": _points(100 * r["gap"]),
                    "clear": bool(r["clear"]),
                }
                for r in its.head(MOST).iter_rows(named=True)
            ],
        }
        for name, its in drawn
    ]
    about = "The model less the survey, in percentage points. Right of the line the model has more than people chose"
    return (
        {
            "title": title,
            "about": about,
            "together": True,
            "parts": parts,
            "note": privacy_limits.LEFT_OUT if left else "",
        }
        if parts
        else None
    )


def _points(x: float) -> str:
    return f"{x:+.1f}".replace("-", "\u2212")


def parts_of_utility(c: Mapping, its: Mapping) -> dict | None:
    """What adds to the utility of the option that was chosen, and of the likeliest other one. None where it can't be worked out again."""
    options = its["options"]
    if options is None:
        return None
    took, chances = options["took"], options["chance"]
    others = [k for k in range(len(chances)) if k != took and options["utility"][k] is not None]
    other = max(others, key=lambda k: chances[k] or 0, default=None)
    shown = [k for k in (took, other) if k is not None and options["utility"][k] is not None]
    parts = [_option(options, k, "chosen" if k == took else "the likeliest other one") for k in shown]
    about = "What adds to the utility of an option, and what takes from it"
    return {"title": f"{c['model']}: {c['took']}", "about": about, "parts": parts} if parts else None


def _option(options: Mapping, k: int, what: str) -> dict:
    adds = sorted(((p["says"], p["adds"][k]) for p in options["parts"] if p["adds"][k]), key=lambda a: -abs(a[1]))
    rows = [_bar(says, x) for says, x in adds[:PARTS]]
    if rest := adds[PARTS:]:
        rows.append(_bar(f"{len(rest)} smaller parts", sum(x for _, x in rest)))
    total = options["utility"][k]
    rows.append({**_bar("Utility", total), "apart": True})
    if options["draw"] is not None and options["draw"][k] is not None:
        draw = options["draw"][k]
        rows += [_bar("Random draw", draw), {**_bar("Together", total + draw), "apart": True}]
    return {
        "title": f"{options['says'][k]}, {what} ({options['chance'][k] or 0:.1%})",
        "kind": "bars",
        "rows": rows,
    }


def _bar(label: str, x: float, now: str = "") -> dict:
    return {"label": label, "x": x, "now": (now or f"{x:+.2f}").replace("-", "\u2212")}
