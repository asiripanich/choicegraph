"""The results of a study in its folder and in words: the files of ranges/, effects.csv, and the page.

core.saved.study_ranges works out how far each result of a project can move, and which input moves it most. `write` and
`report` leave in the study's folder:

    ranges/totals.csv      one row for each scenario and total: the project's own value, low, middle and high, mean and
                           sd of the drawn runs, the input that moves it most, that input's share, the share that all
                           inputs explain, and the drawn runs that have the row
    ranges/<summary>.csv   the same for each row of a summary: its group columns, then value (count, share, sum ...)
    effects.csv            scenario, table, row, value, input, effect, share, chance: every input's part in every result
    report.html            the main results as a page

`lines` are what `choicegraph study` prints of them.
"""

from __future__ import annotations

import json
import math
import shutil
from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

import numpy as np
import polars as pl

from ..machine.files import insist
from . import study_page as page
from .reporting.colour import bare, mark
from .saved.results import MANY, MEMORY, SECONDS, SKIPPED, value_shown
from .saved.study_ranges import (
    BASE,
    FEW,
    HALF,
    KEYS,
    NAMED,
    ORDER,
    SAME,
    TOTAL,
    TOTALS,
    Found,
    is_choice,
    parted,
)
from .settings.studies import ESTIMATED

RANGES, EFFECTS, REPORT = "ranges", "effects.csv", "report.html"
PASSES = "loop passes: "
COST = pl.col("row").is_in([SECONDS, MEMORY, SKIPPED]) | pl.col("row").str.starts_with(PASSES)  # not results


