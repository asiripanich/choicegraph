"""How far each result of a study can move, and which input moves it most.

A study runs a project as it is (run 0) and N times more with drawn inputs (runs 1 to N). `numbers` reads what one
finished run left, `ranges` puts the runs together, and `changes` takes a scenario's runs beside those of the same draws of
the project first, or of the scenario that it starts from (core.saved.study_runs.base_of). core.study_results writes and says
them, and core.compare_results.studies works out the same of the dashboard's tables.

**The range.** low, middle and high are the 5th, 50th and 95th percentile of the drawn runs: 90 in 100 runs lie
between low and high. With fewer than 20 drawn runs they are the lowest, the median and the highest, and all runs lie
between them. A row that a run lacks counts 0 when its value is a count, a sum or a share, as in compare; another
value (a mean) is left out of that run, and so are the shares of a table, or within a group of it, that counts nobody there.

**What moves it.** Each result y is fitted by least squares on all inputs at once, y = a + f1(x1) + f2(x2) + ...
where f is a straight line, or a line and a square when there are three runs or more for each term, and a number for
each name when an input is a choice among names. An input's share is cov(f(x), y) / var(y), so the shares add up to
the fit's R squared (one can be a little under 0 when two inputs go together by chance); `explained` is R squared
adjusted for the number of terms. Its effect is what f changes by from the input's 5th percentile to its 95th
(between names: from the lowest level to the highest). It takes two runs for each term, counting a, to fit at all.

An input is said to move a result only when its share is over 5% and over `chance`, what an input that does nothing
gets in 1 of 20 studies (an F test of its terms). When the inputs explain less than half of a result (`HALF`), more of
its ups and downs is left over than all inputs share, so no input is said to move it: the inputs act together, or the
result bends or jumps.

**The estimated coefficients** (settings.studies.ESTIMATED) are thousands of numbers drawn at once, which no fit could tell
apart. So what the other inputs leave over is theirs, as one input: 1 less R squared, adjusted for the number of terms, and
the others share out the rest. It holds the little that would be called acting together, bends and jumps in a study
without them. Their effect is how far a result goes from its 5th percentile to its 95th by their share alone (of a bell curve,
3.29 standard deviations), which has no sign.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

import numpy as np
import polars as pl

from ..settings.studies import ESTIMATED
from .compare_two_runs import code
from .results import (
    ZERO_WHEN_MISSING,
    Results,
    groups_of,
    key_columns,
    value_shown,
    within,
    zero_where_missing,
)

TOTALS, TOTAL = "totals", "total"  # the table of the one-number results, and the name of their value
KEYS = ["table", "row", "value"]
WHOLE = "whole"  # what the shares of a row are of: the rows with the same text here share out one whole
ROW = "row"  # in place of group columns: the number of a row that nothing names
BASE = "base"

FEW = 20  # with fewer drawn runs, the range is the lowest to the highest
RUNS_A_TERM, RUNS_A_TERM_SQUARED = 2, 3  # the fewest runs for a fit, and for squares in it
HALF = 0.5  # with less than this explained, no input is said to move the result most
NAMED = 0.05  # an input with a smaller share is not named
BELL = 3.29  # standard deviations between the 5th and the 95th percentile of a bell curve
SAME = 1e-9  # a difference this small beside the number itself is the rounding of a sum

SUMS = [*ZERO_WHEN_MISSING, "vehicle_distance", "vehicle_hours", "boardings", "passenger_hours", "passenger_distance"]
ORDER = ["project", "low", "middle", "high", "mean", "sd", "moved_by", "share", "explained", "runs"]


@dataclass
class Found:
    """What a set of runs says. ranges: a row for each table, row and value, with the columns ORDER (`runs`: the drawn
    runs that have the row), and `up` and `down`, the drawn runs over 0 and under it. effects: table, row, value,
    input, effect, share, and `chance`, the share that an input which does nothing gets in 1 of 20 studies; empty when
    there are too few runs. runs: the drawn runs. needed: the drawn runs it takes to say what moves a result. note: what to know
    of a scenario's changes, as that it has other households."""

    ranges: pl.DataFrame
    effects: pl.DataFrame
    runs: int
    needed: int = 0
    note: str = ""


def beside(scenario: str, base: str = BASE) -> str:
    """The name of a scenario's changes among the results: `free_transit beside base`."""
    return f"{scenario} beside {base}"


