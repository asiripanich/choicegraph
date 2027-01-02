"""The alternatives of a model as a screen has room for them: a few lines, each an alternative or several that a reader takes for one.

a few alternatives            each of them
a nested logit of many        its nests, those taken apart first in which the choosers differ most
a schedule                    the hour it starts, with the hours that few choose put together
zones                         how far away they are, where the project has a skim of it; else those chosen most
any other list                those chosen most, and the others together
"""

from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

import numpy as np
import polars as pl

from ...data import Skims
from ..packages.declarations import Declarations
from ..packages.step_dependencies import read_by, stored
from ..result_tables.choice_sets import NONE, Group, grouped
from ..tables import table_formulas as cexpr

MOST = 8  # lines


@dataclass(frozen=True)
class Line:
    options: tuple[int, ...] = ()  # as the choice log has them; () of zones by how far away they are
    nest: str = ""  # the nest that these are the alternatives of
    hours: tuple[float, float] | None = None  # the first and the last hour at which these start
    far: Group | None = None  # how far away these are
    others: int = 0  # so many more alternatives, which no other line has


@dataclass(frozen=True)
class Far:
    """How far each alternative of a model of zones is from where its choosers start."""

    column: str  # the column of the project that says how far the chosen one is, or another with the same skim
    skim: str
    period: str
    keys: np.ndarray  # of the choosers, in order
    origins: np.ndarray  # where each of them starts; -1: nobody knows
    skims: Skims

    def of(self, keys: np.ndarray, zones: np.ndarray) -> np.ndarray:
        """zones: (alternatives,), or (choosers, alternatives)."""
        at = np.minimum(np.searchsorted(self.keys, keys), len(self.keys) - 1)
        origin = np.where(self.keys[at] == keys, self.origins[at], -1)
        zones = np.broadcast_to(zones, (len(keys), zones.shape[-1]))
        start = np.broadcast_to(origin[:, None], zones.shape)
        out, there = np.full(zones.shape, np.nan), (start >= 0) & (zones >= 0)
        out[there] = self.skims.lookup(self.skim, start[there], zones[there], self.period)
        return out


class Lines:
    def __init__(self, lines: Sequence[Line], far: Far | None = None) -> None:
        self.lines, self.far = list(lines), far
        place = {option: k for k, line in enumerate(lines) for option in line.options}
        self._options = np.array(sorted(place), dtype=np.int64)
        self._place = np.array([place[o] for o in self._options.tolist()], dtype=np.int16)
        self._rest = next((k for k, line in enumerate(lines) if line.others), NONE)
        self._ends = [line.far.low for line in lines if line.far is not None and line.far.low is not None]

    def __len__(self) -> int:
        return len(self.lines)

    def of(self, keys: np.ndarray, options: np.ndarray) -> np.ndarray:
        """The line of each option, as the choice log has them: (alternatives,), or (choosers, alternatives). keys: the choosers."""
        if self.far is not None:
            far = self.far.of(keys, options)
            return np.where(np.isfinite(far), np.searchsorted(self._ends, far, side="right"), NONE).astype(np.int16)
        if not len(self._options):
            return np.full(options.shape, self._rest, np.int16)
        at = np.minimum(np.searchsorted(self._options, options), len(self._options) - 1)
        return np.where(self._options[at] == options, self._place[at], self._rest).astype(np.int16)

    def holding(self, option: int) -> int:
        """The line that has this option; NONE: it is among the others, or the lines are not of options."""
        return next((k for k, line in enumerate(self.lines) if option in line.options), NONE)


# --------------------------------------------------------------------------- which lines
def by_option(
    taken: Mapping[int, float],
    every: Sequence[int],
    hours: Mapping[int, float],
    nests: Mapping[int, Sequence[str]],
    asked: int | None = None,
) -> Lines:
    """taken: option -> how many took it. every: the options there are. hours: when each starts, of a schedule. nests: option ->
    the nests it is in, the nearest first. asked: one that is to have a line of its own where the others would be put together."""
    if len(every) <= MOST:
        return Lines([Line((option,)) for option in every])
    if len(hours) == len(every):
        return Lines(_by_hour(taken, every, hours))
    if any(nests.get(option) for option in every) and (found := _by_nest(taken, every, nests)) is not None:
        return Lines(found)
    most = sorted(every, key=lambda o: (-taken.get(o, 0.0), o))[: MOST - 1]
    if asked is not None and asked in every and asked not in most:
        most[-1] = asked
    return Lines([*(Line((option,)) for option in most), Line(others=len(every) - len(most))])


