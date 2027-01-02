"""choicegraph compare A,B --segment NAME: runs beside one base, for everyone or for a part of the population.

    runs/A/compare/                 the tables of A beside the base, as `choicegraph compare A` writes them, and
      models/<model>.csv            the shares of each model's alternatives, or of its bins, side by side as a summary's
                                    are: of several runs or, with --models, of one
    runs/A/compare/<segment>/       the same tables, of the rows that the segment keeps: summaries/, models/, seeds.csv and
                                    compare.json, which says what the segment is and what it does not reach

The numbers are those of the Results screen (core.compare_results.results_screen), and core.compare_printout prints them. Households that
any of the runs skipped are left out of all of them, so that every column is of the same people.

A study stands in several columns, one for its project as it is and one for each scenario. Its tables have a column
`scenario` for that (empty: the project as it is), and `<value>_low` and `<value>_high` hold the range over its draws. A
scenario's change is from the study's own project or, where it starts from another scenario of the study, from that one:
`beside` in compare.json says which.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from ..errors import SpecError
from .compare import FOLDER, Comparison, clear, read_region, together, totals
from .compare_results.results_screen import SEEDS, STUDY, Beside, Board, View, written
from .compare_results.rows import Column, Shown, ranges_of
from .saved import runs, seeds as seed_runs
from .saved.compare_two_runs import OtherPeople, retyped, side_by_side, types_in_all, value_of
from .saved.results import Results, value_shown, within
from .settings import extends, segments
from .settings.segments import Segment


@dataclass(frozen=True)
class Compared:
    """Several runs beside a base, and where their tables are."""

    view: View
    segment: Segment | None
    each: Mapping[str, Comparison]  # run -> its tables beside the base's; not of a study
    not_narrowed: list[str]  # models and summaries that no filter of the segment reaches
    folders: dict[str, Path] = field(default_factory=dict)  # run -> where its tables were written
    region: Mapping[str, dict] = field(default_factory=dict)  # what no segment reaches, where `each` does not say it


def compare_many(
    board: Board,
    base: str,
    names: Sequence[str],
    segment: str | None = None,
    anyway: bool | Collection[str] = (),
    bases: Mapping[str, str] | None = None,
) -> Compared:
    """These runs beside the base. segment: one of the project's, by name. anyway: the runs to show although they are of
    other people than the base's; True for any. bases: run -> the run that it stands beside instead."""
    asked = named(board, segment)
    over = names if anyway is True else anyway or ()
    view = board.look(base, names, asked.filters if asked else {}, over, bases=bases)
    if not view.beside:
        why = {**{n: str(OtherPeople(w)) for n, w in view.said["refused"].items()}, **view.said["cannot"]}
        raise SpecError(next(iter(why.values())) if len(why) == 1 else _each(why))
    out_of_reach = not_reached(view, asked)
    each = {name: _tables(view, name, b, asked, out_of_reach) for name, b in view.beside.items() if b.run.kind != STUDY}
    return Compared(view, asked, each, out_of_reach)


def named(board: Board, segment: str | None) -> Segment | None:
    """The project's segment of this name."""
    return None if segment is None else segments.one(extends.chain_of(board.root)[0], segment)


def not_reached(view: View, segment: Segment | None) -> list[str]:
    """The models and summaries that no filter of the segment reaches."""
    return [s.panel.name for s in view.shown if segment and not _narrowed(view, s)]


def save(
    board: Board,
    base: str,
    names: Sequence[str],
    segment: str | None = None,
    anyway: bool | Collection[str] = (),
    bases: Mapping[str, str] | None = None,
) -> dict[str, Path]:
    """`compare_many`, with its tables written: run -> the folder they are in."""
    found = compare_many(board, base, names, segment, anyway, bases)
    write(found)
    return found.folders


def region(board: Board, base: str, name: str, anyway: bool = False) -> Comparison:
    """What a run says of the whole region, beside the base: its roads, transit, trips in the matrices and what it cost."""
    _, b = board.pair(base, name, anyway)
    each = {k: Comparison(a, r) for k, (a, r) in enumerate(b.pairs)}
    return _as_one(b, each, [*b.notes, *board.told(b)])


