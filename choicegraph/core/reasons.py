"""Which choosers' reasons the choice log keeps: reasons: under save: in project.yaml.

Reasons say how much each utility term pulled toward the option a chooser took; they
are what choicegraph explain reads. They come to about five rows per choice, so a full
run of 20 million trips would keep about 600 million. reasons: chooses whose are kept:

    save:
      reasons: all                          # every chooser
      reasons: 1%                           # a fixed sample of households, and everyone
                                            #   and everything linked to them
      reasons: {households: [1001, 1002]}   # these households and everything linked to them
      reasons: none                         # no reasons

A model's spec may set its own reasons: (the same values), which wins for that model,
and `choicegraph run --option save.reasons=all` (or `=1%`, `=none`,
`="{households: [1001]}"`) sets it for one run, over both.
Without any, a run keeps no reasons: working them out costs time and memory that most
runs never use. Ask for them when you want to explain choices.

A sample and a list of ids pick households (or another entity the list names), then
keep each chooser linked to one: its persons, their tours, the tours' trips, through
the links the packages declare. A chooser with no link to households, such as a firm,
is sampled on its own key. The sample is keyed by household alone (not the project's
seed), so the same households are kept in every step, run and scenario.
Choices and probabilities are logged for everyone either way; only reasons are left out.
A model run on its own, outside a project, explains everyone (keep_mask gives None).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np
import polars as pl
import yaml

from .._yaml import load_yaml
from ..rng import StepStream, _key
from ..spec import SpecError

if TYPE_CHECKING:
    from .store import World

SAMPLE_STREAM = StepStream(_key("log.reasons"))  # its own stream: the same households whatever the seed
ROOT = "households"  # what a sample is drawn over, when the packages declare it
_PERCENT = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*%\s*$")


@dataclass(frozen=True)
class Reasons:
    """A parsed reasons: setting. mode is all, sample, ids or none."""

    mode: str
    share: float = 1.0  # sample: the share of households kept
    ids: dict[str, tuple[int, ...]] = field(default_factory=dict)  # ids: entity -> keys

    def __str__(self) -> str:
        if self.mode == "sample":
            return f"{100 * self.share:g}%"
        if self.mode == "ids":
            return ", ".join(f"{e} {list(k)}" for e, k in self.ids.items())
        return self.mode


NONE = Reasons("none")  # the default: a run keeps no reasons unless it asks


def parse_reasons(value, where: str) -> Reasons:
    """all, none, a percent such as 1% or 0.5%, or a mapping of entity to ids (None: none)."""
    if value is None:
        return NONE
    if isinstance(value, str) and value.lstrip().startswith("{"):  # --option save.reasons={households: [1]}
        try:
            value = load_yaml(value)
        except yaml.YAMLError as e:
            raise SpecError(f"{where}: reasons: {value!r} is not a mapping such as {{households: [1001]}}") from e
    if value is True or value == "all":
        return Reasons("all")
    if value is False or value == "none":
        return Reasons("none")
    if isinstance(value, str) and (m := _PERCENT.match(value)):
        share = float(m.group(1)) / 100
        if not 0 < share <= 1:
            raise SpecError(f"{where}: reasons: {value} must be above 0% and at most 100%")
        return Reasons("all") if share == 1 else Reasons("sample", share)
    if isinstance(value, dict) and value:
        ids: dict[str, tuple[int, ...]] = {}
        for entity, keys in value.items():
            keys = [keys] if isinstance(keys, int) and not isinstance(keys, bool) else keys
            if (
                not isinstance(keys, list)
                or not keys
                or not all(isinstance(k, int) and not isinstance(k, bool) for k in keys)
            ):
                raise SpecError(f"{where}: reasons: {{{entity}: ...}} takes a list of whole-number ids")
            ids[str(entity)] = tuple(keys)
        return Reasons("ids", ids=ids)
    raise SpecError(
        f"{where}: reasons: is all, none, a percent such as 1%, or ids such as {{households: [1001, 1002]}}; "
        f"got {value!r}"
    )


class Scope:
    """One model step's reasons setting, resolved on the world."""

    def __init__(self, setting: Reasons, world: World):
        self.setting, self.world = setting, world
        self._kept: dict[str, np.ndarray | None] = {}  # chooser entity -> keys kept (None: all)

    @property
    def on(self) -> bool:
        return self.setting.mode != "none"

    def keep(self, entity: str, ids: np.ndarray) -> np.ndarray | None:
        """Which of these choosers (ids of entity) get reasons: a mask, or None for all."""
        mode = self.setting.mode
        if mode == "all":
            return None
        ids = np.asarray(ids, np.int64)
        if mode == "none":
            return np.zeros(len(ids), bool)
        if entity not in self._kept:
            self._kept[entity] = self._resolve(entity)
        kept = self._kept[entity]
        if kept is None:  # sampled on the choosers' own keys: no table needed
            return self._draw(ids) < self.setting.share
        return np.isin(ids, kept)

    def _draw(self, keys: np.ndarray) -> np.ndarray:
        return SAMPLE_STREAM.uniform(keys)[:, 0]

    def _resolve(self, entity: str) -> np.ndarray | None:
        """The keys of entity that get reasons (None: sample the choosers' own keys)."""
        decl = self.world.decl
        if self.setting.mode == "sample":
            hops = link_path(decl, entity, ROOT) if ROOT in decl.entities and entity in decl.entities else None
            if not hops:  # households themselves, or no link to them
                return None
            keys, roots = self._linked(entity, hops)
            linked = roots.is_not_null().to_numpy()
            picked = self._draw(roots.fill_null(0).to_numpy()) < self.setting.share
            return keys[linked & picked]
        out = []
        for target, wanted in self.setting.ids.items():
            hops = link_path(decl, entity, target) if entity in decl.entities else None
            if hops is None:
                continue  # these choosers are not linked to that entity
            keys, roots = self._linked(entity, hops)
            hit = roots.is_in(pl.Series(wanted, dtype=pl.Int64).implode()).fill_null(False).to_numpy()
            out.append(keys[hit])
        return np.unique(np.concatenate(out)) if out else np.empty(0, np.int64)

    def _linked(self, entity: str, hops: list[str]) -> tuple[np.ndarray, pl.Series]:
        return _linked(self.world, entity, hops)