def _by_hour(taken: Mapping[int, float], every: Sequence[int], hours: Mapping[int, float]) -> list[Line]:
    """Hours side by side are put together where they have the fewest, until there is room."""
    lines = [
        Line(tuple(o for o in every if hours[o] == hour), hours=(hour, hour)) for hour in sorted(set(hours.values()))
    ]
    many = [sum(taken.get(o, 0.0) for o in line.options) for line in lines]
    while len(lines) > MOST:
        k = min(range(len(lines) - 1), key=lambda k: many[k] + many[k + 1])
        (a, b), n = lines[k : k + 2], many[k] + many[k + 1]
        assert a.hours is not None and b.hours is not None
        lines[k : k + 2], many[k : k + 2] = [Line(a.options + b.options, hours=(a.hours[0], b.hours[1]))], [n]
    return lines


def _by_nest(taken: Mapping[int, float], every: Sequence[int], nests: Mapping[int, Sequence[str]]) -> list[Line] | None:
    """The nests at the top of the tree, then what is in those of them whose choosers differ most, as far as there is room. None: too many at the top."""
    ways = {option: (*reversed(nests.get(option, ())), option) for option in every}  # from the top down to itself

    def split(options: Sequence[int], level: int) -> list[tuple[list[int], int]]:
        found = dict[object, list[int]]()
        for option in options:
            found.setdefault(ways[option][level], []).append(option)
        return [(its, level) for its in found.values()]

    def besides(its: list[int], level: int) -> float:
        """How many took another than the most chosen of what is in a nest: what taking it apart shows. -1: nothing is in it."""
        many = [sum(taken.get(o, 0.0) for o in below) for below, _ in split(its, level + 1)] if len(its) > 1 else []
        return sum(many) - max(many) if many else -1.0

    lines = split(every, 0)
    if len(lines) > MOST:
        return None
    done = False
    while not done:
        done = True
        for its, level in sorted(lines, key=lambda line: -besides(*line)):
            if len(its) == 1:
                break
            below = split(its, level + 1)
            if len(lines) - 1 + len(below) <= MOST:
                k = lines.index((its, level))
                lines[k : k + 1], done = below, False
                break
    return [Line(tuple(its), nest="" if len(its) == 1 else str(ways[its[0]][level])) for its, level in lines]


def by_distance(far: Far, keys: np.ndarray, options: np.ndarray) -> Lines | None:
    """keys, options: the choices of the run. None where the skim tells nothing of them."""
    miles = far.of(keys, options[:, None])[:, 0]
    if not np.isfinite(miles).any():
        return None
    groups, _ = grouped(pl.Series(miles[np.isfinite(miles)]))
    bands = [g for g in groups if g.low is not None or g.high is not None]
    if len(bands) < 2 or len(bands) < len(groups):
        return None
    return Lines([Line(far=replace(g, whole=False)) for g in bands], far)


def skim_of_distance(decl: Declarations, zones: str) -> tuple[str, str, str] | None:
    """A column of the project that is how far one zone is from another, such as `distance_to_work: skim('DIST', 'MD', home_zone_id,
    workplace_zone_id)`, with the skim and the period that it reads."""
    for entity in decl.entities.values():
        for name, formula in entity.derived.items():
            if not any(word in name.lower() for word in ("dist", "mile", "km")) or not isinstance(formula, str):
                continue
            tree = cexpr.parse(formula)
            node = tree.body if isinstance(tree, ast.Expression) else tree
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "where":
                node = node.args[1]
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "skim"):
                continue
            skim, period, *ends = node.args
            there = [stored(decl, read_by(decl, entity.name, end)) for end in ends]
            to_zones = all(any((on := decl.link(*at)) and on.target == zones for at in reads) for reads in there)
            if to_zones and isinstance(skim, ast.Constant) and isinstance(period, ast.Constant):
                return name, str(skim.value), str(period.value)
    return None
