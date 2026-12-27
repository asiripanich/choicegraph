"""What one choice was made from: every option it had, with the chance of each and what each part of the utility adds to it,
all worked out again from the saved run as `choicegraph explain` does (core.saved.asked).

    read         every option of a choice; of a zone, among those that the run drew, or among all of them
    turns        how far a part of the utility must move before the choice is another
    zones_read   what a model knows of the zone its chooser lives or works in
"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from ...errors import DataError, SpecError
from ...spec import ChoiceModel
from ..project import Project
from ..saved.asked import Asked
from ..saved.why import CANNOT
from ..tables import expr as cexpr
from .opened import OpenRun
from .options import Options

ORIGIN = "orig"  # what a spec calls the zone that its choosers start from


@dataclass(frozen=True)
class Space:
    """The options of one choice, as the choice log stores them, the likeliest first."""

    took: int  # the place in the list of the one that was taken
    options: list[int]
    chance: list[float]
    utility: list[float]
    draw: list[float] | None  # the random draw of each in the run; None where it can't be made again, or there was none
    parts: dict[str, list[float]]  # a part of the utility (`labels:` of the spec) -> what it adds to each option
    notes: list[str]  # what is not as the run had it


@dataclass(frozen=True)
class Turn:
    """A part of the utility that changes the choice by itself, with the same random draws."""

    part: str
    times: float  # how many times as much it counts then: 0.8 for a fifth less
    option: int  # what is taken then


def read(part: Project, model: str, key: int, every_zone: bool = False) -> Space:
    """part: the rows of the household of this chooser (OpenRun.household). every_zone: of a model that chooses among a sample of
    the zones, all of them. Raises one of CANNOT when the model can't be worked out again."""
    asked, choice = _asked(part, model, key, "all" if every_zone else "run")
    found, notes = asked.weigh(choice, rivals=None, draws=not every_zone)
    places = found.places.sort("place")  # place 0 is the one that was taken
    if not places.height or found.choosers["taken"].null_count():
        raise DataError(f"{model}: this choice cannot be made again from what the run saved")
    # a sample may hold a zone twice: its chance is that of both
    rows = places.group_by("option", maintain_order=True).agg(pl.sum("prob"), pl.first("utility", "draw", "place"))
    rows = rows.sort("prob", descending=True, maintain_order=True)
    parts = found.parts.pivot(on="label", index="place", values="value", aggregate_function="first")
    parts = rows.select("place").join(parts, on="place", how="left", maintain_order="left").fill_null(0.0)
    drawn = not every_zone and bool(found.choosers["drawn"].all()) and not rows["draw"].null_count()
    return Space(
        int(rows["place"].arg_min() or 0),
        rows["option"].to_list(),
        rows["prob"].to_list(),
        rows["utility"].to_list(),
        rows["draw"].to_list() if drawn else None,
        {label: parts[label].to_list() for label in found.parts["label"].unique(maintain_order=True)},
        [] if every_zone else notes,
    )


def samples(part: Project, model: str) -> bool:
    """Whether the model chooses among a sample of the zones."""
    spec = part.model(model).spec
    return isinstance(spec, ChoiceModel) and spec.sample is not None


def turns(part: Project, model: str, key: int) -> tuple[list[Turn], list[str]]:
    """The parts that change the choice by themselves, the nearest first, and those that do not. Raises one of CANNOT where the
    draws of the run can't be made again."""
    if part.decl.method != "eet":
        raise SpecError("the run kept no random draws to choose again with (method: eet does)")
    asked, choice = _asked(part, model, key, "run")
    found = asked.switches(choice, None, turns=True)
    if not found.choosers["drawn"].all():
        raise DataError("the random draws of this choice cannot be made again")
    rows = found.turns.with_columns(far=(pl.col("times") - 1).abs()).sort("far", maintain_order=True)
    moved = [Turn(*row) for row in rows.select("label", "times", "option").iter_rows()]
    return moved, [label for label in found.labels if label not in {turn.part for turn in moved}]


def _asked(part: Project, model: str, key: int, sample: str) -> tuple[Asked, pl.DataFrame]:
    """The question about one choice, and the choice: its last one, for a model that chose in several iterations."""
    log = part.log
    scan = log._scan("choices", model, part.run_id) if model in log.models else None
    rows = None if scan is None else scan.filter(pl.col("key") == key).collect()
    if rows is None or not rows.height:
        raise DataError(f"{model}: the run has no choice of {key}")
    choice = rows[-1:].select("key", "option", "prob", "weight", "margin")
    return Asked(part, model, log._names(model), choice, None, sample=sample), choice


# --------------------------------------------------------------------------- the zones around a choice
@dataclass(frozen=True)
class Known:
    """A column of the zones that a model reads, at one zone."""

    column: str
    zone: int
    at: int  # the zone's place in the table
    values: list[float | None]  # of every zone, in the order of the table


def zones_read(run: OpenRun, part: Project, options: Options, model: str, key: int) -> list[Known]:
    """The numbers of a zone that this model knows of its chooser: how much there is in reach of home, say. Of a model that chooses
    a zone they are parts of each option, so there are none here."""
    zones, step = run.tables.zones, options.step(model)
    if zones is None or step is None or run.project.log.models[model].alternatives == zones:
        return []
    try:
        spec = step.load()
    except CANNOT:
        return []
    if not isinstance(spec, ChoiceModel):
        return []
    table, has = spec.choosers, run.decl.entities[zones].attrs
    found = dict[tuple[str, str], None]()  # (the links to the zone, a column of it), in the order they are met
    for ref in sorted(spec.requires(), key=str):
        if ref.ns == ORIGIN and ref.name in has and (at := spec.od.get(ORIGIN)) is not None:
            found[_path(run, table, at), ref.name] = None
    derived = {} if spec.prepare is None else spec.prepare.derived
    for formula in derived.values():
        for name in sorted(cexpr.reads(formula).paths) if isinstance(formula, str) else ():
            path, _, column = name.rpartition(".")
            links = run.decl.resolve_path(table, name) if column in has else None
            if links is not None and links[0] and links[0][-1].target == zones:
                found[path, column] = None
    out, keys = [], run.columns.stored(zones, run.decl.entities[zones].key) if found else None
    for path, column in found:
        values = run.columns.stored(zones, column)
        zone = _reached(part, table, key, path) if path else None
        at = None if keys is None or zone is None else keys.index_of(zone)
        if at is not None and zone is not None and values is not None and values.dtype.is_numeric():
            out.append(Known(column, zone, at, values.cast(pl.Float64).to_list()))
    return out


def _path(run: OpenRun, table: str, at: object) -> str:
    """The links that a spec's `orig:` stands for, from its choosers."""
    ns, name = getattr(at, "ns", ""), getattr(at, "name", "")
    if ns in ("", "chooser", table):
        return name
    return f"{ns}.{name}"


def _reached(part: Project, table: str, key: int, path: str) -> int | None:
    rows = part._following(table, {path}) if "." in path else part.world.snapshot().columns(table, set())
    of = rows.filter(pl.col(part.declarations.entities[table].key) == key)
    return None if not of.height or path not in of.columns or of[path][0] is None else int(of[path][0])