def _linked(world: World, entity: str, hops: list[str]) -> tuple[np.ndarray, pl.Series]:
    """Every row of entity, with the key it reaches through the links in hops."""
    # columns(..., set()) has the links but no derived columns: those may read skims,
    # which a saved run does not have
    snap = world.snapshot()
    decl = world.decl
    key = decl.entities[entity].key
    t = snap.columns(entity, set())
    cur = t.select(pl.col(key).alias("_row"), pl.col(key).alias("_at"))
    source = entity
    for name in hops:
        link = decl.link(source, name)
        assert link is not None
        k = decl.entities[source].key
        step = snap.columns(source, set()).select(pl.col(k).alias("_at"), pl.col(name).alias("_next"))
        cur = cur.join(step, on="_at", how="left").drop("_at").rename({"_next": "_at"})
        source = link.target
    return cur["_row"].to_numpy().astype(np.int64), cur["_at"].cast(pl.Int64)


def households_of(world: World, entity: str, ids) -> dict[int, int] | None:
    """The household of each of these rows of entity ({id: household id}), by the links
    the packages declare; None for an entity with no link path to households."""
    decl = world.decl
    if ROOT not in decl.entities or entity not in decl.entities:
        return None
    hops = link_path(decl, entity, ROOT)
    if hops is None:
        return None
    keys, roots = _linked(world, entity, hops)
    want = pl.Series(np.asarray(ids, np.int64)).implode()
    hit = pl.Series(keys).is_in(want) & roots.is_not_null()
    mask = hit.to_numpy()
    return dict(zip(keys[mask].tolist(), roots.filter(pl.Series(mask)).to_list(), strict=True))


def partitioned_entities(decl) -> frozenset[str]:
    """The tables a run in blocks divides between them: households and every table linked
    to them (persons, tours, trips, vehicles). The others (zones, alternatives) are whole in every block."""
    if ROOT not in decl.entities:
        return frozenset()
    return frozenset(e for e in decl.entities if link_path(decl, e, ROOT) is not None)


def end_households(world: World, households) -> None:
    """End these households and everything that belongs to them (their persons, tours and trips, by the
    links the packages declare) in the world."""
    households = set(households)
    if not households:
        return
    found = {}
    for entity in world.decl.entities:  # find them all first: ending a household ends the links to it
        if link_path(world.decl, entity, ROOT) is None:
            continue
        keys = linked_keys(world, entity, ROOT, households)
        if keys is not None and len(keys):
            found[entity] = keys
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
    keys, roots = _linked(world, entity, hops)
    hit = roots.is_in(pl.Series(list(ids), dtype=pl.Int64).implode()).fill_null(False).to_numpy()
    return keys[hit]


def link_path(decl, entity: str, target: str) -> list[str] | None:
    """Link names from entity to target through links to one row (shortest), or None."""
    if entity == target:
        return []
    frontier: list[tuple[str, list[str]]] = [(entity, [])]
    seen = {entity}
    while frontier:
        nxt = []
        for e, path in frontier:
            for link in decl.one_links(e):
                if link.target == target:
                    return [*path, link.name]
                if link.target not in seen:
                    seen.add(link.target)
                    nxt.append((link.target, [*path, link.name]))
        frontier = nxt
    return None


# The scope of the model step running now, set by the project around each step, so every
# kind that logs reasons (run_named, run_entity) keeps the same choosers.
SCOPE: ContextVar[Scope | None] = ContextVar("reasons_scope", default=None)


@contextmanager
def logging_reasons(scope: Scope | None) -> Iterator[None]:
    token = SCOPE.set(scope)
    try:
        yield
    finally:
        SCOPE.reset(token)


def keep_mask(entity: str, ids: np.ndarray) -> np.ndarray | None:
    """The running step's choosers that get reasons: a mask over ids, or None for all
    (also outside a project, where a model run on its own explains everyone)."""
    scope = SCOPE.get()
    return None if scope is None else scope.keep(entity, ids)
