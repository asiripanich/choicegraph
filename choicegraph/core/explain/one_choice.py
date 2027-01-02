"""What one choice was made from: every option it had, with the chance of each and what each part of the utility adds to it,
all worked out again from the saved run as `choicegraph explain` does (core.saved.explain_question).

    read         every option of a choice; of a zone, among those that the run drew, or among all of them
    zones_read   what a model knows of the zone its chooser lives or works in
"""

from __future__ import annotations

import ast
from collections.abc import Collection
from dataclasses import dataclass

import polars as pl

from ...errors import DataError
from ...spec import ChoiceModel
from ..choices.expected_shadow_prices import by_simulation, saved_prices
from ..project import Project
from ..saved.explain_choices import CANNOT
from ..saved.explain_question import SAME, Asked
from ..steps.call_model import ModelCall
from ..tables import table_formulas as cexpr
from .option_names import Options
from .run_to_read import OpenRun

ORIGIN = "orig"  # what a spec calls the zone that its choosers start from


@dataclass(frozen=True)
class Space:
    """The options of one choice, as the choice log stores them, the likeliest first."""

    took: int  # the place in the list of the one that was taken
    options: list[int]
    chance: list[float]
    utility: list[float]
    draw: list[float] | None  # the random draw of each in the run; None where it can't be made again, or there was none
    lost: bool  # the run drew one for each option, and they can't be made again
    parts: dict[str, list[float]]  # a part of the utility (`labels:` of the spec) -> what it adds to each option
    notes: list[str]  # what is not as the run had it


def read(part: Project, model: str, key: int, every_zone: bool = False) -> Space:
    """part: the rows of the household of this chooser (OpenRun.household). every_zone: of a model that chooses among a sample of
    the zones, all of them. Raises one of CANNOT when the model can't be worked out again."""
    asked, choice = _asked(part, model, key, "all" if every_zone else "run")
    found, notes = asked.weigh(choice, rivals=None, draws=not every_zone)
    places = found.places.sort("place")  # place 0 is the one that was taken
    lost = not places.height or found.choosers["taken"].null_count() > 0
    # another chance than the run's says that the utilities are not the run's either: then only the run's is shown
    moved = not lost and not every_zone and abs(found.choosers["taken"][0] - choice["prob"][0]) > SAME
    if lost or moved:
        why = "this choice cannot be made again from what the run saved"
        if moved:
            why = "a later step changed what this model read, so only the probability that the run used is shown"
        if by_simulation(saved_prices(part, model)):
            why = "the run keeps only its last shadow prices, which close zones that were available earlier"
        raise DataError(f"{model}: {why}")
    # a sample may hold a zone twice: its chance is that of both
    rows = places.group_by("option", maintain_order=True).agg(pl.sum("prob"), pl.first("utility", "draw", "place"))
    rows = rows.sort("prob", descending=True, maintain_order=True)
    parts = found.parts.pivot(on="label", index="place", values="value", aggregate_function="first")
    parts = rows.select("place").join(parts, on="place", how="left", maintain_order="left").fill_null(0.0)
    each = not every_zone and not rows["draw"].null_count()  # a random draw for each option
    drawn = each and bool(found.choosers["drawn"].all())  # the draws are the run's when the choice wins again
    return Space(
        int(rows["place"].arg_min() or 0),
        rows["option"].to_list(),
        rows["prob"].to_list(),
        rows["utility"].to_list(),
        rows["draw"].to_list() if drawn else None,
        each and not drawn,
        {label: parts[label].to_list() for label in found.parts["label"].unique(maintain_order=True)},
        [] if every_zone else notes,
    )


def draws_zones(run: OpenRun, options: Options, model: str) -> bool:
    """Whether the model chooses among a sample of the zones."""
    spec = spec_of(options, model)
    return spec is not None and spec.sample is not None and spec.alternatives_from == run.tables.zones


def _asked(part: Project, model: str, key: int, sample: str) -> tuple[Asked, pl.DataFrame]:
    """The question about one choice, and the choice: its last one, for a model that chose in several iterations."""
    log = part.log
    rows = log.choices(model).filter(pl.col("key") == key) if model in log.models else None
    if rows is None or not rows.height:
        raise DataError(f"{model}: the run has no choice of {key}")
    call = part.model(model)
    if counted := call.counted_over_all():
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


