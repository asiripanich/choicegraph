"""A run's rows, ready to be counted under any filter.

index = Index.open(folder)                               # of a saved run
masks = index.masks({"households": "income < 50000"})    # which rows of each table the filters keep
index.tables(masks)["tour_mode_choice"].frame            # as models/summaries.yaml's tables are, of those rows
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import DataError, SpecError
from ..packages.decl import HOUSEHOLDS
from ..tables import expr as cexpr
from ..tables.summaries import Summary, compute, partial
from .levels import Hung, Level, hung, levels, narrow
from .panels import Panel, Panels, panels

if TYPE_CHECKING:
    from ..project import Project

MOST = 40  # a number column with more values than this is filtered by from and to, not value by value
MANY = 200  # the values of a text column listed
Masks = Mapping[str, "np.ndarray | None"]  # table -> which of its rows are kept (None: all of them)


@dataclass(frozen=True)
class Table:
    """One panel of one run under some filters."""

    frame: (
        pl.DataFrame
    )  # as core.tables.summaries.compute makes it; without columns when Python code fails on these rows
    rows: int | None = None  # how many rows it counts, whatever their weight; None for a Python summary
    narrowed: bool = True  # False: the filters do not reach it, so it is that of everyone


class Index:
    def __init__(self, project: Project, shown: Panels | None = None) -> None:
        self.project = project
        self.decl = project.declarations
        self.shown = shown or panels(self.decl, project.packages)
        self.tree: dict[str, Level] = levels(self.decl)

    @classmethod
    def open(cls, folder: str | Path) -> Index:
        """The index of a saved run."""
        from ..project import Project

        return cls(Project.load(folder))

    # ---------------------------------------------------------------- filters
    @cached_property
    def _hangs(self) -> dict[str, Hung]:
        return hung(self.project.world, self.tree)

    def masks(self, filters: Mapping[str, str], without: Collection[int] = ()) -> Masks:
        """table -> which of its rows the filters keep. without: households to leave out, with everything of theirs."""
        own = {table: self._kept(table, text) for table, text in filters.items()}
        if without:
            keys = self.project.view(HOUSEHOLDS, columns=frozenset())[self.decl.entities[HOUSEHOLDS].key]
            there = ~keys.is_in(list(without)).to_numpy()
            own[HOUSEHOLDS] = there & own[HOUSEHOLDS] if HOUSEHOLDS in own else there
        return narrow(self.tree, self._hangs, own)

    def _kept(self, table: str, text: str) -> np.ndarray:
        if table not in self.tree:
            raise SpecError(f"no filter reaches {table!r}: it belongs to no household; try {', '.join(self.tree)}")
        tree = cexpr.parse(text, table)
        df = self.project._following(table, cexpr.names(tree) | cexpr.paths(tree))
        missing = [n for n in sorted(cexpr.names(tree) | cexpr.paths(tree)) if n not in df.columns]
        if missing:
            raise DataError(f"{table}: {text}: {table} has no column {', '.join(missing)}")
        skims = self.project.world.current_skims()
        kept = df.select(kept=cexpr.to_polars(tree, skims, df.schema, self.decl.constants))["kept"]
        if kept.dtype != pl.Boolean:
            raise SpecError(f"{table}: {text}: a filter is true or false for each row, such as income < 50000")
        return kept.fill_null(False).to_numpy()

    def rows(self, masks: Masks) -> dict[str, tuple[int, int]]:
        """table -> how many of its rows the masks keep, and how many it has."""
        out = {}
        for table in self.tree:
            n, mask = self.project.view(table, columns=frozenset()).height, masks.get(table)
            out[table] = (n if mask is None else int(mask.sum()), n)
        return out

    # ---------------------------------------------------------------- what a filter can be on
    def columns(self, table: str) -> list[dict]:
        """The columns a filter on this table can be on, as {name, group, says, step}: `inputs`, from the input files or worked out
        from them; `areas`, a column of the zone that a link leads to (home_zone_id.county_id); `models`, what a step of the
        run made, by the `step` that made it last."""
        e, made = self.decl.entities[table], self._made(table)
        out = []
        for name in dict.fromkeys([*e.attrs, *e.derived, *made]):
            about = e.attrs[name].description if name in e.attrs else ""
            group = "models" if name in made else "inputs"
            out.append({"name": name, "group": group, "says": about, "step": made.get(name)})
        for link in self.decl.one_links(table):
            if link.target == self.project.world.zones:
                zone = self.decl.entities[link.target]
                out += [
                    {"name": f"{link.name}.{c}", "group": "areas", "says": d.description, "step": made.get(link.name)}
                    for c, d in zone.attrs.items()
                ]
        return out

    def _made(self, table: str) -> dict[str, str]:
        """column -> the last step that writes it."""
        out: dict[str, str] = {}
        for package in self.project.packages:
            for step in self.decl.packages[package].steps:
                out.update(dict.fromkeys(step.contract(self.decl)[0].columns.get(table, ()), step.label))
        for panel in self.shown.shown.values():
            if panel.step is not None and panel.entity == table and panel.summary.share_of:
                out[panel.summary.share_of] = panel.step
        return out

    def values(self, table: str, column: str, masks: Masks) -> dict:
        """What the column holds in the rows the masks keep: {values: [{value, label, rows}]} for one of up to MOST values, the most
        common first, else {low, high}, the least and the largest number."""
        df, mask = self.project._following(table, {column}), masks.get(table)
        if column not in df.columns:
            raise SpecError(f"{table} has no column {column!r}")
        s = (df if mask is None else df.filter(mask))[column].drop_nulls()
        if s.dtype.is_float():
            s = s.drop_nans()
        entity, name = table, column
        if "." in column:
            hops, name = self.decl.resolve_path(table, column) or ([], column)
            entity = hops[-1].target if hops else table
        declared = self.decl.entities[entity].attrs.get(name)
        codes = {} if declared is None else declared.codes
        if s.dtype.is_numeric() and s.n_unique() > MOST:
            return {"low": s.min(), "high": s.max()}
        counts = s.value_counts(sort=True)
        rows = [{"value": v, "label": str(codes.get(v) or v), "rows": n} for v, n in counts.head(MANY).iter_rows()]
        return {"values": rows, "more": max(counts.height - MANY, 0)}

    # ---------------------------------------------------------------- tables
    def tables(self, masks: Masks) -> dict[str, Table]:
        """name -> the panel's table of the rows the masks keep."""
        filtered = any(m is not None for m in masks.values())
        skims = self.project.world.current_skims()
        out: dict[str, Table] = {}
        done: dict[str, dict[str, pl.DataFrame]] = {}  # of each package's summaries, for the Python ones that take them

        def one(panel: Panel) -> Table:
            if panel.name in out:
                return out[panel.name]
            s, made = panel.summary, done.setdefault(panel.package, {})
            narrowed = self.reached(panel)
            for other in s.summaries:
                made[other] = one(self._summary(panel.package, other)).frame

            def table(asked: Summary, name: str) -> pl.DataFrame:
                df, mask = self.project._summary_table(asked, name), masks.get(name)
                return df if mask is None or not narrowed else df.filter(mask)

            package = self.decl.packages[panel.package]
            try:
                frame = compute(s, package, table, skims, made, self.decl.constants)
            except Exception:
                if s.kind != "python" or not (filtered and narrowed):
                    raise
                frame = pl.DataFrame()  # a project's own code need not know what to do with the few rows, or none, kept
            rows = None if s.kind == "python" else self._counted(panel, table(s, str(s.table)))
            out[panel.name] = Table(frame, rows, narrowed or not filtered)
            return out[panel.name]

        for panel in self.shown.shown.values():
            one(panel)
        return {name: out[name] for name in self.shown.shown}

    def partial(self, masks: Masks) -> dict[str, Table]:
        """What a block of households adds to each panel that is not Python: `core.tables.summaries.partial` of the rows the masks
        keep, which `merged` puts together with the other blocks' (the rows are added)."""
        skims = self.project.world.current_skims()
        out = {}
        for name, panel in self.shown.shown.items():
            s = panel.summary
            if s.kind == "python":
                continue
            df, mask = self.project._summary_table(s, str(s.table)), masks.get(str(s.table))
            df = df if mask is None else df.filter(mask)
            frame = partial(s, df, skims, name, self.decl.constants)
            out[name] = Table(frame, self._counted(panel, df), self.reached(panel))
        return out

    def reached(self, panel: Panel) -> bool:
        """Whether filters narrow the panel: it counts rows of a table that belongs to households, or is worked out in
        Python from such tables only. Python code that reads tables itself may do anything with them."""
        s = panel.summary
        if s.kind != "python":
            return s.table in self.tree
        return not s.reads and all(self.reached(self._summary(panel.package, name)) for name in s.summaries)

    def _summary(self, package: str, name: str) -> Panel:
        return next(
            p for p in self.shown.shown.values() if p.step is None and (p.package, p.summary.name) == (package, name)
        )

    def _counted(self, panel: Panel, df: pl.DataFrame) -> int:
        from ..tables.summaries import _rows

        return _rows(panel.summary, df, self.project.world.current_skims(), panel.name, self.decl.constants)[0].height
