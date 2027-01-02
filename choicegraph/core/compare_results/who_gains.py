"""Who gains from a scenario: what it is worth a day to each group of people, or area by area, as plain values for JSON.

run, base          the scenario, and what it is beside
why                why nothing can be said; the rest is not there then
in_money           whether there are amounts of money, or minutes alone
currency, prices   the sign of the money, and of when it is ("": the spec does not say)
value_of_time      {value, source}: the published value of an hour that made money of the minutes; None where the model has its own
model, table       the model that the amounts are from, and what its choosers are: trips
unit               the table that an average is over: households, or persons for groups of persons
homes              the households that were asked, and those that the run has (benefits.MOST)
total              the line of everyone: `rows` of the unit, and of each measure below its average a day, with `low` and `high`, the
                   range that holds the average of many runs 95 times in 100 (None where nothing says it), and whether that leaves out zero (`clear`)
                       money, minutes       what the scenario is worth; below 0 where they lose
                       of_income            the money as a share of a day's income (a year's / 365); None where it is not known
                       as_before, as_now    the same if everybody had gone on as in the base, and on the trips of the scenario alone
                   `sum` is the money (or minutes) of everyone in the run together, `gain` and `lose` the shares of the unit that gain or
                   lose at least LEAST
by, can_by         what the groups are of: {table, column, unit, says}; and what else they can be of. Table THEIRS: whom the scenario
                   changes something for alone, a line for each of its groups and one for everybody else
theirs             whether the scenario has such groups
groups             a line for each, with what it is as core.compare_results.could_choose has it; of THEIRS {name}, or {rest: true}
map                with `where` asked for: {by, areas, zones, ids, names, of} as in core.compare_results.where_it_changed, and of each place its `rows`
                   and money and minutes as above, lists each
ranged             what the ranges are from: `seeds`, or `households`
uncounted          what the scenario changes that is not in these numbers, in a sentence; "" where all of it is
notes              what to know of these numbers

The people are the base's: a group is of those who were in it there. Someone who makes no trip gains nothing, and counts in
the average all the same.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import polars as pl

from ...benefit_units import Benefits
from ...errors import SpecError
from ..packages.declarations import HOUSEHOLDS
from ..reporting.text_format import few
from ..result_tables import by_zone, chance_margin, choice_sets
from ..result_tables.filter_reach import above
from ..result_tables.index import Index
from ..result_tables.run_columns import rows_of
from ..saved import seeds
from .benefits import AMOUNTS, Found, asked_of
from .could_choose import group_said

LEAST = {"money": 0.01, "minutes": 0.1}  # who gains or loses less in a day is not counted as one who does
YEAR = 365  # days
THEIRS = "groups"  # in place of a table: the groups of the scenario (core.settings.groups)


@dataclass(frozen=True)
class Lines:
    """What one pair of runs says: `amounts` has a line for each measure and a column for each group, then one for everyone; `apart`
    is the same of each lot of households (core.result_tables.chance_margin)."""

    amounts: np.ndarray
    apart: np.ndarray
    rows: np.ndarray


@dataclass(frozen=True)
class People:
    """Whom the averages are over, in the order of their table."""

    table: str
    keep: np.ndarray  # which rows count
    weight: np.ndarray
    lot: np.ndarray

    @property
    def n(self) -> int:
        return len(self.keep)


def unit_of(
    index: Index, found: Found, filters: Mapping[str, str], by: tuple[str, str] | None, more: Collection[str] = ()
) -> str:
    """Households, or persons where the groups or the filters are of them. more: the tables that the scenario's groups are of."""
    way = above(index.tree, found.whose)
    for table in filters:
        if table not in way:
            raise SpecError(
                f"a filter on {table} says nothing of who gains, as a benefit is of all that a person does in a day: use one on "
                f"{' or '.join(reversed(way))}"
            )
    asked = {*filters, *more, *([by[0]] if by else [])}
    if by and by[0] not in way:
        raise SpecError(f"who gains is told by columns of {' or '.join(reversed(way))}, not of {by[0]}")
    return next(table for table in way if table in asked or table == HOUSEHOLDS)


