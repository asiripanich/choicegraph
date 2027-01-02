"""Which tables of a project hold a household's day. A project may call its people persons or members, so the tables are told by
how they hang together:

    trips    the deepest table under the households with a link `origin` and a link `destination`
    tours    what the trips are under, when that is not the people
    people   the table right under the households, on the way to the trips
    zones    where the origin of a trip leads

A project without trips has people and their choices, and no day: its zones are the first table outside the households that
these link to.

What is in the columns goes by ActivitySim's names (`core.explain.day`), which every importer and starter writes.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ..packages.declarations import HOUSEHOLDS, Declarations
from .filter_reach import Level, above, levels

ENDS = ("origin", "destination")


@dataclass(frozen=True)
class Tables:
    decl: Declarations
    tree: Mapping[str, Level]  # the tables that belong to households; empty: the project has none
    people: str | None
    tours: str | None
    trips: str | None
    zones: str | None
    home: tuple[str, ...]  # the links that lead from a household to its zone; (): none does

    @classmethod
    def of(cls, decl: Declarations) -> Tables:
        tree = levels(decl)
        legs = [e for e in tree if all(decl.link(e, end) is not None for end in ENDS)]
        trips = max(legs, key=lambda e: len(above(tree, e)), default=None)
        over = [] if trips is None else above(tree, trips)[1:-1]  # tours, people
        first = [e for e, level in tree.items() if level.parent == HOUSEHOLDS and e != trips]
        people = over[-1] if over else next(iter(first), None)
        if trips is not None:
            zones = _target(decl, trips, ENDS[0])
        else:
            zones = next((k.target for k in decl.one_links(HOUSEHOLDS) if k.target not in tree), None) if tree else None
        home = _way(decl, tree, zones) if tree and zones is not None else ()
        return cls(decl, tree, people, over[0] if len(over) > 1 else None, trips, zones, home)

    def link(self, table: str | None, *names: str) -> str | None:
        """The first of these links to one row that the table has."""
        if table is None:
            return None
        found = (decl for name in names if (decl := self.decl.link(table, name)) is not None and not decl.many)
        return next((k.name for k in found), None)

    @property
    def party(self) -> str | None:
        """The link of a tour to all the people who go on it, where the project has tours of several people."""
        return None if self.tours is None else self.tree[self.tours].any_of

    @property
    def parent(self) -> str | None:
        """The link of a tour to the tour it is made from (a tour from the workplace)."""
        return (
            next((k.name for k in self.decl.one_links(self.tours) if k.target == self.tours), None)
            if self.tours
            else None
        )

    def person_of(self, table: str) -> tuple[str, ...] | None:
        """The links that lead from a row of the table to a person; () for the people themselves, None where the row is the whole
        household's: a link of its own to the people first (a participant of a tour), else through the tables it is under."""
        if table in (self.people, HOUSEHOLDS):
            return () if table == self.people else None
        own = next((k.name for k in self.decl.one_links(table) if k.target == self.people), None)
        if own is not None:
            return (own,)
        level = self.tree.get(table)
        if level is None or level.parent is None or level.link is None:
            return None
        rest = self.person_of(level.parent)
        return None if rest is None else (level.link, *rest)

    def tour_of(self, table: str) -> tuple[str, ...] | None:
        """The same for the tour that a row is about: () for a tour itself, None where it is about none."""
        if self.tours is None or table == self.tours:
            return None if self.tours is None else ()
        own = next((k.name for k in self.decl.one_links(table) if k.target == self.tours), None)
        return None if own is None else (own,)


def _target(decl: Declarations, table: str, name: str) -> str | None:
    link = decl.link(table, name)
    return None if link is None else link.target


def _way(decl: Declarations, tree: Mapping[str, Level], zones: str) -> tuple[str, ...]:
    """The shortest way by links to one row from a household to a zone: its own link, or one through a dwelling and its parcel."""
    ways: dict[str, tuple[str, ...]] = {HOUSEHOLDS: ()}
    todo = [HOUSEHOLDS]
    while todo and zones not in ways:
        at = todo.pop(0)
        for link in decl.one_links(at):
            if link.target not in ways and link.target not in tree:
                ways[link.target] = (*ways[at], link.name)
                todo.append(link.target)
    return ways.get(zones, ())
