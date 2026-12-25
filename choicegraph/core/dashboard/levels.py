"""Whom a filter reaches.

The tables that belong to households are levels, each under the one it belongs to:

    households > persons > tours > trips
               > vehicles

A filter narrows its own level and those below it: a filter on households keeps these households, and only their persons,
tours and trips. It never narrows a level above: a filter on trips by transit keeps those trips, and every household.

A table belongs to the table its first link goes to (entities.yaml: a trip's tour, a tour's person, a person's household). A row
that also has a link to many rows of that table is kept when any of them is: a joint tour is there when one of its
participants is.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...data import RowIndex
from ..packages.decl import HOUSEHOLDS, Declarations
from ..world.links import partitioned_entities
from .counting import led

if TYPE_CHECKING:
    from ..world.store import World

NONE = -1  # the row of a parent that a row does not have
ROWS = 1 << 20  # rows looked up at a time


@dataclass(frozen=True)
class Level:
    entity: str
    parent: str | None = None  # the level it is under; None for households
    link: str | None = None  # its link there
    any_of: str | None = None  # its link to many rows there, any of which keeps it


def levels(decl: Declarations) -> dict[str, Level]:
    """Every table that belongs to households, each after the one it is under. {} for a project without households."""
    divided = partitioned_entities(decl)
    under: dict[str, Level] = {}
    for e in divided - {HOUSEHOLDS}:
        up = [link for link in decl.links.values() if link.source == e and link.target in divided - {e}]
        first = next(link for link in up if not link.many)
        several = next((link.name for link in up if link.many and link.target == first.target), None)
        under[e] = Level(e, first.target, first.name, several)
    out = {HOUSEHOLDS: Level(HOUSEHOLDS)} if HOUSEHOLDS in divided else {}
    while ready := [e for e in decl.entities if e in under and e not in out and under[e].parent in out]:
        out.update({e: under[e] for e in ready})
    return out


def below(tree: Mapping[str, Level], entity: str) -> list[str]:
    """The level and those under it, which a filter on it narrows."""
    out = [entity]
    for level in tree.values():
        if level.parent in out:
            out.append(level.entity)
    return out


def above(tree: Mapping[str, Level], entity: str) -> list[str]:
    """The level and those it is under, whose filters narrow it: itself, then its parent, up to households."""
    out = [entity]
    while (parent := tree[out[-1]].parent) is not None:
        out.append(parent)
    return out


@dataclass(frozen=True)
class Hung:
    """Which row of its parent each row of a level hangs from."""

    parent: np.ndarray  # int32: the parent's row (NONE: it has none)
    row: np.ndarray | None = None  # the pairs of its link to many rows: the row here, and the row there
    other: np.ndarray | None = None


def hung(world: World, level: Level) -> Hung:
    """Where the rows of a level that has a parent hang, in the order the tables hold them."""
    assert level.parent is not None and level.link is not None
    snap, entities = world.snapshot(), world.decl.entities
    mine = snap.columns(level.entity, set())
    above = RowIndex(_ids(snap.columns(level.parent, set())[entities[level.parent].key]))
    parent = _rows_of(mine[level.link], above)
    if level.any_of is None:
        return Hung(parent)
    pairs = snap.links(f"{level.entity}.{level.any_of}")
    row = _rows_of(pairs["source"], RowIndex(_ids(mine[entities[level.entity].key])))
    other = _rows_of(pairs["target"], above)
    found = (row != NONE) & (other != NONE)
    return Hung(parent, row[found], other[found])


def _ids(keys: pl.Series) -> np.ndarray:
    return keys.cast(pl.Int64).to_numpy()


def _rows_of(keys: pl.Series, among: RowIndex) -> np.ndarray:
    """The row of each key, as int32 (NONE where there is none, or no key)."""
    out = np.empty(len(keys), np.int32)
    for first in range(0, len(keys), ROWS):
        some = keys.slice(first, ROWS)
        found = among.find(some.cast(pl.Int64).fill_null(0).to_numpy())
        out[first : first + ROWS] = np.where(some.is_null().to_numpy(), NONE, found)
    return out


def narrow(
    tree: Mapping[str, Level], hang: Callable[[str], Hung], own: Mapping[str, np.ndarray]
) -> dict[str, np.ndarray | None]:
    """entity -> which of its rows the filters keep (None: all of them). hang: where the rows of a level hang. own: the rows
    that the filters on each level itself keep, for the levels that have one."""
    out: dict[str, np.ndarray | None] = {}
    for e, level in tree.items():
        mask = own.get(e)
        above = None if level.parent is None else out[level.parent]
        if above is not None:
            at = hang(e)
            if at.row is None or at.other is None or not len(at.row):
                mask = led(at.parent, above, mask)
            else:
                kept = led(at.parent, above)
                has, some = np.zeros(len(kept), bool), np.zeros(len(kept), bool)
                has[at.row] = True
                some[at.row[above[at.other]]] = True
                kept = np.where(has, some, kept)
                mask = kept if mask is None else mask & kept
        out[e] = mask
    return out