# --------------------------------------------------------------------------- the files
def write(found: dict[str, Found], folder: Path) -> list[Path]:
    """Write ranges/ and effects.csv to the study's folder (what was there goes first), and say what was written.
    found: "base", each scenario's name, and `beside` for its changes; these are the column `scenario`."""
    where = folder / RANGES
    if where.exists():
        insist(lambda: shutil.rmtree(where), where)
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
    """The tables by one column of names in which something moves, those of `order` first and in that order. Of a scenario the
    tables of shares come by how much it changes them."""
    small = [t for t in _summaries(f) if t.by_name and t.moved(change).height]

    def place(t: Table) -> tuple[float, int]:
        moved = float(t.rows["middle"].abs().sum() or 0) if change and t.value == "share" else 0.0
        return -moved, order.index(t.name) if t.name in order else len(order)

    return sorted(small, key=place)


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
    names (trips by mode), then the changes of each scenario beside what it starts from, with marks (core.reporting.colour):
    green where nearly every run has more of it, red where they have less, dim where they do not agree.

    tables: the small tables shown of the base (one of each scenario); rows: the rows shown of each."""
    if not found:
        return []
    out: list[str] = []
    order = [t.name for t in _summaries(found[BASE])] if BASE in found else []
    doubt = ""
    for name, f in found.items():
        scenario, before = parted(name)
        change = before is not None
        if name != BASE and not change:
            continue  # a scenario's own ranges are in the files; what is printed is its change
        if out:
            out.append("")
        if change:
            out.append(mark("strong", f"{scenario} beside {called(before)}, same draws"))
            out += [mark("quiet", f.note)] if f.note else []
        if not f.runs:
            out.append(mark("care", "no drawn run has finished yet"))
            continue
        most = _moved_most(f)
        small = _small(f, change, order)
        shown = [_totals(f), *small[: 1 if change else tables]]
        heads = ("", "project", _range_said(f), "", "moved most by" if f.effects.height else "")
        cells = [tuple(mark("quiet", head) for head in heads)]
        for t in shown:
            moved = t.moved(change)
            if t.name != TOTALS:
                cells.append((mark("strong", t.title), "", "", "", ""))
                by = pl.col("middle" if change else "project").abs().fill_null(0)
                moved = moved.sort(by, descending=True, maintain_order=True)
            for r in moved.head(rows if t.name != TOTALS else moved.height).iter_rows(named=True):
                own, low, _, high = _numbers_said(r, change)
                by_most = _moved_said(r, most)
                doubt = doubt or (_doubt(f) if by_most.endswith("?") else "")
                label = f"{'' if t.name == TOTALS else '  '}{r['label']}"
                between = f"{low} and {high}"
                if change:  # which way it goes, when most runs agree
                    way = "more" if (r["low"] or 0) > 0 else "less" if (r["high"] or 0) < 0 else "quiet"
                    between = mark(way, between)
                cells.append((label, own, between, _sign_said(r) if change else "", by_most))
            if t.name != TOTALS and moved.height > rows:
                cells.append((mark("quiet", f"  and {moved.height - rows} more"), "", "", "", ""))
        out += _in_columns(cells) if len(cells) > 1 else []
        out += [mark("quiet", line) for line in _left_out(f, len(small) - len(shown) + 1, change)]
        if not change and _skipped_said(f):
            out.append(mark("care", _skipped_said(f)))
    few = [(f.runs, f.needed, parted(name)[0]) for name, f in found.items() if 0 < f.runs < f.needed]
    if few:
        there, needed, name = min(few)
        of = "" if name == BASE else f" of {name}"
        out.append(f"what moves a result takes {needed} runs to say with these inputs; there are {there}{of}")
    if doubt:
        out.append(mark("quiet", f"? {doubt}"))
    return out


def called(scenario: str | None) -> str:
    """What the project as it is, or a scenario, is called beside another."""
    return "the base" if scenario in (BASE, None) else str(scenario)


def _in_columns(cells: Sequence[tuple[str, ...]]) -> list[str]:
    """Rows of text as lines, each column as wide on the screen as its widest text; the numbers (the second) to the
    right, and a column with nothing in it left out."""
    from rich.cells import cell_len  # here, so that `import choicegraph` doesn't load rich

    wide = [max(cell_len(bare(c[i])) for c in cells) for i in range(len(cells[0]))]
    out = []
    for c in cells:
        space = [" " * (w - cell_len(bare(x))) for x, w in zip(c, wide, strict=True)]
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
    body.append(
        page.section(
            "How far the results can move",
            "Each bar is where the drawn runs lie, beside what the project gives as it is.",
            _charts(base, base, order),
        )
    )
    body.append(_movers(base, totals, small, title, inputs))
    for each, f in found.items():
        scenario, before = parted(each)
        if before is not None and f.runs:
            other = called(before)
            words = f"The change that {scenario} makes: each run of it less {other}'s run with the same drawn inputs."
            words += f" {f.note}." if f.note else ""
            body.append(page.section(f"{scenario} beside {other}", words, _charts(found[before], f, order, before)))
    shown = {BASE: base, **{k: f for k, f in found.items() if k != BASE and f.runs}}
    body.append(page.section("Every table", "", _every_table(shown)))
    body.append(page.folded("The inputs and their ranges", _inputs_table(inputs, about)))
    body.append(page.folded("How it was worked out", _how(base, inputs)))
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


def _charts(base: Found, f: Found, order: list[str], name: str = BASE) -> str:
    """The ranges of the totals and of the small table in f, each in percent of the base's own value. name: the base's, among the
    results."""
    totals, small, title = _main(base, f, order)
    out = _chart(f, totals.head(BARS), f is not base, name)
    if small.height:
        out += page.under(title) + _chart(f, small, f is not base, name)
    return page.spans_legend(f"all {f.runs} runs" if f.runs < FEW else "90 in 100 runs") + out


def _chart(f: Found, chosen: pl.DataFrame, change: bool, base: str) -> str:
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
    of = "the project" if base == BASE else base
    foot = f"In percent; 0 is {'no change, and a change is in percent of ' if change else ''}{of}'s own value."
    if any(r.low is None for r in rows):
        foot += f" A result without a bar is 0 in {of}, so it has no percent."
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
        *(
            [('<rect class="among" y="2" width="18" height="8" rx="3"/>', "up or down with the draw")]
            if ESTIMATED in inputs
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
        among = name == ESTIMATED or is_choice(inputs[name])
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
        most, change = _moved_most(f), parted(name)[1] is not None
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
        if name == ESTIMATED:
            said = "all of them anew in every run"
        elif is_choice(x):
            names, runs = np.unique(x.astype(str), return_counts=True)
            said = ", ".join(f"{n} in {k} runs" for n, k in zip(names, runs, strict=True))
        else:
            low, middle, high = float(x.min()), float(np.median(x)), float(x.max())
            decimals = 2 - math.floor(math.log10((high - low) or abs(high) or 1))
            said = _minus(f"{_said(low, decimals)} to {_said(high, decimals)}, middle {_said(middle, decimals)}")
            mine = _minus(_said(float(mine), decimals)) if isinstance(mine, int | float) else mine
        rows.append([name, varies.get(name, ""), str(mine), said])
    return page.table(["input", "varies", "as it is", "drawn"], rows, words=(0, 1, 2, 3))


_ESTIMATED_SAID = (
    "The estimated coefficients are drawn together, as the survey tells them: from the errors of their fit and from how "
    "each goes with the others. They are too many to follow one by one, so their share is what the other inputs do not "
    "follow. The range says nothing of whether the form of the models is right."
)


def _how(base: Found, names: Container[str]) -> str:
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
            "Every draw has the same households and random numbers, so its runs differ by the inputs drawn for them."
            f"{settled if loops else ''}",
            f"{lies}, and the middle run has as many runs below it as above.",
            "What moves a result is a least squares fit over all runs at once: the result is taken as a sum of one line "
            "or curve for each input, and an input's share is the part of the result's ups and downs that its own line "
            "follows. An input is named when that is more than an input that does nothing would get by chance.",
            "When the inputs together follow less than half, beyond what chance gives, the result is marked with a ?: "
            "they act together, or the result bends or jumps, and no one input can be said to move it most.",
            *([_ESTIMATED_SAID] if ESTIMATED in names else []),
        )
    )
