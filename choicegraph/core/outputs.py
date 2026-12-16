"""What a run keeps on disk: the `outputs:` block of project.yaml.

    outputs:
      tables:                                    # one file a table, tables/<name>.parquet
        tours: [tour_type, tour_mode, destination]   # its key, and these columns
        trips: all                               # every column but the derived ones
      format: csv                                # default: parquet
      saved_run: false                           # leave out the world and the choice log

A table holds each row as it stands at the end of the run. A named column may be an attribute, a link, a derived column or one
that a step made (as:, or a python step's). all leaves out derived columns, which are
formulas over the others and often outnumber them; name the ones to keep.

The world and the choice log are what `choicegraph explain` and Project.load read. They are
also most of a run's disk use, so a project that compares many scenarios can drop them.
Summaries, matrices, the loop's record and shadow prices are always kept.
"""

from __future__ import annotations

import shutil
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from ..narrow import wide_type
from ..spec import SpecError
from .decl import WEIGHT
from .layout import Layout

if TYPE_CHECKING:
    from .project import Project

ALL = "all"
FORMATS = ("parquet", "csv")
KEYS = ("tables", "format", "saved_run")


@dataclass(frozen=True)
class Outputs:
    tables: dict[str, tuple[str, ...] | None] = field(default_factory=dict)  # table -> columns (None: all)
    format: str = "parquet"
    saved_run: bool = True


def parse_outputs(raw: object, where: str) -> Outputs:
    if raw is None:
        return Outputs()
    if not isinstance(raw, dict) or set(raw) - set(KEYS):
        raise SpecError(f"{where}: outputs: takes tables:, format: and saved_run:")
    tables: dict[str, tuple[str, ...] | None] = {}
    given = raw.get("tables") or {}
    if not isinstance(given, dict):
        raise SpecError(f"{where}: outputs.tables: maps each table to all, or to a list of its columns")
    for name, columns in given.items():
        if columns == ALL:
            tables[str(name)] = None
        elif isinstance(columns, list) and columns and all(isinstance(c, str) for c in columns):
            tables[str(name)] = tuple(dict.fromkeys(columns))
        else:
            raise SpecError(f"{where}: outputs.tables.{name}: is all, or a list of columns, not {columns!r}")
    form = raw.get("format", FORMATS[0])
    if form not in FORMATS:
        raise SpecError(f"{where}: outputs.format: is {' or '.join(FORMATS)}, not {form!r}")
    return Outputs(tables, form, parse_saved_run(raw.get("saved_run", True), f"{where}: outputs.saved_run:"))


def parse_saved_run(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise SpecError(f"{where} is true or false, not {value!r}")
    return value


def write_tables(project: Project, outputs: Outputs, folder: Path, streamed: frozenset[str] = frozenset()) -> None:
    """results/tables/<name>.<format> (in the run's folder) for every table outputs names; an earlier run's are removed.
    streamed: tables the project did not load (core.stage3), written with all their columns straight from the
    saved files, a chunk at a time."""
    folder = Layout(folder).tables
    if folder.exists():
        shutil.rmtree(folder)
    for name, columns in outputs.tables.items():
        if name not in project.declarations.entities or not project._ran:  # a run of some of the packages
            continue
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.{outputs.format}"
        if name in streamed:
            lazy = _stream_all(project, name, project._saved_run)
            lazy.sink_csv(path) if outputs.format == "csv" else lazy.sink_parquet(path)
            continue
        lazy = _table(project, name, columns)
        lazy.sink_csv(path) if outputs.format == "csv" else lazy.sink_parquet(path)


def _stream_all(project: Project, name: str, saved: Path | None) -> pl.LazyFrame:
    """Every column of a table but the derived ones, as `_table` gives them (the columns a python step attached
    after the stored ones, a weight, narrow integers as Int64 and labels as text), read lazily from the saved run."""
    assert saved is not None
    e = project.declarations.entities[name]
    lazy = pl.scan_parquet(Layout.of(saved).world / "entity" / f"{name}.parquet")
    extra = saved / "state" / "extra" / f"{name}.parquet"
    if extra.exists():
        made = pl.scan_parquet(extra)
        names = [c for c in made.collect_schema().names() if c != e.key]
        lazy = lazy.drop(names, strict=False).join(
            made.select(e.key, *names), on=e.key, how="left", maintain_order="left"
        )
    schema = lazy.collect_schema()
    for column, (_, label) in project._views.get(name, {}).items():
        if label is not None and column in schema:  # a flag is False where the model chose nothing
            lazy = lazy.with_columns(pl.col(column).fill_null(False))
    if WEIGHT not in schema:
        lazy = lazy.with_columns(pl.lit(1.0).alias(WEIGHT))
    schema = lazy.collect_schema()
    derived = set(e.derived)
    return lazy.select(
        [
            (pl.col(c) if (w := wide_type(t)) is None else pl.col(c).cast(w))
            for c, t in schema.items()
            if c not in derived
        ]
    )


def _table(project: Project, name: str, columns: tuple[str, ...] | None) -> pl.LazyFrame:
    """The table as it is written: the columns kept, narrow integers as Int64 and labels as text. The view stays in
    its stored small types and is widened while it is written, so the widened table is never held whole."""
    key = project.declarations.entities[name].key
    derived = set(project.declarations.entities[name].derived)
    named = None if columns is None else frozenset(columns)
    df = project.view(name, derived=derived & set(columns or ()), columns=named, wide=False)
    if columns is None:
        keep = [c for c in df.columns if c not in derived]
    else:
        keep = [key, *(c for c in columns if c in df.columns and c != key)]
        missing = [c for c in columns if c not in df.columns]
        if missing:  # after the run: say so, and keep what there is
            warnings.warn(f"outputs.tables.{name}: no column {', '.join(missing)}", stacklevel=2)
    schema = df.schema
    return df.lazy().select([(pl.col(c) if (w := wide_type(schema[c])) is None else pl.col(c).cast(w)) for c in keep])
