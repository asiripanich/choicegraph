"""Why a group of a model's choosers took an alternative more or less often than everyone, and how often they would if only one
thing about them were another, for the questions that the Explain screen asks of a whole model (core.explain.whole_model counts what they
took).

The model is called again on the rows of the run, for an even sample of its choosers: what each part of the utility adds
to a share (core.choices.why_share_differs), and the shares where a column holds other values than it did. It takes probabilities and draws
nothing, so any run can answer, with explicit error terms or without.
"""

from __future__ import annotations

import ast
from collections import OrderedDict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from time import perf_counter
from typing import TypeVar

import numpy as np
import polars as pl

from ...engine import BoundModel
from ...errors import DataError, SpecError
from ...utility_labels import SAMPLE_CORRECTION, parts_of
from ..choices import why_share_differs
from ..choices.why_share_differs import Reasons, Weighed
from ..packages.declarations import HOUSEHOLDS
from ..packages.step_dependencies import node_id, stored
from ..project import Project
from ..result_tables.choice_sets import HOMES
from ..result_tables.index import Index
from ..saved.explain_choices import names_of
from ..saved.explain_question import Asked
from .option_names import Options
from .run_to_read import OpenRun
from .whole_model import FAR, Column, Split, Whole

T = TypeVar("T")
CHOOSERS = 20_000  # the choosers that the reasons are worked out for
ENOUGH = 2_000  # of a group: one with fewer in the sample gets a sample of its own
CELLS = 1_000_000  # choosers times alternatives, which bounds the sample of a model with many
MOVED = 5_000  # the choosers of a curve, who are asked again at each point of it
POINTS = 9  # of a curve, evenly apart
MORE = 12  # points that go where it bends most
FEW = 12  # the values that a column has so few of that each is a point
STEP = 0.02  # a share that changes by more than this between two points is looked at again between them
PATIENCE = 6.0  # seconds: once a curve has taken so long, it is drawn with the points it has
OPEN = 3  # models whose sample is kept


@dataclass(frozen=True)
class Homes:
    """Households whose rows are read."""

    keys: list[int]
    all: bool  # whether the run has no others


@dataclass(frozen=True)
class Counts:
    """A term of the utility: how much a value counts."""

    name: str  # of the coefficient; "": the value counts as it is
    low: float  # the coefficient: one number, or from one to another where it is not the same for everyone
    high: float
    value: str  # an expression
    option: int | None  # the alternative that it is a term of; None where the alternatives are rows of a table


@dataclass(frozen=True)
class Why:
    """From the share of everyone that took a line to that of a group, in shares of 1."""

    parts: dict[str, float]  # label -> what it adds
    available: float  # what is left with every part at its average: what they had to choose from
    rest: float  # what the model did not expect of them, which is the chance of the draws
    terms: dict[str, list[Counts]]  # label -> what is under it


@dataclass(frozen=True)
class Curve:
    """The share of each line, were a column to hold another value for everybody who is asked about, or for the one chooser."""

    x: list[float]
    shares: list[list[float]]  # of each x, the share of each line
    now: float | None = None  # what the one chooser holds


@dataclass
class _Sample:
    """Some choosers of a model, and what the model makes of them."""

    at: np.ndarray  # their places among the choosers of the whole
    found: list[Weighed]
    means: dict[str, np.ndarray]
    reasons: dict[int, Reasons]  # line -> what was worked out of it


