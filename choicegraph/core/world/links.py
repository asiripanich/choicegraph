"""The rows a row is linked to, along the links the packages declare: which household a tour belongs to, and which rows
belong to a household."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ..packages.decl import HOUSEHOLDS, Declarations, LinkDecl

if TYPE_CHECKING:
    from .store import World


def reached(world: World, entity: str, hops: list[LinkDecl]) -> tuple[np.ndarray, pl.Series]:
    """Every row of entity, with the key it reaches through the links in hops."""
    # columns(..., set()) has the links but no derived columns: those may read skims,
    # which a saved run does not have
    snap = world.snapshot()
    rows = snap.columns(entity, set())
    return rows[world.decl.entities[entity].key].to_numpy(), snap.walk(entity, rows, hops)


def households_of(world: World, entity: str, ids) -> dict[int, int] | None:
    """The household of each of these rows of entity ({id: household id}), by the links
    the packages declare; None for an entity with no link path to households."""
    decl = world.decl
    if not {HOUSEHOLDS, entity} <= decl.entities.keys():
        return None
    hops = link_path(decl, entity, HOUSEHOLDS)
    if hops is None:
        return None
    snap, key = world.snapshot(), decl.entities[entity].key
    rows = snap.columns(entity, set()).filter(pl.col(key).is_in(pl.Series(np.asarray(ids, np.int64)).implode()))
    roots = snap.walk(entity, rows, hops)
    return {i: h for i, h in zip(rows[key].to_list(), roots.to_list(), strict=True) if h is not None}


def household_links(decl: Declarations) -> dict[str, LinkDecl]:
    """Every table linked to households (persons, tours, trips, vehicles), with its first link on the shortest way
    there. A table comes after the one its link goes to, so one pass over them finds the rows of some households."""
    paths = {e: link_path(decl, e, HOUSEHOLDS) for e in decl.entities if e != HOUSEHOLDS}
    return {e: hops[0] for e, hops in sorted(paths.items(), key=lambda at: len(at[1] or ())) if hops}


def partitioned_entities(decl: Declarations) -> frozenset[str]:
    """The tables a run in blocks divides between them: households and every table linked
    to them (persons, tours, trips, vehicles). The others (zones, alternatives) are whole in every block."""
    return frozenset({HOUSEHOLDS, *household_links(decl)}) if HOUSEHOLDS in decl.entities else frozenset()


def end_households(world: World, households) -> None:
    """End these households and everything that belongs to them (their persons, tours and trips, by the
    links the packages declare) in the world."""
    if not len(households):
        return
    snap = world.snapshot()
    found = {HOUSEHOLDS: pl.Series(list(households), dtype=pl.Int64)}
    for entity, link in household_links(world.decl).items():  # find them all first: ending a row ends the links to it
        rows = snap.columns(entity, set())
        mine = rows[link.name].is_in(found[link.target].implode())
        found[entity] = rows[world.decl.entities[entity].key].filter(mine)
    for entity, keys in found.items():
        world.remove(entity, keys)


def link_target(decl, name: str) -> str | None:
    """The entity a name points at: an entity (households) or a link named after one (household)."""
    if name in decl.entities:
        return name
    targets = {link.target for link in decl.links.values() if link.name == name and not link.many}
    return targets.pop() if len(targets) == 1 else None


def linked_keys(world: World, entity: str, target: str, ids) -> np.ndarray | None:
    """Keys of entity that reach one of these target ids through links to one row
    (persons of household 165, tours of its persons). None when entity has no such path."""
    hops = link_path(world.decl, entity, target) if entity in world.decl.entities else None
    if hops is None:
        return None
    keys, roots = reached(world, entity, hops)
    hit = roots.is_in(pl.Series(list(ids), dtype=pl.Int64).implode()).fill_null(False).to_numpy()
    return keys[hit]


def link_path(decl: Declarations, entity: str, target: str) -> list[LinkDecl] | None:
    """The links to one row that lead from entity to target (the shortest way), or None."""
    if entity == target:
        return []
    frontier: list[tuple[str, list[LinkDecl]]] = [(entity, [])]
    seen = {entity}
    while frontier:
        nxt = []
        for e, path in frontier:
            for link in decl.one_links(e):
                if link.target == target:
                    return [*path, link]
                if link.target not in seen:
                    seen.add(link.target)
                    nxt.append((link.target, [*path, link]))
        frontier = nxt
    return None
