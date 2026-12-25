"""The results of a study: how far each result of a project can move, and which input moves it most.

A study runs a project as it is (run 0) and N times more with drawn inputs (runs 1 to N). `numbers` reads what one
finished run left, `ranges` puts the runs together, and `changes` takes a scenario's runs beside the base's runs of the
same draws first. `write` and `report` leave in the study's folder:

    ranges/totals.csv      one row for each scenario and total: the project's own value, low, middle and high, mean and
                           sd of the drawn runs, the input that moves it most, that input's share, the share that all
                           inputs explain, and the drawn runs that have the row
    ranges/<summary>.csv   the same for each row of a summary: its group columns, then value (count, share, sum ...)
    effects.csv            scenario, table, row, value, input, effect, share, chance: every input's part in every result
    report.html            the main results as a page

**The range.** low, middle and high are the 5th, 50th and 95th percentile of the drawn runs: 90 in 100 runs lie
between low and high. With fewer than 20 drawn runs they are the lowest, the median and the highest, and all runs lie
between them. A row that a run lacks counts 0 when its value is a count, a sum or a share, as in compare; another
value (a mean) is left out of that run.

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
"""

from __future__ import annotations

import json
import math
import re
import shutil
from collections import Counter
from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TypedDict

import numpy as np
import polars as pl
from rich.cells import cell_len

from . import study_page as page
from .saved.results import (
    MANY,
    MEMORY,
    SECONDS,
    SKIPPED,
    ZERO_WHEN_MISSING,
    Results,
    key_columns,
    value_shown,
)

TOTALS, TOTAL = "totals", "total"  # the table of the one-number results, and the name of their value
KEYS = ["table", "row", "value"]
ROW = "row"  # in place of group columns: the number of a row that nothing names
BASE = "base"
RANGES, EFFECTS, REPORT = "ranges", "effects.csv", "report.html"

FEW = 20  # with fewer drawn runs, the range is the lowest to the highest
RUNS_A_TERM, RUNS_A_TERM_SQUARED = 2, 3  # the fewest runs for a fit, and for squares in it
HALF = 0.5  # with less than this explained, no input is said to move the result most
NAMED = 0.05  # an input with a smaller share is not named
SAME = 1e-9  # a difference this small beside the number itself is the rounding of a sum

PASSES = "loop passes: "
_NUMBER = re.compile(r"-?\d+(\.\d+)?")
COST = pl.col("row").is_in([SECONDS, MEMORY, SKIPPED]) | pl.col("row").str.starts_with(PASSES)  # not results
SUMS = [*ZERO_WHEN_MISSING, "vehicle_distance", "vehicle_hours", "boardings", "passenger_hours", "passenger_distance"]
ORDER = ["project", "low", "middle", "high", "mean", "sd", "moved_by", "share", "explained", "runs"]


@dataclass
class Found:
    """What a set of runs says. ranges: a row for each table, row and value, with the columns ORDER (`runs`: the drawn
    runs that have the row), and `up` and `down`, the drawn runs over 0 and under it. effects: table, row, value,
    input, effect, share, and `chance`, the share that an input which does nothing gets in 1 of 20 studies; empty when
    there are too few runs. runs: the drawn runs. needed: the drawn runs it takes to say what moves a result."""

    ranges: pl.DataFrame
    effects: pl.DataFrame
    runs: int
    needed: int = 0


def beside(scenario: str) -> str:
    """The name of a scenario's changes among the results: `free_transit beside base`."""
    return f"{scenario} beside {BASE}"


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
        row = {k: _code(v) for k, v in row.items()}
        name = json.dumps(row, ensure_ascii=False, default=str)
        seen[name] += 1
        if not keys or seen[name] > 1:
            name = json.dumps({**row, ROW: seen[name]}, ensure_ascii=False, default=str)
        out.append(name)
    return out


