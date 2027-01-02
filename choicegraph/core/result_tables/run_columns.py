"""Where the columns of a run come from: a run in memory (`OfProject`), or the files of a saved one (`OfFolder`), which are read a
column at a time, so that a table of twenty million rows is never in memory whole.

`stored` gives a column that is there; `worked_out` one that is not, as the project works it out for a step. core.result_tables.columns
asks for the second only where it has no quicker way.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
import polars as pl

from ...data import RowIndex, Skims
from ...errors import DataError, SpecError
from ..packages.step_dependencies import to_load
from ..saved import runs
from ..world.run_folder_layout import Layout
from ..world.skim_catalog import SkimCatalog, SkimSource
from .counting import in_blocks

if TYPE_CHECKING:
    from ..project import Project


class Source(Protocol):
    """A run's tables, a column at a time, as they are stored (narrow)."""

    def height(self, table: str) -> int: ...

    def stored(self, table: str, name: str) -> pl.Series | None:
        """The column, as the steps of the run left it; None when nothing holds it (a derived one)."""
        ...

    def made(self, table: str) -> set[str]:
        """The columns that steps made beside those of entities.yaml, which `stored` gives too. A derived column does not see them."""
        ...

    def filled(self, table: str) -> set[str]:
        """The columns that `stored` gives with a value in some row."""
        ...

    def worked_out(self, table: str, name: str) -> pl.Series | None:
        """The column as the project gives it to a step; None when it has none of this name."""
        ...

    def pairs(self, link: str) -> pl.DataFrame:
        """source and target of a link to many rows (tours.participants)."""
        ...


class OfProject:
    """The tables of a run in memory."""

    def __init__(self, project: Project) -> None:
        self._project = project

    def height(self, table: str) -> int:
        return self._project.world.snapshot().columns(table, set()).height

    def stored(self, table: str, name: str) -> pl.Series | None:
        if name in self.made(table):
            return self.worked_out(table, name)
        df = self._project.world.snapshot().columns(table, set())
        return df[name] if name in df.columns else None

    def made(self, table: str) -> set[str]:
        return self._project._held.columns(table)

    def filled(self, table: str) -> set[str]:
        df = self._project.view(table, set(), wide=False)
        return {c for c in df.columns if df[c].null_count() < df.height}

    def worked_out(self, table: str, name: str) -> pl.Series | None:
        df = self._project._following(table, {name}, wide=False)
        return df[name] if name in df.columns else None

    def pairs(self, link: str) -> pl.DataFrame:
        return self._project.world.snapshot().links(link)


class OfFolder:
    """The tables of a saved run."""

    def __init__(self, run: Path, project: Project) -> None:
        """project: the run's, loaded without its tables."""
        self._run, self._project, self._layout = run, project, Layout.of(run)
        self._key = runs.read(run).get("key")
        self._files: dict[Path, tuple[pl.LazyFrame, frozenset[str]] | None] = {}
        self._in_order: dict[str, bool] = {}  # table -> whether the columns made for it are in the order of its rows
        # columns that `as:` gives a yes or no: a row that its model did not choose for holds a no there
        self._flags = {(v["entity"], v["column"]) for v in project._held.chosen() if v["label"] is not None}

    def _file(self, path: Path) -> tuple[pl.LazyFrame, frozenset[str]] | None:
        """The file and its columns; None where there is none."""
        if path not in self._files:
            lazy = pl.scan_parquet(path) if path.is_file() else None
            self._files[path] = None if lazy is None else (lazy, frozenset(lazy.collect_schema().names()))
        return self._files[path]

    def _read(self, file: tuple[pl.LazyFrame, frozenset[str]], *what: str | pl.Expr) -> pl.DataFrame:
        try:
            return file[0].select(*what).collect()
        finally:  # what was read, or could not be, may be of a run that took the folder since
            self.check()

    def check(self) -> None:
        """Stop when the folder holds another run than the one that was opened, or none."""
        if not runs.is_run(self._run) or runs.read(self._run).get("key") != self._key:
            raise SpecError(f"{self._run} is no longer the run that was opened: open it again")

    def _rows(self, table: str) -> tuple[pl.LazyFrame, frozenset[str]] | None:
        return self._file(self._layout.world / "entity" / f"{table}.parquet")

    def _beside(self, table: str) -> tuple[pl.LazyFrame, frozenset[str]] | None:
        """The columns that steps made for the table, with its key."""
        return self._file(self._layout.state / "extra" / f"{table}.parquet")

    def height(self, table: str) -> int:
        rows = self._rows(table)
        return 0 if rows is None else int(self._read(rows, pl.len()).item())

    def stored(self, table: str, name: str) -> pl.Series | None:
        rows = self._rows(table)
        if rows is None:  # a table that no step added a row to
            return self.worked_out(table, name)
        if name in self.made(table):
            beside = self._beside(table)
            if beside is None or (table, name) in self._flags or not self._same_order(table):
                return self.worked_out(table, name)
            return self._read(beside, name)[name]
        return self._read(rows, name)[name] if name in rows[1] else None

    def _same_order(self, table: str) -> bool:
        if table not in self._in_order:
            rows, beside, key = self._rows(table), self._beside(table), self._project.declarations.entities[table].key
            assert rows is not None and beside is not None
            mine, theirs = (self._read(file, key)[key] for file in (rows, beside))
            self._in_order[table] = len(mine) == len(theirs) and np.array_equal(mine.to_numpy(), theirs.to_numpy())
        return self._in_order[table]

    def made(self, table: str) -> set[str]:
        beside = self._beside(table)
        its = set() if beside is None else set(beside[1]) - {self._project.declarations.entities[table].key}
        return its | self._project._held.columns(table)

    def filled(self, table: str) -> set[str]:
        out: set[str] = set()
        for file in (self._rows(table), self._beside(table)):
            if file is not None and file[1]:
                found = self._read(file, *(pl.col(c).is_not_null().any() for c in sorted(file[1])))
                out |= {c for c in found.columns if found[c][0]}
        return out

    def worked_out(self, table: str, name: str) -> pl.Series | None:
        decl = self._project.declarations
        project = type(self._project)._load(self._run, only=to_load(decl, {table: {name}}), links=False)
        project.world.skim_catalog = self._project.world.skim_catalog
        self.check()
        df = project._following(table, {name}, wide=False)
        return df[name] if name in df.columns else None

    def pairs(self, link: str) -> pl.DataFrame:
        file = self._file(self._layout.world / "link" / f"{link}.parquet")
        none = pl.DataFrame(schema={"source": pl.Int64, "target": pl.Int64})
        return none if file is None else self._read(file, "source", "target")


