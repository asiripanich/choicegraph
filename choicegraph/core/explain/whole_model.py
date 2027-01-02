"""Every choice of one model of a saved run: how many took each of its lines (core.explain.grouped_options), and how the groups of its choosers
differ in that. Counted from the whole choice log, so nothing is worked out again and nothing is a sample; why a group
differs is core.explain.why_group_differs's.
"""

from __future__ import annotations

import ast
from collections.abc import Collection
from dataclasses import dataclass
from functools import cached_property

import numpy as np
import polars as pl

from ..packages.declarations import HOUSEHOLDS, Declarations
from ..packages.step_dependencies import node_id, read_by, stored
from ..result_tables.choice_sets import Group, grouped
from ..result_tables.filter_reach import above
from ..result_tables.index import Index
from ..result_tables.run_columns import rows_of
from ..tables import table_formulas as cexpr
from . import grouped_options, one_choice
from .grouped_options import Lines
from .option_names import Options
from .run_to_read import OpenRun

SHOWN = 6  # the columns whose groups differ most
RANKED = 50_000  # the choosers, evenly picked, by which those are found
FAR = "(distance)"  # in the place of a column: how far it is from where a chooser starts to where they go
KEPT = 12  # splits of every chooser that are kept, a byte each
ALIKE = 0.98  # two columns that put this many choosers in the same groups say the same

Column = tuple[str, str]  # a table that the choosers belong to, or theirs, and a column of it


@dataclass(frozen=True)
class Split:
    """The choosers by what they hold in a column."""

    by: Column
    groups: list[Group]
    at: np.ndarray  # the place of each chooser's group
    of: np.ndarray  # (groups,): its choosers
    took: np.ndarray  # (groups, lines): those of them that took each
    mean: np.ndarray | None = None  # (groups,): what they hold on average; None where these are no numbers

    def share(self, line: int) -> np.ndarray:
        return self.took[:, line] / np.maximum(self.of, 1e-9)

    def apart(self, line: int) -> float:
        """How far the groups are from each other in the share that took the line."""
        share, weight = self.share(line), self.of / max(self.of.sum(), 1e-9)
        return float(np.sqrt((weight * (share - weight @ share) ** 2).sum()))