def _code(value: object) -> object:
    """A group's value whatever else its column has in this run: a CSV column of 1 and 2 is read as whole numbers, as
    text beside "unknown" and as fractions beside 0.5, and 1 is one group in all of them."""
    if isinstance(value, str):
        if value in ("true", "false"):
            return value == "true"
        if not _NUMBER.fullmatch(value):
            return value
        value = float(value) if "." in value else int(value)
    return int(value) if isinstance(value, float) and value.is_integer() else value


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
    first met, and a column for each run. A row that a run lacks is 0 when it is a count, a sum or a share, else NaN."""

    rows: pl.DataFrame
    runs: list[int]
    number: np.ndarray  # rows x runs

    @classmethod
    def of(cls, runs: Mapping[int, pl.DataFrame | Path]) -> Grid:
        """runs: run number -> its `numbers`, or the parquet file of them, which are read one run at a time."""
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
        sums = rows["value"].is_in(SUMS).to_numpy()
        grid[sums] = np.nan_to_num(grid[sums])
        return cls(rows, order, grid)


def _places(rows: pl.DataFrame, more: pl.DataFrame) -> tuple[pl.DataFrame, np.ndarray]:
    """rows with the rows of `more` that it lacks after them, and the place of each row of `more` in it."""
    lacked = more.select(KEYS).join(rows, on=KEYS, how="anti", maintain_order="left").unique(maintain_order=True)
    rows = pl.concat([rows, lacked]) if lacked.height else rows
    at = more.select(KEYS).join(rows.with_row_index("at"), on=KEYS, how="left", maintain_order="left")["at"]
    return rows, at.to_numpy()


def changes(scenario: Grid, base: Grid) -> Grid:
    """The scenario's numbers less the base's, run by run, for the runs that both have. A row that one of the two
    lacks counts 0 there when it is a count, a sum or a share, and is left out otherwise."""
    order = [k for k in scenario.runs if k in base.runs]
    rows, at = _places(scenario.rows, base.rows)
    a, b = (np.full((len(rows), len(order)), np.nan) for _ in range(2))
    a[: len(scenario.rows)] = scenario.number[:, [scenario.runs.index(k) for k in order]]
    b[at] = base.number[:, [base.runs.index(k) for k in order]]
    sums = rows["value"].is_in(SUMS).to_numpy()
    a[sums], b[sums] = np.nan_to_num(a[sums]), np.nan_to_num(b[sums])
    change = a - b
    change[np.abs(change) <= SAME * np.maximum(np.abs(a), np.abs(b))] = 0.0
    both = ~np.isnan(change).all(1)
    return Grid(rows.filter(both), order, change[both])


# --------------------------------------------------------------------------- the range, and what moves it
def ranges(runs: Grid | Mapping[int, pl.DataFrame], inputs: Mapping[str, np.ndarray]) -> Found:
    """The range of every result over the drawn runs, and what moves it (see the module).

    runs: run number -> its `numbers`; run 0 is the project as it is, the others are the draws. inputs: input name ->
    its value in each drawn run present, in the order of their numbers; an array of text is a choice among names."""
    grid = runs if isinstance(runs, Grid) else Grid.of(runs)
    drawn = [k for k in grid.runs if k != 0]
    inputs = {name: np.asarray(x) for name, x in inputs.items()}
    for name, x in inputs.items():
        if len(x) != len(drawn):
            raise ValueError(f"input {name}: {len(x)} values for {len(drawn)} drawn runs")
    rows, n = grid.rows, len(grid.rows)
    y = grid.number[:, len(grid.runs) - len(drawn) :]
    project = grid.number[:, 0] if len(drawn) < len(grid.runs) else np.full(n, np.nan)
    figures = {c: np.full(n, np.nan) for c in ("low", "middle", "high", "mean", "sd", "explained")}
    count, up, down = (np.zeros(n, int) for _ in range(3))
    share, effect, chance = (np.full((n, len(inputs)), np.nan) for _ in range(3))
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
        if moves.any() and there.sum() >= RUNS_A_TERM * terms.count > RUNS_A_TERM:
            at = at[moves]
            share[at], effect[at], chance[at], figures["explained"][at] = terms.fit(part[moves], there)

    names = np.array(list(inputs), object)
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
    values = [np.asarray(x) for x in inputs.values()]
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


# --------------------------------------------------------------------------- the files
def write(found: dict[str, Found], folder: Path) -> list[Path]:
    """Write ranges/ and effects.csv to the study's folder (what was there goes first), and say what was written.
    found: "base", each scenario's name, and `beside(scenario)` for its changes; these are the column `scenario`."""
    where = folder / RANGES
    if where.exists():
        shutil.rmtree(where)
    where.mkdir(parents=True)
    out = []
    every = pl.concat(f.ranges.select(pl.lit(name).alias("scenario"), pl.all()) for name, f in found.items())
    for df in every.partition_by("table", maintain_order=True):
        name = str(df["table"][0])
        path = where / f"{name}.csv"
        _group_columns(df).select(pl.exclude("table", "up", "down")).pipe(_rounded).write_csv(path)
        out.append(path)
    rows = every.select("table", "row").unique(maintain_order=True)
    words = pl.Series("words", [_in_words(t, r) for t, r in rows.iter_rows()], pl.String)
    effects = pl.concat(f.effects.select(pl.lit(name).alias("scenario"), pl.all()) for name, f in found.items())
    effects = effects.join(rows.with_columns(words), on=["table", "row"], how="left", maintain_order="left")
    path = folder / EFFECTS
    effects.select(
        "scenario", "table", pl.col("words").alias("row"), "value", "input",
        pl.col("effect").round_sig_figs(4), pl.col("share", "chance").round(4),
    ).write_csv(path)  # fmt: skip
    return [*out, path]