def parted(name: str) -> tuple[str, str | None]:
    """The scenario that a name among the results is of, and what its changes are from; None for its own numbers."""
    scenario, _, base = name.partition(beside("", ""))
    return scenario, base or None


# --------------------------------------------------------------------------- the numbers of the runs
def numbers(folder: Path, first: pl.DataFrame | None = None) -> pl.DataFrame:
    """Every number that the finished run in `folder` left: table, row, value, number.

    Table "totals": row is the measure as compare names it ("vehicle distance", a summary of one row, "seconds"), and
    value is "total". Each summary is a table of its own: row is its group columns as JSON, {"trip_mode": "WALK"} (or
    {"row": 3} when nothing names its rows), and value the column (count, share, sum ...). So are the roads by period
    and the transit lines by period and type. The trips in the matrices are read only for a run without summaries, as
    they take longer than all the rest. A number that is missing or not finite is left out.

    first: the numbers of the study's first run. A summary that doesn't declare its group columns has those it has
    there, so that all runs name their rows alike."""
    run = Results.of(folder, "a study")
    totals = dict(run.totals(matrices=not run.summaries))
    tables = [_measures(name, df) for name, df in (("roads", run.roads), ("transit", run.transit)) if df is not None]
    taken = {TOTALS, *(df["table"][0] for df in tables if df.height), *run.summaries}
    before = _group_names(first)
    for name, df in run.summaries.items():
        own = key_columns(run.declared.get(name), df)
        if ROW in df.columns:  # a group column of that name, and not the number of a row
            df, own = df.rename({ROW: f"{ROW}_"}), [f"{ROW}_" if c == ROW else c for c in own]
        table = name if name not in (TOTALS, "roads", "transit") else _free(name, taken)  # a file of ranges/ each
        taken.add(table)
        keys = before.get(table)
        if keys is None or not set(keys) <= set(df.columns):
            keys = own
        values = [c for c in df.columns if c not in keys and df[c].dtype.is_numeric()]
        if not values:
            continue
        if df.height == 1 and not keys:
            totals[_free(table, totals)] = df[value_shown(values)][0]
        rows = pl.Series("__row", _row_names(df, keys), pl.String)
        long = df.select(rows, pl.col(values).cast(pl.Float64)).unpivot(
            index="__row", variable_name="value", value_name="number"
        )
        tables.append(long.select(pl.lit(table).alias("table"), pl.col("__row").alias("row"), "value", "number"))
    one = pl.DataFrame(
        {"table": TOTALS, "row": list(totals), "value": TOTAL, "number": list(totals.values())},
        schema={**dict.fromkeys(KEYS, pl.String), "number": pl.Float64},
        strict=False,
    )
    return pl.concat([one, *tables]).filter(pl.col("number").is_finite())


def shares_within(folder: Path) -> dict[str, list[str]]:
    """The table of each summary that the run in `folder` declares, in its `numbers` -> the group columns, as `row` has them,
    that its shares are within."""
    out = {}
    for name, summary in Results.of(folder, "a study").declared.items():
        table = f"{name}_summary" if name in (TOTALS, "roads", "transit") else name  # as `_free` calls it
        out[table] = [f"{ROW}_" if c == ROW else c for c in within(summary)]
    return out


def _free(name: str, taken: Container[str]) -> str:
    """name, with _summary after it as often as it takes to be no other's."""
    while name in taken:
        name += "_summary"
    return name


def _group_names(of: pl.DataFrame | None) -> dict[str, list[str]]:
    """The group columns of each summary among a run's numbers."""
    if of is None:
        return {}
    first = of.filter(pl.col("table") != TOTALS).unique("table", keep="first").select("table", "row").iter_rows()
    return {table: [k for k in json.loads(row) if k != ROW] for table, row in first}


def _row_names(df: pl.DataFrame, keys: list[str]) -> list[str]:
    """The group columns of each row as JSON, with the row's number among those that they don't tell apart."""
    out, seen = [], Counter[str]()
    for row in df.select(keys).iter_rows(named=True) if keys else [{}] * df.height:
        row = {k: code(v) for k, v in row.items()}
        name = json.dumps(row, ensure_ascii=False, default=str)
        seen[name] += 1
        if not keys or seen[name] > 1:
            name = json.dumps({**row, ROW: seen[name]}, ensure_ascii=False, default=str)
        out.append(name)
    return out


