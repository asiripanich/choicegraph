"""What the people of one run could choose, beside what they chose, as plain values for JSON (core.result_tables.choice_sets):

panel, table       the model, and what its choosers are: tours
panels             every decision of the run -> why this can't be told of it; "" where it may
why                why it can't be told of this one; the rest is not there then
homes              the households that were read, and those that the run has
model              its name in the choice log
notes              what is not as the run had it
by                 what the groups are of: {table, column, unit}; None: everyone alone
can_by             what else they can be of: {table, column, says} of each table that the choosers belong to, theirs first
groups             everyone, then each group: its choosers (`rows`), and what it is: a `value` with its `label`, or from `low` up to
                   `high` (which it does not hold; `whole` where these are whole numbers), `others` for so many more values,
                   or `empty`
options, nests     each option, and each nest of a nested logit: its `value` and `label`, and for each group the shares of its
                   choosers for whom it was `available`, who had `chosen` it, and `took`, those who chose it of those for whom
                   it was available (None: nobody). `option`: as the choice log has it (None: it is several there). `holds` of a
                   nest: the places of its options
clock              each option that is a period of the day -> the hour at which it begins
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
import polars as pl

from ...errors import ChoicegraphError, SpecError
from ..result_tables import choice_sets
from ..result_tables.choice_sets import Counted, Group
from ..result_tables.filter_reach import above
from ..result_tables.index import CouldChoose, Index
from ..result_tables.index_files import FolderGone
from .row_kinds import About

CANNOT = (ChoicegraphError, KeyError, pl.exceptions.PolarsError)  # what a model that can't be called again raises


def could(
    index: Index, about: About, panel: str, filters: Mapping[str, str], by: tuple[str, str] | None, likely: int
) -> dict:
    """panel: "" for the one to look at first. by: None for the column whose groups differ most."""
    if index.project._mode != "micro":
        raise SpecError(choice_sets.SHARED)
    if likely and likely not in choice_sets.LEASTS:
        raise SpecError(
            f"a probability to count from is one of {', '.join(map(str, choice_sets.LEASTS))} (%), and not {likely}"
        )
    shown = {n: p for n, p in index.shown.shown.items() if p.step is not None}
    whys = {n: why for n, why in index.no_choice_sets().items() if n in shown}
    name = panel or choice_sets.first(index.decl, [p for n, p in shown.items() if not whys[n]])
    if name not in whys:
        raise SpecError(
            f"there is no decision {name!r} in this run" if name else "no model of this run chooses from a list"
        )
    masks = index.masks(filters)
    out = {"panel": name, "table": index.shown.shown[name].entity, "panels": whys, "why": ""}
    if by is not None:
        index.path(str(out["table"]), by)
    try:
        found = index.choice_sets(name, masks, by, likely)
    except FolderGone:
        raise  # the board opens the run again
    except CANNOT as exc:
        return {**out, "why": _line(exc).removeprefix(f"{name}: ")}
    return {**out, **_said(index, about, found)}


def _said(index: Index, about: About, found: CouldChoose) -> dict:
    panel, sets, column = found.panel, found.sets, str(found.panel.summary.share_of)
    text = panel.text
    options = [
        {"value": v, "label": text.get(v, str(v)), "option": option, **_shares(found.lines, k)}
        for k, (v, option) in enumerate(zip(sets.lines, sets.options, strict=True))
    ]
    nests = [
        {"value": name, "label": name, "holds": holds, **_shares(found.nests, k)}
        for k, (name, holds) in enumerate(sets.nests.items())
    ]
    by, groups = None, [{"rows": found.lines[0].rows}]
    if found.by is not None:
        table, name = found.by
        unit = next((c["unit"] for c in index.columns(table) if c["name"] == name), "")
        by, says = {"table": table, "column": name, "unit": unit}, index.meaning(table, name)
        groups += [{**group_said(g, says), "rows": c.rows} for g, c in zip(found.groups, found.lines[1:], strict=True)]
    return {
        "homes": list(sets.homes),
        "model": sets.model,
        "notes": sets.notes,
        "by": by,
        "can_by": [
            {"table": table, "column": c["name"], "says": c["says"]}
            for table in above(index.tree, str(panel.entity))
            for c in index.columns(table)
            if not c["cannot"] and (not c["more"] or (table, c["name"]) == found.by)
        ],
        "groups": groups,
        "options": options,
        "nests": nests,
        "clock": about.clocks([column], [(v,) for v in sets.lines]).get(0, {}),
    }


def group_said(group: Group, says: Mapping[object, str]) -> dict:
    if group.empty:
        return {"empty": True}
    if group.others:
        return {"others": group.others}
    if group.low is not None or group.high is not None:
        return {"low": group.low, "high": group.high, "whole": group.whole}
    value = group.value
    if isinstance(value, float) and value.is_integer() and value not in says:
        value = int(value)
    return {"value": value, "label": says.get(value, str(value))}


def _shares(counted: Sequence[Counted], k: int) -> dict[str, list[float | None]]:
    def share(part: np.ndarray, whole: float) -> float | None:
        return round(float(part[k]) / whole, 5) if whole else None

    return {
        "available": [share(c.available, c.weight) for c in counted],
        "chosen": [share(c.chosen, c.weight) for c in counted],
        "took": [share(c.both, float(c.available[k])) for c in counted],
    }


def _line(exc: BaseException) -> str:
    """What stopped it, in a line; some errors have the reason on a line of its own."""
    lines = [line.strip(" -") for line in str(exc).splitlines()] or [type(exc).__name__]
    return " ".join(lines[: 1 + lines[0].endswith(":")])
