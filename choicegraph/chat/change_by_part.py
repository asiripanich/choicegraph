"""Which change did what, for an AI chat: the numbers of `compare --parts`, which the Results screen of the app has too (ui.change_by_part).

A scenario that changes several things takes more runs of its own to tell apart (core.change_by_part). The first question about one starts them,
as `run_scenario` starts a run (answers.Chat.what_did_what), and this module says what came out of them.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ..core.change_by_part import CONVENTION
from ..core.settings.scenario_parts import TOGETHER, WHOLE
from ..errors import SpecError
from . import privacy_limits, results

HEADS = 3  # totals of the chart
MOST = 8  # rows beyond the totals, of those that all together changed most
DRAWN = 2  # of them in the chart


def told(answer: Mapping, table: str = "") -> results.Told:
    """The view of ui.change_by_part as the chat reads it, and as chart.html draws it."""
    view, run, base = answer["view"], answer["run"], answer["base"]
    panels = [p for p in (*view["heads"], *view["panels"]) if not results._private(p) and not results._unknown(p)]
    columns = [WHOLE, *answer["parts"], TOGETHER]
    out = [f"Effect of each change: {run} beside {base}."]
    parts = {name: [x["says"] for x in answer["lines"] if x["part"] == name] for name in answer["parts"]}
    out += [f"- the part {name} is {'; '.join(says)}" for name, says in parts.items()]
    out.append(
        f"Under each number: what {WHOLE} changes, then the share of each part in that. The range after a change holds the average change "
        "of many runs 95 times in 100."
    )
    if table:
        shown = next((p for p in panels if table in (p["name"], p["step"])), None)
        if shown is None:
            raise SpecError(f"no table {table!r}: {', '.join(p['name'] for p in panels)}")
        picked = [(shown, r) for r in shown["alternatives"] if not results._few(shown, r, WHOLE)][: results.ROWS]
        totals: list = []
        left = any(results._few(shown, r, WHOLE) for r in shown["alternatives"])
    else:
        totals = [
            (p, r) for p in view["heads"] if p in panels for r in p["alternatives"] if not results._few(p, r, WHOLE)
        ]
        picked = results._most(panels, WHOLE)[:MOST]
        left = results._hidden_change(panels, WHOLE) or any(
            results._few(p, r, WHOLE) for p in view["heads"] if p in panels for r in p["alternatives"]
        )
    drawn = []
    for title, rows in (("", picked),) if table else (("Totals", totals), ("What changed most", picked)):
        if title:
            out += ["", title]
        for panel, row in rows:
            out.append(f"- {_label(panel, row, title)}: {results._number_of(panel, row, WHOLE).said}")
            out += [
                f"    of which {name}: {_share(panel, row, name)[0]}" for name in columns[1:] if name in row["values"]
            ]
    if not table:
        out += ["", f"Tables: {', '.join(p['name'] for p in view['panels'] if p in panels)}"]
    if left:
        out.append(f"{privacy_limits.LEFT_OUT} Tell the person.")
    out.append(f"About the shares: {CONVENTION}.")
    for panel, row in picked[:DRAWN] if table else [*_clear(totals), *_models(picked)]:
        if row["values"].get(WHOLE) == row["values"].get(""):
            continue  # bars of nothing
        lines = []
        for name in columns:
            if name in row["values"]:
                lines.append(
                    {"label": "All together" if name == WHOLE else name, "cells": [], **_share(panel, row, name)[1]}
                )
        if len(lines) > 1:
            lines[1]["apart"] = True
        drawn.append(
            {
                "title": _label(panel, row, "Totals" if (panel, row) in totals else ""),
                "kind": "changes",
                "heads": ["", "Change, in points" if panel["value"] == "share" else "Change"],
                "rows": lines,
            }
        )
    about = "What the changes did all together, and the share of each in that"
    chart = {"title": f"Effect of each change: {run} beside {base}", "about": about, "parts": drawn}
    if left:
        chart["note"] = privacy_limits.LEFT_OUT
    return results.Told("\n".join(out), chart)


def _clear(totals: Sequence[tuple[Mapping, Mapping]]) -> list[tuple[Mapping, Mapping]]:
    """The totals of the chart: those that changed for sure, one of those that changed by the same share, such as miles and miles
    for each person."""
    found: dict[str, tuple[Mapping, Mapping]] = {}
    for panel, row in totals:
        was, now = row["values"].get(""), row["values"].get(WHOLE)
        if (row["changes"].get(WHOLE) or {}).get("clear") and was and now is not None:
            found.setdefault(f"{(now - was) / abs(was):.4f}", (panel, row))
    return list(found.values())[:HEADS]


def _models(rows: Sequence[tuple[Mapping, Mapping]]) -> list[tuple[Mapping, Mapping]]:
    """The rows of the chart beside the totals: of the models where they have any, as a summary's names are long, and one of
    those whose numbers are the same."""
    found: dict[tuple, tuple[Mapping, Mapping]] = {}
    for panel, row in [x for x in rows if x[0]["step"]] or rows:
        found.setdefault((row["values"].get(""), row["values"].get(WHOLE)), (panel, row))
    return list(found.values())[:DRAWN]


def _label(panel: Mapping, row: Mapping, under: str) -> str:
    if under == "Totals" and len(panel["alternatives"]) == 1:
        return results._title(panel)
    name = results._name(panel, row) or results._title(panel)
    of = results.plain_name(panel["step"]) if panel["step"] else results._title(panel)
    return f"{of}, {name}" if name != of else of


def _share(panel: Mapping, row: Mapping, column: str) -> tuple[str, dict]:
    """The change of one column as words, and as chart.html draws it: a number, or points of a share."""
    was, now = row["values"].get(""), row["values"].get(column)
    if not isinstance(was, (int, float)) or not isinstance(now, (int, float)):
        return "can't be said", {"x": None, "by": ""}
    share = panel["value"] == "share"
    times = 100 if share else 1
    unit = " points" if share else ""
    change = row["changes"].get(column) or {}
    x = times * (now - was)
    said = results._signed(x) + unit
    drawn: dict = {"x": x, "by": results._signed(x)}
    low, high = change.get("low"), change.get("high")
    if low is not None and high is not None:
        clear = bool(change.get("clear"))
        between = f"{results._signed(times * low)} to {results._signed(times * high)}"
        said += f", range {between}{unit}" + ("" if clear else "; it could be chance")
        drawn |= {"low": times * low, "high": times * high, "clear": clear, "range": between + unit}
    return said, drawn