def people(index: Index, table: str, filters: Mapping[str, str], without: Collection[int]) -> People:
    mask, weight = index.masks(filters, without).get(table), index.weights(table)
    n = index.heights[table]
    homes, at = index.keys(HOUSEHOLDS), index.households_of(table)
    asked = homes.is_in(asked_of(homes).implode()).to_numpy()[at]
    homes = homes.to_numpy()[at]
    return People(
        table,
        asked if mask is None else asked & mask,
        np.ones(n) if weight is None else np.asarray(weight, float),
        chance_margin.lots_of(homes).astype(np.int64),
    )


def usual(index: Index, about: Benefits) -> tuple[str, str] | None:
    """What the groups are of where nobody says: the income, or the first column of a household that means something."""
    table, _, column = about.income.rpartition(".")
    if table in index.tree:
        return table, column
    return next(
        (("households", c["name"]) for c in index.columns(HOUSEHOLDS) if not c["more"] and not c["cannot"]), None
    )


def whose(index: Index, table: str, theirs: Mapping[str, Mapping[str, str]]) -> np.ndarray:
    """The group of the scenario that each row is in, and the number of them for a row in none. Of two, the first counts, as it does in a run."""
    out = np.full(index.heights[table], len(theirs))
    for k, filters in reversed([*enumerate(theirs.values())]):
        mask = index.masks(filters).get(table)
        out[slice(None) if mask is None else mask] = k
    return out


def amounts(index: Index, found: Found, who: People, about: Benefits) -> tuple[list[str], np.ndarray]:
    """What each row of the unit gains, a line for each measure: AMOUNTS, then a day's income."""
    whose = found.whose
    at = rows_of(found.each["person"], index.keys(whose))
    if who.table == HOUSEHOLDS:
        at = np.where(at < 0, -1, index.households_of(whose)[at])
    there = at >= 0
    each = [np.bincount(at[there], found.each[c].to_numpy()[there], who.n) for c in AMOUNTS]
    table, _, column = about.income.rpartition(".")
    income = np.full(who.n, np.nan)
    if table == who.table and about.money is not None:
        held = index.held_by(who.table, (table, column), np.arange(who.n))
        income = held.cast(pl.Float64).fill_null(0.0).fill_nan(0.0).to_numpy() / YEAR
    return [*AMOUNTS, "income"], np.array([*each, income])


def lines(who: People, each: np.ndarray, at: np.ndarray, n: int) -> Lines:
    """The average of each measure in each of n groups, and in all. at: the group of each row, -1 for none."""
    weight = np.where(who.keep, who.weight, 0.0)
    cell = np.where(at < 0, n, at) + who.lot * (n + 1)

    def added(values: np.ndarray) -> np.ndarray:
        """lots x (groups, and those in none)."""
        return np.bincount(cell, values * weight, chance_margin.LOTS * (n + 1)).reshape(chance_margin.LOTS, n + 1)

    def whole(values: np.ndarray) -> np.ndarray:
        return np.column_stack([values[:, :n], values.sum(axis=1)])

    rows = whole(added(np.ones(who.n)))
    total = rows.sum(axis=0)
    out, apart = [], []
    for values in each:
        its = whole(added(values))
        mean = np.divide(its.sum(axis=0), total, out=np.full(n + 1, np.nan), where=total > 0)
        out.append(mean)
        apart.append(np.divide(its - mean * rows, total, out=np.zeros_like(its), where=total > 0))
    return Lines(np.array(out), np.array(apart), total)


@dataclass(frozen=True)
class Table:
    """The mean of the runs' pairs, with its ranges."""

    names: list[str]
    mean: np.ndarray
    low: np.ndarray
    high: np.ndarray
    rows: np.ndarray
    ranged: str

    def of(self, k: int) -> dict:
        """The line of a group, for JSON."""
        at = {name: i for i, name in enumerate(self.names)}
        out: dict = {"rows": _plain(self.rows[k])}
        for name in AMOUNTS:
            i = at[name]
            low, high = self.low[i, k], self.high[i, k]
            out[name] = {
                "value": _plain(self.mean[i, k]),
                "low": _plain(low),
                "high": _plain(high),
                "clear": bool(low > 0 or high < 0),
            }
        income, money = self.mean[at["income"], k], self.mean[at["money"], k]
        out["of_income"] = _plain(money / income) if income > 0 else None
        return out


