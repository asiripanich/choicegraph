"""The chart in a note of the AI chat (static/chat-figure.js draws it): the numbers that the AI gives as bars, or the parts of the
utility of a choice that choicegraph told of. The charts of results, who_gains and what_did_what are drawn as they are."""

from __future__ import annotations

import math
from collections.abc import Mapping

from ..errors import SpecError

MOST = 20  # bars that an AI may give
LABEL = 60  # characters beside one bar
PARTS = 8  # of a utility that have a bar of their own, those that weigh most


def bars(given: Mapping[str, float]) -> dict:
    """Numbers of the AI itself, which the note says."""
    if len(given) > MOST:
        raise SpecError(f"a note has room for {MOST} bars, and these are {len(given)}: give those that matter most")
    if bad := [name for name, x in given.items() if not math.isfinite(x)]:
        raise SpecError(f"a bar needs a number, and {bad[0][:LABEL]!r} has none")
    rows = [_bar(name.strip()[:LABEL], x, f"{x:,.6g}") for name, x in given.items()]
    return {"by": "ai", "parts": [{"title": "", "kind": "bars", "rows": rows}]}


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
