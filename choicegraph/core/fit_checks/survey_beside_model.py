"""What people chose in a survey beside what a saved run has them choose, for everyone or by any column of theirs.

It is the step before a calibration or an estimation: nothing is run and nothing is fitted. `look` counts one table, and `misses`
counts one for each column that the people can be told apart by, and says by which of them the model is furthest from the survey:
that is where a target, or a term of the utilities, has something to explain.

Both sides are counted alike, from their own tables: those of the survey project, and those that the run saved. A column is one of
the table, one at the end of its links (`person.household.income`), a formula of them, or `distance`, from where a person starts to
the zone that was chosen. Of a number with many values, bands with about as many people each are made.

How sure the survey is of a share is its sampling error, sqrt(share x (1 - share) / people). A gap is `clear` when it is more than
twice that error and the drawing noise of the run together: a smaller one may be chance.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ..._closest_name import near
from ...errors import ChoicegraphError, SpecError
from ..calibration import survey_targets
from ..packages.declarations import WEIGHT
from ..project import Project
from ..result_tables.choice_sets import Group, grouped
from ..saved import runs
from ..settings import calibration
from ..settings.project_settings import ProjectDecl
from ..tables import table_formulas as cexpr

if TYPE_CHECKING:
    from ..packages.declarations import Declarations

BASE = "base"
DISTANCE = "distance"  # what a formula calls the distance to the zone that was chosen
EVERYONE = "everyone"
MOST = 40  # the values that a choice may have
FEW = 20  # a share of fewer people than this says too little to rank a column by
SURE = 2.0  # sampling errors
ZONES = "zones"
PLACE = re.compile(r"zone|\btaz|_taz|maz\b|(^|[._])id$", re.IGNORECASE)  # a column that names one place or one thing
_DISTANCE = re.compile(r"(^|_)DIST(ANCE)?($|_)", re.IGNORECASE)
_LACKS = re.compile(r'unable to find column "([^"]+)"')  # as Polars says it
_HOME = ("home_zone_id", "home_zone", "home")
_LINKS = 2  # how many links away a column is offered from


@dataclass(frozen=True)
class Of:
    """What is looked at: a choice, as the column that holds it, and the survey that says what people chose."""

    table: str
    choice: str  # a column of the table, or a formula
    survey: calibration.Survey
    where: str | None = None
    label: str = "look"  # the file that asks, for messages
    observed: str | None = None  # the column of it that the survey has, where that is another
    reads: tuple[str, ...] = ()  # columns that the model of it reads, offered too


@dataclass(frozen=True)
class Look:
    """A choice in the survey beside the model, by the groups of one column."""

    table: pl.DataFrame
    """A row for each group and choice: `people` the survey has of the group and how many `chose` it, the share `observed` and its
    sampling `error`, the share of the `model`, the `gap` between them, and whether it is `clear`, more than chance would give."""
    by: str | None
    run: str | None
    """The saved run that is beside the survey; None where the project has none yet, and then `model` is empty."""
    choice: str
    where: str | None = None
    behind: tuple[int, ...] = ()
    """How many of the saved run are behind each row of the table, as `chose` is of the survey."""

    @property
    def misfit(self) -> float:
        """How far the model is from the survey over all the groups, beyond what chance gives: 0.05 is about 5 percentage points."""
        return _misfit(self.table)


# ---------------------------------------------------------------------------- the two sides
@dataclass
class Side:
    """The tables of the survey, or those of a saved run."""

    project: Project
    of: Of
    weights: Mapping[str, str | float] = field(default_factory=dict)

    def columns(self, formulas: Mapping[str, str]) -> pl.DataFrame:
        """The table, of the rows that count, with a column for each formula and `__w`, the weight."""
        constants, skims = self.project.declarations.constants, self.project.world.current_skims()
        weight = self.weights.get(self.of.table)
        wanted = {**formulas, **({"__w": weight} if isinstance(weight, str) else {})}
        trees = {name: cexpr.parse(text) for name, text in wanted.items()}
        where = None if self.of.where is None else cexpr.parse(self.of.where)
        reads = {c for t in [*trees.values(), *([where] if where else [])] for c in cexpr.names(t) | cexpr.paths(t)}
        df = self.project._following(self.of.table, reads)
        if where is not None:
            df = df.filter(cexpr.condition(where, skims, df.schema, constants))
        out = df.select(cexpr.to_polars(t, skims, df.schema, constants).alias(n) for n, t in trees.items())
        if weight is None and WEIGHT in df.columns:
            out = out.with_columns(df[WEIGHT].alias("__w"))
        elif not isinstance(weight, str):
            out = out.with_columns(pl.lit(float(1 if weight is None else weight)).alias("__w"))
        w = pl.col("__w").cast(pl.Float64).fill_nan(None).fill_null(0.0)
        return out.with_columns(w).filter(pl.col("__w") > 0)


class Looking:
    """A survey and a saved run, opened once for as many looks as are asked for. Use it in a `with`."""

    def __init__(self, decl: ProjectDecl, of: Of, survey: Side, run: str | None, model: Side | None) -> None:
        self.decl, self.of, self.survey, self.run, self.model = decl, of, survey, run, model

    @cached_property
    def distance(self) -> str | None:
        """The formula of the distance to the zone that was chosen, where the project has one."""
        return self._distance(self.of.observed or self.of.choice)

    def _distance(self, choice: str) -> str | None:
        return distance(self.survey.project, self.of.table, choice)

    @cached_property
    def choice(self) -> str:
        """What is counted: the choice, or of a zone how far it is, as the zones themselves are too many."""
        if self.of.choice not in _to_zones(self.survey.project.declarations, self.of.table):
            return self.of.choice
        if self.distance is None:
            raise SpecError(
                f"{self.of.table}.{self.of.choice} is a zone, and the project has no skim of distances to count it by"
            )
        return self.distance

    def _observed(self, formula: str) -> str:
        """A formula as the survey has it, where its column of the choice has a name of its own."""
        if self.of.observed is None or formula not in (self.choice, self.distance):
            return formula
        return self.of.observed if formula == self.of.choice else self.distance or formula

    @property
    def chosen(self) -> str:
        return DISTANCE if self.choice != self.of.choice else self.of.choice

    def offered(self) -> dict[str, str]:
        """The columns that the people can be told apart by, and the formula of each."""
        out = offered(self.survey.project.declarations, self.of)
        if self.distance is not None and self.choice == self.of.choice:
            out[DISTANCE] = self.distance
        return out

    def at(self, by: str | None, together: Mapping[str, Sequence[str]] | None = None) -> Look:
        formula = None if by is None else self.offered().get(by, by)
        if formula == DISTANCE:
            raise SpecError(f"the project has no skim of distances, or {self.of.table} no zone to measure them to")
        wanted = {"choice": self.choice, **({"by": formula} if formula else {})}
        seen = {name: self._observed(text) for name, text in wanted.items()}
        if self.of.observed is not None and self.choice != self.of.choice:  # a zone under another name in the survey
            wanted = {n: (self._distance(self.of.choice) or t) if t == self.distance else t for n, t in wanted.items()}
        try:
            sides = [self.survey.columns(seen), None if self.model is None else self.model.columns(wanted)]
        except pl.exceptions.ColumnNotFoundError as exc:
            lacks = (found := _LACKS.search(str(exc))) and found[1] or by
            many = self.offered()
            raise SpecError(
                f"{self.of.label}: the survey and the run have no column {lacks} of {self.of.table}"
                + near(str(lacks), many, f"; they can be told apart by {', '.join(many)}")
            ) from None
        table, behind = self._table(sides, by, together or {})
        return Look(table, by, self.run, self.chosen, self.of.where, behind)

    def _table(
        self, sides: list[pl.DataFrame | None], by: str | None, together: Mapping[str, Sequence[str]]
    ) -> tuple[pl.DataFrame, tuple[int, ...]]:
        there = [s for s in sides if s is not None]
        choices, at_choice = _cut([s["choice"] for s in there], whole=self.choice == self.of.choice, together=together)
        if by is None:
            groups, at_group = [EVERYONE], [np.zeros(s.height, np.int64) for s in there]
        else:
            groups, at_group = _cut([s["by"] for s in there])
        counted = [_shares(s["__w"], g, c, len(groups), len(choices)) for s, g, c in zip(there, at_group, at_choice)]
        seen = counted[0]
        model = counted[1] if len(counted) > 1 else None
        rows, behind = [], list[int]()
        for g, group in enumerate(groups):
            for c, choice in enumerate(choices):
                if not seen.n[g] or (not seen.k[g, c] and (model is None or not model.share[g, c])):
                    continue
                has = None if model is None or not model.n[g] else float(model.share[g, c])
                gap = None if has is None else has - float(seen.share[g, c])
                both = float(np.hypot(seen.error[g, c], 0.0 if model is None else model.error[g, c]))
                behind.append(0 if model is None else int(model.k[g, c]))
                rows.append(
                    {
                        "group": group,
                        "choice": choice,
                        "people": int(seen.n[g]),
                        "chose": int(seen.k[g, c]),
                        "observed": float(seen.share[g, c]),
                        "error": float(seen.error[g, c]),
                        "model": has,
                        "gap": gap,
                        "clear": None if gap is None else abs(gap) > SURE * both,
                        "noise": None if model is None else float(model.error[g, c]),
                    }
                )
        if not rows:
            raise SpecError(f"the survey has nobody that {self.of.table}.{self.chosen} says something of")
        return pl.DataFrame(rows, schema=SCHEMA), tuple(behind)

    def misses(self, told: Callable[[Look], pl.DataFrame] | None = None) -> pl.DataFrame:
        """Each column that the people can be told apart by, the one by which the model is furthest from the survey first.
        told: of a look, the rows of its table that one may be named from; those of FEW people or more when not given."""
        if self.model is None:
            raise SpecError("there is no saved run to set beside the survey: run the model first (`choicegraph run`)")
        all_ = self.at(None)
        found = [(EVERYONE, all_)]
        for name in self.offered():
            try:
                found.append((name, self.at(name)))
            except (ChoicegraphError, pl.exceptions.PolarsError, KeyError, ValueError, TypeError):
                continue  # a column that one of the two does not have
        rows, had = [], set[tuple]()
        for name, one in found:
            t = told(one) if told else one.table.filter(pl.col("chose") >= FEW)
            if t["group"].n_unique() < 2 and name != EVERYONE or not t.height:
                continue
            same = tuple(t["people"]), tuple(t["chose"])
            if same in had:  # another column that says the same of everyone
                continue
            had.add(same)
            worst = t.sort(pl.col("clear").fill_null(False), pl.col("gap").abs().fill_null(0), descending=True).row(
                0, named=True
            )
            rows.append({"by": name, "misfit": one.misfit, **{k: worst[k] for k in WORST}})
        rows.sort(key=lambda r: -r["misfit"])
        return pl.DataFrame(rows, schema={"by": pl.String, "misfit": pl.Float64, **{k: SCHEMA[k] for k in WORST}})


SCHEMA: dict[str, Any] = {
    "group": pl.String,
    "choice": pl.String,
    "people": pl.Int64,
    "chose": pl.Int64,
    "observed": pl.Float64,
    "error": pl.Float64,
    "model": pl.Float64,
    "gap": pl.Float64,
    "clear": pl.Boolean,
    "noise": pl.Float64,
}
WORST = ("group", "choice", "people", "chose", "observed", "model", "gap", "clear")


@contextmanager
def looking(decl: ProjectDecl, of: Of, run: str | None = None, alone: bool = False) -> Iterator[Looking]:
    """Open the survey, and the saved run: the one that is named, or the base run where there is one. alone: no run, as none
    has a column of this choice."""
    summary = {"from": of.table, "share_of": of.observed or of.choice, **({"where": of.where} if of.where else {})}
    goal = calibration.Goal("look", summary, tolerance=1, where=of.label, surveyed=True)
    folder = runs.run_folder(decl.root, run or BASE)
    there = not alone and folder.is_dir() and runs.read(folder).get("status") == "finished"
    if run and not there:
        raise SpecError(f"there is no finished run {run} to look at")
    with survey_targets.opened(decl, [goal], of.survey, Path(), of.label, "look") as (survey, _):
        model = Side(Project.load(folder), of) if there else None
        yield Looking(decl, of, Side(survey, of, of.survey.weights), folder.name if there else None, model)


# ---------------------------------------------------------------------------- counting
@dataclass(frozen=True)
class _Counted:
    n: np.ndarray  # rows of each group
    k: np.ndarray  # rows of each group and choice
    share: np.ndarray
    error: np.ndarray


def _shares(weight: pl.Series, group: np.ndarray, choice: np.ndarray, groups: int, choices: int) -> _Counted:
    w = weight.to_numpy()
    there = (group >= 0) & (choice >= 0)
    w, cell = w[there], group[there] * choices + choice[there]
    k = np.bincount(cell, minlength=groups * choices).reshape(groups, choices)
    of = np.bincount(cell, w, groups * choices).reshape(groups, choices)
    whole = of.sum(1, keepdims=True)
    square = np.bincount(group[there], w * w, groups)[:, None]
    with np.errstate(invalid="ignore", divide="ignore"):
        share = np.nan_to_num(of / whole)
        behind = np.nan_to_num(whole**2 / square)  # as many people as the weights leave them worth
        error = np.nan_to_num(np.sqrt(share * (1 - share) / behind))
    return _Counted(k.sum(1), k, share, error)


def _cut(
    sides: list[pl.Series], whole: bool = False, together: Mapping[str, Sequence[str]] | None = None
) -> tuple[list[str], list[np.ndarray]]:
    """The groups of the values of both sides, and the place of each value's (-1: it has none). whole: every value is a group."""
    numbers = all(s.dtype.is_numeric() for s in sides)
    sides = [
        s.replace_strict({True: "yes", False: "no"}, return_dtype=pl.String) if s.dtype == pl.Boolean else s
        for s in sides
    ]
    each = [s.cast(pl.Float64 if numbers else pl.String).alias("v") for s in sides]
    if together and not numbers:
        other = {value: name for name, values in together.items() for value in values}
        each = [s.replace(other) for s in each]
    every = pl.concat(each)
    if not numbers and whole:
        names = every.drop_nulls().value_counts(sort=True)["v"].to_list()
        if len(names) > MOST:
            raise SpecError(f"the choice has {len(names):,} values, too many to show beside each other")
        at = np.concatenate(
            [
                s.to_frame()
                .join(pl.DataFrame({"v": names}).with_row_index("at"), on="v", how="left", maintain_order="left")["at"]
                .cast(pl.Int64)
                .fill_null(-1)
                .to_numpy()
                for s in each
            ]
        )
        labels = names
    else:
        groups, at = grouped(every)
        labels = [said(g) for g in groups]
        if groups and groups[-1].empty:
            at = np.where(at == len(groups) - 1, -1, at)
            labels = labels[:-1]
    parts, start = [], 0
    for s in each:
        parts.append(at[start : start + len(s)].astype(np.int64))
        start += len(s)
    return labels, parts


