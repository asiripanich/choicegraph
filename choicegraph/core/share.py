"""Which rows of a saved world belong to one block of households (core.blocks).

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

from .decl import Declarations
from .reasons import ROOT, link_path


def share_keys(folder: Path, decl: Declarations, in_slice: Callable[[np.ndarray], np.ndarray]) -> dict[str, np.ndarray]:
    """entity -> the keys of its rows in the share, for households and every table linked to them."""
    if ROOT not in decl.entities:
        return {}
    files = Path(folder) / "entity"
    key = decl.entities[ROOT].key
    households = pl.read_parquet(files / f"{ROOT}.parquet", columns=[key])[key].to_numpy().astype(np.int64)
    keep: dict[str, np.ndarray] = {ROOT: households[in_slice(households)]}
    paths = {e: link_path(decl, e, ROOT) for e in decl.entities if e != ROOT}
    for entity, hops in sorted(((e, h) for e, h in paths.items() if h is not None), key=lambda x: len(x[1])):
        link = decl.link(entity, hops[0])
        assert link is not None
        file = files / f"{entity}.parquet"
        if not file.exists():
            continue
        ekey = decl.entities[entity].key
        table = pl.read_parquet(file, columns=[ekey, hops[0]])
        parent = keep.get(link.target)
        if parent is None:
            continue
        mine = table.filter(pl.col(hops[0]).is_in(pl.Series(parent).implode()))
        keep[entity] = np.sort(mine[ekey].to_numpy().astype(np.int64))
    return keep
