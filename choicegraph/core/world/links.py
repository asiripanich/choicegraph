"""The rows a row is linked to, along the links the packages declare: which household a tour belongs to, and which rows
belong to a household."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import DataError
from ...spec_tree import NAMESPACES, PARAM
from ..packages.decl import HOUSEHOLDS, Declarations, LinkDecl

if TYPE_CHECKING:
    from .snapshot import Snapshot
    from .store import World

_RESERVED = (NAMESPACES - {"person", "hh"}) | {PARAM}  # person and hh are ordinary names here


def reached(world: World, entity: str, target: str, ids=None) -> tuple[np.ndarray, pl.Series] | None:
    """The key of every row of entity (ids: of these rows), with the key of the row of target that its links to one row
    lead to, null for none: the household it belongs to (`household_links`), a row of another table by the shortest way.
    None for an entity with no such links."""
    decl = world.decl
    hops = link_path(decl, entity, target) if {entity, target} <= decl.entities.keys() else None
    if hops is None:
        return None
    # columns(..., set()) has the links but no derived columns: those may read skims,
    # which a saved run does not have
    snap, key = world.snapshot(), decl.entities[entity].key
    rows = snap.columns(entity, set())
    if ids is not None:
        rows = rows.filter(pl.col(key).is_in(pl.Series(np.asarray(ids, np.int64)).implode()))
    if target == HOUSEHOLDS and hops:
        end = _household(snap, household_links(decl), entity)
    else:
        end = pl.col(".".join(link.name for link in hops) or key)
    values = snap.path_values(entity, rows, end.meta.root_names())
    return rows[key].to_numpy(), pl.DataFrame(values).select(end).to_series()


def _household(snap: Snapshot, links: dict[str, list[LinkDecl]], entity: str, at: str = "") -> pl.Expr:
    """The household that a row of a table belongs to, from the values at the ends of its link paths: the one that the
    first link it has leads to. at: the path that led to the table, `person.`"""
    rows, out = snap.columns(entity, set()), pl.lit(None, dtype=pl.Int64)
    for link in reversed(links[entity]):
        path = f"{at}{link.name}"
        end = pl.col(path) if link.target == HOUSEHOLDS else _household(snap, links, link.target, f"{path}.")
        # a link that every row has leaves nothing to the ones after it
        out = pl.when(pl.col(path).is_not_null()).then(end).otherwise(out) if rows[link.name].has_nulls() else end
    return out


def households_of(world: World, entity: str, ids) -> dict[int, int] | None:
    """The household of each of these rows of entity ({id: household id}), by the links
    the packages declare; None for an entity with no link path to households."""
    found = reached(world, entity, HOUSEHOLDS, ids)
    if found is None:
        return None
    return {i: h for i, h in zip(found[0].tolist(), found[1].to_list(), strict=True) if h is not None}


def household_links(decl: Declarations) -> dict[str, list[LinkDecl]]:
    """Every table linked to households (persons, tours, trips, vehicles), with the links that say whose a row is: the
    first on the shortest way there, then those a row goes by where it has none of the links before (a trip that names its
    tour and no person). A table comes after the ones these links go to, so one pass over them finds the rows of some
    households (`of_households`)."""
    paths = {e: link_path(decl, e, HOUSEHOLDS) for e in decl.entities if e != HOUSEHOLDS}
    first = {e: hops[0] for e, hops in sorted(paths.items(), key=lambda at: len(at[1] or ())) if hops}
    out: dict[str, list[LinkDecl]] = {}
    while left := [e for e in first if e not in out]:
        waits = {e: {link.target for link in decl.one_links(e)}.intersection(left) - {e} for e in left}
        e = next((e for e in left if not waits[e]), left[0])  # links in a circle: the nearest to households
        others = [link for link in decl.one_links(e) if link.target in (HOUSEHOLDS, *out) and link != first[e]]
        out[e] = [first[e], *others]
    return out


def of_households(links: list[LinkDecl], held: Mapping[str, pl.Series], no_link: bool = False) -> pl.Expr:
    """Whether a row of a table belongs to some households. links: the table's (`household_links`); held: the keys of
    those households and of the rows found to belong to them, by table; no_link: what to say of a row with no link."""
    none = pl.Series([], dtype=pl.Int64)
    of_link = [pl.col(link.name).is_in(held.get(link.target, none).implode()) for link in links]
    return pl.coalesce(of_link).fill_null(no_link)


def check_whole(world: World, held: Mapping[str, pl.Series], others: Callable[[str], pl.Series], part: str) -> None:
    """Raise DataError when a row of this share of the households links to a row of another share: what is read through
    the link would be missing here, and is there in one piece. held: the keys of the share's rows, by table; others: those
    of the rows of a table that the other shares hold; part: what has a share each, process or block."""
    snap = world.snapshot()
    for link in world.decl.links.values():
        if link.source not in held or link.target not in held:
            continue
        away = snap.links(link.id).filter(
            pl.col("source").is_in(held[link.source].implode()), ~pl.col("target").is_in(held[link.target].implode())
        )
        if away.height:  # to a row of another share, or to no row, as a step may leave a link
            away = away.filter(pl.col("target").is_in(others(link.target).implode()))
        if away.height:
            raise DataError(
                f"{link.id} leads to a household that another {part} holds, in {away.height:,} rows, e.g. "
                f"{world.decl.entities[link.source].key} {', '.join(map(str, away['source'].head(5)))}. A row is in one "
                f"{part}, with a whole household: run the project in one piece, with --blocks 1"
            )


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
    for entity, links in household_links(world.decl).items():  # find them all first: ending a row ends the links to it
        rows = snap.columns(entity, set())
        found[entity] = rows.filter(of_households(links, found))[world.decl.entities[entity].key]
    for entity, keys in found.items():
        world.remove(entity, keys)


def end_others(world: World, before: Mapping[str, pl.Series]) -> None:
    """Of the rows added since, which every process of a run in blocks made alike, end those of the other shares: this one
    keeps the households of its share and what links to a row it holds, the first also the rows that link to nothing.
    before: the keys of the rows there were, by table."""
    assert world._slice is not None
    first = world._slice[0] == 0
    held: dict[str, pl.Series] = {}
    ends: dict[str, pl.Series] = {}
    for table, links in {HOUSEHOLDS: [], **household_links(world.decl)}.items():
        if table not in world._rows:
            continue
        rows, keys = world._rows[table], world._rows[table][world.decl.entities[table].key]
        if table == HOUSEHOLDS:
            mine = pl.Series(world._in_slice(keys))
        else:
            mine = rows.select(of_households(links, held, no_link=first)).to_series()
        if table in before:
            mine |= keys.is_in(before[table].implode())
        held[table], ends[table] = keys.filter(mine), keys.filter(~mine)
    for table, keys in ends.items():  # last: ending a row ends the links to it
        world.remove(table, keys)


def link_target(decl, name: str) -> str | None:
    """The entity a name points at: an entity (households) or a link named after one (household)."""
    if name in decl.entities:
        return name
    targets = {link.target for link in decl.links.values() if link.name == name and not link.many}
    return targets.pop() if len(targets) == 1 else None


def linked_keys(world: World, entity: str, target: str, ids) -> np.ndarray | None:
    """Keys of entity that reach one of these target ids through links to one row
    (persons of household 165, tours of its persons). None when entity has no such path."""
    found = reached(world, entity, target)
    if found is None:
        return None
    keys, roots = found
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


def relations_of(decl: Declarations, chooser: str) -> dict[str, tuple[str, str]]:
    """Spec namespaces reachable from a chooser through one-target links: namespace -> (the
    entity it reaches, the path of links to it).

    Each link is a namespace (person.age from tours) and so is the target
    entity's alias where it has one; further hops chain (hh = person.household).
    """
    out: dict[str, tuple[str, str]] = {}
    frontier: list[tuple[str, str | None]] = [(chooser, None)]  # (entity, namespace that reaches it)
    seen = {chooser}
    while frontier:
        nxt: list[tuple[str, str | None]] = []
        for entity, via in frontier:
            for link in decl.one_links(entity):
                key = link.name if via is None else f"{via}.{link.name}"
                target = link.target
                if target not in decl.entities:
                    continue  # lint reports it
                names = [link.name]
                alias = decl.entities[target].alias
                if alias:
                    names.append(alias)
                for ns in names:
                    if ns not in out and ns not in _RESERVED:
                        out[ns] = (target, key)
                if target not in seen:
                    seen.add(target)
                    nxt.append((target, names[-1] if names[-1] in out and out[names[-1]][1] == key else link.name))
        frontier = nxt
    return out
