"""Which rows of a saved world belong to one block of households (core.parallel.blocks).

A block holds a keyed share of the households (`World._in_slice`) and everything that belongs
to them: their persons, tours and trips, by the links the packages declare. A row of such a table that
belongs to no household (a person whose household is empty) is in the first block of a save. `share_keys` works
out the keys of those rows from the saved files, reading only each table's key and these links,
so that a block loads its own rows and never the other blocks'.

The steps of a run can be in different numbers of blocks (core.parallel.block_plan), so a block may take its households
from a part of one save, from several whole ones, or from parts of two: `overlap` says which.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import polars as pl

from ...compact_columns import stacked, weighted, widen
from ...errors import BlocksError
from ..packages.declarations import HOUSEHOLDS, Declarations, LinkDecl
from ..tables.join_parquet import is_empty, mixes
from .links import household_links, of_households


def overlap(k: int, of: int, others: int) -> range:
    """Which of `others` equal shares of the households have some in common with share `k` of `of`: block 1 of 4 reads
    saves 2 and 3 of 8, and block 5 of 8 reads save 2 of 4."""
    return range(k * others // of, -(-(k + 1) * others // of))


def share_keys(
    folder: Path,
    decl: Declarations,
    in_slice: Callable[[np.ndarray, tuple[int, int]], np.ndarray],
    share: tuple[int, int],
    saves: Sequence[Path] = (),
) -> dict[str, np.ndarray]:
    """entity -> the keys of the rows of the saved world in `folder` that are in the share (block, blocks), for households
    and every table linked to them.

    saves: the saved worlds the blocks divide between them, this one among them, when each holds a share of the
    households (that of a process of the shared phase, or of a block). A block that reads several asks for each. The first block of each takes its rows of no
    household too, and the households that a step made there, whatever share their keys fall in. What a step made alike
    in several saves (the trips of trucks, by a step that also reads persons) is in one: the one whose share a household
    falls in, or the first. BlocksError when rows of another belong to it that are not in this one."""
    if HOUSEHOLDS not in decl.entities:
        return {}
    size, at = max(len(saves), 1), list(saves).index(folder) if saves else 0
    (block, blocks), key = share, decl.entities[HOUSEHOLDS].key
    first = block == overlap(at, size, blocks)[0]
    files = Path(folder) / "entity"
    households = pl.read_parquet(files / f"{HOUSEHOLDS}.parquet", columns=[key])[key].cast(pl.Int64)
    mine = pl.Series(in_slice(households.to_numpy(), share))
    if size > 1:  # and not those a step made in this save, which its first block takes
        here = pl.Series(in_slice(households.to_numpy(), (at, size)))
        mine &= here
    copies: dict[int, dict[str, pl.Series]] = {}  # save -> table -> the rows left to that save, which has them too
    if first and size > 1:
        made = households.filter(~here)
        falls = lambda keys, other: keys.filter(pl.Series(in_slice(keys.to_numpy(), (other, size))))
        mine |= households.is_in(made.implode())
        for other, twins in _twins(saves, at, HOUSEHOLDS, key, made, falls).items():
            mine &= ~households.is_in(twins.implode())
            copies.setdefault(other, {})[HOUSEHOLDS] = twins
    keep = {HOUSEHOLDS: households.filter(mine)}
    others = {HOUSEHOLDS: households.filter(~mine)}
    for entity, links in household_links(decl).items():
        file = files / f"{entity}.parquet"
        if not file.exists():
            continue
        key = decl.entities[entity].key
        ours, theirs = of_households(links, keep), of_households(links, others) if first else pl.lit(False)
        left = {f"left{other}": of_households(links, rows) for other, rows in copies.items()}
        columns = {"key": pl.col(key).cast(pl.Int64), "ours": ours, "theirs": theirs, **left}
        table = pl.scan_parquet(file).select(**columns).collect()
        keep[entity], others[entity] = table["key"].filter(table["ours"]), table["key"].filter(table["theirs"])
        for other, rows in copies.items():  # what belongs to a row left to another save has to be there as well
            rows[entity] = table["key"].filter(table[f"left{other}"])
            lost = rows[entity].filter(
                ~rows[entity].is_in(_there(saves, at, other, entity, key, rows[entity]).implode())
            )
            if lost.len():
                raise _of_two(file, entity, key, links, lost)
        if first:  # and those of no household
            none = table["key"].filter(~table["ours"] & ~table["theirs"])
            for other, twins in _twins(saves, at, entity, key, none).items():
                none = none.filter(~none.is_in(twins.implode()))
                others[entity] = others[entity].append(twins)
                rows = copies.setdefault(other, {})
                rows[entity] = twins.append(rows[entity]) if entity in rows else twins
            keep[entity] = keep[entity].append(none)
    return {entity: np.sort(keys.to_numpy()) for entity, keys in keep.items()}


def _of_two(file: Path, entity: str, key: str, links: list[LinkDecl], lost: pl.Series) -> BlocksError:
    """What to say of rows that belong to a row left to another save, which does not have them."""
    rows = pl.scan_parquet(file).filter(pl.col(key).is_in(lost.implode())).collect()
    link = next(link for link in links if rows[link.name][0] is not None)
    of = rows[link.name][0]
    some = ", ".join(map(str, rows.filter(pl.col(link.name) == of)[key].head(5)))
    return BlocksError(
        f"{link.target} {of}: two processes of the run made this row, and each linked {entity} of its own to it, e.g. "
        f"{key} {some}. A row is in one block, with all that belongs to it: run the project in one piece, with --blocks 1"
    )


def _twins(
    saves: Sequence[Path],
    at: int,
    table: str,
    key: str,
    keys: pl.Series,
    falls: Callable[[pl.Series, int], pl.Series] | None = None,
) -> dict[int, pl.Series]:
    """Of these rows of the save at `at`, those that another save has too, the same in every column, by the save that
    keeps them: the one in whose share they fall (falls), or the first. Two rows with one key that differ are no twins:
    the run stops at them when the blocks are put together (core.parallel.join_block_saves)."""
    out: dict[int, pl.Series] = {}
    asked = [(other, falls(keys, other)) for other in range(len(saves))] if falls else []
    for other, ask in [*asked, *((other, keys) for other in range(at))]:
        ask = ask.filter(~ask.is_in(pl.concat([keys.clear(), *out.values()]).implode()))
        found = _there(saves, at, other, table, key, ask)
        if other != at and found.len():
            out[other] = out[other].append(found) if other in out else found
    return out


def _there(saves: Sequence[Path], at: int, other: int, table: str, key: str, keys: pl.Series) -> pl.Series:
    """Of these rows of the save at `at`, those that the other save has too, the same in every column."""
    file = f"entity/{table}.parquet"
    if not keys.len() or other == at or not (saves[other] / file).exists():
        return keys.clear()
    there = pl.read_parquet(saves[other] / file, columns=[key])[key].cast(pl.Int64)
    both = keys.filter(keys.is_in(there.implode())).sort()
    if not both.len():
        return both
    rows = pl.col(key).is_in(both.implode())
    one, two = (pl.scan_parquet(save / file).filter(rows).sort(key).collect() for save in (saves[at], saves[other]))
    return both.filter(_alike(one, two))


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
