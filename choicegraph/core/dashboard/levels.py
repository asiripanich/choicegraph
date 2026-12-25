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

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ..packages.decl import HOUSEHOLDS, Declarations
from ..world.links import partitioned_entities

if TYPE_CHECKING:
    from ..world.store import World

NONE = -1  # the row of a parent that a row does not have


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


def hung(world: World, tree: Mapping[str, Level]) -> dict[str, Hung]:
    """entity -> where its rows hang, for every level but households, in the order the tables hold them."""
    snap = world.snapshot()
    keys = {e: snap.columns(e, set())[world.decl.entities[e].key] for e in tree}
    out: dict[str, Hung] = {}
    for e, level in tree.items():
        if level.parent is None or level.link is None:
            continue
        parent = rows_of(snap.columns(e, set())[level.link], keys[level.parent])
        row = other = None
        if level.any_of is not None:
            pairs = snap.links(f"{e}.{level.any_of}")
            row, other = rows_of(pairs["source"], keys[e]), rows_of(pairs["target"], keys[level.parent])
            found = (row != NONE) & (other != NONE)
            row, other = row[found], other[found]
        out[e] = Hung(parent, row, other)
    return out


def rows_of(keys: pl.Series, among: pl.Series) -> np.ndarray:
    """The row of `among` that holds each key, as int32 (NONE where there is none, or no key)."""
    table = pl.DataFrame({"key": among.cast(pl.Int64)}).with_row_index("row")
    found = pl.DataFrame({"key": keys.cast(pl.Int64)}).join(table, on="key", how="left", maintain_order="left")
    return found["row"].cast(pl.Int32).fill_null(NONE).to_numpy()


def narrow(
    tree: Mapping[str, Level], hangs: Mapping[str, Hung], own: Mapping[str, np.ndarray]
) -> dict[str, np.ndarray | None]:
    """entity -> which of its rows the filters keep (None: all of them). own: the rows that the filters on each level
    itself keep, for the levels that have one."""
    out: dict[str, np.ndarray | None] = {}
    for e, level in tree.items():
        mask = own.get(e)
        above = None if level.parent is None else out[level.parent]
        if above is not None:
            at = hangs[e]
            kept = np.where(at.parent == NONE, False, above[at.parent])
            if at.row is not None and at.other is not None:
                has = np.zeros(len(kept), bool)
                has[at.row] = True
                some = np.zeros(len(kept), bool)
                some[at.row[above[at.other]]] = True
                kept = np.where(has, some, kept)
            mask = kept if mask is None else mask & kept
        out[e] = mask
    return out