def said(group: Group) -> str:
    """A group as a table names it: `5 to 10`, `under 2`, `20 or more`."""
    if group.others:
        return f"{group.others:,} others"
    if group.low is None and group.high is None:
        v = group.value
        return f"{v:,g}" if isinstance(v, float) else str(v)
    low, high = group.low, group.high
    if low is None:
        return f"under {high:,g}"
    if high is None:
        return f"{low:,g} or more"
    if group.whole:
        return f"{low:,g}" if high - 1 == low else f"{low:,g} to {high - 1:,g}"
    return f"{low:,g} to {high:,g}"


def _misfit(table: pl.DataFrame) -> float:
    """The root of the mean squared gap of the groups beyond chance, each group by its people, over the choices of a group."""
    t = table.drop_nulls("gap")
    if not t.height:
        return 0.0
    chance = pl.col("error") ** 2 + pl.col("noise") ** 2
    each = t.group_by("group").agg(pl.col("people").first(), (pl.col("gap") ** 2 - chance).sum().alias("s"))
    return float(np.sqrt(max(0.0, np.average(each["s"].to_numpy(), weights=each["people"].to_numpy()))))


# ---------------------------------------------------------------------------- the columns
def offered(decl: Declarations, of: Of) -> dict[str, str]:
    """The columns of the table and of those that its links lead to, without what names one place or one thing."""
    out: dict[str, str] = {}

    def add(table: str, path: str, far: int) -> None:
        entity = decl.entities[table]
        links = decl.one_links(table)
        named = {link.name for link in links}
        for column in [*entity.attrs, *entity.derived]:
            formula = entity.derived.get(column)
            if (
                column in named
                or column == entity.key
                or column.startswith("_")
                or (column in entity.attrs and entity.attrs[column].draw is not None)  # drawn at random: no one's own
                or PLACE.search(column)
                or (not path and column in (of.choice, of.observed))
                or (formula is not None and (path or cexpr.aggregates(cexpr.parse(formula))))
            ):
                continue
            out.setdefault(f"{path}{column}", f"{path}{column}")
        if far:
            for link in links:
                if link.target not in (table, of.table, ZONES) and link.target in decl.entities:
                    if f"{path}{link.name}".count(".") < _LINKS and not link.missing:
                        add(link.target, f"{path}{link.name}.", far - 1)

    add(of.table, "", _LINKS)
    return out | {r: r for r in of.reads if r not in out and not PLACE.search(r)}


