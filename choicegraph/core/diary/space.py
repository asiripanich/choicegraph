"""What one choice was made from: every option it had, with the chance of each and what each part of the utility adds to it,
all worked out again from the saved run as `choicegraph explain` does (core.saved.asked).

    read         every option of a choice; of a zone, among those that the run drew, or among all of them
    turns        how far a part of the utility must move before the choice is another
    zones_read   what a model knows of the zone its chooser lives or works in
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import polars as pl

from ...errors import DataError, SpecError
from ...spec import ChoiceModel
from ..choices.expected import by_simulation, saved_prices
from ..choices.switch import turning_points
from ..packages.depends import node_id, stored
from ..project import Project
from ..saved.asked import Asked
from ..saved.why import CANNOT
from ..steps.call import ModelCall
from ..tables import expr as cexpr
from ..world.links import partitioned_entities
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
        why = "this choice cannot be made again from what the run saved"
        if by_simulation(saved_prices(part, model)):
            why = "the run keeps only its last shadow prices, which close zones that were open earlier"
        raise DataError(f"{model}: {why}")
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


def draws_zones(run: OpenRun, options: Options, model: str) -> bool:
    """Whether the model chooses among a sample of the zones."""
    spec = _spec(options, model)
    return spec is not None and spec.sample is not None and spec.alternatives_from == run.tables.zones


def turns(
    part: Project, model: str, key: int, its: Space | None = None, says: Callable[[str], str] = str
) -> tuple[list[Turn], list[str]]:
    """The parts that change the choice by themselves, the nearest first, and those that do not: each as `read` has it, all of
    it. A part that is only a constant, or a yes or no, is in neither, as it is no amount. its: the choice, where it has been
    read. says: the words of a part, which it then goes by here; parts with the same words count for more or less together, as
    a screen shows them as one. Raises one of CANNOT where the draws of the run can't be made again."""
    if part.decl.method != "eet":
        raise SpecError("the run kept no random draws to choose again with (method: eet does)")
    asked, choice = _asked(part, model, key, "run")
    found, its = asked.switches(choice, {}, turns=False), its or read(part, model, key)
    if its.draw is None or not found.choosers["drawn"].all():
        raise DataError("the random draws of this choice cannot be made again")
    total, took = np.array([np.add(its.utility, its.draw)]), np.array([its.took])
    named = {words: np.zeros(total.shape) for words in dict.fromkeys(map(says, found.labels))}
    for label, adds in its.parts.items():
        if says(label) in named:
            named[says(label)] += adds
    moved = []
    for words, value in named.items():
        for times, at in turning_points(total, value, took):
            if np.isfinite(times[0]):
                moved.append(Turn(words, float(times[0]), its.options[at[0]]))
    moved.sort(key=lambda turn: abs(turn.times - 1))
    return moved, [words for words in named if words not in {turn.part for turn in moved}]


def _asked(part: Project, model: str, key: int, sample: str) -> tuple[Asked, pl.DataFrame]:
    """The question about one choice, and the choice: its last one, for a model that chose in several iterations."""
    log = part.log
    rows = log.choices(model).filter(pl.col("key") == key) if model in log.models else None
    if rows is None or not rows.height:
        raise DataError(f"{model}: the run has no choice of {key}")
    call = part.model(model)
    if counted := _counted(part, call):
        raise DataError(
            f"{model}: it reads {', '.join(counted)}, which counts rows of every household, and only this one's are read "
            "here. `choicegraph explain` has them all"
        )
    if (blank := _no_round(part, call, key)) is not None:
        raise DataError(f"{model}: the {blank} of this row is blank, and the model chooses in rounds that go by it")
    choice = rows[-1:].select("key", "option", "prob", "weight", "margin")
    return Asked(part, model, log._names(model), choice, None, sample=sample), choice


def _no_round(part: Project, call: ModelCall, key: int) -> str | None:
    """The column that says in which round this row chooses, of a model that chooses in rounds, where it is blank."""
    rounds = getattr(getattr(call.spec, "sequence", None), "rounds", None)
    if rounds is None:
        return None
    entity = part.declarations.entities[part.log.models[call.spec.name].chooser]
    rows = part.view(entity.name, {rounds} & set(entity.derived))
    return rounds if rounds in rows.columns and rows.filter(pl.col(entity.key) == key)[rounds].null_count() else None


def _counted(part: Project, call: ModelCall) -> list[str]:
    """The columns that the model reads of zones and other tables of no household, and that are worked out from the rows of
    all households: one household's rows give another number."""
    decl, mine = part.declarations, partitioned_entities(part.declarations)
    at = node_id(call.package.name, call.package.steps.index(call.step))
    reads = next((touched.reads for touched in part.graph.touched if touched.step == at), set())
    derived = ((t, c) for t, c in stored(decl, reads) if t in decl.entities and c in decl.entities[t].derived)
    return sorted(
        f"{t}.{c}" for t, c in derived if t not in mine and any(of in mine for of, _ in stored(decl, {(t, c)}))
    )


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
    zones, spec = run.tables.zones, _spec(options, model)
    if zones is None or spec is None or spec.alternatives_from == zones:
        return []
    table, entity = spec.choosers, run.decl.entities[zones]
    has = {name for name, about in entity.attrs.items() if not about.codes} | run.columns.made(zones)
    found = dict[tuple[str, str], None]()  # (the links to the zone, a column of it), in the order they are met
    for ref in sorted(spec.requires(), key=str):
        if ref.ns == ORIGIN and ref.name in has and (at := spec.od.get(ORIGIN)) is not None:
            found[_path(table, at), ref.name] = None
    derived = {} if spec.prepare is None else spec.prepare.derived
    for formula in derived.values():
        for name in sorted(cexpr.reads(formula).paths) if isinstance(formula, str) else ():
            path, _, column = name.rpartition(".")
            links = run.decl.resolve_path(table, name, {zones: {column}}) if column in has else None
            if links is not None and links[0] and links[0][-1].target == zones:
                found[path, column] = None
    out, keys = [], run.columns.stored(zones, entity.key) if found else None
    for path, column in found:
        values, zone = run.columns.stored(zones, column), _reached(part, table, key, path)
        at_zone = None if keys is None or zone is None else keys.index_of(zone)
        if at_zone is not None and zone is not None and values is not None and values.dtype.is_numeric():
            out.append(Known(column, zone, at_zone, values.cast(pl.Float64).to_list()))
    return out


def _spec(options: Options, model: str) -> ChoiceModel | None:
    """The spec of a model as the run has it; None for one of another kind, or one that can't be read."""
    step = options.step(model)
    try:
        spec = None if step is None else step.load()
    except CANNOT:
        return None
    return spec if isinstance(spec, ChoiceModel) else None


def _path(table: str, at: object) -> str:
    """The links that a spec's `orig:` stands for, from its choosers."""
    ns, name = getattr(at, "ns", ""), getattr(at, "name", "")
    return name if ns in ("", "chooser", table) else f"{ns}.{name}"


def _reached(part: Project, table: str, key: int, path: str) -> int | None:
    rows = part._following(table, {path}) if "." in path else part.world.snapshot().columns(table, set())
    of = rows.filter(pl.col(part.declarations.entities[table].key) == key)
    return None if not of.height or path not in of.columns or of[path][0] is None else int(of[path][0])