def _group_columns(df: pl.DataFrame) -> pl.DataFrame:
    """A table's rows with the group columns of its summary in place of `row`; the totals keep `row`, and a summary of
    one row has none."""
    if df["table"][0] == TOTALS:
        return df
    rows = df["row"].unique(maintain_order=True)
    keys = pl.DataFrame([json.loads(r) for r in rows], infer_schema_length=None, strict=False)
    if keys.columns == ["row"] and keys.height == 1:
        return df.drop("row")
    taken = {*df.columns, *ORDER} - {"row"}
    keys = keys.rename({c: f"{c}_" for c in keys.columns if c in taken or c == "row"})
    df = df.join(
        keys.with_columns(rows.alias("__row")), left_on="row", right_on="__row", how="left", maintain_order="left"
    )
    return df.select(
        "scenario", "table", *(pl.col(c).alias("row" if c == "row_" else c) for c in keys.columns), "value", *ORDER
    )


def _in_words(table: str, row: str) -> str:
    """trip_mode WALK, depart 7; a total's own name; nothing for the one row of a summary."""
    if table == TOTALS:
        return row
    keys = json.loads(row)
    return "" if keys == {"row": 1} else ", ".join(f"{k} {_label({k: v})}" for k, v in keys.items())


def _rounded(df: pl.DataFrame) -> pl.DataFrame:
    """Each row's numbers to a thousandth of what the row moves by (of its own size when it never moves)."""
    size = pl.when(pl.col("high") > pl.col("low")).then(pl.col("high") - pl.col("low")).otherwise(pl.col("mean").abs())
    ten = pl.lit(10.0).pow((3 - pl.when(size > 0).then(size).otherwise(1).log10().floor()).clip(0, 12))
    names = ["project", "low", "middle", "high", "mean", "sd"]
    return df.with_columns(*((pl.col(c) * ten).round() / ten for c in names), pl.col("share", "explained").round(4))


# --------------------------------------------------------------------------- the results a person reads
@dataclass
class Table:
    """One table of a Found with one value of each row, the one that is shown."""

    name: str
    value: str
    rows: pl.DataFrame  # of Found.ranges
    keys: list[dict]  # the group columns of each row; none for the totals

    @property
    def title(self) -> str:
        return self.name if self.value in (TOTAL, *self.name.split("_")) else f"{self.name} ({self.value})"

    @property
    def by_name(self) -> bool:
        """Whether its rows go by one column of names and are few, as trips by mode."""
        labels = [next(iter(k.values())) for k in self.keys if len(k) == 1]
        few = len(labels) == len(self.keys) and 1 < len(labels) <= MANY
        return few and all(isinstance(x, str | None) for x in labels)

    def labels(self) -> list[str]:
        return [_label(k) for k in self.keys] if self.keys else self.rows["row"].to_list()

    def moved(self, change: bool = False) -> pl.DataFrame:
        """The rows that `_moves` keeps, with a column `label`."""
        return self.rows.with_columns(pl.Series("label", self.labels(), pl.String)).filter(_moves(change))


def _moves(change: bool = False) -> pl.Expr:
    """Whether a result is not the same in every run; whether a scenario changes it in any."""
    if change:
        return pl.any_horizontal(pl.col("project", "low", "high", "sd") != 0)
    same = (pl.col("low") - pl.col("project")).abs() <= SAME * pl.col("project").abs()
    return (pl.col("sd") > 0) | ~same.fill_null(True)


def _label(keys: dict) -> str:
    return ", ".join("(none)" if v is None else str(v) for v in keys.values())


def _totals(f: Found) -> Table:
    """The one-number results, but for what the runs cost."""
    rows = f.ranges.filter((pl.col("table") == TOTALS) & ~COST)
    return Table(TOTALS, TOTAL, rows, [])