def table(names: list[str], pairs: Sequence[Lines]) -> Table:
    each = np.array([p.amounts for p in pairs])
    mean, rows = each.mean(axis=0), np.mean([p.rows for p in pairs], axis=0)
    if len(pairs) >= seeds.FEWEST:
        low, high = seeds.spread(each.reshape(len(pairs), -1))
        ranged = "seeds"
    else:
        apart = np.mean([p.apart for p in pairs], axis=0).swapaxes(0, 1)  # lots x measures x groups
        low, high = seeds.from_lots(mean.ravel(), apart.reshape(chance_margin.LOTS, -1))
        ranged = "households"
    return Table(names, mean, low.reshape(mean.shape), high.reshape(mean.shape), rows, ranged)


def _plain(value: float) -> float | None:
    return None if not np.isfinite(value) else float(f"{value:.6g}")


# --------------------------------------------------------------------------- what is not in it
def nothing_counted(pairs: Sequence[Found]) -> str:
    """Why these amounts, all of them 0, say nothing of who gains: the scenario changes what they do not count. "" where they do."""
    left = _uncounted(pairs)
    if not left or any(found.each[c].fill_nan(0).abs().max() for found in pairs for c in ("money", "minutes")):
        return ""
    return (
        f"the benefit counts what changes for {pairs[0].table} in {pairs[0].step}, and nothing does here: only other steps read "
        f"{few(left)}. People may still gain or lose by it, so no 0 is shown"
    )


def _not_in_it(pairs: Sequence[Found]) -> str:
    left = _uncounted(pairs)
    if not left:
        return ""
    are, them = ("is", "it") if len(left) == 1 else ("are", "them")
    return (
        f"{few(left)} {are} not in these numbers: only steps other than {pairs[0].step} read {them}, and what people gain or lose "
        "there is not counted"
    )


def _uncounted(pairs: Sequence[Found]) -> list[str]:
    return list(dict.fromkeys(what for found in pairs for what in found.uncounted))


# --------------------------------------------------------------------------- the answer
def said(
    index: Index,
    about: Benefits,
    pairs: Sequence[Found],
    filters: Mapping[str, str],
    without: Collection[int],
    by: tuple[str, str] | None,
    where: bool,
    area: str | None,
    theirs: Mapping[str, Mapping[str, str]] | None = None,
    larger: str | None = None,
) -> dict:
    """The answer for JSON, but for `run` and `base`. index: of the base (of several seeds, the first). pairs: what the runs of each
    seed gave. area: a column of the zones, "" for the zones as they are, None for what there is to start with. theirs: the
    segments that the scenario changes something for alone, with their filters, in its order: the groups that there are to start with."""
    first = pairs[0]
    theirs = theirs or {}
    tables = {table for filters in theirs.values() for table in filters}
    if tables - set(above(index.tree, first.whose)):
        theirs, tables = {}, set()
    if by is not None and by[0] == THEIRS and not theirs:
        raise SpecError("the scenario changes nothing for a group of people alone")
    alone = bool(theirs) and not where and (by is None or by[0] == THEIRS)
    if alone:
        by = None
    elif by is None:
        by = usual(index, about)
        if by is not None and by[0] not in above(index.tree, first.whose):
            by = None
    who = people(
        index, unit_of(index, first, filters, None if where else by, tables if alone else ()), filters, without
    )
    if not who.keep.any():
        raise SpecError(f"the filters keep none of the {who.table}")
    every = [amounts(index, found, who, about) for found in pairs]
    names = every[0][0]
    out: dict = {
        "in_money": about.in_money,
        "currency": about.currency,
        "prices": about.prices,
        "value_of_time": None
        if about.value_of_time is None
        else {"value": about.value_of_time, "source": about.source},
        "model": f"{first.package}.{first.step}",
        "table": first.table,
        "unit": who.table,
        "homes": list(first.homes),
        "uncounted": _not_in_it(pairs),
        "notes": _notes(pairs),
        "theirs": bool(theirs),
    }
    if where:
        out |= {"by": None, "can_by": [], "groups": []}
        found, asked = _on_the_map(index, who, every, area, larger)
        out["map"] = asked
    elif alone:
        found = table(names, [lines(who, each, whose(index, who.table, theirs), len(theirs) + 1) for _, each in every])
        heads: list[dict[str, object]] = [*(dict[str, object](name=name) for name in theirs), {"rest": True}]
        out["groups"] = [{**head, **found.of(k)} for k, head in enumerate(heads) if found.rows[k] > 0]
        out |= _what_by(index, None, first.whose)
        out |= {"by": {"table": THEIRS, "column": "", "says": "", "unit": ""}, "map": None}
    else:
        groups: list[choice_sets.Group] = []
        at = np.full(who.n, choice_sets.NONE)
        if by is not None:
            says = index.meaning(*by)
            held = index.held_by(who.table, by, np.arange(who.n))
            groups, at = choice_sets.grouped(held.filter(pl.Series(who.keep)), says)
            whole = np.full(who.n, choice_sets.NONE)
            whole[who.keep] = at
            at = whole
        found = table(names, [lines(who, each, at, len(groups)) for _, each in every])
        out["groups"] = [
            {**group_said(g, index.meaning(*by) if by else {}), **found.of(k)} for k, g in enumerate(groups)
        ]
        out |= _what_by(index, by, first.whose)
        out["map"] = None
    total = found.of(len(found.rows) - 1)
    amount = "money" if about.in_money else "minutes"
    mean = np.mean([each[names.index(amount)] for _, each in every], axis=0)
    weight = np.where(who.keep, who.weight, 0.0)
    shares = {"gain": mean >= LEAST[amount], "lose": mean <= -LEAST[amount]}
    total |= {name: _plain(float(weight[some].sum()) / float(weight.sum())) for name, some in shares.items()}
    total["sum"] = _plain(float((mean * weight).sum()) * first.homes[1] / first.homes[0])
    return {**out, "total": total, "ranged": found.ranged}


