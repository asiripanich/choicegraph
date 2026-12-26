"""Which rows of a saved world belong to one block of households (core.parallel.blocks).

A block holds a keyed share of the households (`World._in_slice`) and everything that belongs
to them: their persons, tours and trips, by the links the packages declare. A row of such a table that
belongs to no household (a person whose household is empty) is in the first block of a save. `share_keys` works
out the keys of those rows from the saved files, reading only each table's key and these links,
so that a block loads its own rows and never the other blocks'.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import polars as pl

from ...narrow import stacked, weighted, widen
from ..packages.decl import HOUSEHOLDS, Declarations
from ..tables.stack import is_empty, mixes
from .links import household_links, of_households


def share_keys(
    folder: Path,
    decl: Declarations,
    in_slice: Callable[[np.ndarray, tuple[int, int]], np.ndarray],
    share: tuple[int, int],
    saves: Sequence[Path] = (),
) -> dict[str, np.ndarray]:
    """entity -> the keys of its rows in the share (block, blocks), for households and every table linked to them.

    saves: the saved worlds the blocks divide between them, this one among them, when each holds a share of the
    households (that of a process of the shared phase, or of a block). The first block of each takes its rows of no
    household too, and the households that a step made there, whatever share their keys fall in. What a step made alike
    in several saves (the trips of trucks, by a step that also reads persons) is in one: the one whose share a household
    falls in, or the first."""
    if HOUSEHOLDS not in decl.entities:
        return {}
    size = max(len(saves), 1)
    (block, blocks), key = share, decl.entities[HOUSEHOLDS].key
    each = blocks // size  # blocks to a save
    at, first = block // each, block % each == 0
    files = Path(folder) / "entity"
    households = pl.read_parquet(files / f"{HOUSEHOLDS}.parquet", columns=[key])[key].cast(pl.Int64)
    mine = pl.Series(in_slice(households.to_numpy(), share))
    if first:
        made = households.filter(~pl.Series(in_slice(households.to_numpy(), (at, size))))
        falls = lambda keys, other: keys.filter(pl.Series(in_slice(keys.to_numpy(), (other, size))))
        twins = _twins(saves, at, HOUSEHOLDS, key, made, falls)
        mine |= households.is_in(made.implode()) & ~households.is_in(twins.implode())
    keep = {HOUSEHOLDS: households.filter(mine)}
    others = {HOUSEHOLDS: households.filter(~mine)}
    for entity, links in household_links(decl).items():
        file = files / f"{entity}.parquet"
        if not file.exists():
            continue
        key = decl.entities[entity].key
        ours, theirs = of_households(links, keep), of_households(links, others) if first else pl.lit(False)
        table = pl.scan_parquet(file).select(key=pl.col(key).cast(pl.Int64), ours=ours, theirs=theirs).collect()
        keep[entity], others[entity] = table["key"].filter(table["ours"]), table["key"].filter(table["theirs"])
        if first:  # and those of no household
            none = table["key"].filter(~table["ours"] & ~table["theirs"])
            twins = _twins(saves, at, entity, key, none)
            keep[entity] = keep[entity].append(none.filter(~none.is_in(twins.implode())))
            others[entity] = others[entity].append(twins)
    return {entity: np.sort(keys.to_numpy()) for entity, keys in keep.items()}


def _twins(
    saves: Sequence[Path],
    at: int,
    table: str,
    key: str,
    keys: pl.Series,
    falls: Callable[[pl.Series, int], pl.Series] | None = None,
) -> pl.Series:
    """Of these rows of the save at `at`, those that an earlier save has too, the same in every column, and those of a
    later one in whose share they fall (falls). Two rows with one key that differ are no twins: the run stops at them
    when the blocks are put together (core.parallel.merge)."""
    file, out = f"entity/{table}.parquet", keys.clear()
    for other, save in enumerate(saves):
        ask = keys if other < at else keys.clear() if other == at or falls is None else falls(keys, other)
        if not ask.len() or not (save / file).exists():
            continue
        there = pl.read_parquet(save / file, columns=[key])[key].cast(pl.Int64)
        both = ask.filter(ask.is_in(there.implode()))
        if both.len():
            rows = [
                pl.scan_parquet(s / file).filter(pl.col(key).is_in(both.implode())).sort(key).collect()
                for s in (saves[at], save)
            ]
            out = out.append(both.sort().filter(_alike(*rows)))
    return out.unique()


def _alike(one: pl.DataFrame, other: pl.DataFrame) -> pl.Series:
    """Which rows of two saves hold the same in every column, given in one order. A save stores a column in the type that
    all its rows need, and the weights only when one of them is not 1. A null is the same as a null, and NaN as NaN."""
    one, other = widen(weighted(one)), widen(weighted(other))
    same = pl.repeat(True, one.height, eager=True)
    for c in dict.fromkeys([*one.columns, *other.columns]):
        a, b = (t[c] if c in t.columns else pl.Series(c, [None] * t.height) for t in (one, other))
        if is_empty(a) or is_empty(b) or mixes(a, b):  # of two sorts: no value of the one is one of the other
            same &= a.is_null() & b.is_null()
        else:
            both = stacked([a.to_frame(c), b.to_frame(c)])[c]
            same &= both.head(len(a)).eq_missing(both.tail(len(b)))
    return same