def _summaries(f: Found) -> list[Table]:
    """The tables of more than one row, those whose rows go by a few names first: shares, then the ones that move most
    beside their whole."""
    out = []
    rest = f.ranges.filter(pl.col("table") != TOTALS)
    for df in rest.partition_by("table", maintain_order=True) if rest.height else []:
        value = value_shown(df["value"].unique(maintain_order=True).to_list())
        df = df.filter(pl.col("value") == value)
        keys = [json.loads(r) for r in df["row"]]
        if keys != [{"row": 1}]:  # a summary of one row is among the totals
            out.append(Table(df["table"][0], value, df, keys))

    def order(t: Table) -> tuple:
        spread = float((t.rows["high"] - t.rows["low"]).sum() or 0)
        return not t.by_name, t.value != "share", -spread / (float(t.rows["project"].abs().sum() or 0) or 1.0), t.name

    return sorted(out, key=order)


def _small(f: Found, change: bool, order: list[str]) -> list[Table]:
    """The tables by one column of names in which something moves, those of `order` first and in that order."""
    small = [t for t in _summaries(f) if t.by_name and t.moved(change).height]
    return sorted(small, key=lambda t: order.index(t.name) if t.name in order else len(order))


def _range_said(f: Found) -> str:
    if f.runs == 1:
        return "the one run gives"
    return f"all {f.runs} runs lie between" if f.runs < FEW else "90 in 100 runs lie between"


def _said(x: float | None, decimals: int, sign: bool = False) -> str:
    if x is None:
        return "-"
    x = round(x, decimals) + 0.0  # no -0
    return f"{x:{'+' if sign and x else ''},.{max(decimals, 0)}f}"


def _numbers_said(r: Mapping, change: bool = False) -> tuple[str, str, str, str]:
    """project, low, middle and high of a row in words: the range to two figures of its width, and the project's own
    value at least to the whole number. One that would round to 0 without being 0 has a figure of its own."""
    all_four = [r[c] for c in ("project", "low", "middle", "high")]
    some = [x for x in all_four if x is not None]
    size = abs(r["high"] - r["low"]) if r["low"] is not None else 0
    most = max(map(abs, some), default=0) or 1
    size = size if size > SAME * most else 0
    decimals = 1 - math.floor(math.log10(size)) if size else max(3 - math.floor(math.log10(most)), 0)
    if all(r[c] is None or r[c] == round(r[c]) for c in ("project", "low", "high")):
        decimals = min(decimals, 0)

    def said(x: float | None, decimals: int) -> str:
        if x is not None and not round(x, decimals) and abs(x) > SAME * most:
            decimals = -math.floor(math.log10(abs(x)))
        return _said(x, decimals, change)

    own, *others = all_four
    low, middle, high = (said(x, decimals) for x in others)
    return said(own, max(decimals, 0)), low, middle, high


def _moved_most(f: Found) -> dict[tuple[str, str, str], list[tuple[str, float, float]]]:
    """(table, row, value) -> (input, share, effect) of the inputs that move it, the largest share first: those with a
    share over NAMED that chance alone would seldom give."""
    seen = f.effects.filter(pl.col("share") >= pl.max_horizontal("chance", pl.lit(NAMED)))
    out: dict[tuple[str, str, str], list[tuple[str, float, float]]] = {}
    for table, row, value, name, share, effect in (
        seen.sort("share", descending=True, maintain_order=True).select(*KEYS, "input", "share", "effect").iter_rows()
    ):
        out.setdefault((table, row, value), []).append((name, share, effect))
    return out


def _moved_said(r: Mapping, most: Mapping) -> str:
    """fares 64%, costPerMile 27%; and a ? for a result that the inputs explain less than half of."""
    if r["explained"] is None:
        return ""
    if r["explained"] < HALF:
        return "no one input ?"
    return ", ".join(f"{name} {share:.0%}" for name, share, _ in _movers_of(r, most)[:2]) or "no one input"


def _movers_of(r: Mapping, most: Mapping) -> list[tuple[str, float, float]]:
    return most.get(tuple(r[k] for k in KEYS), [])


def _doubt(f: Found) -> str:
    """What a ? says."""
    if f.effects["input"].n_unique() == 1:
        return "less than half of this follows the input: the rest jumps with it, or comes and goes"
    return "less than half of this comes from the inputs one by one: they act together, or the result bends or jumps"


def _sign_said(r: Mapping) -> str:
    """up in 97 of 100 runs; up in 6, down in 5 of 12 runs when the middle run has no change."""
    middle = r["middle"] or 0
    ways = [f"{word} in {r[word]}" for word, way in (("up", middle >= 0), ("down", middle <= 0)) if way and r[word]]
    return f"{', '.join(ways)} of {r['runs']} runs" if ways else "no change in any run"


def _skipped_said(f: Found) -> str:
    """That runs left households out, when any did."""
    for r in f.ranges.filter(table=TOTALS, row=SKIPPED).iter_rows(named=True):
        if r["project"] or r["mean"]:
            own, low, _, high = _numbers_said(r)
            return (
                f"the runs left households out: {own} in the project's own, {low} to {high} in the others (see run.log)"
            )
    return ""


