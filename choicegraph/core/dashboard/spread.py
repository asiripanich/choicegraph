"""One row of a panel in every run behind it: each seed of a run, each draw of a study, and what moves it in a study.

    {"value": "share",
     "base": [{"run": "base/seed_0", "at": 0, "value": 0.12, "change": null}, ...],
     "columns": {"fares_and_fuel": {"points": [{"run": "fares_and_fuel/base_001", "at": 1, "value": .., "change": ..}, ...],
                                    "moved_by": [{"input": "fares", "effect": -0.01, "share": 0.7, "said": true, "among": false}, ...],
                                    "explained": 0.9, "needed": 8}}}

`at` is the seed or the draw. A run without draws is not among a study's points: it is the row's own value. The change of a
seed is from the base's run of that seed; of a draw of the project, from the base; and of a scenario's draw, from the run with
the same draw of the project, or of the scenario it starts from, as the ranges of the screen are. An effect is what the value (of a scenario, its
change) goes by when the input goes from near its lowest to near its highest value and the others stay, and `said`
whether that is more than chance would give (core.saved.study_ranges); `among`: of a choice among names, it is from the
lowest to the highest, and has no sign, as that of the estimated coefficients has none. A scenario has the same three of its value as `of_value`.

`inputs` is what a study takes as uncertain, for the card that puts several studies beside each other.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

import numpy as np
import polars as pl

from ..saved import study_runs
from ..saved.study_ranges import NAMED, TOTAL, Grid, changes, is_choice, ranges
from ..settings.studies import BASE, ESTIMATED
from . import studies
from .rows import Number, Pair, Shown, plain

Point = dict[str, object]


def points(runs: Sequence[tuple[str, int]], pairs: Sequence[Pair]) -> list[Point]:
    """A point for each run (its name and its seed) that has the row. pairs: what its change is from, and its value."""
    return [_point(run, at, now, was) for (run, at), (was, now) in zip(runs, pairs, strict=True) if now is not None]


def _point(run: str, at: int, value: Number, was: Number) -> Point:
    return {"run": run, "at": at, "value": value, "change": None if value is None or was is None else value - was}


def of_study(
    folder: Path,
    filters: dict[str, str],
    shown: Shown,
    key: Sequence[object],
    nest: bool,
    base: Number,
    before: Mapping[str, str],
) -> dict[str | None, dict]:
    """scenario (None: the project as it is) -> the points of the row in the study's runs, and what moves it. base: the row in what
    the project as it is stands beside; before: the scenarios that stand beside another one, and that one."""
    of_nest = nest and key[-1] in shown.panel.groups.values()  # an alternative in no nest stands among the nests too
    found = studies.every_run(folder, filters, f"{shown.panel.name}/{studies.GROUPS}" if of_nest else shown.panel.name)
    if found is None:
        return {}
    keys = ["group"] if of_nest else shown.keys
    rows = [[plain(v) for v in at] for at in found.keys.select(keys).rows()] if keys else [[]]
    if list(key) not in rows and keys:
        return {}
    line = found.number[rows.index(list(key)) if keys else 0]
    one = pl.DataFrame({"table": [shown.panel.name], "row": [""], "value": [TOTAL]})
    grids = {}
    for scenario in dict.fromkeys(s for s, _, _ in found.runs):
        at = [i for i, (s, _, _) in enumerate(found.runs) if s == scenario]
        grids[scenario] = Grid(one, [found.runs[i][1] for i in at], line[at][None, :])
    names = {(s, k): f"{folder.name}/{name}" for s, k, name in found.runs}
    drawn = studies.inputs_of(folder)
    among = {c for c in drawn.columns if _no_sign(c, np.asarray(drawn[c].to_list()))} if drawn is not None else set()
    out: dict[str | None, dict] = {}
    for scenario, grid in grids.items():
        if (other := before.get(scenario, BASE)) not in grids:
            continue
        its = grid if scenario == BASE else changes(grid, grids[other])
        if not its.rows.height or not any(its.runs):
            continue
        value = dict(zip(grid.runs, grid.number[0].tolist(), strict=True))
        moved = its.number[0] - (base if base is not None else math.nan) if scenario == BASE else its.number[0]
        out[None if scenario == BASE else scenario] = {
            "points": [
                {"run": names[scenario, k], "at": k, "value": value[k], "change": None if math.isnan(c) else c}
                for k, c in zip(its.runs, moved.tolist(), strict=True)
                if k and not math.isnan(value[k])
            ],
            **_moved_by(its, drawn, among),
            **({} if scenario == BASE else {"of_value": _moved_by(grid, drawn, among)}),
        }
    return out


def _no_sign(name: str, x: np.ndarray) -> bool:
    """Whether the effect of an input has no direction: a choice among names, or many numbers at once."""
    return name == ESTIMATED or is_choice(x)


def _moved_by(grid: Grid, drawn: pl.DataFrame | None, among: Collection[str]) -> dict:
    """What moves the one number of the grid, the largest share first, how much of it they explain, and the draws that
    takes. among: the inputs whose effect has no sign."""
    said = ranges(grid, studies.given(drawn, [k for k in grid.runs if k]))
    each = said.effects.sort("share", descending=True).select("input", "effect", "share", "chance")
    return {
        "moved_by": [
            {
                "input": name,
                "effect": effect,
                "share": share,
                "said": share >= max(chance, NAMED),
                "among": name in among,
            }
            for name, effect, share, chance in each.iter_rows()
        ],
        "explained": said.ranges["explained"][0],
        "needed": said.needed,
    }


def inputs(folder: Path) -> dict:
    """What the study takes as uncertain: its question, and for each input what the project has and how it varies, in words,
    with the lowest and the highest value its runs drew as shares of the project's own (-0.2 for 20% less). These are None
    for a choice among names, for an input that is 0 in the project, and until the study has written what it drew."""
    meta, drawn = study_runs.read(folder), studies.inputs_of(folder)
    return {
        "name": folder.name,
        "description": meta.get("description") or "",
        "scenarios": list(meta.get("scenarios") or ()),
        "inputs": [
            {"input": name, "says": says, **_reach(drawn, name)} for name, says in (meta.get("vary") or {}).items()
        ],
    }


def _reach(drawn: pl.DataFrame | None, name: str) -> Mapping[str, float | None]:
    out: dict[str, float | None] = {"low": None, "high": None}
    if drawn is None or name not in drawn.columns:
        return out
    x = np.asarray(drawn.filter(pl.col("draw") > 0)[name].to_list())
    own = drawn.filter(draw=0)[name].to_list()
    if not len(x) or is_choice(x) or not own or not isinstance(own[0], int | float) or not own[0]:
        return out
    ends = sorted((float(x.min()) / own[0] - 1, float(x.max()) / own[0] - 1))
    return {"low": ends[0], "high": ends[1]}