class SkimsOfRun(Skims):
    """The skims that a saved run read, for the formulas of its tables, which ask for their names and look values up. They
    are opened when the first formula asks, as a run may be looked at where its skims are not. Skims that are not
    the run's any more are never read: the one who asks gets an error that says so."""

    def __init__(self, catalog: SkimCatalog, state: Mapping[str, Any]) -> None:
        """catalog: the project's, as it is now. state: what run.json keeps of the run's (core.saved.run_state)."""
        self._catalog, self._state = catalog, state
        self._opened: Skims | None = None
        self._lock = threading.Lock()  # the blocks of a table ask at once
        self.refused = ""  # why something that asked for them did not get them

    def why_not(self) -> str:
        """Why they cannot be read, as the files are now; "" when they can."""
        if self._opened is not None:
            return ""
        was, stores = self._state.get("skims"), self._catalog.stores()
        try:
            now = self._catalog.digest()
        except OSError:  # half of the store went away
            now = None
        if now is None and stores:
            return (
                f"the skims that this run read are not there ({stores[0]}), so what reads them can't be worked out: put "
                "them there, or run it again"
            )
        if was not in (None, now):  # None: skims held in memory, which the project makes again as it is loaded
            return "the skims changed after this run, so what reads them can't be worked out: run it again"
        wrote = [v["iteration"] for v in self._state.get("skim_versions") or ()]
        if wrote and self._catalog.gone(wrote[-1]):
            return (
                "the skims that this run wrote are not all there, so what reads them can't be worked out: run it again"
            )
        return ""

    def _read(self) -> Skims:
        with self._lock:
            if self._opened is None:
                why, found = self.why_not(), None
                if not why:
                    found = self._catalog.current()
                if found is None:
                    self.refused = why or "no skims are loaded"
                    raise DataError(self.refused)
                self._opened = found
            return self._opened

    def names(self) -> set[str]:
        return self._read().names()

    def lookup(self, name: str, orig, dest, period) -> np.ndarray:
        return self._read().lookup(name, orig, dest, period)

    def catalog(self) -> SkimCatalog:
        """The run's skims themselves, for a model that is called again on its rows: it reads whole matrices."""
        if why := self.why_not():
            raise DataError(why)
        return self._catalog.copy()

    @classmethod
    def given_to(cls, project: Project, state: Mapping[str, Any]) -> SkimsOfRun | None:
        """Have the project of a saved run read its skims this way; None for one that has none."""
        catalog = project.world.skim_catalog
        if not catalog and not catalog.versions():
            return None
        skims, project.world.skim_catalog = cls(catalog, state), SkimCatalog()
        project.world.skim_catalog.add(SkimSource(skims=skims))
        return skims


def rows_of(keys: pl.Series, ids: pl.Series) -> np.ndarray:
    """The row that each key has among the ids, as int32: -1 for an empty one, or one that is not there."""
    index, out = RowIndex(_whole(ids)), np.empty(len(keys), np.int32)

    def block(first: int, last: int) -> None:
        some = keys.slice(first, last - first)
        found = index.find(_whole(some.fill_null(0)))
        out[first:last] = np.where(some.is_null().to_numpy(), -1, found) if some.null_count() else found

    in_blocks(block, len(keys))
    return out


def _whole(keys: pl.Series) -> np.ndarray:
    return keys.cast(pl.Int64).to_numpy()