def lines(found: dict[str, Found], tables: int = 2, rows: int = 6) -> list[str]:
    """The short table that `choicegraph study` prints: the base's totals and its first small tables by one column of
    names (trips by mode), then the changes of each scenario beside the base.

    tables: the small tables shown of the base (one of each scenario); rows: the rows shown of each."""
    if not found:
        return []
    out: list[str] = []
    order = [t.name for t in _summaries(found[BASE])] if BASE in found else []
    doubt = ""
    for name, f in found.items():
        change = name != BASE
        if change and not name.endswith(beside("")):
            continue  # a scenario's own ranges are in the files; what is printed is its change
        if out:
            out.append("")
        if change:
            out.append(f"{name.removesuffix(beside(''))} beside the base, same draws")
        if not f.runs:
            out.append("no drawn run has finished yet")
            continue
        most = _moved_most(f)
        small = _small(f, change, order)
        shown = [_totals(f), *small[: 1 if change else tables]]
        cells = [("", "project", _range_said(f), "", "moved most by" if f.effects.height else "")]
        for t in shown:
            moved = t.moved(change)
            if t.name != TOTALS:
                cells.append((t.title, "", "", "", ""))
                by = pl.col("middle" if change else "project").abs().fill_null(0)
                moved = moved.sort(by, descending=True, maintain_order=True)
            for r in moved.head(rows if t.name != TOTALS else moved.height).iter_rows(named=True):
                own, low, _, high = _numbers_said(r, change)
                by_most = _moved_said(r, most)
                doubt = doubt or (_doubt(f) if by_most.endswith("?") else "")
                label = f"{'' if t.name == TOTALS else '  '}{r['label']}"
                cells.append((label, own, f"{low} and {high}", _sign_said(r) if change else "", by_most))
            if t.name != TOTALS and moved.height > rows:
                cells.append((f"  and {moved.height - rows} more", "", "", "", ""))
        out += _in_columns(cells) if len(cells) > 1 else []
        out += _left_out(f, len(small) - len(shown) + 1, change)
        if not change and _skipped_said(f):
            out.append(_skipped_said(f))
    few = [(f.runs, f.needed, name.removesuffix(beside(""))) for name, f in found.items() if 0 < f.runs < f.needed]
    if few:
        there, needed, name = min(few)
        of = "" if name == BASE else f" of {name}"
        out.append(f"what moves a result takes {needed} runs to say with these inputs; there are {there}{of}")
    if doubt:
        out.append(f"? {doubt}")
    return out


def _in_columns(cells: Sequence[tuple[str, ...]]) -> list[str]:
    """Rows of text as lines, each column as wide on the screen as its widest text; the numbers (the second) to the
    right, and a column with nothing in it left out."""
    wide = [max(cell_len(c[i]) for c in cells) for i in range(len(cells[0]))]
    out = []
    for c in cells:
        space = [" " * (w - cell_len(x)) for x, w in zip(c, wide, strict=True)]
        one = [space[i] + c[i] if i == 1 else c[i] + space[i] for i in range(len(c)) if wide[i]]
        out.append("   ".join(one).rstrip())
    return out


def _left_out(f: Found, small: int, change: bool) -> list[str]:
    """What a printed table does not show."""
    tables = _summaries(f)
    results = pl.concat([_totals(f).rows, *(t.rows for t in tables)])
    still = results.height - results.filter(_moves(change)).height
    if change:
        return [f"{still:,} of {results.height:,} results do not change in any run, and are left out"] if still else []
    more = sum(not t.by_name for t in tables)
    out = []
    if small or more:
        names = [f"{small} more by name"] if small else []
        names += [f"{more} by zone, by hour or by two columns"] if more else []
        out.append(f"more tables: {' and '.join(names)}; every table is in {RANGES}/")
    if still:
        out.append(f"{still:,} of {results.height:,} results are the same in every run, and are left out")
    return out


# --------------------------------------------------------------------------- the page
class About(TypedDict, total=False):
    """What the page says of the study itself; leave out what is not known."""

    name: str
    description: str
    project: str
    varies: dict[str, str]  # input -> how it varies, as the study's file says it: "from -20% to +50%"
    own: dict[str, float | str]  # input -> the project's own value


BARS = 10  # results in the first chart
ROWS = 8  # rows of a small table in a chart
CARDS = 6  # results whose movers are drawn
WIDE = 0.1  # a total that moves less than this beside the one that moves most leaves its card to a row of a table
FEW_INPUTS = 6  # inputs drawn for one result


