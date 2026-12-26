"""Which rows of a saved world belong to one block of households (core.parallel.blocks).

A block holds a keyed share of the households (`World._in_slice`) and everything that belongs
to them: their persons, tours and trips, by the links the packages declare. A row of such a table that
belongs to no household (a person whose household is empty) is in the first block. `share_keys` works
out the keys of those rows from the saved files, reading only each table's key and these links,
so that a block loads its own rows and never the other blocks'.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import polars as pl

from ..packages.decl import HOUSEHOLDS, Declarations
from .links import household_links, of_households


def share_keys(
    folder: Path, decl: Declarations, in_slice: Callable[[np.ndarray], np.ndarray], first: bool
) -> dict[str, np.ndarray]:
    """entity -> the keys of its rows in the share, for households and every table linked to them.
    first: it is the first share of this save, which holds its rows of no household too."""
    if HOUSEHOLDS not in decl.entities:
        return {}
    files = Path(folder) / "entity"
    key = decl.entities[HOUSEHOLDS].key
    households = pl.read_parquet(files / f"{HOUSEHOLDS}.parquet", columns=[key])[key].cast(pl.Int64)
    mine = in_slice(households.to_numpy())
    keep = {HOUSEHOLDS: households.filter(mine)}
    found = {HOUSEHOLDS: households.filter(~mine)} if first else keep  # first: the rows of the other shares' households
    for entity, links in household_links(decl).items():
        file = files / f"{entity}.parquet"
        if not file.exists():
            continue
        row, belongs = pl.col(decl.entities[entity].key).cast(pl.Int64), of_households(links, found)
        table = pl.scan_parquet(file).select(row.alias("key"), belongs.alias("belongs")).collect()
        keep[entity] = table["key"].filter(~table["belongs"] if first else table["belongs"])
        if first:
            found[entity] = table["key"].filter(table["belongs"])
    return {entity: np.sort(keys.to_numpy()) for entity, keys in keep.items()}
