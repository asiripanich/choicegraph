"""Where a run differs from its base: a change counted zone by zone, or by larger areas, as plain values for JSON.

panel, table       the decision or summary, and what its rows are: trips
panels             every one of them -> why it can't be shown on a map; "" where it may
key, nest          the option that is counted, as `key` of a panel's row names it, and whether it is a nest; key None: every row
at, places         which zone a row is in, and what else could say it: {name, table, column, own}: trips.origin of the trip itself, or
                   households.home_zone_id of its household
by, areas          the column of the zones that puts them together ("": the zones as they are), and those that can:
                   {column, n}
ids, names         every area and what it is called; or the zones that have rows in either run, and None, as a map has their names
of                 {zones, area}: for each zone the place of its area in `ids`, -1 for none; None for the zones as they are
zones              how many zones there are
was, now           the rows in each, in the base and in the run; `was` alone where nothing stands beside the base
change, low, high, clear   the change, the range that it lies in 95 times in 100 (None where nothing says it), and whether that leaves out zero
total, nowhere     the same of all of them together, and of the rows whose zone is not known
ranged             what the ranges are from: `seeds`, or `households`

**Is it chance?** Runs of three seeds or more are paired seed by seed, and a zone's range is that of a panel's row
(core.saved.seeds). With fewer, the households say it. Two runs of the same people draw the same random numbers, so most
households do in both what they did before, and the change of a zone is the sum of a few households that changed. Had each of them
gone the other way as easily, that sum would lie within t times the root of their squared changes, 95 times in 100: with m households
that changed, t is Student's with m - 1 degrees of freedom. So a zone where six households changed, all in one direction, says nothing yet,
and one with seven does.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import polars as pl

from ...errors import SpecError
from ..panels import by_zone
from ..panels.by_zone import NOWHERE, Areas, Place
from ..panels.index import Index
from ..panels.panels import Panel
from ..saved import seeds
from ..steps.steps import ModelStep
from .rows import plain

EVERY = "all"  # the option that is every row
FULL = 100  # zones: with more, a map starts with larger areas
SMALL = 1e-9  # a change of a household below this is the rounding of its weights
MANY = 1000  # households: with more, Student's t is that of so many

Pick = Callable[[tuple], bool]


@dataclass(frozen=True)
class Asked:
    """What is counted, and where: the base's own names, as every run of the question has them."""

    panel: Panel
    key: list | None  # None: every row
    nest: bool
    place: Place
    places: list[Place]
    zones: list  # the zones of the base
    areas: list[Areas]
    by: Areas | None  # None: the zones as they are
    says: Mapping[object, str]  # what the values of `by` stand for, where entities.yaml says it

    @property
    def n(self) -> int:
        return len(self.zones) if self.by is None else len(self.by.values)

    @property
    def pick(self) -> Pick | None:
        if self.key is None:
            return None
        return lambda at: named(self.panel, at, self.nest) == self.key

    def numbers(self) -> dict[object, int]:
        """A zone -> the place of it, or of its area."""
        return {zone: k if self.by is None else self.by.of[k] for k, zone in enumerate(self.zones)}


def named(panel: Panel, at: tuple, nest: bool) -> list:
    """The key that a panel's row has, as JSON says it; nest: that of the nest that it is in."""
    last = panel.groups.get(at[-1], at[-1]) if nest and at else at[-1] if at else None
    return [*map(plain, at[:-1]), plain(last)] if at else []


def cannot(index: Index) -> dict[str, str]:
    """Each panel of the run -> why it can't be shown on a map; "" where it can."""
    decl, tree = index.decl, index.tree
    out = {}
    for name, panel in index.shown.shown.items():
        why = by_zone.why_not(tree, panel)
        if not why and not by_zone.places(decl, tree, index.zones, str(panel.entity)):
            why = f"nothing says in which zone the {panel.entity} are"
        out[name] = why
    return out