def is_distance(skim: str) -> bool:
    """Whether the name of a skim says that it is a distance."""
    return bool(_DISTANCE.search(skim))


def _to_zones(decl: Declarations, table: str) -> list[str]:
    return [link.name for link in decl.one_links(table) if link.target == ZONES]


def distance(project: Project, table: str, choice: str) -> str | None:
    """The distance from where the rows of a table start to the zone that they go to: from their origin, else from home."""
    skims, decl = project.world.current_skims(), project.declarations
    if skims is None:
        return None
    names = sorted((n for n in skims.names() if _DISTANCE.search(n)), key=lambda n: (len(n), n))
    here = _to_zones(decl, table)
    to = next((n for n in (choice, "destination", *here) if n in here and n not in _HOME and n != "origin"), None)
    start = "origin" if "origin" in here else _home(decl, table)
    if not names or to is None or start is None:
        return None
    period = next((p for p in [*skims.periods(), "ALL"] if skims.has(names[0], p)), None)
    return None if period is None else f"skim('{names[0]}', '{period}', {start}, {to})"


def _home(decl: Declarations, table: str, path: str = "", far: int = 3) -> str | None:
    """The way from a table to the zone of a home: `person.household.home_zone_id`."""
    links = decl.one_links(table)
    for link in links:
        if link.target == ZONES and "home" in link.name:
            return path + link.name
    if far:
        for link in links:
            if link.target not in (table, ZONES) and (
                found := _home(decl, link.target, f"{path}{link.name}.", far - 1)
            ):
                return found
    return None
