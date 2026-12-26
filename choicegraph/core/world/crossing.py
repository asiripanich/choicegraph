"""Links that lead out of a share of the households (a person's friend, who lives in another one).

A process of the shared phase and a block hold whole households, so what a step reads through such a link is missing
there, and is there in one piece. A run in blocks goes on while no step of the phase reads through it: the link itself
stays as it is, for the combine phase, which holds every household. A step that does read through it stops the run.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import DataError
from ..packages.decl import HOUSEHOLDS, Declarations
from ..packages.depends import Touched, read_by, stored
from ..tables import expr as cexpr
from .links import reached

if TYPE_CHECKING:
    from .store import World


@dataclass(frozen=True)
class Crossing:
    """The rows of a share of the households that a link leads to another share, which holds what is read through it."""

    rows: int
    some: tuple[int, ...]  # the keys of a few of them


def crossings(world: World, held: Mapping[str, pl.Series], others: Callable[[str], pl.Series]) -> dict[str, Crossing]:
    """The links by which rows of this share of the households lead to rows of another one, by their ids. held: the keys
    of the share's rows, by table; others: those of the rows of a table that the other shares hold."""
    snap, out = world.snapshot(), {}
    for link in world.decl.links.values():
        if link.source not in held or link.target not in held:
            continue
        away = snap.links(link.id).filter(
            pl.col("source").is_in(held[link.source].implode()), ~pl.col("target").is_in(held[link.target].implode())
        )
        if away.height:  # to a row of another share, or to no row, as a step may leave a link
            away = away.filter(pl.col("target").is_in(others(link.target).implode()))
        if away.height:
            out[link.id] = Crossing(away.height, tuple(away["source"].head(5)))
    return out


def crossings_of_blocks(world: World, links: Iterable[str], blocks: int) -> dict[str, Crossing]:
    """Those of these links by which rows of the world lead to rows that another block will hold, when its households go
    to this many blocks."""
    snap, out, (rank, size) = world.snapshot(), {}, world._slice or (0, 1)
    of: dict[str, pl.DataFrame] = {}  # the block of each row, by table
    for link in (world.decl.links[name] for name in links):
        if not {link.source, link.target} <= world._rows.keys():
            continue
        for table in {link.source, link.target} - of.keys():
            found = reached(world, table, HOUSEHOLDS)
            keys, homes = found if found is not None else (np.empty(0, np.int64), pl.Series([], dtype=pl.Int64))
            block = np.full(len(keys), rank * (blocks // size))  # of no household: the first that this process leaves
            known = homes.is_not_null().to_numpy()
            block[known] = world._block_of(homes.drop_nulls().to_numpy(), blocks)
            of[table] = pl.DataFrame({"key": keys, "block": block})
        away = (
            snap.links(link.id)
            .join(of[link.source], left_on="source", right_on="key")
            .join(of[link.target], left_on="target", right_on="key", suffix="_of_target")
            .filter(pl.col("block") != pl.col("block_of_target"))
        )
        if away.height:
            out[link.id] = Crossing(away.height, tuple(away["source"].head(5)))
    return out


def links_of(decl: Declarations, step: Touched) -> set[str]:
    """The links that a step goes by to other rows, by their ids: any of them, when they are not worked out."""
    return set(decl.links) if step.links is None else {f"{table}.{name}" for table, name in step.links}


def read_across(world: World, table: str, formulas: Iterable[str]) -> list[str]:
    """The links that lead out of the world's share, among those these formulas on a table read through."""
    if not world._crossing:
        return []
    read = set().union(*(read_by(world.decl, table, cexpr.parse(f)) for f in formulas))
    return sorted(world._crossing.keys() & {f"{at}.{name}" for at, name in stored(world.decl, read)})


def refused(decl: Declarations, link: str, found: Crossing, step: str, part: str) -> DataError:
    """What to say of a step that reads through such a link. part: what has a share each, process or block."""
    key = decl.entities[decl.links[link].source].key
    return DataError(
        f"{step} reads through {link}, which leads to a row that another {part} holds, in {found.rows:,} rows, e.g. "
        f"{key} {', '.join(map(str, found.some))}. A row is in one {part}, with a whole household: run the project in one "
        "piece, with --blocks 1, which holds every household in memory at once"
    )