def first(panels: Mapping[str, dict], whys: Mapping[str, str], column: str) -> str:
    """The panel to look at first: the one whose largest share moved most in the column, one with many rows before one with few;
    else the first that can be shown. panels: as JSON has them, in their order."""

    def moved(name: str) -> tuple[bool, float]:
        panel = panels[name]
        big = (panel.get("biggest") or {}).get(column)
        if panel["value"] != "share" or not big or not panel["step"] or panel["by_zone"]:
            return False, 0.0
        return not panel["few"], abs(big["change"])

    can = [name for name in panels if whys.get(name) == ""]
    return max(can, key=lambda name: moved(name) if moved(name)[1] else (False, 0.0), default="")


def asked(index: Index, panel: dict, key: str, nest: bool, at: str, by: str | None, column: str) -> Asked:
    """The question in full. panel: as JSON has it; key: JSON, EVERY, or "" for the option that moved most in the column;
    at: a place by its name, "" for the first; by: a column of the zones, "" for the zones as they are, None for what there is
    to start with."""
    its, decl = index.shown.shown[panel["name"]], index.decl
    if (
        key == EVERY or its.summary.kind == "bins" or (not key and panel["by_zone"])
    ):  # an option that is a zone is a place already
        want, nest = None, False
    elif key:
        want = _key(key)
    else:
        big = panel["biggest"].get(column) if panel["value"] == "share" else None
        want, nest = (big["key"], big["nest"]) if big else (None, False)
    places = by_zone.places(decl, index.tree, index.zones, str(its.entity))
    place = next((p for p in places if p.name == at), None) if at else _usual(index, its, places)
    if place is None:
        raise SpecError(f"{at!r} does not say where the {its.entity} are: {', '.join(p.name for p in places)} do")
    areas = by_zone.areas(decl, index.zones, lambda name: index.stored(index.zones, name))
    crowded = len(index.keys(index.zones)) > FULL
    among = (
        next((a for a in areas if a.column == by), None)
        if by
        else areas[0]
        if areas and by is None and crowded
        else None
    )
    if by and among is None:
        names = ", ".join(a.column for a in areas) or "none does"
        raise SpecError(f"{by!r} does not put the zones together: {names}")
    says = index.meaning(index.zones, among.column) if among is not None else {}
    return Asked(its, want, nest, place, places, index.keys(index.zones).to_list(), areas, among, says)


def _key(text: str) -> list:
    try:
        read = json.loads(text)
    except ValueError:
        read = None
    if not isinstance(read, list) or any(isinstance(v, list | dict) for v in read):
        raise SpecError(f"key is a list of what names a row, or {EVERY!r}, and not {text[:80]!r}")
    return read


def _usual(index: Index, panel: Panel, places: list[Place]) -> Place | None:
    """The place to start with: the zone that the model chose, for one that chooses zones; else the home, whose zone no scenario moves,
    or what comes nearest to it."""
    steps = index.decl.packages[panel.package].steps if panel.step is not None else ()
    step = next((s for s in steps if s.label == panel.step), None)
    link = step.options.get("link") if isinstance(step, ModelStep) else None
    chosen = next((p for p in places if p.table == panel.entity and p.column == link), None)
    return chosen or (places[-1] if places else None)


def counted(index: Index, a: Asked, filters: Mapping[str, str], without: Collection[int]) -> pl.DataFrame:
    """What each household of a run adds to each place (core.panels.by_zone)."""
    panel = index.shown.shown.get(a.panel.name)
    if panel is None:
        raise SpecError(f"it has no {a.panel.name}")
    masks = index.masks(filters, without)
    return by_zone.by_household(index, panel, a.pick, a.place, a.numbers(), masks)


# --------------------------------------------------------------------------- the change
@dataclass(frozen=True)
class Change:
    """An array each, with a number for every place, then one for the rows that are nowhere, then one for all of them."""

    base: np.ndarray
    run: np.ndarray
    low: np.ndarray  # NaN: nothing says it
    high: np.ndarray
    ranged: str

    @property
    def change(self) -> np.ndarray:
        return self.run - self.base

    @property
    def clear(self) -> np.ndarray:
        return (self.low > 0) | (self.high < 0)


def change(pairs: Sequence[tuple[pl.DataFrame, pl.DataFrame]], n: int, same_people: bool = True) -> Change:
    """The change from the first of each pair to the second, in each of n places. The pairs are of the runs' seeds."""
    sides = [np.array([_added(pair[k], n) for pair in pairs]) for k in (0, 1)]
    was, now = (side.mean(axis=0) for side in sides)
    if len(pairs) >= seeds.FEWEST:
        low, high = seeds.spread(sides[1] - sides[0])
        return Change(was, now, low, high, "seeds")
    half = _half(pairs, n, same_people)
    return Change(was, now, now - was - half, now - was + half, "households")