def report(found: dict[str, Found], inputs: dict[str, np.ndarray], about: About, folder: Path) -> Path:
    """Write report.html: the main results as ranges around the project's own values, what moves them, each scenario's
    change, and folded away every small table, the inputs and how it was worked out. inputs: as `ranges` takes them."""
    path = folder / REPORT
    name = about.get("name") or folder.name
    base = found[BASE]
    body = [page.text(about.get("description", ""), "lead")]
    if not base.runs:
        path.write_text(page.whole(name, [*body, page.text("No drawn run has finished yet.")]), encoding="utf-8")
        return path
    order = [t.name for t in _summaries(base)]
    totals, small, title = _main(base, base, order)
    ran = f"The project {about.get('project', '')} ran once as it is and {base.runs} times with other values of"
    many = f"{len(inputs)} input{'' if len(inputs) == 1 else 's'}"
    body.append(page.text(f"{' '.join(ran.split())} {many}. {_headline(base, totals)}"))
    if skipped := _skipped_said(base):
        body.append(page.text(f"{skipped[0].upper()}{skipped[1:]}."))
    others = {k.removesuffix(beside("")): f for k, f in found.items() if k.endswith(beside("")) and f.runs}
    body.append(
        page.section(
            "How far the results can move",
            "Each bar is where the drawn runs lie, beside what the project gives as it is.",
            _charts(base, base, order),
        )
    )
    body.append(_movers(base, totals, small, title, inputs))
    for scenario, f in others.items():
        words = f"The change that {scenario} makes: each run of it less the base's run with the same drawn inputs."
        body.append(page.section(f"{scenario} beside the base", words, _charts(base, f, order)))
    shown = {BASE: base, **{k: f for k, f in found.items() if k != BASE and f.runs}}
    body.append(page.section("Every table", "", _every_table(shown)))
    body.append(page.folded("The inputs and their ranges", _inputs_table(inputs, about)))
    body.append(page.folded("How it was worked out", _how(base)))
    path.write_text(page.whole(name, body), encoding="utf-8")
    return path


def _main(base: Found, f: Found, order: list[str]) -> tuple[pl.DataFrame, pl.DataFrame, str]:
    """What the page draws of f, the base or a scenario's changes: the totals that move, those that move most first,
    and the largest rows of the first small table by one column of names, with its title. Totals that move alike in
    every way (trips, and trips per household) are one row, with the names of the others in `alike`."""
    change = f is not base
    moved = _in_percent(_totals(f).moved(change), base, change)
    ends = ["by_low", "by_high", "by_mean", "by_sd"]
    still = pl.col("by_low").is_null() | (pl.col("by_low") == pl.col("by_high"))  # which says nothing of how it moves
    moved = moved.with_columns(alone=pl.when(still).then("label"))
    alike = moved.group_by(*ends, "alone", maintain_order=True)
    moved = alike.agg(pl.exclude(*ends, "alone").first(), alike=pl.col("label").slice(1)).drop("alone")
    totals = moved.sort("size", descending=True, nulls_last=True, maintain_order=True)
    small = next(iter(_small(f, change, order)), None)
    if small is None:
        return totals, totals.clear(), ""
    size = pl.coalesce("middle" if change else "project", "middle").abs()
    rows = small.moved(change).sort(size, descending=True, maintain_order=True).head(ROWS)
    return totals, _in_percent(rows, base, change), small.title


def _in_percent(rows: pl.DataFrame, base: Found, change: bool) -> pl.DataFrame:
    """rows with whole, the size of the base's own value (of its middle run when the project has none); by_own, by_low,
    by_middle, by_high and by_mean in percent of it, away from it or, for a change, from 0; by_sd; and size, how far it
    moves. All are null when the whole is 0."""
    own = base.ranges.select(*KEYS, whole=pl.coalesce("project", "middle").abs())
    less = 0.0 if change else pl.coalesce("project", "middle")
    whole = pl.when(pl.col("whole") > 0).then("whole")
    rows = rows.join(own, on=KEYS, how="left", maintain_order="left").with_columns(whole)
    rows = rows.with_columns(
        (100 * (pl.col(c) - (0.0 if c == "sd" else less)) / pl.col("whole"))
        .round(7)
        .alias(f"by_{c if c != 'project' else 'own'}")
        for c in ("project", "low", "middle", "high", "mean", "sd")
    )
    return rows.with_columns(size=pl.col("by_middle").abs() if change else pl.col("by_high") - pl.col("by_low"))


