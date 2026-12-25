"""The results of a study: how far each result of a project can move, and which input moves it most.

A study runs a project as it is (run 0) and N times more with drawn inputs (runs 1 to N). `numbers` reads what one
finished run left, `ranges` puts the runs together, and `changes` takes a scenario's runs beside the base's runs of the
same draws first. `write` and `report` leave in the study's folder:

    ranges/totals.csv      one row for each scenario and total: the project's own value, low, middle and high, mean and
                           sd of the drawn runs, the input that moves it most, that input's share, and the share that
                           all inputs explain
    ranges/<summary>.csv   the same for each row of a summary: its group columns, then value (count, share, sum ...)
    effects.csv            scenario, table, row, value, input, effect, share: every input's part in every result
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
When the inputs explain less than half of a result (`HALF`), more of its ups and downs is left over than all inputs
share, so no input can be said to move it most: the inputs act together, or the result bends or jumps.
"""

from __future__ import annotations

import json
import math
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

import numpy as np
import polars as pl

from . import study_page as page
from .saved.results import (
    MANY,
    MEMORY,
    SECONDS,
    ZERO_WHEN_MISSING,
    Results,
    key_columns,
    value_shown,
)

TOTALS, TOTAL = "totals", "total"  # the table of the one-number results, and the name of their value
KEYS = ["table", "row", "value"]
BASE = "base"
RANGES, EFFECTS, REPORT = "ranges", "effects.csv", "report.html"

FEW = 20  # with fewer drawn runs, the range is the lowest to the highest
RUNS_A_TERM, RUNS_A_TERM_SQUARED = 2, 3  # the fewest runs for a fit, and for squares in it
HALF = 0.5  # with less than this explained, no input is said to move the result most
NAMED = 0.05  # an input with a smaller share is not named
SAME = 1e-9  # a difference this small beside the number itself is the rounding of a sum

COST = {SECONDS, MEMORY}  # totals of the machine, not of the project
ORDER = ["project", "low", "middle", "high", "mean", "sd", "moved_by", "share", "explained"]


@dataclass
class Found:
    """What a set of runs says. ranges: a row for each table, row and value, with the columns ORDER, `runs` (the drawn
    runs that have the row) and `same_sign` (those with the sign of the middle). effects: table, row, value, input,
    effect, share, and `chance`, the share that an input which does nothing gets in 1 of 20 studies; empty when there
    are too few runs. runs: the drawn runs. needed: the drawn runs it takes to say what moves a result."""

    ranges: pl.DataFrame
    effects: pl.DataFrame
    runs: int
    needed: int = 0


def beside(scenario: str) -> str:
    """The name of a scenario's changes among the results: `free_transit beside base`."""
    return f"{scenario} beside {BASE}"


# --------------------------------------------------------------------------- the numbers of the runs
def numbers(folder: Path) -> pl.DataFrame:
    """Every number that the finished run in `folder` left: table, row, value, number.

    Table "totals": row is the measure as compare names it ("vehicle distance", a summary of one row, "seconds"), and
    value is "total". Each summary is a table of its own: row is its group columns as JSON, {"trip_mode": "WALK"} (or
    {"row": 3} when nothing names its rows), and value the column (count, share, sum ...). So are the roads by period
    and the transit lines by period and type. The trips in the matrices are read only for a run without summaries, as
    they take longer than all the rest. A number that is missing or not finite is left out."""
    run = Results.of(folder, "a study")
    totals = dict(run.totals(matrices=not run.summaries))
    tables = [_measures(name, df) for name, df in (("roads", run.roads), ("transit", run.transit)) if df is not None]
    for name, df in run.summaries.items():
        keys = key_columns(run.declared.get(name), df)
        values = [c for c in df.columns if c not in keys and df[c].dtype.is_numeric()]
        if not values:
            continue
        if df.height == 1 and not keys:
            totals[name] = df[value_shown(values)][0]
        names = df.select(keys).rows(named=True) if keys else [{"row": i + 1} for i in range(df.height)]
        rows = pl.Series("__row", [json.dumps(r, ensure_ascii=False, default=str) for r in names], pl.String)
        long = df.select(rows, pl.col(values).cast(pl.Float64)).unpivot(
            index="__row", variable_name="value", value_name="number"
        )
        table = f"{name}_summary" if name == TOTALS else name  # a file of ranges/ each
        tables.append(long.select(pl.lit(table).alias("table"), pl.col("__row").alias("row"), "value", "number"))
    first = pl.DataFrame(
        {"table": TOTALS, "row": list(totals), "value": TOTAL, "number": list(totals.values())},
        schema={**dict.fromkeys(KEYS, pl.String), "number": pl.Float64},
        strict=False,
    )
    return pl.concat([first, *tables]).filter(pl.col("number").is_finite())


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


