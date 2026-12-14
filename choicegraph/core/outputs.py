"""What a run keeps on disk: the `outputs:` block of project.yaml.

    outputs:
      tables:                                    # one file a table, tables/<name>.parquet
        tours: [tour_type, tour_mode, destination]   # its key, and these columns
        trips: all                               # every column but the derived ones
      format: csv                                # default: parquet
      saved_run: false                           # leave out the world and the choice log

A table holds each row as it stands at the end of each year the run covered, with the year
in its first column. A named column may be an attribute, a link, a derived column or one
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

from ..spec import SpecError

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


def write_tables(project: Project, outputs: Outputs, folder: Path) -> None:
    """tables/<name>.<format> for every table outputs names; an earlier run's are removed."""
    folder = folder / "tables"
    if folder.exists():
        shutil.rmtree(folder)
    years = sorted({year for year, _ in project._ran})
    for name, columns in outputs.tables.items():
        if name not in project.declarations.entities or not years:  # a run of some of the packages
            continue
        df = pl.concat([_table(project, name, columns, year) for year in years], how="diagonal_relaxed")
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.{outputs.format}"
        df.write_csv(path) if outputs.format == "csv" else df.write_parquet(path)


def _table(project: Project, name: str, columns: tuple[str, ...] | None, year: int) -> pl.DataFrame:
    key = project.declarations.entities[name].key
    derived = set(project.declarations.entities[name].derived)
    df = project.view(name, year, derived=derived & set(columns or ()))
    if columns is None:
        keep = [c for c in df.columns if c not in derived]
    else:
        keep = [key, *(c for c in columns if c in df.columns and c != key)]
        missing = [c for c in columns if c not in df.columns]
        if missing:  # after the run: say so, and keep what there is
            warnings.warn(f"outputs.tables.{name}: no column {', '.join(missing)} in {year}", stacklevel=2)
    return df.select(pl.lit(year, pl.Int32).alias("year"), *keep)