class Whole:
    _between: grouped_options.Far | None = (
        None  # of a model whose choosers go from one zone to another, how far that is
    )

    def __init__(
        self, run: OpenRun, options: Options, index: Index, model: str, kept: np.ndarray | None, asked: int | None
    ) -> None:
        """kept: the rows of the choosers' table that are asked about (None: all). asked: an option that is to have a line of its
        own where the others are put together."""
        info = run.project.log.models[model]
        self.run, self.options, self.model, self.table = run, options, model, info.chooser
        found = run.project.log.choices(model, run=run.project.run_id, columns=["key", "option", "weight"])
        found = found.unique("key", keep="last", maintain_order=True)  # of a loop, those of its last iteration
        rows = rows_of(found["key"], index.keys(self.table))
        here = rows >= 0
        if kept is not None:
            here &= kept[np.maximum(rows, 0)]
        found = found.filter(pl.Series(here))
        self.keys = found["key"].cast(pl.Int64).to_numpy()
        self.rows, self.weight = rows[here], found["weight"].cast(pl.Float64).to_numpy()
        option = found["option"].cast(pl.Int64).to_numpy()
        by = found.group_by("option").agg(pl.col("weight").sum()).sort("option")
        self.taken: dict[int, float] = {int(o): n for o, n in by.iter_rows()}
        self.lines = self._lines(index, info, option, asked)
        self.line = self.lines.of(self.keys, option[:, None])[:, 0].astype(np.int64)
        self.took = self._count(self.line, self.weight)
        zones, to = self.run.tables.zones, one_choice.zone_of(self.spec, "dest")
        if zones is not None and info.alternatives != zones and to is not None and index.has(self.table, to):
            self._between = self._far(index, zones)
        self._kept: dict[Column, Split] = {}
        self._ranked: list[Split] | None = None  # every column that says something, of RANKED choosers

    def __len__(self) -> int:
        return len(self.keys)

    @property
    def total(self) -> float:
        return float(self.weight.sum())

    @cached_property
    def spec(self) -> object:
        return one_choice.spec_of(self.options, self.model)

    def _count(self, line: np.ndarray, weight: np.ndarray) -> np.ndarray:
        there = line >= 0
        return np.bincount(line[there], weight[there], len(self.lines))

    def _lines(self, index: Index, info: object, option: np.ndarray, asked: int | None) -> Lines:
        labels, zones = getattr(info, "labels", None), self.run.tables.zones
        if getattr(info, "alternatives", None) == zones and zones is not None:
            far = self._far(index, zones)
            found = None if far is None or not len(self.keys) else grouped_options.by_distance(far, self.keys, option)
            if found is not None:
                return found
            return grouped_options.by_option(self.taken, sorted(self.taken), {}, {}, asked)
        every = list(range(len(labels))) if labels is not None else sorted(self.taken)
        nests = {o: self.options.nests.get(labels[o], ()) for o in every} if labels is not None else {}
        starts = {o: hours[0] for o in every if (hours := self.options.of(self.model, o).hours)}
        return grouped_options.by_option(self.taken, every, starts, nests, asked)

    def _far(self, index: Index, zones: str) -> grouped_options.Far | None:
        """How far the zones are from where each chooser starts; None where the project has no skim that says so."""
        found, at = grouped_options.skim_of_distance(self.run.decl, zones), one_choice.zone_of(self.spec, "orig")
        if found is None or at is None or self.run.skims is None or self.run.skims.why_not():
            return None
        origin = self._zones_at(index, at, self.rows)
        self.run.lend_skims(self.run.project)
        skims = self.run.project.world.current_skims()
        column, skim, period = found
        if origin is None or skims is None or skim not in skims.names():
            return None
        order = np.argsort(self.keys)
        return grouped_options.Far(column, skim, period, self.keys[order], origin[order], skims)

    def _zones_at(self, index: Index, path: str, rows: np.ndarray) -> np.ndarray | None:
        """The zone that these links lead to from each of these choosers; -1 for none."""
        found = index.at(self.table, path, rows)
        return None if found is None else found.cast(pl.Float64).fill_null(-1).fill_nan(-1).cast(pl.Int64).to_numpy()

    @property
    def distance(self) -> str:
        """The column that says what the numbers of FAR are, for its unit; "" where there are none."""
        return "" if self._between is None else self._between.column

    def held(self, index: Index, by: Column, rows: np.ndarray, keys: np.ndarray) -> pl.Series:
        """What these choosers hold in a column, or how far they go."""
        if by != (self.table, FAR):
            return index.held_by(self.table, by, rows)
        to = self._zones_at(index, one_choice.zone_of(self.spec, "dest") or "", rows)
        assert self._between is not None and to is not None
        return pl.Series("value", self._between.of(keys, to[:, None])[:, 0]).fill_nan(None)

    # ------------------------------------------------------------------ the groups
    def split(self, index: Index, by: Column) -> Split:
        """The choosers by one column. The last few are kept: another alternative is often shown by the same ones."""
        found = self._kept.pop(by, None) or self._split(index, by, slice(None))
        self._kept[by] = found
        while len(self._kept) > KEPT:
            del self._kept[next(iter(self._kept))]
        return found

    def _split(self, index: Index, by: Column, some: slice | np.ndarray) -> Split:
        values = self.held(index, by, self.rows[some], self.keys[some])
        says = {} if by[1] == FAR else index.meaning(*by)
        groups, at = grouped(values, says)
        line, weight = self.line[some], self.weight[some]
        n, size = len(groups), len(self.lines)
        there = line >= 0
        took = np.bincount(at[there] * size + line[there], weight[there], n * size).reshape(n, size)
        of, mean = np.bincount(at, weight, n), None
        if is_amount(values, says):
            held = values.cast(pl.Float64).fill_null(np.nan).to_numpy()
            fine = np.isfinite(held)
            mean = np.bincount(at[fine], held[fine] * weight[fine], n) / np.maximum(
                np.bincount(at[fine], weight[fine], n), 1e-9
            )
        return Split(by, groups, at.astype(np.int8), of, took, mean)

    def telling(self, index: Index, line: int, most: int = SHOWN) -> list[Column]:
        """The columns whose groups differ most in the share that took this line, the first the most."""
        out, origins = list[Split](), list[frozenset[Column]]()
        for split in sorted(self._splits(index), key=lambda s: -s.apart(line)):
            came_from = self.origins(index, split.by)
            if split.apart(line) <= 0 or came_from in origins or any(_alike(split.at, other.at) for other in out):
                continue
            if self._of_a_zone(split) and any(self._of_a_zone(split) == self._of_a_zone(other) for other in out):
                continue  # one that is a number, and one that is not, say enough of the same zone
            out.append(split)
            origins.append(came_from)
            if len(out) == most:
                break
        return [split.by for split in out]

    def most_telling(self, index: Index) -> int:
        """The line that groups of the choosers differ in most; of several that none differ in, the one chosen most."""
        apart = [max((split.apart(k) for split in self._splits(index)), default=0.0) for k in range(len(self.lines))]
        return max(range(len(self.lines)), key=lambda k: (round(apart[k], 9), self.took[k]))

    def _splits(self, index: Index) -> list[Split]:
        if self._ranked is None:
            some = np.unique(np.linspace(0, len(self) - 1, min(len(self), RANKED)).round().astype(int))
            found = [self._split(index, by, some) for by in self.candidates(index) if not self.counts_rows(index, by)]
            self._ranked = [split for split in found if len(split.groups) > 1]
        return self._ranked

    def counts_rows(self, index: Index, by: Column) -> bool:
        """Whether a column holds the number of another row by a formula that `_names_a_row` can't follow, such as the first of the
        household's people: whole numbers worked out from those, nearly all of them different."""
        entities, (table, _) = self.run.decl.entities, by
        if not any(
            c == entities[t].key or self.run.decl.link(t, c) for t, c in self.origins(index, by) if t in entities
        ):
            return False
        height = index.heights[table]
        held = index.held_by(
            table, by, np.unique(np.linspace(0, height - 1, min(height, 5_000)).astype(int))
        ).drop_nulls()
        return held.dtype.is_numeric() and held.n_unique() > 0.9 * len(held) and bool((held % 1 == 0).all())

    def candidates(self, index: Index) -> list[Column]:
        """What the model reads of its choosers, what the input says that this is worked out from, and the areas they live in; not what the
        model itself or a later step wrote."""
        decl, project = self.run.decl, self.run.project
        step = self.options.step(self.model)
        plan = [(p, i, decl.packages[p].steps[i]) for p, i in project.plan.steps]
        at = next((k for k, (*_, one) in enumerate(plan) if one is step), len(plan))
        before = {one.label for *_, one in plan[:at]}
        reads = {touched.step: touched.reads for touched in project.graph.touched}
        own = reads.get(node_id(*plan[at][:2]), set()) if at < len(plan) else set()
        zones = {column for table, column in set().union(*reads.values()) if table == self.run.tables.zones}
        known, behind = self.of_zones(), stored(decl, own)
        out = [] if self._between is None else [(self.table, FAR)]
        for table in above(index.tree, self.table):
            for column in index.columns(table):
                by = table, column["name"]
                if column["cannot"] or not before.issuperset(column["steps"]) or _names_a_row(decl, *by):
                    continue
                if column["group"] == "areas":
                    area = column["codes"] and by[1].rpartition(".")[2] in zones and table == HOUSEHOLDS
                    wanted = by in known or area
                else:
                    wanted = by in own or by in behind and not column["more"]
                if wanted:
                    out.append(by)
        return out

    def of_zones(self) -> dict[Column, str]:
        """The columns of a zone that the model reads at the home or another zone of its choosers: (households, home_zone_id.density) ->
        the links that lead to the zone from the choosers."""
        decl, out = self.run.decl, dict[Column, str]()
        ends = ("orig", "dest") if getattr(self.spec, "alternatives_from", None) != self.run.tables.zones else ("orig",)
        for path, column in one_choice.zone_columns(self.run, self.spec, ends):
            for table, link in stored(decl, read_by(decl, self.table, cexpr.parse(path))):
                on = decl.link(table, link)
                if on is not None and on.target == self.run.tables.zones:
                    out[table, f"{link}.{column}"] = path
        return out

    @staticmethod
    def _of_a_zone(split: Split) -> tuple | None:
        table, (link, dot, _) = split.by[0], split.by[1].rpartition(".")
        return (table, link, split.mean is None) if dot else None

    def is_amount(self, index: Index, by: Column) -> bool:
        some = self.rows[np.linspace(0, len(self) - 1, min(len(self), RANKED)).astype(int)]
        held = index.held_by(self.table, by, some)
        return is_amount(held, index.meaning(*by)) and held.n_unique() > 2

    def origins(self, index: Index, by: Column) -> frozenset[Column]:
        """The stored columns that a column is worked out from."""
        decl, (table, name) = self.run.decl, by
        if name == FAR:
            return frozenset({by})
        found = decl.resolve_path(table, name)
        at = (found[0][-1].target if found and found[0] else table, name.rpartition(".")[2])
        return frozenset(
            (t, c) for t, c in stored(decl, {at}) if t not in decl.entities or c not in decl.entities[t].derived
        )