def changes(scenario: dict[int, pl.DataFrame], base: dict[int, pl.DataFrame]) -> dict[int, pl.DataFrame]:
    """The scenario's numbers less the base's, run by run, for the runs that both have. A row that one of the two
    lacks counts 0 there when it is a count, a sum or a share, and is left out otherwise."""
    a, b = pl.col("number"), pl.col("number_right")
    zero = pl.col("value").is_in(list(ZERO_WHEN_MISSING))
    change = pl.when((a - b).abs() > SAME * pl.max_horizontal(a.abs(), b.abs())).then(a - b).otherwise(a * 0)
    out = {}
    for k in sorted(set(scenario) & set(base)):
        both = scenario[k].join(base[k], on=KEYS, how="full", coalesce=True, maintain_order="left_right")
        both = both.with_columns(
            pl.when(zero).then(n.fill_null(0.0)).otherwise(n).alias(n.meta.output_name()) for n in (a, b)
        )
        out[k] = both.select(*KEYS, change.alias("number")).drop_nulls("number")
    return out


def _grid(runs: dict[int, pl.DataFrame], order: list[int]) -> tuple[pl.DataFrame, np.ndarray]:
    """The rows of all runs, in the order they are first met, and the number of each row (down) in each run (across);
    NaN where a run lacks the row."""
    rows = pl.concat([runs[k].select(KEYS) for k in order if k in runs]).unique(maintain_order=True)
    grid = np.full((rows.height, len(order)), np.nan)
    zero = rows["value"].is_in(list(ZERO_WHEN_MISSING)).to_numpy()
    for i, k in enumerate(order):
        if k in runs:
            number = rows.join(runs[k], on=KEYS, how="left", maintain_order="left")["number"]
            grid[:, i] = number.to_numpy()
            grid[zero, i] = np.nan_to_num(grid[zero, i])
    return rows, grid