class Everyone:
    """The models of an open run, asked about one after another."""

    def __init__(self, run: OpenRun, options: Options) -> None:
        self.run, self.options = run, options
        self._wholes: OrderedDict[tuple, Whole] = OrderedDict()
        self._samples: OrderedDict[Whole, _Sample] = OrderedDict()
        self._part: tuple[list[int], Project] | None = None  # the households that were read last, and their rows
        self._curves: OrderedDict[tuple, Curve] = OrderedDict()

    # ------------------------------------------------------------------ what was chosen
    def whole(
        self, index: Index, model: str, kept: np.ndarray | None = None, under: str = "", asked: int | None = None
    ) -> Whole:
        """Every choice of a model. kept: the rows of the choosers' table that filters keep; under: what these filters are. asked: as
        for Whole."""
        if model not in self.run.project.log.models:
            raise SpecError(f"{self.run.folder.name} has no choices of a model {model!r}")
        key = (model, under, asked)
        if key not in self._wholes:
            found = Whole(self.run, self.options, index, model, kept, asked)
            if asked is not None and found.lines.far is None:
                plain = self._wholes.get((model, under, None)) or Whole(
                    self.run, self.options, index, model, kept, None
                )
                if plain.lines.lines == found.lines.lines:
                    found = self._wholes[model, under, None] = plain
            self._wholes[key] = found
        self._wholes.move_to_end(key)
        while len(self._wholes) > 2 * OPEN:
            self._wholes.popitem(last=False)
        return self._wholes[key]

    # ------------------------------------------------------------------ why
    def why(self, index: Index, whole: Whole, line: int, split: Split, group: int) -> Callable[[], Why]:
        """Why this share of the group took the line, and not the share of everyone. The index is read now; what comes back calls the
        model, which may take seconds and raises one of core.saved.explain_choices.CANNOT where it can't be called again."""
        at = _even(len(whole), min(CHOOSERS, self._room(whole)))
        homes = self._homes(index, whole, at)
        theirs = np.flatnonzero(split.at == group)
        own = theirs[_even(len(theirs), ENOUGH)]
        enough = np.isin(at, theirs).sum() >= len(own)
        own_homes = None if enough else self._homes(index, whole, own)

        def work_out() -> Why:
            sample = self._sample(whole, at, homes)
            every = self._reasons(whole, sample, line)
            if own_homes is None:
                found, some = every, np.isin(sample.at, theirs)
                weight = np.where(some, whole.weight[sample.at], 0.0)
            else:
                held = self._weighed(whole, own, own_homes)
                there = own[_among(whole.keys[own], held)]
                found = _reasons(held, sample.means, line, whole.keys[there])
                weight = whole.weight[there]
            of_all = whole.weight[sample.at]

            def apart(values: Callable[[Reasons], np.ndarray]) -> np.ndarray:
                return _mean(values(found), weight) - _mean(values(every), of_all)

            adds = dict(zip(sample.means, apart(lambda r: r.parts).tolist(), strict=True))
            available = float(apart(lambda r: r.start)) + adds.pop(SAMPLE_CORRECTION, 0.0)
            gap = float(split.share(line)[group] - whole.took[line] / max(whole.total, 1e-9))
            return Why(adds, available, gap - available - sum(adds.values()), self._terms(sample, line))

        return work_out

    def _terms(self, sample: _Sample, line: int) -> dict[str, list[Counts]]:
        """label -> the terms under it, those of the line's own alternatives first: the others count too, as a better one of them
        makes the line less likely."""
        own, others = dict[str, dict[Counts, None]](), dict[str, dict[Counts, None]]()
        for w in sample.found:
            b, its = w.bound, (w.line == line).any(axis=0)
            if not b.n:
                continue
            options = np.broadcast_to(b.option_values(), w.line.shape)[0]
            for j, alternative in enumerate(b.spec.alternatives):
                found = own if b.spec.alternatives_from or its[j] else others
                option = None if b.spec.alternatives_from else int(options[j])
                for term in alternative.terms:
                    value = b.coef(term.coef) if term.coef is not None else np.ones(1)
                    low, high = float(np.min(value)), float(np.max(value))
                    for part in parts_of(b.spec, term):
                        its_term = Counts(term.coef or "", low, high, ast.unparse(part.data), option)
                        found.setdefault(part.label, {})[its_term] = None
        return {label: list(own.get(label, {}) | others.get(label, {})) for label in {**own, **others}}

    def _reasons(self, whole: Whole, sample: _Sample, line: int) -> Reasons:
        if line not in sample.reasons:
            sample.reasons[line] = _reasons(sample.found, sample.means, line, whole.keys[sample.at])
        return sample.reasons[line]

    def _sample(self, whole: Whole, at: np.ndarray, homes: Homes) -> _Sample:
        if whole not in self._samples:
            found = self._weighed(whole, at, homes)
            at = at[_among(whole.keys[at], found)]  # a few may have nothing to choose from any more
            self._samples[whole] = _Sample(at, found, why_share_differs.averages(found, whole.keys[at]), {})
            while len(self._samples) > OPEN:
                self._samples.popitem(last=False)
        self._samples.move_to_end(whole)
        return self._samples[whole]

    def _room(self, whole: Whole) -> int:
        """How many choosers of a model are asked at most."""
        return max(CELLS // max(self._alternatives(whole), 1), 1)

    def _alternatives(self, whole: Whole) -> int:
        spec, labels = whole.spec, self.run.project.log.models[whole.model].labels
        if (sample := getattr(spec, "sample", None)) is not None:
            return int(getattr(sample, "size", 0) or 30)
        zones = self.run.tables.zones
        if zones is not None and getattr(spec, "alternatives_from", None) == zones:
            return self.run.columns.height(zones)
        return len(labels) if labels is not None else len(whole.taken)

    def _weighed(self, whole: Whole, at: np.ndarray, homes: Homes) -> list[Weighed]:
        by_option = whole.lines.far is None and getattr(whole.spec, "sample", None) is None
        return self._ask(
            self._rows(whole, homes),
            whole.model,
            whole.keys[at],
            lambda b: why_share_differs.weighed(b, lambda b: whole.lines.of(b.ids, b.option_values()), by_option),
        )

    # ------------------------------------------------------------------ only one thing changed
    def curve(self, index: Index, whole: Whole, by: Column) -> Callable[[], Curve]:
        """The share of each line, were everybody to hold the same in this column, for one value after another. What comes back
        calls the model, as `why` does."""
        key = (whole, by)
        if (found := self._curves.get(key)) is not None:
            self._curves.move_to_end(key)
            return lambda: found
        at = _even(len(whole), min(MOVED, max(self._room(whole) // 2, 1)))
        held, homes = _numbers(index.held_by(whole.table, by, whole.rows[at])), self._homes(index, whole, at)

        def work_out() -> Curve:
            self._curves[key] = curve = self._moved(self._rows(whole, homes), whole, by, whole.keys[at], held)
            while len(self._curves) > 4 * OPEN:
                self._curves.popitem(last=False)
            return curve

        return work_out

    def curve_of_one(self, index: Index, part: Project, whole: Whole, by: Column, key: int) -> Callable[[], Curve]:
        """The same for one chooser, whose household `part` has. Only what is theirs takes another value: their own row, or the one
        of their tour, home or zone, and not those of the others of the home or of other zones."""
        held = _numbers(index.held_by(whole.table, by, whole.rows[_even(len(whole), MOVED)]))
        own = _numbers(index.held_by(whole.table, by, whole.rows[whole.keys == key]))
        here = float(own[0]) if len(own) else None
        links = index.path(whole.table, by).rpartition(".")[0]  # from the chooser to the row that holds the column

        def work_out() -> Curve:
            rows = _theirs(part, whole.table, key, links)
            found = self._moved(part, whole, by, np.array([key]), held, here, rows)
            return Curve(found.x, found.shares, here)

        return work_out

    def _moved(
        self,
        part: Project,
        whole: Whole,
        by: Column,
        keys: np.ndarray,
        held: np.ndarray,
        here: float | None = None,
        rows: list[int] | None = None,
    ) -> Curve:
        """held: what choosers of the run hold, which says how far the curve goes. rows: the only rows that take another value
        (None: every row of the table)."""
        each = np.unique(held)
        whole_numbers = bool((each == np.round(each)).all())

        def at(value: float) -> np.ndarray:
            with holding(part, _table_of(part, by), by[1].rpartition(".")[2], value, rows):
                found = self._ask(
                    part,
                    whole.model,
                    keys,
                    lambda b: why_share_differs.shares(
                        b, lambda b: whole.lines.of(b.ids, b.option_values()), len(whole.lines)
                    ),
                    terms=False,
                )
            ids, shares = (np.concatenate([f[k] for f in found]) for k in (0, 1))
            return shares[np.isin(ids, keys)].mean(axis=0)

        began = perf_counter()
        found = {value: at(value) for value in points(held, here)}
        for _ in range(0 if len(each) <= FEW else MORE):
            if perf_counter() - began > PATIENCE:
                break
            its = sorted(found)
            least = max((its[-1] - its[0]) / 200, 1.0 if whole_numbers else 0.0)
            steps = [(float(np.abs(found[b] - found[a]).max()), a, b) for a, b in zip(its, its[1:]) if b - a > least]
            far, a, b = max(steps, default=(0.0, 0.0, 0.0))
            if far < STEP:
                break
            middle = float(round((a + b) / 2)) if whole_numbers else (a + b) / 2
            found[middle] = at(middle)
        its = sorted(found)
        return Curve(its, [found[value].tolist() for value in its])

    def movable(self, index: Index, whole: Whole) -> list[Column]:
        """The columns of numbers that the model goes by, each by itself: a curve can be made of them."""
        decl, project = self.run.decl, self.run.project
        step = self.options.step(whole.model)
        at = next(((p, i) for p, i in project.plan.steps if decl.packages[p].steps[i] is step), None)
        if at is None:
            return []
        reads = next((t.reads for t in project.graph.touched if t.step == node_id(*at)), set())
        behind, zones = stored(decl, reads), whole.of_zones()
        ends = [column.rpartition(".")[2] for _, column in zones]
        out = []
        for by in whole.candidates(index):
            if by[1] == FAR:
                continue
            last = by[1].rpartition(".")[2]
            # a zone that is home to one is where another goes: only what the model reads at one end can change at that end alone
            goes_by = by in zones and ends.count(last) == 1 if "." in by[1] else by in behind
            if goes_by and whole.is_amount(index, by) and not whole.counts_rows(index, by):
                out.append(by)
        given = [by for by in out if by[1] not in decl.entities[by[0]].derived]
        origins = {whole.origins(index, by) for by in given}
        # what is worked out from one column alone, such as income in thousands, moves with it
        return [by for by in out if by in given or whole.origins(index, by) not in origins]

    # ------------------------------------------------------------------ the rows
    def _ask(
        self, part: Project, model: str, keys: np.ndarray, make: Callable[[BoundModel], T], terms: bool = True
    ) -> list[T]:
        choices = pl.DataFrame({"key": keys})
        asked = Asked(part, model, names_of(part, model), choices, None)
        return asked.compute(choices, lambda call, some: call.each(some["key"], make, terms))[0]

    def _homes(self, index: Index, whole: Whole, at: np.ndarray) -> Homes:
        """The households that these choosers are of."""
        homes = index.households_of(whole.table)[whole.rows[at]]
        every = index.keys(HOUSEHOLDS)
        keys = every[np.unique(homes[homes >= 0])]
        if len(keys) < len(every) <= HOMES and self.run.project.model(whole.model).counted_over_all():
            keys = every
        return Homes(keys.sort().to_list(), len(keys) == len(every))

    def _rows(self, whole: Whole, homes: Homes) -> Project:
        if self._part is None or self._part[0] != homes.keys:
            self._part = None  # before the next are read, as both may not fit
            self._part = homes.keys, self.run.project._of_household(*homes.keys)
        part = self._part[1]
        self.run.lend_skims(part)
        if not homes.all and (counted := part.model(whole.model).counted_over_all()):
            raise DataError(
                f"it reads {', '.join(counted)}, which counts rows of every household, and only some of them are read here"
            )
        return part


# --------------------------------------------------------------------------- what a column holds, for a while
@contextmanager
def holding(part: Project, table: str, column: str, value: float, rows: list[int] | None = None) -> Iterator[None]:
    """The rows of the table have this value in the column until the end of the block; what is worked out from it follows.
    rows: the keys of the only rows that take it (None: every row)."""
    entity, world = part.declarations.entities[table], part.world
    these = pl.lit(True) if rows is None else pl.col(entity.key).is_in(rows)
    if column in entity.derived:
        new = pl.when(these).then(pl.lit(value)).otherwise(pl.col(column)).alias(column)
        world._hold(table, part.view(table, {column}).select(entity.key, new))
        try:
            yield
        finally:
            world._changed({(table, column)})  # which has it worked out again
        return
    was_held = part.view(table, set(), wide=False).select(entity.key, column)
    dtype = was_held.schema[column]
    new = pl.when(these).then(pl.lit(value).cast(dtype, strict=False)).otherwise(pl.col(column)).alias(column)
    world.update(table, was_held.with_columns(new))
    try:
        yield
    finally:
        world.update(table, was_held)


def points(held: np.ndarray, here: float | None = None) -> list[float]:
    """Where a curve is worked out first: each value of a column that has a few, else round numbers from the lowest to the highest
    that more than a few choosers hold. here: a value to go as far as."""
    if not len(held):
        return []
    each = np.unique(held)
    if len(each) <= FEW:
        return sorted({*each.tolist(), *([] if here is None else [here])})
    low, high = np.quantile(held, [0.01, 0.98])
    if here is not None:
        low, high = min(low, here), max(high, here)
    wide = (high - low) / (POINTS - 1)
    if wide <= 0:
        return sorted({float(low), float(high)})
    ten = 10.0 ** np.floor(np.log10(wide))
    step = next(k * ten for k in (1, 2, 2.5, 5, 10) if k * ten >= wide * 0.999)
    first = np.floor(low / step) * step
    found = [float(round(first + k * step, 9)) for k in range(POINTS + 2)]
    whole = bool((each == np.round(each)).all())
    least = float(each.min())
    found = [max(x, least) if x < least else x for x in found if x < high + step * 0.999]
    # the chooser's own value is a point too: the page marks the nearest one as it is
    return sorted({float(round(x)) if whole else x for x in found} | ({here} if here is not None else set()))


def _theirs(part: Project, table: str, key: int, links: str) -> list[int]:
    """The keys of the row at the end of the links from a chooser: itself where there are none, no row where a link is blank."""
    if not links:
        return [key]
    mine = pl.col(part.declarations.entities[table].key) == key
    return part._following(table, {links}).filter(mine)[links].drop_nulls().to_list()


def _table_of(part: Project, by: Column) -> str:
    """The table that has the column at the end of the links."""
    table, name = by
    for link in name.split(".")[:-1]:
        on = part.declarations.link(table, link)
        assert on is not None
        table = on.target
    return table


# --------------------------------------------------------------------------- some of them
def _even(n: int, most: int) -> np.ndarray:
    """At most so many places out of n, evenly spaced."""
    return np.arange(n) if n <= most else np.linspace(0, n - 1, most).round().astype(np.int64)


def _numbers(held: pl.Series) -> np.ndarray:
    found = held.cast(pl.Float64).drop_nulls().to_numpy()
    return found[np.isfinite(found)]


def _among(keys: np.ndarray, found: Sequence[Weighed]) -> np.ndarray:
    return np.isin(keys, np.concatenate([w.ids for w in found]) if found else np.empty(0, np.int64))


def _reasons(found: Sequence[Weighed], means: dict[str, np.ndarray], line: int, keys: np.ndarray) -> Reasons:
    """Of the choosers with these keys, in their order."""
    each = [why_share_differs.reasons(w, means, line) for w in found]
    ids, start, now, parts = (
        np.concatenate([getattr(r, name) for r in each]) for name in ("ids", "start", "now", "parts")
    )
    order = np.argsort(ids)
    at = order[np.searchsorted(ids, keys, sorter=order)]
    return Reasons(keys, start[at], now[at], parts[at])


def _mean(values: np.ndarray, weight: np.ndarray) -> np.ndarray:
    return weight @ values / max(float(weight.sum()), 1e-9)