def _headline(base: Found, totals: pl.DataFrame) -> str:
    """The range of the result that moves most, and what moves it, in one sentence."""
    if not totals.height:
        return "No total moved."
    r = totals.row(0, named=True)
    _, low, _, high = _numbers_said(r)
    runs = f"all {base.runs}" if base.runs < FEW else "90 in 100"
    mover = f", and {r['moved_by']} moves it most ({r['share']:.0%} of its ups and downs)" if r["moved_by"] else ""
    return f"The total that moves most is {r['label']}: {runs} runs lie between {low} and {high}{mover}."


def _charts(base: Found, f: Found, order: list[str]) -> str:
    """The ranges of the totals and of the small table in f, each in percent of the base's own value."""
    totals, small, title = _main(base, f, order)
    out = _chart(f, totals.head(BARS), f is not base)
    if small.height:
        out += page.under(title) + _chart(f, small, f is not base)
    return page.spans_legend(f"all {f.runs} runs" if f.runs < FEW else "90 in 100 runs") + out


def _chart(f: Found, chosen: pl.DataFrame, change: bool) -> str:
    most = _moved_most(f)
    rows = []
    for r in chosen.iter_rows(named=True):
        if r["low"] is None:
            continue
        said = _numbers_said(r, change)
        words = [_sign_said(r)] if change else []
        if r["explained"] is not None:
            words.append(f"{'moved by ' if r['explained'] >= HALF else ''}{_moved_said(r, most)}")
        rows.append(
            page.Span(
                ", ".join([r["label"], *(r.get("alike") or [])]),
                _minus(said[0]),
                _minus(f"{said[1]} to {said[3]}"),
                r["by_low"],
                r["by_middle"],
                r["by_high"],
                r["by_own"],
                tuple(words),
            )
        )
    if not rows:
        return page.text("No total moves here.")
    zero = "no change, and a change is in percent of the project's own value" if change else "the project's own value"
    foot = f"In percent; 0 is {zero}."
    if any(r.low is None for r in rows):
        foot += " A result without a bar is 0 in the project, so it has no percent."
    if any(r.more and r.more[-1].endswith("?") for r in rows):
        foot += f" ? {_doubt(f)}."
    return page.spans(rows, "as it is", _range_said(f), foot)


def _minus(said: str) -> str:
    return said if said == "-" else said.replace("-", "\N{MINUS SIGN}")


def _movers(
    base: Found, totals: pl.DataFrame, small: pl.DataFrame, title: str, inputs: Mapping[str, np.ndarray]
) -> str:
    """What moves the results that move most: a card each, with a bar for each input."""
    if not base.effects.height:
        if base.runs >= base.needed:
            return ""  # nothing moved
        few = f"It takes {base.needed} runs to say what moves a result with these inputs; there are {base.runs}."
        return page.section("What moves them", few, "")
    wide = totals.filter(pl.col("size") >= WIDE * (totals["size"].max() or 0))  # type: ignore[operator]  # a float
    chosen = list(wide.head(CARDS - 2 if small.height else CARDS).iter_rows(named=True))
    chosen += [{**r, "label": f"{title}: {r['label']}"} for r in small.iter_rows(named=True)]
    chosen = [r for r in chosen if r["explained"] is not None and r["whole"]]
    drawn = [(r, *_parts(base, r, inputs)) for r in chosen[:CARDS]]
    sizes = [0.0, *(part.size for _, rows, _ in drawn for part in rows)]
    pad = 0.04 * (max(sizes) - min(sizes)) or 1.0
    ends = min(sizes) - pad, max(sizes) + pad
    cards = []
    for r, rows, note in drawn:
        _, low, _, high = _numbers_said(r)
        cards.append(page.parts(r["label"], _minus(f"{low} to {high}"), rows, note, *ends))
    key = page.legend(
        ('<rect class="up" y="2" width="18" height="8" rx="3"/>', "rises with the input"),
        ('<rect class="down" y="2" width="18" height="8" rx="3"/>', "falls when the input rises"),
        *(
            [('<rect class="among" y="2" width="18" height="8" rx="3"/>', "between the choices of an input")]
            if any(is_choice(x) for x in inputs.values())
            else []
        ),
    )
    words = (
        "Each bar is what a result changes by, in percent of the project's own value, when one input goes from near its "
        "lowest to near its highest value, all on one scale. The share is how much of the result's ups and downs goes "
        "with that input."
    )
    return page.section("What moves them", words, key + f'<div class="cards">{"".join(cards)}</div>')


