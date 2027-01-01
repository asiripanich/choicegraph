"""What to agree on before anything runs: the targets and how far the base run is from each, the coefficients that may move and
how far, what such a move is worth in minutes of travel, and what documents and other models say of it.

Nothing here runs a model or fits one. `targets` counts the saved base run as a calibration would, `moves` reads the ranges
of a calibration's file, and `coefficients` lists what a model has, with the kind of each (coefficients.py).
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import TYPE_CHECKING, Any

import polars as pl

from ...errors import SpecError
from ..calibration import calibrate
from ..dashboard.board import Board
from ..saved import runs
from ..saved.results import Results
from ..settings.calibration import Calibration, Goal
from ..settings.parameters import Group
from ..settings.validation import Measure
from ..tables.targets import COUNT, against, sample_scale
from ..validation.measure import Saved, table_of
from . import reference
from .coefficients import CONSTANT, GROUP, MINUTES, NEST, TIME, Coefficient, in_minutes, minute, of_model
from .looking import BASE

if TYPE_CHECKING:
    from ..project import Project

COST = "cost"


def planned(project: Project, cal: Calibration) -> calibrate.Plan:
    """What a calibration will do. Raises the first thing that is wrong with its file."""
    at, wrong = calibrate.problems(project, cal)
    if at is None:
        raise SpecError("; ".join(wrong))
    return at


# ---------------------------------------------------------------------------- the targets
TARGETS: dict[str, Any] = {
    "target": pl.String,
    "row": pl.String,
    "aim": pl.Float64,
    "tolerance": pl.Float64,
    "error": pl.Float64,
    "people": pl.Float64,
    "model": pl.Float64,
    "gap": pl.Float64,
    "off": pl.Float64,
    "objective": pl.Boolean,
}


def targets(project: Project, at: calibrate.Plan, run: str = BASE) -> pl.DataFrame:
    """Each row of each target: what to `aim` at, its `tolerance`, its sampling `error` as a share of it and how many `people` are
    behind it, what the saved run has (`model`), the `gap`, and how many tolerances that is (`off`). `model` is empty where
    there is no saved run."""
    folder = runs.run_folder(project.decl.root, run)
    meta = runs.read(folder) if folder.is_dir() else {}
    saved = Saved(run, folder, Results(folder, meta)) if meta.get("status") == "finished" else None
    board = Board(project.decl.root, models=False)
    parts = []
    every: list[calibrate.Matched | calibrate.Reported] = [*at.matched, *at.reported]
    for m in every:
        rows = m.rows
        if saved is not None:
            goal = Measure(m.name, Goal(m.name, where=m.name))
            table = table_of(goal, m.summary, m.package, board, saved)
            rate = saved.rate(project.declarations, m.summary.table) if m.summary.table else 1.0
            rows = against(m.summary, m.target, table, m.rows, scale=sample_scale(m.summary, m.target, rate))
        have = lambda name, rows=rows: (
            pl.col(name).cast(pl.Float64) if name in rows.columns else pl.lit(None, pl.Float64).alias(name)
        )
        part = rows.select(
            pl.lit(m.name).alias("target"),
            pl.Series("row", m.labels),
            pl.col("target").cast(pl.Float64).alias("aim"),
            have("tolerance"),
            have("error"),
            have("n").alias("people") if "n" in rows.columns else have(COUNT).alias("people"),
            have("model"),
        )
        gap = pl.col("model") - pl.col("aim")
        part = part.with_columns(
            gap.alias("gap"),
            (gap.abs() / pl.col("tolerance")).alias("off"),
            pl.lit(isinstance(m, calibrate.Matched)).alias("objective"),
        )
        parts.append(part.cast(pl.Schema(TARGETS)))
    return pl.concat(parts) if parts else pl.DataFrame(schema=TARGETS)


# ---------------------------------------------------------------------------- what may move
COEFFICIENTS: dict[str, Any] = {
    "model": pl.String,
    "coefficient": pl.String,
    "kind": pl.String,
    "values": pl.Int64,
    "lowest": pl.Float64,
    "highest": pl.Float64,
    "minutes_lowest": pl.Float64,
    "minutes_highest": pl.Float64,
    "of": pl.String,
    "elsewhere": pl.String,
}


def coefficients(project: Project, models: Collection[str]) -> pl.DataFrame:
    """The coefficients of some models: the `kind` of each, how many `values` it has and the `lowest` and `highest`, what these are
    worth in minutes of riding (of walking or waiting: how many minutes of riding one of them counts for), what it is multiplied
    by (`of`), and the range that documents give for such a number (`elsewhere`)."""
    rows = []
    for model in models:
        all_ = of_model(project, model)
        for c in all_:
            worth = (
                [] if c.kind in (TIME, NEST, "other") else [w for x in c.cells if (w := _worth(c, x, all_)) is not None]
            )
            rows.append(
                {
                    "model": c.model,
                    "coefficient": c.name,
                    "kind": c.kind,
                    "values": len(c.cells),
                    "lowest": c.lowest,
                    "highest": c.highest,
                    "minutes_lowest": min(worth, default=None),
                    "minutes_highest": max(worth, default=None),
                    "of": c.of,
                    "elsewhere": "; ".join(f"{r.low:g} to {r.high:g}" for r in reference.ranges([c.kind])) or None,
                }
            )
    return pl.DataFrame(rows, schema=COEFFICIENTS)


def _worth(c: Coefficient, cell, all_: Sequence[Coefficient]) -> float | None:
    """A value in minutes of riding: of a constant, the minutes that it takes off the journey."""
    worth = in_minutes(cell.value, cell, all_)
    return worth if worth is None or c.kind in MINUTES or c.kind == "transfer" else -worth


MOVES: dict[str, Any] = {
    "shift": pl.String,
    "kind": pl.String,
    "values": pl.Int64,
    "lowest": pl.Float64,
    "highest": pl.Float64,
    "down": pl.Float64,
    "up": pl.Float64,
    "minutes": pl.Float64,
    "targets": pl.String,
}


def moves(project: Project, at: calibrate.Plan) -> pl.DataFrame:
    """Each shift of a calibration: the `kind` of coefficient, how many `values` it holds and the `lowest` and `highest` now, how
    far `down` and `up` it may go, how many `minutes` of riding the longer of the two is worth, and the `targets` that answer."""
    known = {model: of_model(project, model) for model in {c.model for s in at.shifts for c in s.cells}}
    rows = []
    for s in at.shifts:
        values = [c.value for c in s.cells]
        rows.append(
            {
                "shift": s.name,
                "kind": " and ".join(
                    sorted({c.kind for c in known[s.cells[0].model] if c.name in {x.name for x in s.cells}})
                ),
                "values": len(s.cells),
                "lowest": min(values),
                "highest": max(values),
                "down": s.lo,
                "up": s.hi,
                "minutes": _minutes(s, known),
                "targets": ", ".join(at.linked.get(s.name, [])),
            }
        )
    return pl.DataFrame(rows, schema=MOVES)


def _minutes(shift: Group, known: dict[str, list[Coefficient]]) -> float | None:
    far = max(abs(shift.lo), abs(shift.hi))
    its = [
        abs(far / one)
        for x in shift.cells
        for c in known[x.model]
        if c.name == x.name and c.kind in (CONSTANT, GROUP) and (one := minute(x, known[x.model])) is not None
    ]
    return max(its, default=None)


# ---------------------------------------------------------------------------- what is known elsewhere
# what a line of `ideas` is
RANGE, ANSWER, OTHER, IDEA = "usual range", "how people answer a change", "another model", "idea"
IDEAS = {"about": pl.String, "says": pl.String, "source": pl.String, "link": pl.String}


def ideas(project: Project, models: Collection[str], estimating: bool) -> pl.DataFrame:
    """What documents and other published models say that bears on these models: the usual range of a number that they have, what
    other models have for the same, and, for an estimation, what is worth trying. Each with its `source`."""
    kinds = {c.kind for model in models for c in of_model(project, model)}
    rows = [
        {
            "about": ANSWER if r.kind == "test" else RANGE,
            "says": r.said().partition(f". {r.source.title}")[0],
            "source": _from(r),
            "link": r.source.url,
        }
        for r in reference.ranges()
        if r.kind in kinds or r.kind not in {*MINUTES, NEST, "transfer"}
    ]
    if TIME in kinds:
        rows += [
            {
                "about": OTHER,
                "says": o.said(),
                "source": f"{o.source.title}, {o.source.date}",
                "link": o.source.url,
            }
            for o in reference.others()
        ]
    when = (
        {"constants", "distance"}
        | ({"time"} if TIME in kinds else set())
        | ({COST, "income"} if COST in kinds else set())
    )
    only = when if estimating else {"constants", "distance"}
    rows += [{"about": IDEA, "says": i.says, "source": _from(i), "link": i.source.url} for i in reference.ideas(only)]
    return pl.DataFrame(rows, schema=IDEAS)


def _from(one: reference.Range | reference.Idea) -> str:
    return f"{one.source.title}, {one.source.date}, {one.place}"