# --------------------------------------------------------------------------- the zones around a choice
@dataclass(frozen=True)
class Known:
    """A column of the zones that a model reads, at one zone."""

    column: str
    zone: int
    at: int  # the zone's place in the table
    values: list[float | None]  # of every zone, in the order of the table


def zone_columns(run: OpenRun, spec: object, ends: Collection[str]) -> list[tuple[str, str]]:
    """(the links that lead to a zone, a column of it) of every one that a model reads at a zone of its choosers, in the order they are
    met. ends: what the spec calls those zones in its `od:`, such as orig."""
    zones = run.tables.zones
    if zones is None or not isinstance(spec, ChoiceModel):
        return []
    table, entity = spec.choosers, run.decl.entities[zones]
    has = {name for name, about in entity.attrs.items() if not about.codes} | run.columns.made(zones)
    has |= entity.derived.keys() - entity.of_groups
    found = dict[tuple[str, str], None]()
    for ref in sorted(spec.requires(), key=str):
        if ref.ns in ends and ref.name in has and (at := spec.od.get(ref.ns)) is not None:
            found[_path(spec, at), ref.name] = None
    derived = {} if spec.prepare is None else spec.prepare.derived
    for formula in derived.values():
        for name in sorted(cexpr.reads(formula).paths) if isinstance(formula, str) else ():
            path, _, column = name.rpartition(".")
            links = run.decl.resolve_path(table, name, {zones: {column}}) if column in has else None
            if links is not None and links[0] and links[0][-1].target == zones:
                found[path, column] = None
    return list(found)


def zones_read(run: OpenRun, part: Project, options: Options, model: str, key: int) -> list[Known]:
    """The numbers of a zone that this model knows of its chooser: how much there is in reach of home, say. Of a model that chooses
    a zone they are parts of each option, so there are none here."""
    zones, spec = run.tables.zones, spec_of(options, model)
    if zones is None or spec is None or spec.alternatives_from == zones:
        return []
    table, entity = spec.choosers, run.decl.entities[zones]
    found = zone_columns(run, spec, (ORIGIN,))
    out, keys = [], run.columns.stored(zones, entity.key) if found else None
    for path, column in found:
        values, zone = run.columns.stored(zones, column), _reached(part, table, key, path)
        at_zone = None if keys is None or zone is None else keys.index_of(zone)
        if at_zone is not None and zone is not None and values is not None and values.dtype.is_numeric():
            out.append(Known(column, zone, at_zone, values.cast(pl.Float64).to_list()))
    return out


def spec_of(options: Options, model: str) -> ChoiceModel | None:
    """The spec of a model as the run has it; None for one of another kind, or one that can't be read."""
    step = options.step(model)
    try:
        spec = None if step is None else step.load()
    except CANNOT:
        return None
    return spec if isinstance(spec, ChoiceModel) else None


def zone_of(spec: object, end: str) -> str | None:
    """The links that lead from the choosers of a model to one end of its `od:`: orig, where they start, or dest."""
    at = spec.od.get(end) if isinstance(spec, ChoiceModel) else None
    return None if at is None or not isinstance(spec, ChoiceModel) else _path(spec, at)


def _path(spec: ChoiceModel, at: object) -> str:
    """The links that an end of a spec's `od:` stands for, from its choosers; what `prepare:` only names again is followed."""
    ns, name = getattr(at, "ns", ""), getattr(at, "name", "")
    path = name if ns in ("", "chooser", spec.choosers) else f"{ns}.{name}"
    formula = None if spec.prepare is None else spec.prepare.derived.get(path)
    tree = cexpr.parse(formula) if isinstance(formula, str) else None
    return ast.unparse(tree) if isinstance(tree, ast.Name | ast.Attribute) else path


def _reached(part: Project, table: str, key: int, path: str) -> int | None:
    rows = part._following(table, {path}) if "." in path else part.world.snapshot().columns(table, set())
    of = rows.filter(pl.col(part.declarations.entities[table].key) == key)
    return None if not of.height or path not in of.columns or of[path][0] is None else int(of[path][0])
