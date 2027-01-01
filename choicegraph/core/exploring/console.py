"""The tables of a look, of what may move and of what is known elsewhere, as lines for the console."""

from __future__ import annotations

from collections.abc import Sequence

import polars as pl

from ..reporting.colour import mark

MOST = 12  # columns or rows of a list


def _table(rows: Sequence[Sequence[str]], left: int = 1) -> list[str]:
    """Rows in columns, the first of them the head. left: how many columns are words, and the others numbers."""
    width = [max(len(r[k]) for r in rows) for k in range(len(rows[0]))]
    return [
        "  ".join(c.ljust(w) if k < left else c.rjust(w) for k, (c, w) in enumerate(zip(r, width))).rstrip()
        for r in rows
    ]


def _share(x: float | None) -> str:
    return "" if x is None else f"{100 * x:.1f}%"


def _points(x: float | None) -> str:
    return "" if x is None else f"{100 * x:+.1f}"


def _number(x: float | None) -> str:
    return "" if x is None else f"{x:,.4g}"


def _more(n: int, most: int, what: str) -> list[str]:
    return [f"and {n - most} more {what}"] if n > most else []


def misses(table: pl.DataFrame, most: int = MOST) -> list[str]:
    """Looking.misses: by which columns the model is furthest from the survey."""
    rows: list[tuple[str, ...]] = [("by", "off by", "where most", "", "survey", "model")]
    for r in table.head(most).iter_rows(named=True):
        rows.append(
            (
                r["by"],
                _points(r["misfit"]).lstrip("+"),
                r["group"],
                r["choice"],
                _share(r["observed"]),
                _share(r["model"]),
            )
        )
    width = [max(len(r[k]) for r in rows) for k in range(6)]
    out = [
        "  ".join(c.rjust(w) if k in (1, 4, 5) else c.ljust(w) for k, (c, w) in enumerate(zip(r, width))).rstrip()
        for r in rows
    ]
    return [
        *out,
        *_more(table.height, most, "columns"),
        "off by: percentage points, over all the groups and beyond chance",
    ]


def look(table: pl.DataFrame, by: str | None, few: int = 20) -> list[str]:
    """Look.table: a row for each group and choice that `few` people or more made."""
    told = table.filter(pl.col("chose") >= few)
    rows: list[tuple[str, ...]] = [(by or "", "chosen", "people", "survey", "give or take", "model", "gap", "")]
    last = None
    for r in told.iter_rows(named=True):
        group = "" if r["group"] == last else r["group"]
        last = r["group"]
        sure = {None: "", True: "clear", False: "may be chance"}[r["clear"]]
        rows.append(
            (
                group,
                r["choice"],
                f"{r['chose']:,}",
                _share(r["observed"]),
                _points(r["error"]).lstrip("+"),
                _share(r["model"]),
            )
            + (_points(r["gap"]), sure)
        )
    left = table.height - told.height
    out = _table([r[:-1] for r in rows], 2)
    out = [f"{line.ljust(max(map(len, out)))}  {r[-1]}".rstrip() for line, r in zip(out, rows)]
    return [*out, *([f"left out, as fewer than {few} people chose them: {left}"] if left else [])]


def targets(table: pl.DataFrame, most: int = MOST) -> list[str]:
    """agreeing.targets, the row that is furthest off first."""
    aims = table.filter("objective").sort("off", descending=True, nulls_last=True)
    rows: list[tuple[str, ...]] = [("target", "", "aim", "give or take", "model", "off")]
    for r in aims.head(most).iter_rows(named=True):
        off = "" if r["off"] is None else f"{r['off']:.1f}x"
        rows.append((r["target"], r["row"], *(_number(r[k]) for k in ("aim", "tolerance", "model")), off))
    met = aims.filter(pl.col("off") <= 1).height
    said = f"{met} of {aims.height} rows are met by the saved run; off: how many times its tolerance a row is away"
    return [
        *_table(rows, 2),
        *_more(aims.height, most, "rows"),
        said if aims["model"].count() else "there is no saved run yet",
    ]


def moves(table: pl.DataFrame) -> list[str]:
    """agreeing.moves: each shift, and how far it may go."""
    rows: list[tuple[str, ...]] = [("may move", "kind", "values", "now", "down", "up", "worth up to")]
    for r in table.iter_rows(named=True):
        now = (
            _number(r["lowest"])
            if r["lowest"] == r["highest"]
            else f"{_number(r['lowest'])} to {_number(r['highest'])}"
        )
        worth = "" if r["minutes"] is None else f"{r['minutes']:,.0f} minutes"
        rows.append((r["shift"], r["kind"], str(r["values"]), now, _number(r["down"]), _number(r["up"]), worth))
    return _table(rows, 2)


def coefficients(table: pl.DataFrame) -> list[str]:
    rows: list[tuple[str, ...]] = [("coefficient", "kind", "values", "lowest", "highest", "in minutes", "usual")]
    for r in table.iter_rows(named=True):
        low, high = r["minutes_lowest"], r["minutes_highest"]
        worth = "" if low is None else f"{low:,.3g}" if low == high else f"{low:,.3g} to {high:,.3g}"
        rows.append(
            (
                r["coefficient"],
                r["kind"],
                str(r["values"]),
                _number(r["lowest"]),
                _number(r["highest"]),
                worth,
                r["elsewhere"] or "",
            )
        )
    return _table(rows, 2)


def ideas(table: pl.DataFrame) -> list[str]:
    """agreeing.ideas: what is said, under what it is, each with the place it is from, and where the documents are."""
    out: list[str] = []
    titles = list(
        table.select("link", pl.col("source").str.splitn(",", 2).struct.field("field_0"))
        .unique(maintain_order=True)
        .iter_rows()
    )
    for (about,), part in table.group_by(["about"], maintain_order=True):
        out.append(mark("strong", f"{about}:"))
        for says, source in part.select("says", "source").iter_rows():
            out.append(f"  - {says} " + mark("quiet", f"[{source}]"))
    return [*out, mark("strong", "sources:"), *(f"  - {title}: {link}" for link, title in titles)]