def is_amount(values: pl.Series, says: Collection[object]) -> bool:
    """Whether the values are numbers that there can be more or less of, and no codes."""
    if not values.dtype.is_numeric():
        return False
    return not (set(values.drop_nulls().unique().head(200)) <= set(says)) if says else True


def _names_a_row(decl: Declarations, table: str, name: str) -> bool:
    """Whether a column holds the number of a row, its own or that of another: nothing to group by."""
    tree = cexpr.parse(name)
    while True:
        found = decl.resolve_path(table, ast.unparse(tree))
        if found is None:
            return False
        links, last = found
        at = links[-1].target if links else table
        if last == decl.entities[at].key or decl.link(at, last) is not None:
            return True
        formula = decl.entities[at].derived.get(last)
        if formula is None or not isinstance(tree := cexpr.parse(formula), ast.Name | ast.Attribute):
            return False
        table = at


def _alike(a: np.ndarray, b: np.ndarray) -> bool:
    """Whether two columns put the choosers in the same groups, whatever their order."""
    size = int(b.max(initial=0)) + 1
    both = np.bincount(a * size + b, minlength=(int(a.max(initial=0)) + 1) * size).reshape(-1, size)
    same = min(both.max(axis=1).sum(), both.max(axis=0).sum())
    return bool(same >= ALIKE * len(a))
