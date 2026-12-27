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
from ..packages.decl import HOUSEHOLDS, Declarations, LinkDecl
from ..packages.depends import Touched, followed
from .links import reached

if TYPE_CHECKING:
    from .store import World


@dataclass(frozen=True)
class Crossing:
    """The rows of a share of the households that a link leads to another share, which holds what is read through it."""

    rows: int
    some: tuple[int, ...]  # the keys of a few of them
    key: str  # what those are called: person_id

    @staticmethod
    def together(shares: Iterable[Crossing]) -> Crossing:
        """That of one link, which each share found among its own rows."""
        first, *rest = shares
        some = sorted({k for c in (first, *rest) for k in c.some})[:5]
        return Crossing(first.rows + sum(c.rows for c in rest), tuple(some), first.key)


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
            out[link.id] = _found(world.decl, link, away)
    return out


def _found(decl: Declarations, link: LinkDecl, away: pl.DataFrame) -> Crossing:
    return Crossing(away.height, tuple(away["source"].head(5)), decl.entities[link.source].key)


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
            out[link.id] = _found(world.decl, link, away)
    return out


def links_of(decl: Declarations, step: Touched) -> set[str]:
    """The links that a step goes by to other rows, by their ids: any of them, when they are not worked out."""
    return set(decl.links) if step.links is None else {f"{table}.{name}" for table, name in step.links}


def links_named(step: Touched) -> set[str]:
    """The links that a step's code or settings name and that it does not visibly go by, by their ids."""
    return {f"{table}.{name}" for table, name in step.named}


def read_across(world: World, table: str, formulas: Iterable[str]) -> list[str]:
    """The links that lead out of the world's share, among those these formulas on a table read through."""
    if not world._crossing:
        return []
    read = followed(world.decl, [(table, formula) for formula in formulas])
    return sorted(world._crossing.keys() & {f"{at}.{name}" for at, name in read})


def _leads(link: str, found: Crossing, part: str) -> str:
    """part: what has a share each, process or block."""
    rows, some = f"{found.rows:,} row{'' if found.rows == 1 else 's'}", ", ".join(map(str, found.some))
    return f"{link}, which leads to a row that another {part} holds, in {rows}, e.g. {found.key} {some}"


def refused(link: str, found: Crossing, step: str, part: str) -> DataError:
    """What to say of a step that reads through such a link."""
    return DataError(
        f"{step} reads through {_leads(link, found, part)}. A row is in one {part}, with a whole household: run the "
        "project in one piece, with --blocks 1, which holds every household in memory at once"
    )


def noted(link: str, found: Crossing, step: str, part: str) -> str:
    """What to say of a step that names such a link, and may only carry or test its ids."""
    return (
        f"{step} names {_leads(link, found, part)}. The {part} does not have that row: if the step looks it up, run the "
        "project in one piece, with --blocks 1"
    )