def _measures(name: str, df: pl.DataFrame) -> pl.DataFrame:
    """What the roads or the transit lines carry, by period (and type), as a table of `numbers`; the whole is a total."""
    keys = [c for c in ("period", "type") if c in df.columns]
    parts = df.filter(~pl.all_horizontal(pl.col(keys) == "all"))
    rows = pl.Series("row", [json.dumps(r) for r in parts.select(keys).rows(named=True)], pl.String)
    return parts.select(
        pl.lit(name).alias("table"),
        rows,
        pl.col("measure").alias("value"),
        pl.col("value").cast(pl.Float64).alias("number"),
    )


@dataclass
class Grid:
    """The numbers of several runs: a row for each table, row and value that any of them has, in the order they are
    first met, and a column for each run. A row that a run lacks is as `_filled` has it."""

    rows: pl.DataFrame  # KEYS, and WHOLE where the shares of a table are of several wholes
    runs: list[int]
    number: np.ndarray  # rows x runs

    @classmethod
    def of(
        cls, runs: Mapping[int, pl.DataFrame | Path], shares: Mapping[str, Sequence[str]] = MappingProxyType({})
    ) -> Grid:
        """runs: run number -> its `numbers`, or the parquet file of them, which are read one run at a time. shares:
        `shares_within`."""
        rows = pl.DataFrame(schema=dict.fromkeys(KEYS, pl.String))
        order, columns = sorted(runs), []
        for k in order:
            source = runs[k]
            df = pl.read_parquet(source) if isinstance(source, Path) else source
            rows, at = _places(rows, df)
            columns.append(np.full(len(rows), np.nan))
            columns[-1][at] = df["number"].to_numpy()
        grid = np.full((len(rows), len(order)), np.nan)
        for i, column in enumerate(columns):
            grid[: len(column), i] = column
        rows = rows.with_columns(
            pl.Series(WHOLE, [_whole(t, row, shares.get(t, ())) for t, row, _ in rows.iter_rows()], pl.String)
        )
        return cls(rows, order, _filled(rows, grid))


def _whole(table: str, row: str, columns: Sequence[str]) -> str:
    names = json.loads(row) if columns else {}
    return json.dumps([table, *(names.get(c) for c in columns)])


def _places(rows: pl.DataFrame, more: pl.DataFrame) -> tuple[pl.DataFrame, np.ndarray]:
    """rows with the rows of `more` that it lacks after them, and the place of each row of `more` in it."""
    lacked = (
        more.select(rows.columns).join(rows, on=KEYS, how="anti", maintain_order="left").unique(maintain_order=True)
    )
    rows = pl.concat([rows, lacked]) if lacked.height else rows
    at = more.select(KEYS).join(rows.with_row_index("at"), on=KEYS, how="left", maintain_order="left")["at"]
    return rows, at.to_numpy()


def _filled(rows: pl.DataFrame, grid: np.ndarray) -> np.ndarray:
    """The grid with 0 where a run lacks a count, a sum or a share. What else it lacks stays NaN, and so do the shares of
    nobody (results.zero_where_missing)."""
    out, sums = grid.copy(), rows["value"].is_in(SUMS).to_numpy()
    of = rows.filter(sums)
    whole = groups_of(of.select(WHOLE if WHOLE in of.columns else "table").rows())
    out[sums] = zero_where_missing(grid[sums], (of["value"] == "share").to_numpy(), whole)
    return out


def changes(scenario: Grid, base: Grid) -> Grid:
    """The scenario's numbers less the base's, run by run, for the runs that both have. A row that one of the two
    lacks there is as `_filled` has it, and is left out where that is no number."""
    order = [k for k in scenario.runs if k in base.runs]
    rows, at = _places(scenario.rows, base.rows)
    a, b = (np.full((len(rows), len(order)), np.nan) for _ in range(2))
    a[: len(scenario.rows)] = scenario.number[:, [scenario.runs.index(k) for k in order]]
    b[at] = base.number[:, [base.runs.index(k) for k in order]]
    a, b = _filled(rows, a), _filled(rows, b)
    change = a - b
    change[np.abs(change) <= SAME * np.maximum(np.abs(a), np.abs(b))] = 0.0
    both = ~np.isnan(change).all(1)
    return Grid(rows.filter(both), order, change[both])