# --------------------------------------------------------------------------- the range, and what moves it
def ranges(runs: dict[int, pl.DataFrame], inputs: dict[str, np.ndarray]) -> Found:
    """The range of every result over the drawn runs, and what moves it (see the module).

    runs: run number -> its `numbers`; run 0 is the project as it is, the others are the draws. inputs: input name ->
    its value in each drawn run present, in the order of their numbers; an array of text is a choice among names."""
    drawn = sorted(k for k in runs if k != 0)
    inputs = {name: np.asarray(x) for name, x in inputs.items()}
    for name, x in inputs.items():
        if len(x) != len(drawn):
            raise ValueError(f"input {name}: {len(x)} values for {len(drawn)} drawn runs")
    rows, grid = _grid(runs, [0, *drawn])
    project, y = grid[:, 0], grid[:, 1:]
    n = len(rows)
    figures = {c: np.full(n, np.nan) for c in ("low", "middle", "high", "mean", "sd", "explained")}
    count, same_sign = np.zeros(n, int), np.zeros(n, int)
    share, effect, chance = (np.full((n, len(inputs)), np.nan) for _ in range(3))
    line, curve = (Terms.of(list(inputs.values()), len(drawn), squares) for squares in (False, True))
    has, which = np.unique(~np.isnan(y), axis=0, return_inverse=True)  # the rows by the runs that have them
    for i, there in enumerate(has):
        if not there.any():
            continue
        at = np.flatnonzero(which.ravel() == i)
        part = y[np.ix_(at, there)]
        if len(drawn) < FEW:
            low, middle, high = part.min(1), np.median(part, 1), part.max(1)
        else:
            low, middle, high = np.percentile(part, [5, 50, 95], axis=1)
        for c, x in (("low", low), ("middle", middle), ("high", high), ("mean", part.mean(1))):
            figures[c][at] = x
        if part.shape[1] > 1:
            figures["sd"][at] = part.std(1, ddof=1)
        count[at], same_sign[at] = part.shape[1], (np.sign(part) == np.sign(middle)[:, None]).sum(1)
        moves = np.ptp(part, 1) > SAME * np.abs(part).max(1)
        figures["sd"][at[~moves]] = 0
        terms = curve if there.sum() >= RUNS_A_TERM_SQUARED * curve.count else line
        if moves.any() and there.sum() >= RUNS_A_TERM * terms.count > RUNS_A_TERM:
            at = at[moves]
            share[at], effect[at], chance[at], figures["explained"][at] = terms.fit(part[moves], there)

    names = np.array(list(inputs), object)
    fitted = np.flatnonzero(~np.isnan(figures["explained"]))
    most = np.argmax(share[fitted], 1) if len(fitted) else np.zeros(0, int)
    top, moved_by = np.full(n, np.nan), np.full(n, None, object)
    top[fitted], moved_by[fitted] = share[fitted, most], names[most]
    table = rows.with_columns(
        pl.Series("project", project),
        *(pl.Series(c, figures[c]) for c in ("low", "middle", "high", "mean", "sd")),
        pl.Series("moved_by", moved_by.tolist(), pl.String),
        pl.Series("share", top),
        pl.Series("explained", figures["explained"]),
        pl.Series("runs", count),
        pl.Series("same_sign", same_sign),
    ).with_columns(pl.selectors.float().fill_nan(None))
    effects = rows[np.repeat(fitted, len(names))].with_columns(
        pl.Series("input", np.tile(names, len(fitted)).tolist(), pl.String),
        pl.Series("effect", effect[fitted].ravel()),
        pl.Series("share", share[fitted].ravel()),
        pl.Series("chance", chance[fitted].ravel()),
    )
    return Found(table, effects, len(drawn), RUNS_A_TERM * line.count)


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
            if is_choice(x):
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
        left = (1 - share.sum(1)) * (n - 1) / (n - 1 - keep.sum())
        explained = np.clip(1 - left, 0, 1)
        names = np.isnan(self.step)
        effect = (slope * np.where(names, 0, self.step)) @ self.whose
        for j in np.flatnonzero(self.whose[names].any(0)):
            level = slope[:, self.whose[:, j] == 1]  # beside the first name, which is 0
            effect[:, j] = level.max(1).clip(0) - level.min(1).clip(None, 0)
        return share, effect, (1 - explained)[:, None] * _chance(self.whose.sum(0)) / (n - 1), explained


