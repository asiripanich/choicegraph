"""Households that a link joins, which a run in blocks keeps together (core.parallel.blocks).

A row belongs to one household (`links.household_links`). When another link of it leads to a row of a second household, such
as a person's friend or the driver of a lift, what a step reads through the link is there only if both households are. So
the two go to the same block, and so does any household that is joined to one of them.

    groups = find(world)                    # from the links as they are now, added to those the world knew of
    groups.leaders(households)              # the household whose block each goes to: its own key where nothing joins it
    groups.save(folder); read([folder])     # beside a saved world, for the blocks that load a share of it

`World._block_of` asks for the leaders before it draws a block, so every split goes by them: the input tables of several
processes, a share of a save, the rows that every process makes alike.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...data import RowIndex
from ...errors import DataError
from ..packages.decl import HOUSEHOLDS, LinkDecl
from .links import household_links, partitioned_entities, reached

if TYPE_CHECKING:
    from .store import World

FILE = "groups.parquet"
NOBODY = np.iinfo(np.int64).min  # stands for the rows of no household, which are in the first block
# The most a block may hold when links join households, as a multiple of an even share: a run in blocks is for a peak that
# the size of a block sets. Small blocks are let be.
MOST, SMALL = 1.5, 1000


@dataclass(frozen=True)
class Groups:
    """The households that are joined to another, in order, and the first of each one's group: its leader."""

    households: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))
    leader: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))

    def leaders(self, households: np.ndarray) -> np.ndarray:
        """The leader of each of these households: NOBODY for one that is joined to a row of no household."""
        if not len(self.households):
            return households
        at = np.minimum(np.searchsorted(self.households, households), len(self.households) - 1)
        return np.where(self.households[at] == households, self.leader[at], households)

    def save(self, folder: Path) -> None:
        if len(self.households):
            pl.DataFrame({"household": self.households, "leader": self.leader}).write_parquet(Path(folder) / FILE)


def read(folders: Sequence[Path]) -> Groups:
    """The groups of the worlds saved in these folders, taken together: a household that two of them hold joins theirs."""
    found = [pl.read_parquet(file) for folder in folders if (file := Path(folder) / FILE).exists()]
    return _grouped([(f["household"].to_numpy(), f["leader"].to_numpy()) for f in found])


def find(world: World) -> Groups:
    """The groups that the world's links make, with those it knew of before."""
    return _grouped([(world._groups.households, world._groups.leader), *joins(world).values()])


def joins(world: World) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """The two households of every link that leads from a row of one to a row of another, by the link's id; NOBODY for a row of
    none. A link to a row that is not there joins nothing."""
    decl, out = world.decl, dict[str, tuple[np.ndarray, np.ndarray]]()
    if HOUSEHOLDS not in decl.entities:
        return out
    whose, divided = household_links(decl), partitioned_entities(decl)
    held: dict[str, tuple[RowIndex, np.ndarray]] = {}  # table -> the row of each key, and the household of each row

    def households(table: str, keys: pl.Series) -> tuple[np.ndarray, np.ndarray]:
        """The household of the row of each key, and whether there is such a row."""
        if table not in held:
            found = reached(world, table, HOUSEHOLDS)
            assert found is not None  # a table that the blocks divide has links that lead there
            held[table] = RowIndex(found[0]), found[1].fill_null(NOBODY).to_numpy()
        index, of = held[table]
        rows = index.find(keys.cast(pl.Int64).to_numpy())
        return (of[rows], rows >= 0) if len(of) else (np.zeros(len(rows), np.int64), rows >= 0)

    for link in decl.links.values():
        if link.source not in divided or link.target not in divided:
            continue
        if link in whose.get(link.source, ())[:1]:  # it says whose the row is
            continue
        pairs = _pairs(world, link)
        if not pairs.height:
            continue
        (one, here), (other, there) = households(link.source, pairs["source"]), households(link.target, pairs["target"])
        apart = here & there & (one != other)
        if apart.any():
            out[link.id] = one[apart], other[apart]
    return out


def _pairs(world: World, link: LinkDecl) -> pl.DataFrame:
    """source, target of a link's rows."""
    rows = None if link.many else world._rows.get(link.source)
    if rows is not None and rows[link.name].null_count() == rows.height:
        return pl.DataFrame(schema={"source": pl.Int64, "target": pl.Int64})
    return world.snapshot().links(link.id)


def _grouped(pairs: Sequence[tuple[np.ndarray, np.ndarray]]) -> Groups:
    """The groups that these pairs of households make."""
    pairs = [p for p in pairs if len(p[0])]
    if not pairs:
        return Groups()
    ends = np.concatenate([np.concatenate([p[side] for p in pairs]) for side in (0, 1)])
    households, at = np.unique(ends, return_inverse=True)
    one, other = np.split(at.reshape(-1), 2)
    # each is given the lowest of the group so far, and that one's own, until both ends of every pair have the same
    first = np.arange(len(households))
    while (first[one] != first[other]).any():
        low, high = np.minimum(first[one], first[other]), np.maximum(first[one], first[other])
        np.minimum.at(first, high, low)
        while (first[first] != first).any():
            first = first[first]
    joined = households != NOBODY
    return Groups(households[joined], households[first][joined])


def check_blocks(world: World, blocks: int, households: int) -> None:
    """Raise DataError when links join so many households that one block would hold much more than its share: the run would
    need the memory of one in one piece. households: how many the run has, of which this process may hold a share."""
    if not len(world._groups.households) or HOUSEHOLDS not in world._rows:
        return
    keys = world._rows[HOUSEHOLDS][world.decl.entities[HOUSEHOLDS].key].to_numpy()
    most = int(np.max(np.bincount(world._block_of(keys, blocks), minlength=blocks)))
    share = households / blocks
    if most <= max(SMALL, MOST * share):
        return
    names = ", ".join(joins(world))
    raise DataError(
        f"{names}: these links join so many households to each other that one of the {blocks} blocks would hold {most:,} of "
        f"the {households:,}, and an even share is {round(share):,}. Households that a link joins go to one block, where what a "
        "step reads through it is there. Run the project in one piece, with --blocks 1"
    )


def leading_out(world: World, links: Collection[str] | None = None) -> dict[str, pl.Series]:
    """The rows whose link leads to a row that this process, one of several that share the households, does not hold: their
    keys, by the link's id. links: the ones to look at (None: all)."""
    divided, out = partitioned_entities(world.decl), dict[str, pl.Series]()
    for link in world.decl.links.values():
        if link.source not in divided or link.target not in divided or not (links is None or link.id in links):
            continue
        pairs, rows = _pairs(world, link), world._rows.get(link.target)
        if rows is not None:
            held = rows[world.decl.entities[link.target].key]
            pairs = pairs.filter(~pl.col("target").is_in(held.implode()))
        if pairs.height:
            out[link.id] = pairs["source"]
    return out


def check_links(world: World, links: Collection[str], step: str) -> None:
    """Raise DataError when one of these links, which a step has set in one process of a run in blocks, leads to a row that
    this process does not have: another holds it, and what is read through the link would be empty."""
    for name, rows in leading_out(world, links).items() if links else ():
        link = world.decl.links[name]
        raise DataError(
            f"{step} sets {name} of {rows.len():,} row{'s' * (rows.len() != 1)} to {link.target} that this process does not "
            f"have, e.g. {world.decl.entities[link.source].key} {', '.join(map(str, rows.head(5)))}. In a run in blocks each "
            f"process holds some of the households, and a step has the {link.target} of those alone: run the project in one "
            "piece, with --blocks 1"
        )
