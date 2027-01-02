"""Who gains from a scenario, for an AI chat: the numbers of `compare --benefits` for everyone and for each group of a column.

They are those of the Results screen (ui.compare_results), and its words are those of the command (core.compare_benefits). Left out, as in
results: groups of fewer than FEW, groups by a place or an id, and the map (chat.privacy_limits).

The first answer about a run can take a minute, as the model is asked again. So it is worked out on a thread of its own, and an answer
that is not there soon says to ask again (`Gains.of`).
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from typing import TYPE_CHECKING

from ..core import compare_benefits
from ..core.compare_results.who_gains import THEIRS
from ..core.reporting.colour import bare
from ..core.settings import segments
from ..errors import SpecError
from . import privacy_limits, results
from .privacy_limits import Withheld

if TYPE_CHECKING:
    from ..ui.compare_results import Dashboard

GROUPS = 20  # of the chart
NOT_YET = "Still working out who gains from {run}: every person's day goes through the model again. Ask who_gains again, with the same arguments."


class _Work:
    """One answer of the dashboard, on a thread."""

    def __init__(self, dashboard: "Dashboard", base: str, run: str, filters: Mapping[str, str], by: str) -> None:
        self.answer: dict = {}
        self.error: BaseException | None = None

        def work() -> None:
            try:
                self.answer = dashboard.gains(base, [run], filters, (), {"run": run, "by": by})
            except BaseException as exc:  # raised again in the thread that asks
                self.error = exc

        self.thread = threading.Thread(target=work, name="choicegraph-mcp-gains", daemon=True)
        self.thread.start()


class Gains:
    def __init__(self, dashboard: "Dashboard", wait: float) -> None:
        self.dashboard = dashboard
        self.wait = wait
        self._going: dict[tuple, _Work] = {}
        self._lock = threading.Lock()

    def of(self, run: str, against: str = "", by: str = "", segment: str = "") -> results.Told | str:
        """What the run is worth to the people of the one that it stands beside; a text alone while that is being worked out."""
        dashboard = self.dashboard
        have = results._finished(dashboard, run, against)
        base = against or results.base_of(dashboard, run)
        if base == run:
            raise SpecError(
                f"a benefit is of a change, and {run} stands beside no other run: give a scenario's run, or `against`"
            )
        table, _, column = by.partition(".")
        if by and by != THEIRS and results._PLACES.search(column):
            raise Withheld(f"groups by {by} would be of single places or ids")
        if column:
            privacy_limits.columns(
                dashboard.workspace._loaded().declarations, by, segments.Segment(by, {table: column})
            )
        filters = results._filters(dashboard, segment) if segment else {}
        privacy_limits.answer(dashboard, have, (run, base), segment)
        key = (base, run, by, segment, have[run]["ended"], have[base]["ended"])
        with self._lock:
            work = self._going.get(key)
            if work is None:
                work = self._going[key] = _Work(dashboard, base, run, filters, by)
        work.thread.join(self.wait)
        if work.thread.is_alive():
            return NOT_YET.format(run=run)
        with self._lock:  # the model's answers are kept in the run's folder, so nothing is kept here
            self._going.pop(key, None)
        if work.error is not None:
            raise work.error
        return told(work.answer, segment)


def told(said: Mapping, segment: str = "") -> results.Told:
    """The answer of Dashboard.gains as the chat reads it, and as chart.html draws it."""
    if said["why"]:
        raise SpecError(f"{said['run']}: {said['why']}")
    few = results.FEW
    if said["total"]["rows"] < few:
        raise Withheld(f"fewer than {few} {said['unit']} are in this")
    by = said["by"]
    groups = [g for g in said["groups"] if g["rows"] >= few]
    if by:  # the words of the app for a group, such as $20,000 to $60,000
        groups = [
            g if g.get("empty") else {**g, "name": g.get("said") or compare_benefits._label(g, by)} for g in groups
        ]
    kept = {**said, "groups": groups}
    out = [bare(line) for line in compare_benefits.lines(kept, segment or None, few=few)]
    lost = len(said["groups"]) - len(groups)
    why = f"{lost} group{'s' * (lost > 1)} not shown, to protect privacy: fewer than {few} {said['unit']} in each."
    if lost:
        out.append(f"{why} Tell the person.")
    others = [f"{c['table']}.{c['column']}" for c in said["can_by"] if not results._PLACES.search(c["column"])]
    others = [*([THEIRS] if said["theirs"] else []), *others]
    if others:
        out += ["", f"The groups can be by: {', '.join(others)} (give one as `by`)."]
    return results.Told("\n".join(out), {**_chart(kept, segment), **({"note": why} if lost else {})})


def _chart(said: Mapping, segment: str) -> dict:
    total, unit = said["total"], "people" if said["unit"] == "persons" else said["unit"]
    measure = "money" if said["in_money"] else "minutes"

    def amount(value: float | None, whole: bool = False) -> str:
        text = compare_benefits._amount(said, measure, value, whole)
        return f"+{text}" if value is not None and value > 0 and any(c in "123456789" for c in text) else text

    tiles = [{"label": f"a day, on average of {total['rows']:,.0f} {unit}", "now": amount(total[measure]["value"])}]
    if said["in_money"] and total["minutes"]["value"] is not None:
        minutes = total["minutes"]["value"]
        tiles.append({"label": "minutes a day, on average", "now": f"{'+' if minutes >= 0.05 else ''}{minutes:,.1f}"})
    tiles.append({"label": "everyone together, a day", "now": amount(total["sum"], whole=True)})
    parts: list[dict] = [{"title": "", "kind": "tiles", "rows": tiles}]
    rows = []
    income = any(g["of_income"] is not None for g in said["groups"])
    for g in [*said["groups"], {**total, "all": True}]:
        one = g[measure]
        row = {
            "label": compare_benefits._label(g, said["by"] or {}).capitalize(),
            "cells": [f"{g['rows']:,.0f}", *([compare_benefits._percent(g["of_income"], True)] if income else [])],
            "x": one["value"],
            "by": amount(one["value"]),
            "clear": one["clear"],
            "apart": bool(g.get("all")) and bool(said["groups"]),
        }
        if one["low"] is not None:
            row |= {"low": one["low"], "high": one["high"], "range": f"{amount(one['low'])} to {amount(one['high'])}"}
        rows.append(row)
    money = said["currency"] if said["in_money"] else "minutes"
    by = said["by"]
    of = (by.get("said") or by["column"]) if by else ""
    heads = [str(of).capitalize(), unit, *(["of a day's income"] if income else []), f"Gain a day, in {money}"]
    parts.append({"title": "Who gains", "kind": "changes", "heads": heads, "rows": rows})
    about = f"{said['prices']}" if said["in_money"] and said["prices"] else "a day"
    if segment:
        about += f", of the segment {segment}"
    return {"title": f"Who gains from {said['run']}, beside {said['base']}", "about": about, "parts": parts}