def _chance(terms: np.ndarray) -> np.ndarray:
    """The 95th percentile of chi squared by the number of terms (Wilson and Hilferty): over n - 1, about the share
    that an input which does nothing gets of what is left over in 1 of 20 studies."""
    k = np.maximum(terms, 1)
    return np.where(terms > 0, k * (1 - 2 / (9 * k) + 1.645 * np.sqrt(2 / (9 * k))) ** 3, 0.0)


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
        _group_columns(df).select(pl.exclude("table", "runs", "same_sign")).pipe(_rounded).write_csv(path)
        out.append(path)
    rows = every.select("table", "row").unique(maintain_order=True)
    words = pl.Series("words", [_in_words(t, r) for t, r in rows.iter_rows()], pl.String)
    effects = pl.concat(f.effects.select(pl.lit(name).alias("scenario"), pl.all()) for name, f in found.items())
    effects = effects.join(rows.with_columns(words), on=["table", "row"], how="left", maintain_order="left")
    path = folder / EFFECTS
    effects.select(
        "scenario", "table", pl.col("words").alias("row"), "value", "input",
        pl.col("effect").round_sig_figs(4), pl.col("share").round(4),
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
    return (pl.col("sd") > 0) | ~same.fill_null(False)


def _label(keys: dict) -> str:
    return ", ".join("(none)" if v is None else str(v) for v in keys.values())


def _totals(f: Found) -> Table:
    """The one-number results, but for what the runs cost."""
    rows = f.ranges.filter((pl.col("table") == TOTALS) & ~pl.col("row").is_in(list(COST)))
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


def _range_said(f: Found) -> str:
    return f"all {f.runs} runs lie between" if f.runs < FEW else "90 in 100 runs lie between"


def _said(x: float | None, decimals: int, sign: bool = False) -> str:
    if x is None:
        return "-"
    x = round(x, decimals) + 0.0  # no -0
    return f"{x:{'+' if sign and x else ''},.{max(decimals, 0)}f}"


def _numbers_said(r: Mapping, change: bool = False) -> tuple[str, str, str, str]:
    """project, low, middle and high of a row in words: the range to two figures of its width, and the project's own
    value at least to the whole number."""
    all_four = [r[c] for c in ("project", "low", "middle", "high")]
    some = [x for x in all_four if x is not None]
    size = abs(r["high"] - r["low"]) if r["low"] is not None else 0
    most = max(map(abs, some), default=0) or 1
    decimals = 1 - math.floor(math.log10(size)) if size else max(3 - math.floor(math.log10(most)), 0)
    if all(r[c] is None or r[c] == round(r[c]) for c in ("project", "low", "high")):
        decimals = min(decimals, 0)
    own, low, middle, high = (
        _said(x, max(decimals, 0) if i == 0 else decimals, change) for i, x in enumerate(all_four)
    )
    return own, low, middle, high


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
    """fares 64%, costPerMile 27%; a ? after a result that the inputs explain less than half of."""
    if r["explained"] is None:
        return ""
    two = ", ".join(f"{name} {share:.0%}" for name, share, _ in most.get(tuple(r[k] for k in KEYS), [])[:2])
    return (two or "no one input") + (" ?" if r["explained"] < HALF else "")


def _sign_said(r: Mapping) -> str:
    """up in 97 of 100 runs"""
    middle = r["middle"] or 0
    return f"{'up' if middle > 0 else 'down' if middle < 0 else 'no change'} in {r['same_sign']} of {r['runs']} runs"


def lines(found: dict[str, Found], tables: int = 2, rows: int = 6) -> list[str]:
    """The short table that `choicegraph study` prints: the base's totals and its first small tables by one column of
    names (trips by mode), then the changes of each scenario beside the base.

    tables: the small tables shown of the base (one of each scenario); rows: the rows shown of each."""
    if not found:
        return []
    out: list[str] = []
    first = found.get(BASE)
    order = [t.name for t in _summaries(first)] if first is not None else []
    doubtful = False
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
        small = [t for t in _summaries(f) if t.by_name and t.moved(change).height]
        small = sorted(small, key=lambda t: order.index(t.name) if t.name in order else len(order))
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
                doubtful |= by_most.endswith("?")
                label = f"{'' if t.name == TOTALS else '  '}{r['label']}"
                cells.append((label, own, f"{low} and {high}", _sign_said(r) if change else "", by_most))
            if t.name != TOTALS and moved.height > rows:
                cells.append((f"  and {moved.height - rows} more", "", "", "", ""))
        width = [max(len(c[i]) for c in cells) for i in range(5)]
        for c in cells:
            one = [c[0].ljust(width[0]), c[1].rjust(width[1]), *(c[i].ljust(width[i]) for i in (2, 3, 4) if width[i])]
            out.append("   ".join(one).rstrip())
        out += _left_out(f, len(small) - len(shown) + 1, change)
    if any(0 < f.runs < f.needed for f in found.values()):
        n = max(f.needed for f in found.values())
        out.append(
            f"what moves a result takes {n} runs to say with these inputs; there are {max(f.runs for f in found.values())}"
        )
    if doubtful:
        out.append(f"? {DOUBT}")
    return out


DOUBT = "less than half of this comes from the inputs one by one: they act together, or the result bends or jumps"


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
    totals, small = _main(base)
    ran = f"The project {about.get('project', '')} ran once as it is and {base.runs} times with other values of"
    many = f"{len(inputs)} input{'' if len(inputs) == 1 else 's'}"
    body.append(page.text(f"{' '.join(ran.split())} {many}. {_headline(base, totals)}"))
    others = {k.removesuffix(beside("")): f for k, f in found.items() if k.endswith(beside("")) and f.runs}
    body.append(
        page.section(
            "How far the results can move",
            "Each bar is where the drawn runs lie, beside what the project gives as it is.",
            _charts(base, base, totals, small),
        )
    )
    body.append(_movers(base, totals, small, inputs))
    for scenario, f in others.items():
        words = f"The change that {scenario} makes: each run of it less the base's run with the same drawn inputs."
        body.append(page.section(f"{scenario} beside the base", words, _charts(base, f, totals, small)))
    shown = {BASE: base, **{k: f for k, f in found.items() if k != BASE and f.runs}}
    body.append(page.section("Every table", "", _every_table(shown)))
    body.append(page.folded("The inputs and their ranges", _inputs_table(inputs, about)))
    body.append(page.folded("How it was worked out", _how(base)))
    path.write_text(page.whole(name, body), encoding="utf-8")
    return path


def _main(base: Found) -> tuple[pl.DataFrame, Table | None]:
    """The totals that move, the widest range first, and the first small table by one column of names. Totals that
    move alike (trips, and trips per household) are one row, with the names of the others in `alike`."""
    away = (pl.col("low", "high") / pl.col("project")).name.prefix("by_")
    moved = _totals(base).moved().filter(pl.col("project") != 0).with_columns(away)
    moved = moved.with_columns(wide=(pl.col("by_high") - pl.col("by_low")).abs())
    alike = moved.group_by(pl.col("by_low", "by_high").round(7), maintain_order=True)
    moved = alike.agg(pl.exclude("by_low", "by_high").first(), alike=pl.col("label").slice(1))
    small = next((t for t in _summaries(base) if t.by_name and t.moved().height), None)
    return moved.sort("wide", descending=True, maintain_order=True), small


def _headline(base: Found, totals: pl.DataFrame) -> str:
    """The range of the result that moves most, and what moves it, in one sentence."""
    if not totals.height:
        return "No total moved."
    r = totals.row(0, named=True)
    _, low, _, high = _numbers_said(r)
    runs = f"all {base.runs}" if base.runs < FEW else "90 in 100"
    by = _moved_most(base).get(tuple(r[k] for k in KEYS), [])
    mover = (
        f", and {by[0][0]} moves it most ({by[0][1]:.0%} of its ups and downs)" if by and r["explained"] >= HALF else ""
    )
    return f"The total that moves most is {r['label']}: {runs} runs lie between {low} and {high}{mover}."


def _charts(base: Found, f: Found, totals: pl.DataFrame, small: Table | None) -> str:
    """The ranges of the totals and of the small table in f, each in percent of the base's own value."""
    out = _chart(base, f, totals.head(BARS))
    if small is not None:
        out += page.under(small.title) + _chart(base, f, _largest(small))
    return page.spans_legend(f"all {f.runs} runs" if f.runs < FEW else "90 in 100 runs") + out


def _largest(t: Table) -> pl.DataFrame:
    rows = t.moved().filter(pl.col("project") != 0)
    return rows.sort(pl.col("project").abs(), descending=True, maintain_order=True).head(ROWS)


def _chart(base: Found, f: Found, chosen: pl.DataFrame) -> str:
    change = f is not base
    most = _moved_most(f)
    own = chosen.select(
        *KEYS, "label", *(["alike"] if "alike" in chosen.columns else []), whole=pl.col("project").abs()
    )
    rows = []
    for r in own.join(f.ranges, on=KEYS, maintain_order="left").iter_rows(named=True):
        if r["low"] is None or r["project"] is None:
            continue
        said = _numbers_said(r, change)
        less = 0 if change else r["project"]
        low, middle, high, mine = (100 * (r[c] - less) / r["whole"] for c in ("low", "middle", "high", "project"))
        words = [_sign_said(r)] if change else []
        words += [f"moved by {_moved_said(r, most)}"] if r["explained"] is not None else []
        name = ", ".join([r["label"], *(r.get("alike") or [])])
        rows.append(
            page.Span(name, _minus(said[0]), _minus(f"{said[1]} to {said[3]}"), low, middle, high, mine, tuple(words))
        )
    if not rows:
        return page.text("None of the main results moves here.")
    zero = "no change, and a change is in percent of the project's own value" if change else "the project's own value"
    foot = f"In percent; 0 is {zero}."
    if any(r.more and r.more[-1].endswith("?") for r in rows):
        foot += f" ? {DOUBT}."
    return page.spans(rows, "as it is", _range_said(f), foot)


def _minus(said: str) -> str:
    return said.replace("-", "\N{MINUS SIGN}")


def _movers(base: Found, totals: pl.DataFrame, small: Table | None, inputs: Mapping[str, np.ndarray]) -> str:
    """What moves the results that move most: a card each, with a bar for each input."""
    title = "What moves them"
    if not base.effects.height:
        if base.runs >= base.needed:
            return ""  # nothing moved
        few = f"It takes {base.needed} runs to say what moves a result with these inputs; there are {base.runs}."
        return page.section(title, few, "")
    wide = totals.filter(pl.col("wide") >= WIDE * (totals["wide"].max() or 0))  # type: ignore[operator]  # a float
    chosen = list(wide.head(CARDS - 2 if small is not None else CARDS).iter_rows(named=True))
    if small is not None:
        chosen += [{**r, "label": f"{small.title}: {r['label']}"} for r in _largest(small).iter_rows(named=True)]
    drawn = [(r, *_parts(base, r, inputs)) for r in chosen[:CARDS] if r["explained"] is not None]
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
    return page.section(title, words, key + f'<div class="cards">{"".join(cards)}</div>')


def _parts(base: Found, r: Mapping, inputs: Mapping[str, np.ndarray]) -> tuple[list[page.Part], str]:
    """The bar of each input that moves the result r more than chance would, and a note on the others."""
    mine = base.effects.filter(*(pl.col(k) == r[k] for k in KEYS)).sort("share", descending=True, maintain_order=True)
    said = mine.filter(pl.col("share") >= pl.max_horizontal("chance", pl.lit(0.01)))
    said = (said if said.height else mine).head(FEW_INPUTS if said.height else 1)
    rows = []
    for name, effect, share in said.select("input", "effect", "share").iter_rows():
        size = 100 * effect / abs(r["project"])
        among = is_choice(inputs[name])
        kind = "among" if among else "up" if size >= 0 else "down"
        rows.append(
            page.Part(name, page.percent(size).lstrip("+") if among else page.percent(size), f"{share:.0%}", size, kind)
        )
    notes = []
    if mine.height > said.height:
        rest = mine.height - said.height
        less = "moved it less" if said.height == FEW_INPUTS else "hardly moved it"
        notes.append(f"{rest} more input{'s' if rest > 1 else ''} {less}.")
    if r["explained"] < HALF:
        notes.append(f"{DOUBT[0].upper()}{DOUBT[1:]}.")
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
    """How it was worked out, in four sentences."""
    lies = (
        f"A range goes from the lowest to the highest of all {base.runs} runs"
        if base.runs < FEW
        else "A range leaves out the lowest 5 and the highest 5 in 100 runs, so 90 in 100 lie in it"
    )
    return "".join(
        page.text(words)
        for words in (
            "Every run has the project's own households and random numbers, so two runs differ only by the inputs drawn "
            "for them.",
            f"{lies}, and the middle run has as many runs below it as above.",
            "What moves a result is a least squares fit over all runs at once: the result is taken as a sum of one line "
            "or curve for each input, and an input's share is the part of the result's ups and downs that its own line "
            "follows.",
            "When the shares add up to less than half, the result is marked with a ?: the inputs act together, or the "
            "result bends or jumps, and no one input can be said to move it most.",
        )
    )