def _what_by(index: Index, by: tuple[str, str] | None, whose: str) -> dict:
    way = list(reversed(above(index.tree, whose)))
    can = [
        {"table": t, "column": c["name"], "says": c["says"], "unit": c["unit"]}
        for t in way
        for c in index.columns(t)
        if not c["cannot"] and (not c["more"] or (t, c["name"]) == by)
    ]
    now = next((c for c in can if by == (c["table"], c["column"])), None)
    if by is not None and now is None:
        now = {"table": by[0], "column": by[1], "says": "", "unit": ""}
    return {"by": now, "can_by": can}


def _on_the_map(
    index: Index, who: People, every: list[tuple[list[str], np.ndarray]], area: str | None, larger: str | None
) -> tuple[Table, dict]:
    """The same by where they live."""
    places = by_zone.places(index.decl, index.tree, index.zones, HOUSEHOLDS)
    if not places:
        raise SpecError("nothing says in which zone the households live")
    home, zones = places[0], index.keys(index.zones).to_list()
    areas = by_zone.areas(index.decl, index.zones, lambda name: index.stored(index.zones, name))
    among = next((a for a in areas if a.column == area), None) if area else None
    if area and among is None:
        raise SpecError(
            f"{area!r} does not put the zones together: {', '.join(a.column for a in areas) or 'none does'}"
        )
    if area is None:
        among = by_zone.start(areas, len(zones), larger)
    number = {zone: k if among is None else among.of[k] for k, zone in enumerate(zones)}
    n = len(zones) if among is None else len(among.values)
    at = index.numbered(who.table, index.path(who.table, (HOUSEHOLDS, home.column)), number, by_zone.NOWHERE)
    found = table(every[0][0], [lines(who, each, at, n) for _, each in every])
    some = [k for k in range(n) if among is not None or found.rows[k] > 0]
    each = [found.of(k) for k in some]
    says = index.meaning(index.zones, among.column) if among is not None else {}
    out = {
        "by": "" if among is None else among.column,
        "areas": [{"column": a.column, "n": len(a.values)} for a in areas],
        "zones": len(zones),
        "ids": [(zones if among is None else among.values)[k] for k in some],
        "names": None if among is None else [str(says.get(v, v)) for v in among.values],
        "of": None if among is None else {"zones": zones, "area": among.of},
        "rows": [e["rows"] for e in each],
        **{name: [e[name] for e in each] for name in ("money", "minutes")},
    }
    return found, out


def _notes(pairs: Sequence[Found]) -> list[str]:
    out = [note for found in pairs for note in found.notes]
    gone, rows = (sum(found.left_out[k] for found in pairs) for k in (0, 1))
    if gone:
        out.append(
            f"{gone:,} of {rows:,} {pairs[0].table} have no way left to be made in the other run, so what they are worth is not in "
            "these numbers"
        )
    return list(dict.fromkeys(out))