# --------------------------------------------------------------------------- the range, and what moves it
def ranges(runs: Grid | Mapping[int, pl.DataFrame], inputs: Mapping[str, np.ndarray]) -> Found:
    """The range of every result over the drawn runs, and what moves it (see the module).

    runs: run number -> its `numbers`; run 0 is the project as it is, the others are the draws. inputs: input name ->
    its value in each drawn run present, in the order of their numbers; an array of text is a choice among names, and
    of ESTIMATED only that it is there counts."""
    grid = runs if isinstance(runs, Grid) else Grid.of(runs)
    drawn = [k for k in grid.runs if k != 0]
    inputs = {name: np.asarray(x) for name, x in inputs.items()}
    for name, x in inputs.items():
        if len(x) != len(drawn):
            raise ValueError(f"input {name}: {len(x)} values for {len(drawn)} drawn runs")
    estimated = inputs.pop(ESTIMATED, None) is not None  # what the others leave over
    movers = [*inputs, *([ESTIMATED] if estimated else [])]
    rows, n = grid.rows.select(KEYS), len(grid.rows)
    y = grid.number[:, len(grid.runs) - len(drawn) :]
    project = grid.number[:, 0] if len(drawn) < len(grid.runs) else np.full(n, np.nan)
    figures = {c: np.full(n, np.nan) for c in ("low", "middle", "high", "mean", "sd", "explained")}
    count, up, down = (np.zeros(n, int) for _ in range(3))
    share, effect, chance = (np.full((n, len(movers)), np.nan) for _ in range(3))
    line, curve = (Terms.of(list(inputs.values()), len(drawn), squares) for squares in (False, True))
    has = ~np.isnan(y)
    alike: dict[bytes, list[int]] = {}  # the rows that the same runs have
    for i, runs_of in enumerate(np.packbits(has, axis=1)):
        alike.setdefault(runs_of.tobytes(), []).append(i)
    for places in alike.values():
        at, there = np.array(places), has[places[0]]
        if not there.any():
            continue
        part = y[np.ix_(at, there)]
        if len(drawn) < FEW:
            low, middle, high = part.min(1), np.median(part, 1), part.max(1)
        else:
            low, middle, high = np.percentile(part, [5, 50, 95], axis=1)
        for c, x in (("low", low), ("middle", middle), ("high", high), ("mean", part.mean(1))):
            figures[c][at] = x
        if part.shape[1] > 1:
            figures["sd"][at] = part.std(1, ddof=1)
        count[at], up[at], down[at] = part.shape[1], (part > 0).sum(1), (part < 0).sum(1)
        moves = np.ptp(part, 1) > SAME * np.abs(part).max(1)
        figures["sd"][at[~moves]] = 0
        terms = curve if there.sum() >= RUNS_A_TERM_SQUARED * curve.count else line
        if moves.any() and there.sum() >= RUNS_A_TERM * terms.count and movers:
            at, k = at[moves], len(inputs)
            share[at, :k], effect[at, :k], chance[at, :k], explained = terms.fit(part[moves], there)
            if estimated:
                share[at, :k] *= (explained / share[at, :k].sum(1).clip(SAME))[:, None]
                share[at, k], chance[at, k] = 1 - explained, 0
                effect[at, k] = BELL * figures["sd"][at] * np.sqrt(1 - explained)
                explained = np.ones(len(at))
            figures["explained"][at] = explained

    names = np.array(movers, object)
    fitted = np.flatnonzero(~np.isnan(figures["explained"]))
    named = np.where(share[fitted] >= np.maximum(chance[fitted], NAMED), share[fitted], 0)
    most = np.argmax(named, 1) if len(fitted) else np.zeros(0, int)
    said = (figures["explained"][fitted] >= HALF) & (named > 0).any(1)
    top, moved_by = np.full(n, np.nan), np.full(n, None, object)
    top[fitted[said]], moved_by[fitted[said]] = share[fitted, most][said], names[most[said]]
    table = rows.with_columns(
        pl.Series("project", project),
        *(pl.Series(c, figures[c]) for c in ("low", "middle", "high", "mean", "sd")),
        pl.Series("moved_by", moved_by.tolist(), pl.String),
        pl.Series("share", top),
        pl.Series("explained", figures["explained"]),
        pl.Series("runs", count),
        pl.Series("up", up),
        pl.Series("down", down),
    ).with_columns(pl.selectors.float().fill_nan(None))
    effects = rows[np.repeat(fitted, len(names))].with_columns(
        pl.Series("input", np.tile(names, len(fitted)).tolist(), pl.String),
        pl.Series("effect", effect[fitted].ravel()),
        pl.Series("share", share[fitted].ravel()),
        pl.Series("chance", chance[fitted].ravel()),
    )
    return Found(table, effects, len(drawn), runs_needed(inputs))


