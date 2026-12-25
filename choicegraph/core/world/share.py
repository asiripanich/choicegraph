"""Which rows of a saved world belong to one block of households (core.parallel.blocks).

A block holds a keyed share of the households (`World._in_slice`) and everything that belongs
to them: their persons, tours and trips, by the links the packages declare. `share_keys` works
out the keys of those rows from the saved files, reading only each table's key and its first link,
so that a block loads its own rows and never the other blocks'.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import polars as pl

from ..packages.decl import HOUSEHOLDS, Declarations
from .links import household_links


def share_keys(folder: Path, decl: Declarations, in_slice: Callable[[np.ndarray], np.ndarray]) -> dict[str, np.ndarray]:
    """entity -> the keys of its rows in the share, for households and every table linked to them."""
    if HOUSEHOLDS not in decl.entities:
        return {}
    files = Path(folder) / "entity"
    key = decl.entities[HOUSEHOLDS].key
    households = pl.read_parquet(files / f"{HOUSEHOLDS}.parquet", columns=[key])[key].to_numpy().astype(np.int64)
    keep: dict[str, np.ndarray] = {HOUSEHOLDS: households[in_slice(households)]}
    for entity, link in household_links(decl).items():
        file = files / f"{entity}.parquet"
        parent = keep.get(link.target)
        if parent is None or not file.exists():
            continue
        ekey = decl.entities[entity].key
        table = pl.read_parquet(file, columns=[ekey, link.name])
        mine = table.filter(pl.col(link.name).is_in(pl.Series(parent).implode()))
        keep[entity] = np.sort(mine[ekey].to_numpy().astype(np.int64))
    return keep
