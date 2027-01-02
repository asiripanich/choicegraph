"""What a panel's rows are, for whoever puts them in words: zones, hours of the day, or bins of something with a unit; and
what a ratio divides by what."""

from __future__ import annotations

import ast
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import polars as pl

from ..._yaml import model_file
from ...errors import ChoicegraphError, SpecError
from ...spec_files import named_file
from ..packages.declarations import HOUSEHOLDS, Declarations
from ..result_tables.filter_reach import Level, above
from ..result_tables.tables_shown import Panel
from ..result_tables.value_names import HOURS, way
from ..saved.results import MANY
from ..steps.steps import ModelStep
from ..tables import table_formulas as cexpr
from ..world.inputs import read_input
from ..world.links import partitioned_entities

DEPART, CLOCK = "depart", "clock"  # columns of the trips: the period one leaves in, and the hour at which that begins
PERIODS = 200  # more than a day has, in periods of a quarter of an hour
DAY = 24  # a schedule whose last period is a later one counts in half hours, or less; before noon, in parts of a day


def begins_of(decl: Declarations) -> dict[int, float] | None:
    """Each period -> the hour at which it begins, as the derived column `clock` of the trips says; None without one."""
    trips = [n for n, e in decl.entities.items() if CLOCK in e.derived and decl.link(n, "origin") is not None]
    if not trips:
        return None
    formula = decl.entities[trips[0]].derived[CLOCK]
    periods = pl.DataFrame({DEPART: range(PERIODS)})
    try:
        hour = cexpr.to_polars(cexpr.parse(formula), constants=decl.constants).cast(pl.Float64)
        begins = periods.select(hour.alias(CLOCK))[CLOCK].to_list()
    except pl.exceptions.PolarsError as exc:
        raise SpecError(
            f"{CLOCK} of {trips[0]} says at what hour each period begins, from {DEPART} alone: {formula} "
            f"does not ({str(exc).splitlines()[0]})"
        ) from None
    return {period: hour for period, hour in enumerate(begins) if hour is not None and math.isfinite(hour)}