def runs_needed(inputs: Mapping[str, np.ndarray]) -> int:
    """The drawn runs it takes to say what moves a result. inputs: input name -> its value in each draw, as `ranges`
    takes them."""
    values = [np.asarray(x) for name, x in inputs.items() if name != ESTIMATED]
    return RUNS_A_TERM * (1 + sum(max(len(np.unique(x)) - 1, 1) if is_choice(x) else 1 for x in values))


def is_choice(x: np.ndarray) -> bool:
    """Whether an input is a choice among names, not a number."""
    return np.asarray(x).dtype.kind not in "iuf"


@dataclass
class Terms:
    """The inputs of the drawn runs as the columns of a least squares fit: a line for each number, or a line and a
    square, and a column for each name but the first of a choice among names."""

    x: np.ndarray  # runs x terms
    whose: np.ndarray  # terms x inputs: 1 where the term is of the input
    step: np.ndarray  # what each term changes by from its input's 5th percentile to its 95th; NaN for a name

    @classmethod
    def of(cls, inputs: list[np.ndarray], runs: int, squares: bool) -> Terms:
        columns: list[np.ndarray] = []
        whose: list[int] = []
        step: list[float] = []
        for j, x in enumerate(inputs):
            different = np.unique(x)
            if not len(x):
                mine = []
            elif is_choice(x):
                mine = [(x == name).astype(float) for name in different[1:]]
                step += [np.nan] * len(mine)
            else:
                z = (x - x.mean()) / (x.std() or 1.0)
                powers = range(1, 1 + min(len(different) - 1, 2 if squares else 1))  # two points lie on a line
                mine = [z**k for k in powers]
                low, high = np.percentile(z, [5, 95])
                step += [high**k - low**k for k in powers]
            columns += mine
            whose += [j] * len(mine)
        x = np.array(columns, float).reshape(len(columns), runs).T
        return cls(x, np.eye(len(inputs))[np.array(whose, int)], np.array(step, float))

    @property
    def count(self) -> int:
        """The terms of the fit, with the number it starts from."""
        return 1 + self.x.shape[1]

    def fit(self, y: np.ndarray, runs: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """For each result of y (results x the runs that `runs` marks): the share, the effect and the chance share of
        each input, and what they explain together. Inputs that always move together share alike what they move."""
        x, n = self.x[runs], y.shape[1]
        if not x.shape[1]:  # nothing but the estimated coefficients varies
            none = np.zeros((len(y), 0))
            return none, none, none, np.zeros(len(y))
        x = x - x.mean(0)
        y = y - y.mean(1, keepdims=True)
        size, vectors = np.linalg.eigh(x.T @ x)
        keep = size > 1e-10 * size.max()
        across = y @ x
        slope = (across @ vectors[:, keep] / size[keep]) @ vectors[:, keep].T
        share = (slope * across) @ self.whose / (y * y).sum(1, keepdims=True)
        together = share.sum(1)
        share = share.clip(0, 1)  # of inputs that go together by chance, as in few runs, one can pass 1 and one 0
        left = (1 - together) * (n - 1) / (n - 1 - keep.sum())
        explained = np.clip(1 - left, 0, 1)
        names = np.isnan(self.step)
        effect = (slope * np.where(names, 0, self.step)) @ self.whose
        for j in np.flatnonzero(self.whose[names].any(0)):
            level = slope[:, self.whose[:, j] == 1]  # beside the first name, which is 0
            effect[:, j] = level.max(1).clip(0) - level.min(1).clip(None, 0)
        free = n - 1 - int(keep.sum())
        chance = (1 - together).clip(0)[:, None] * [_chance(int(k), free) for k in self.whose.sum(0)]
        return share, effect, chance, explained


@lru_cache
def _chance(terms: int, free: int) -> float:
    """The share that an input which does nothing stays under in 19 of 20 studies, beside what is left over: its terms
    and the runs left free after the fit share the left-over ups and downs as an F test has it. The share is tan² of
    an angle with the density sin^(terms - 1) cos^(free - 1)."""
    if not terms:
        return 0.0
    angle = (np.arange(4000) + 0.5) / 4000 * np.pi / 2
    below = np.cumsum(np.sin(angle) ** (terms - 1) * np.cos(angle) ** (free - 1))
    return float(np.tan(np.interp(0.95, below / below[-1], angle)) ** 2)