def _parts(base: Found, r: Mapping, inputs: Mapping[str, np.ndarray]) -> tuple[list[page.Part], str]:
    """The bar of each input that moves the result r more than chance would, and a note on the others."""
    mine = base.effects.filter(*(pl.col(k) == r[k] for k in KEYS)).sort("share", descending=True, maintain_order=True)
    said = mine.filter(pl.col("share") >= pl.max_horizontal("chance", pl.lit(0.01)))
    said = said.head(FEW_INPUTS)
    rows = []
    for name, effect, share in said.select("input", "effect", "share").iter_rows():
        size = 100 * effect / r["whole"]
        among = is_choice(inputs[name])
        kind = "among" if among else "up" if size >= 0 else "down"
        rows.append(
            page.Part(name, page.percent(size).lstrip("+") if among else page.percent(size), f"{share:.0%}", size, kind)
        )
    notes = []
    if mine.height > said.height > 0:
        rest = mine.height - said.height
        less = "moved it less" if said.height == FEW_INPUTS else "hardly moved it"
        notes.append(f"{rest} more input{'s' if rest > 1 else ''} {less}.")
    if r["explained"] < HALF:
        doubt = _doubt(base)
        notes.append(f"{doubt[0].upper()}{doubt[1:]}.")
    return rows, " ".join(notes)


def _every_table(found: Mapping[str, Found]) -> str:
    """The totals and every table of at most MANY rows, folded: the ranges of the base, each scenario and each
    change."""
    pages: dict[str, list[str]] = {}
    long: set[str] = set()
    for name, f in found.items():
        most, change = _moved_most(f), name.endswith(beside(""))
        for t in [_totals(f), *_summaries(f)]:
            if t.rows.height > MANY:
                long.add(t.name)
                continue
            head = [
                ", ".join(t.keys[0]) if t.keys else "",
                "as it is",
                "low",
                "middle",
                "high",
                *(["moved most by"] if f.effects.height else []),
            ]
            rows = []
            for label, r in zip(t.labels(), t.rows.iter_rows(named=True), strict=True):
                by = [_moved_said(r, most)] if f.effects.height else []
                rows.append([label, *map(_minus, _numbers_said(r, change)), *by])
            words = page.text(name, "soft") if len(found) > 1 else ""
            pages.setdefault("the totals" if t.name == TOTALS else t.title, []).append(
                words + page.table(head, rows, words=(0, 5))
            )
    out = "".join(page.folded(title, "".join(parts)) for title, parts in pages.items())
    more = f"Longer tables, by zone or the like, are in {RANGES}/: {', '.join(sorted(long))}." if long else ""
    return out + page.text(more, "soft")


def _inputs_table(inputs: Mapping[str, np.ndarray], about: About) -> str:
    varies, own = about.get("varies", {}), about.get("own", {})
    rows = []
    for name, drawn in inputs.items():
        x, mine = np.asarray(drawn), own.get(name, "")
        if is_choice(x):
            names, runs = np.unique(x.astype(str), return_counts=True)
            said = ", ".join(f"{n} in {k} runs" for n, k in zip(names, runs, strict=True))
        else:
            low, middle, high = float(x.min()), float(np.median(x)), float(x.max())
            decimals = 2 - math.floor(math.log10((high - low) or abs(high) or 1))
            said = _minus(f"{_said(low, decimals)} to {_said(high, decimals)}, middle {_said(middle, decimals)}")
            mine = _minus(_said(float(mine), decimals)) if isinstance(mine, int | float) else mine
        rows.append([name, varies.get(name, ""), str(mine), said])
    return page.table(["input", "varies", "as it is", "drawn"], rows, words=(0, 1, 2, 3))


def _how(base: Found) -> str:
    """How it was worked out, in a few sentences."""
    lies = (
        f"A range goes from the lowest to the highest of all {base.runs} runs"
        if base.runs < FEW
        else "A range leaves out the lowest 5 and the highest 5 in 100 runs, so 90 in 100 lie in it"
    )
    loops = base.ranges.filter((pl.col("table") == TOTALS) & pl.col("row").str.starts_with(PASSES)).height
    settled = " Its loop stops when little still moves, so a small difference can also be what was left to settle."
    return "".join(
        page.text(words)
        for words in (
            "Every run has the project's own households and random numbers, so two runs differ by the inputs drawn for "
            f"them.{settled if loops else ''}",
            f"{lies}, and the middle run has as many runs below it as above.",
            "What moves a result is a least squares fit over all runs at once: the result is taken as a sum of one line "
            "or curve for each input, and an input's share is the part of the result's ups and downs that its own line "
            "follows. An input is named when that is more than an input that does nothing would get by chance.",
            "When the inputs together follow less than half, beyond what chance gives, the result is marked with a ?: "
            "they act together, or the result bends or jumps, and no one input can be said to move it most.",
        )
    )