def alone(tables: Sequence[pl.DataFrame], n: int) -> np.ndarray:
    """What a run has in each place, as an array of a Change: the mean of its seeds."""
    return np.array([_added(t, n) for t in tables]).mean(axis=0)


def _added(table: pl.DataFrame, n: int) -> np.ndarray:
    at = table["place"].to_numpy()
    sums = np.bincount(np.where(at == NOWHERE, n, at), table["n"].to_numpy(), n + 1)
    return np.append(sums, sums.sum())


def _half(pairs: Sequence[tuple[pl.DataFrame, pl.DataFrame]], n: int, same_people: bool) -> np.ndarray:
    """Half the width of the range that the households give the change of each place. same_people: whether a number is the same
    household in both runs; else each run has households of its own."""
    each = []
    for was, now in pairs:
        sign = pl.col("n") / len(pairs)
        own = pl.lit(0) if same_people else pl.lit(1)
        each += [was.with_columns(side=pl.lit(0), n=-sign), now.with_columns(side=own, n=sign)]
    moved = pl.concat(each).group_by("side", "household", "place").agg(pl.col("n").sum())
    whole = moved.group_by("side", "household").agg(pl.col("n").sum()).with_columns(place=pl.lit(n + 1, pl.Int32))
    moved = moved.with_columns(place=pl.when(pl.col("place") == NOWHERE).then(n).otherwise("place").cast(pl.Int32))
    moved = pl.concat([moved, whole.select(moved.columns)]).filter(pl.col("n").abs() > SMALL)
    at, d = moved["place"].to_numpy(), moved["n"].to_numpy()
    households = np.bincount(at, minlength=n + 2)
    t = np.array([seeds.t_value(m) if m > 1 else np.nan for m in range(MANY + 1)])
    return t[np.minimum(households, MANY)] * np.sqrt(np.bincount(at, d * d, n + 2))


# --------------------------------------------------------------------------- the answer
def said(a: Asked, whys: Mapping[str, str], base: np.ndarray, found: Change | None) -> dict:
    """The answer for JSON. base: of the base alone, where nothing stands beside it (`found` None)."""
    was = base if found is None else found.base
    now = was if found is None else found.run
    ids = a.zones if a.by is None else a.by.values
    some = np.flatnonzero((was[: a.n] != 0) | (now[: a.n] != 0)) if a.by is None else np.arange(a.n)

    def numbers(values: np.ndarray, at: Sequence[int] | np.ndarray) -> list[float | None]:
        return [None if np.isnan(v) else round(float(v), 4) for v in values[at]]

    def beside(at: Sequence[int] | np.ndarray) -> dict[str, list]:
        out: dict[str, list] = {"was": numbers(was, at)}
        if found is not None:
            parts = {"now": now, "change": found.change, "low": found.low, "high": found.high}
            out |= {name: numbers(values, at) for name, values in parts.items()}
            out["clear"] = [bool(c) for c in found.clear[at]]
        return out

    nowhere, total = ({name: v[0] for name, v in beside([a.n + k]).items()} for k in (0, 1))
    return {
        "panel": a.panel.name,
        "table": a.panel.entity,
        "panels": dict(whys),
        "key": a.key,
        "nest": a.nest,
        "at": a.place.name,
        "places": [
            {"name": p.name, "table": p.table, "column": p.column, "own": p.table == a.panel.entity} for p in a.places
        ],
        "by": "" if a.by is None else a.by.column,
        "areas": [{"column": each.column, "n": len(each.values)} for each in a.areas],
        "zones": len(a.zones),
        "ids": [ids[k] for k in some],
        "names": None if a.by is None else [str(a.says.get(v, v)) for v in a.by.values],
        "of": None if a.by is None else {"zones": a.zones, "area": a.by.of},
        **beside(some),
        "nowhere": nowhere,
        "total": total,
        "ranged": "" if found is None else found.ranged,
    }
