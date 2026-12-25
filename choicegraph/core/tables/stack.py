"""Parquet files of one table, one after another in one file: how the blocks of a run in blocks (core.parallel.blocks)
become the table of the whole region. Each block wrote the types and labels its own rows needed; the file has those of
all of them.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import polars as pl

from ...errors import DataError
from ...narrow import WEIGHT


def stack_files(files: list[Path], target: Path, fill: bool = False) -> None:
    """The parquet files one after another in target, without holding a table in memory: the rows are written as they
    are read. Every column has one type (an Enum with the labels of every file; the wider of two number types), and the
    weight is in every row or in none: a file without it has weights of 1.
    fill: a column that a file lacks is null in its rows, not an error."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if len(files) == 1:
        shutil.copy2(files[0], target)
        return
    schemas = [pl.read_parquet_schema(f) for f in files]
    names = list(dict.fromkeys(c for sc in schemas for c in sc))
    weighted = WEIGHT in names
    types: dict[str, pl.DataType] = {}
    for c in names:
        found = [(f, sc[c]) for f, sc in zip(files, schemas) if c in sc]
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
        else:  # the wider of two integer types, a float for an integer and a float: as stacking would give
            empty = [pl.DataFrame(schema={c: t}) for _, t in found]
            types[c] = pl.concat(empty, how="vertical_relaxed")[c].dtype
    lazies = []
    for f, sc in zip(files, schemas):
        lazy = pl.scan_parquet(f)
        if weighted and WEIGHT not in sc:
            lazy = lazy.with_columns(pl.lit(1.0).alias(WEIGHT))
        have = {*sc, *([WEIGHT] if weighted else [])}
        if not fill and have != set(names):
            raise DataError(f"{f}: its columns differ from the other blocks' ({sorted(set(names) ^ have)})")
        lazies.append(lazy.select([(pl.col(c) if c in have else pl.lit(None).alias(c)).cast(types[c]) for c in names]))
    pl.concat(lazies, how="vertical").sink_parquet(target)


def link_file(src: str | Path, dst: str | Path) -> None:
    """dst as the same file as src (a hard link), or a copy where the disk cannot link."""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)