def write(found: Compared) -> None:
    """Write each run's tables to its own folder: runs/NAME/compare, and in it one for the segment."""
    for name, b in found.view.beside.items():
        folder = b.run.folder / FOLDER / (found.segment.name if found.segment else "")
        if name in found.each:
            found.each[name].write(folder)
        else:
            _write_study(found, name, b, folder)
        found.folders[name] = folder


def _each(why: Mapping[str, str]) -> str:
    return "\n  - ".join(["none of the runs can stand beside the base:", *(f"{n}: {s}" for n, s in why.items())])


def _narrowed(view: View, shown: Shown) -> bool:
    """Whether any of the filters reaches a panel."""
    said = view.panels.get(shown.panel.name)
    return said is None or (said["narrowed"] and set(said["not_narrowed_by"]) != set(view.said["filters"]))


# --------------------------------------------------------------------------- the tables of a run
def _tables(view: View, name: str, b: Beside, segment: Segment | None, out_of_reach: Collection[str]) -> Comparison:
    """A run's tables beside the base's: those of each seed, and of several seeds their means and ranges."""
    about = None if segment is None else _about(view, segment, out_of_reach)
    whole = segment is None and not view.without
    each = {k: Comparison(a, r, segment=about) for k, (a, r) in enumerate(b.pairs)}
    for shown in view.shown:
        s = shown.panel
        column = next((c for c in shown.columns if c.name == name), None)
        if s.name in out_of_reach:
            continue
        if whole and s.step is None:  # no row is left out, so they are as the runs wrote them
            pairs = [(written(c.base.folder, s), written(c.scenario.folder, s)) for c in each.values()]
        else:
            tables = column.pairs if column else [(None, None)] * len(each)
            pairs = [(None if a is None else a.frame, None if b is None else b.frame) for a, b in tables]
        types = types_in_all(df for pair in pairs for df in pair if df is not None)  # of every seed, for their mean
        for c, (was, now) in zip(each.values(), pairs, strict=True):
            c.kinds[s.name], c.within[s.name] = s.summary.kind, within(s.summary)
            c.values[s.name] = None if s.summary.kind == "python" else (s.summary.stat or "share")
            if was is not None and now is not None:
                was, now = retyped(was, types), retyped(now, types)
                zero = s.summary.kind != "python"
                table = side_by_side(was, now, shown.keys, zero=zero, within=c.within[s.name])
                (c.summaries if s.step is None else c.models)[s.name] = table
            elif s.step is None and (shown.base or column):
                c.only_one.append(s.name)
    out = _as_one(b, each, view.notes.get(name, []))
    out.range = next(c["range"] for c in view.said["columns"] if c["name"] == name)
    for shown in view.shown if len(b.pairs) < seed_runs.FEWEST else ():
        column = next((c for c in shown.columns if c.name == name), None)
        its = out.summaries if shown.panel.step is None else out.models
        if column is not None and shown.panel.name in its:
            its[shown.panel.name] = _with_ranges(its[shown.panel.name], shown, column)
    return out


def _with_ranges(table: pl.DataFrame, shown: Shown, column: Column) -> pl.DataFrame:
    """A table of a run without enough seeds, with the range of chance that its households give the value that the screen
    shows (core.result_tables.chance_margin) after its change; as it is where they give none."""
    ranges = ranges_of(shown, column)
    if ranges["low"].is_null().all() or not shown.keys and table.height != ranges.height:
        return table
    value = value_of(table, shown.panel.summary.stat)
    low, high = f"{value}_low", f"{value}_high"
    ranges = ranges.rename({"low": low, "high": high})
    columns = [c for c in table.columns if c not in (low, high)]
    table = table.select(columns)
    if shown.keys:
        types = types_in_all([table.select(shown.keys), ranges.select(shown.keys)])
        table = retyped(table, types).join(
            retyped(ranges, types), on=shown.keys, how="left", nulls_equal=True, maintain_order="left"
        )
    else:
        table = pl.concat([table, ranges.select(low, high)], how="horizontal")
    at = columns.index(f"{value}_change") + 1
    return table.select(*columns[:at], low, high, *columns[at:])