@dataclass(frozen=True)
class About:
    """What a run's declarations say of the rows of its panels."""

    decl: Declarations
    clock: bool  # whether the periods of its schedules are the hours of the day
    places: Mapping[str, str]  # a column that holds a zone -> what the zone is to the row ("" where nothing says)

    @classmethod
    def of(cls, decl: Declarations) -> About:
        ends, lists = list[object](), set[str]()
        for step in (s for p in decl.packages.values() for s in p.steps if isinstance(s, ModelStep)):
            raw = model_file(Path(step.target))[1]  # not step.load(), which reads all of a spec and those it names
            files, name, table = raw.get("files") or {}, raw.get("alternatives_from"), None
            if isinstance(name, dict):  # a grid: the spec lists them itself
                model = step.load()
                name, table = model.alternatives_from, model.alternatives_table
                lists.add(name)
            elif name in files:
                table = _read(named_file(Path(step.target), files[name], step.folders))
            lists |= {*files}
            if table is not None and {"start", "end"} <= set(table.columns):
                ends += [table[c].max() for c in ("start", "end")]
        clock = bool(ends) and all(isinstance(e, int | float) and DAY / 2 < e <= DAY for e in ends)
        homes, zones, todo = partitioned_entities(decl), list[str](), [HOUSEHOLDS]
        while todo:  # where the households live, and what that is in: a zone, or a parcel and its zone
            more = {k.target for k in decl.one_links(todo.pop())} - {*homes, *lists, *zones}
            zones, todo = [*zones, *more], [*todo, *more]
        places = {decl.entities[e].key: "" for e in zones}
        places |= {k.name: place_name(k.name) for k in decl.links.values() if k.source in homes and k.target in zones}
        return cls(decl, clock, places)

    @cached_property
    def hours(self) -> Mapping[int, float]:
        """Each period of the schedules -> the hour of the day at which it begins, 7.5 for half past seven. A project that counts
        in hours needs nothing for it. One that counts otherwise has a derived column `clock` on its trips, of `depart`
        alone; without it nothing says when its trips are, and this is empty."""
        begins = begins_of(self.decl)
        if begins is not None:
            return begins
        return {hour: float(hour) for hour in range(DAY + 1)} if self.clock else {}

    def place(self, table: str | None, column: str) -> str | None:
        """What a zone in this column is to the row (home, workplace); None for a column that holds no zone."""
        if table is not None and self.decl.resolve_path(table, column) is not None:
            column = way(self.decl, table, column)[-1][1]
        return self.places.get(column)

    def by_zone(self, panel: Panel, keys: Sequence[str], rows: Sequence[tuple]) -> bool:
        """Whether the panel has a row for each zone: too many, or too small, to say what moved. A Python summary does not
        say what its rows are, so many that go by a number alone are taken for zones."""
        if any(self.place(panel.entity, key) is not None for key in keys):
            return True
        numbered = len(keys) == 1 and all(isinstance(at[0], int) for at in rows)
        return panel.summary.kind == "python" and numbered and len(rows) > MANY

    def clocks(self, keys: Sequence[str], rows: Iterable[Sequence[object]]) -> dict[int, dict[int, float]]:
        """Of the columns that name a panel's rows, those that hold a period of the day: column -> each period in the rows ->
        the hour at which it begins. {} where nothing says it."""
        found = [k for k, key in enumerate(keys) if key.rpartition(".")[2] in HOURS]
        try:
            hours = self.hours if found else {}
        except SpecError:  # the Explain screen says what is wrong with it; here the periods have their numbers
            return {}
        held = [(k, {at[k] for at in rows if k < len(at)}) for k in found] if hours else []
        return {k: {v: hours[v] for v in its if isinstance(v, int) and v in hours} for k, its in held}

    def measured(self, panel: Panel) -> dict | None:
        """What the bins of a panel are of, by the name that a model's spec or a table has for it, and its unit where
        entities.yaml says one: {of: od.DIST, unit: ""}, {of: trips.miles, unit: miles}. None for a panel without bins."""
        s = panel.summary
        if s.kind != "bins" or s.table is None or s.value is None:
            return None
        return self._measured(s.table, s.value)

    def _measured(self, table: str, value: str) -> dict:
        tree = cexpr.parse(value)
        if isinstance(tree, ast.Call) and ast.unparse(tree.func) == "skim" and isinstance(tree.args[0], ast.Constant):
            return {"of": f"od.{tree.args[0].value!s}", "unit": ""}
        if isinstance(tree, ast.Name | ast.Attribute) and self.decl.resolve_path(table, value) is not None:
            of, name = way(self.decl, table, value)[-1]
            entity = self.decl.entities[of]
            if name in entity.derived:
                return self._measured(of, entity.derived[name])
            about = entity.attrs.get(name)
            return {"of": f"{of}.{name}", "unit": "" if about is None else about.unit}
        return {"of": f"{table}.{value}" if isinstance(tree, ast.Name) else value, "unit": ""}


def place_name(link: str) -> str:
    """workplace_zone_id is the workplace, and work_zone the work zone."""
    return link.removesuffix("_zone_id").removesuffix("_taz").replace("_", " ")


def _read(path: Path) -> pl.DataFrame | None:
    try:
        return read_input(path, comment="#")
    except (ChoicegraphError, OSError, pl.exceptions.PolarsError):  # the run says what is wrong with the file
        return None


def ratio(parts: Sequence[Mapping], tree: Mapping[str, Level], asked: Mapping[str, str]) -> dict:
    """Of a number worked out from others, each a count or a sum: the rows of the one furthest from the households, which it
    divides (trips per household), and `divided_by`, the table of the one nearest to them, with the filters that reach
    the first and not the second. {} for one that divides nothing. parts: those others, as JSON has them."""
    deep = sorted((p for p in parts if p["table"] in tree), key=lambda p: len(above(tree, p["table"])))
    if len(deep) < 2 or deep[0]["table"] == deep[-1]["table"]:
        return {}
    under, over = deep[0], deep[-1]
    there, here = (above(tree, p["table"]) for p in (over, under))
    return {
        **{k: over[k] for k in ("table", "rows", "few")},
        "divided_by": {"table": under["table"], "not_narrowed_by": [t for t in asked if t in there and t not in here]},
    }
