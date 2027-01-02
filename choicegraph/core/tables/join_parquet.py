"""Parquet files of one table, one after another in one file: how the blocks of a run in blocks (core.parallel.blocks)
become the table of the whole region. Each block wrote the types and labels its own rows needed; the file has those of
all of them.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Sequence
from pathlib import Path

import polars as pl

from ...compact_columns import WEIGHT, is_mixed, mixed_type
from ...errors import DataError


def stack_files(files: list[Path], target: Path, fill: bool = False) -> None:
    """The parquet files one after another in target (`stack_scan`), without holding a table in memory: the rows are
    written as they are read."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if len(files) == 1:
        shutil.copy2(files[0], target)
    else:
        stack_scan(files, target.stem, fill).sink_parquet(target)


def stack_scan(
    files: list[Path], table: str, fill: bool = False, rows: Sequence[pl.Expr] | None = None
) -> pl.LazyFrame:
    """The parquet files one after another, read when collected. Every column has one type (an Enum with the labels of
    every file; the wider of two number types), and the weight is in every row or in none: a file without it has weights
    of 1.
    table: what an error calls it. fill: a column that a file lacks is null in its rows, not an error. rows: which rows of each file to take."""
    if len(files) == 1:
        scan = pl.scan_parquet(files[0])
        return scan if rows is None else scan.filter(rows[0])
    schemas = [pl.read_parquet_schema(f) for f in files]
    names = list(dict.fromkeys(c for sc in schemas for c in sc))
    weighted = WEIGHT in names
    types: dict[str, pl.DataType | type[pl.DataType]] = {}
    for c in names:
        found = [(f, sc[c]) for f, sc in zip(files, schemas) if c in sc]
        if len({sort_of(t) for _, t in found}) > 1:
            found = _one_sort(table, c, found)
        kinds = {t for _, t in found}
        if len(kinds) == 1:
            types[c] = found[0][1]
        elif any(isinstance(t, pl.Enum) for _, t in found):
            labels: list[str] = []
            for f, t in found:
                names_ = (
                    t.categories.to_list()
                    if isinstance(t, pl.Enum)
                    else [
                        x
                        for x in pl.read_parquet(f, columns=[c])[c].unique(maintain_order=True).to_list()
                        if x is not None
                    ]
                )
                labels += [x for x in names_ if x not in labels]
            types[c] = pl.Enum(labels)
        elif is_mixed(kinds):
            types[c] = mixed_type(pl.read_parquet(f, columns=[c])[c].min() for f, _ in found)
        else:  # the wider of two integer types, a float for an integer and a float: as stacking would give
            empty = [pl.DataFrame(schema={c: t}) for _, t in found]
            types[c] = pl.concat(empty, how="vertical_relaxed")[c].dtype
    lazies = []
    for k, (f, sc) in enumerate(zip(files, schemas)):
        lazy = pl.scan_parquet(f)
        if rows is not None:
            lazy = lazy.filter(rows[k])
        if weighted and WEIGHT not in sc:
            lazy = lazy.with_columns(pl.lit(1.0).alias(WEIGHT))
        have = {*sc, *([WEIGHT] if weighted else [])}
        if not fill and have != set(names):
            raise DataError(f"{f}: its columns differ from the other blocks' ({sorted(set(names) ^ have)})")
        lazies.append(lazy.select([(pl.col(c) if c in have else pl.lit(None).alias(c)).cast(types[c]) for c in names]))
    return pl.concat(lazies, how="vertical")


def sort_of(dtype: pl.DataType) -> str:
    """The sort of values that a column of this type holds, in a message's words."""
    if dtype.is_numeric():
        return "numbers"
    base = dtype.base_type()
    names = {pl.String: "text", pl.Enum: "text", pl.Categorical: "text", pl.Boolean: "true/false"}
    return names.get(base) or f"{base.__name__.lower()}s"  # lists, dates


def mixes(held: pl.Series, new: pl.Series) -> str:
    """What to say of a column whose rows would hold two sorts of values, those of `held` and of `new`; '' when they do
    not. Numbers and true/false make numbers, and a column with no value says nothing of its sort."""
    have, more = sort_of(held.dtype), sort_of(new.dtype)
    if have == more or {have, more} == {"numbers", "true/false"} or is_empty(held) or is_empty(new):
        return ""
    return f"holds {have} and these rows are {more}"


def is_empty(column: pl.Series) -> bool:
    """Whether it holds no value, so that its type says nothing."""
    return column.null_count() == len(column)


def _one_sort(table: str, column: str, found: list[tuple[Path, pl.DataType]]) -> list[tuple[Path, pl.DataType]]:
    """The files whose column holds a value, as the type of an empty one says nothing (one file when all are empty).
    Values that no one type takes are refused: numbers and true/false make numbers, text and numbers make neither."""
    held = [(f, t) for f, t in found if pl.read_parquet(f, columns=[column])[column].count()] or found[:1]
    sorts = sorted({sort_of(t) for _, t in held})
    if len(sorts) > 1 and sorts != ["numbers", "true/false"]:
        raise DataError(
            f"{table}.{column} holds {' and '.join(sorts)}: {sorts[0]} in some blocks of households and {sorts[1]} in "
            "others. The step that makes the column has to give the same sort of values in every block"
        )
    return held


def link_file(src: str | Path, dst: str | Path) -> None:
    """dst as the same file as src (a hard link), or a copy where the disk cannot link."""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)