def _as_one(b: Beside, each: Mapping[int, Comparison], told: Sequence[str]) -> Comparison:
    """The comparison of a run, from those of its seeds: with what they say of the region, and their means and ranges."""
    for c in each.values():
        c.told = list(told)
        c.left_out = {side.name: len(side.skipped()) for side in (c.base, c.scenario)}
        if c.segment is None:
            read_region(c)
        c.totals = totals(c)
    if not (b.base.kind == b.run.kind == SEEDS):
        return each[0]
    first, last = (Results(run.folder, {"name": run.name}) for run in (b.base, b.run))
    seeds = [int(r.meta.get("seed") or 0) for _, r in b.pairs]
    out = together(first, last, dict(zip(seeds, each.values(), strict=True)), list(told))
    out.left_out = {n: sum(c.left_out[n] for c in each.values()) for n in each[0].left_out}
    return out


def _about(view: View, segment: Segment, out_of_reach: Collection[str]) -> dict:
    """What compare.json says of the segment."""
    return {
        "name": segment.name,
        "description": segment.description,
        "filters": segment.filters,
        "kept": {level["table"]: [level["kept"], level["rows"]] for level in view.said["levels"]},
        "not_narrowed": list(out_of_reach),
    }


def study_tables(found: Compared, name: str) -> dict[str, dict[str, pl.DataFrame]]:
    """The tables of a study, under "summaries" and "models": every side's rows in one table, by the scenario it ran."""
    sides = [c for c in found.view.said["columns"] if c["run"] == name]
    out: dict[str, dict[str, pl.DataFrame]] = {"summaries": {}, "models": {}}
    for shown in found.view.shown:
        if shown.panel.name in found.not_narrowed:
            continue
        columns = {c.name: c for c in shown.columns}
        there = [(s["scenario"] or "", columns[s["name"]]) for s in sides if s["name"] in columns]
        tables = [_of_side(shown, scenario, c) for scenario, c in there if c.pairs[0][0] is not None]
        if tables:
            kind = "summaries" if shown.panel.step is None else "models"
            out[kind][shown.panel.name] = pl.concat(tables, how="diagonal_relaxed")
    return out


def _write_study(found: Compared, name: str, b: Beside, folder: Path) -> None:
    """Write `study_tables`, and compare.json."""
    sides = [c for c in found.view.said["columns"] if c["run"] == name]
    clear(folder)
    for kind, tables in study_tables(found, name).items():
        for table, df in tables.items():
            (folder / kind).mkdir(parents=True, exist_ok=True)
            df.write_csv(folder / kind / f"{table}.csv")
    folder.mkdir(parents=True, exist_ok=True)
    of = {s["name"]: s["scenario"] or "" for s in sides}
    about = {
        "base": runs.relative_to(b.pairs[0][0].folder, b.run.folder.parent),
        "study": runs.relative_to(b.run.folder, b.run.folder.parent),
        "draws": {s["scenario"] or "": s["n"] for s in sides},
        "beside": {s["scenario"]: of.get(s["beside"], "") for s in sides if s["scenario"]},  # "": the project as it is
        "told_differently": found.view.notes.get(name, []),
        **({"segment": _about(found.view, found.segment, found.not_narrowed)} if found.segment else {}),
    }
    (folder / "compare.json").write_text(json.dumps(about, indent=1), encoding="utf-8")


def _of_side(shown: Shown, scenario: str, column: Column) -> pl.DataFrame:
    """One side of a study beside what its change is from, with the range of the value that the screen shows."""
    was, now = column.pairs[0]
    assert was is not None and now is not None
    s = shown.panel.summary
    table = side_by_side(was.frame, now.frame, shown.keys, zero=s.kind != "python", within=within(s))
    numbers = [c for c in now.frame.columns if c not in shown.keys and now.frame[c].dtype.is_numeric()]
    if column.ranges is not None and numbers:
        value = value_shown(numbers, s.stat)
        low, high = pl.col("low"), pl.col("high")
        if not column.of_change:  # of the value: the base has one value, so the change moves as far as the value does
            low, high = low - pl.col(f"{value}_base"), high - pl.col(f"{value}_base")
        ranges = column.ranges.select(*shown.keys, "low", "high", "moved_by")
        if shown.keys:
            table = table.join(ranges, on=shown.keys, how="left", nulls_equal=True, maintain_order="left")
        else:
            table = pl.concat([table, ranges], how="horizontal")
        table = table.with_columns(low.alias(f"{value}_low"), high.alias(f"{value}_high")).drop("low", "high")
    return table.select(pl.lit(scenario).alias("scenario"), pl.all())
