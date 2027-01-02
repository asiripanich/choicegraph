"""What a study of many runs (`choicegraph study`) shows on the dashboard: its project as it is, and each of its scenarios, with
the range of every table over the drawn runs and the input that moves each row most.

    sides(folder, {})                                   for everyone
    sides(folder, {"households": "income < 50000"})     for a segment that its runs worked out as they ended

A drawn run keeps no rows (keep: results), so its tables are those it left (core.result_tables.results_only_runs). Which segment a run has
is asked by its filters and never by its name: a table is of these filters, or it is not there. A study that says keep:
runs answers any filter, from the rows of its runs. A study made before runs left their tables has the project's
summaries for everyone, and no tables of models.

The ranges, and what moves a row, are those of `ranges/` in the study's folder (core.saved.study_ranges). They are worked out
the first time they are asked for and kept in `result_tables/`, until a run of the study is made or made again.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import polars as pl

from ...errors import SpecError
from ..result_tables import results_only_runs
from ..result_tables.index import Table
from ..result_tables.tables_shown import Panel, panels
from ..saved import runs as saved_runs, study_runs
from ..saved.results import groups_of, key_columns, value_shown, within, zero_where_missing
from ..saved.study_ranges import ROW, SUMS, TOTALS, WHOLE, Found, Grid, changes, ranges
from ..settings import segments
from ..settings.project_settings import ProjectDecl
from ..settings.studies import BASE
from ..world.run_folder_layout import Layout
from .run_to_count import opened

FOLDER = "panels"  # in a study's folder: the sides worked out so far, a file for each set of filters
FORM = 4  # of these files: one written in another form is worked out again
HELD = 20  # files kept there: a study whose runs keep their rows answers any filter, and many are tried once
GROUPS = "groups"  # tour_mode_choice/groups: the shares of a model's nests


class NeedsSaving(SpecError):
    """The runs of the study have no tables for these filters."""


@dataclass(frozen=True)
class Side:
    """One column of the dashboard: the project of a study as it is, or one of its scenarios."""

    name: str  # "fares_and_fuel" (the project as it is), or "fares_and_fuel: free_transit" for a scenario of it
    scenario: str | None
    draws: int  # how many drawn runs are behind the ranges
    # panel -> its table in the run without draws. A panel with nests also has `<panel>/groups`: group, count, share
    tables: dict[str, Table]
    # panel (also `<panel>/groups`) -> its key columns, then `low`, `high` (the 5th and 95th percentile) and `moved_by` (the
    # input that moves the row most, null for none), of the panel's shown value (results.value_shown). For the project
    # they are those of the value; for a scenario those of its change from what it stands beside, taken draw by draw
    ranges: dict[str, pl.DataFrame] = field(default_factory=dict)
    # of a scenario, the ranges of the value itself, without `moved_by`; those of the project are `ranges`
    of_value: dict[str, pl.DataFrame] = field(default_factory=dict)
    note: str = ""  # what a reader should know: tables that are missing, draws that do not have the segment
    beside: str | None = None  # the scenario its changes are from, where it starts from one that the study runs too


def sides(folder: str | Path, filters: dict[str, str]) -> list[Side]:
    """The study in `folder` under these filters: the project as it is first, then each scenario. NeedsSaving when its runs
    have no tables for them."""
    folder = Path(folder)
    if not study_runs.is_study(folder):
        raise SpecError(f"{folder} is not a study")
    meta = study_runs.read(folder)
    of = [folder.name, saved_runs.version(), meta.get("started")]  # a study that was copied, or an older choicegraph
    runs_ = {n: meta["runs"][n] for n in study_runs.finished(meta)}
    state = _digest([FORM, *of, runs_, meta.get("wanted"), meta.get("starts_from")])
    file = folder / FOLDER / f"{_digest(sorted(filters.items()))}-{state}.parquet"
    with contextlib.suppress(OSError, pl.exceptions.PolarsError):  # not there, or not whole
        out, no_skims = _read(file)
        if not no_skims or no_skims == opened(study_runs.run_folder(folder, study_runs.FIRST)).no_skims:
            with contextlib.suppress(OSError):
                os.utime(file)  # it was of use, so it stays
            return out
    out, no_skims = _worked_out(folder, meta, filters)
    with contextlib.suppress(OSError, pl.exceptions.PolarsError):  # a folder that cannot be written to only costs time
        _write(file, out, no_skims)
        _tidy(file.parent, state)
    return out


def _digest(what: object) -> str:
    return hashlib.sha256(json.dumps(what).encode()).hexdigest()[:16]


def segments_of(folder: str | Path, meta: dict | None = None) -> list[dict]:
    """The segments that the runs of a study left tables for: name, filters, and runs, how many of them did. A name whose
    filters changed while the study went on is there for each of its meanings. meta: its study.json."""
    out: list[dict] = []
    for run in study_runs.finished(meta or study_runs.read(folder)):
        for name, filters in results_only_runs.filters_of(study_runs.run_folder(folder, run)).items():
            known = next((s for s in out if s["name"] == name and segments.same(s["filters"], filters)), None)
            if known is None:
                out.append({"name": name, "filters": filters, "runs": 1})
            else:
                known["runs"] += 1
    return out


# --------------------------------------------------------------------------- the runs' tables
Tables = dict[str, Table]  # panel -> table, of one run
Run = tuple[str, int]  # its scenario and its draw
RUN = "__run"


@dataclass(frozen=True)
class _Piece:
    """One panel in several runs at once: a study has hundreds, and each is a few rows."""

    runs: list[int]  # the runs that have it, by their places in the list of runs
    frame: pl.DataFrame  # its rows in all of them; RUN says whose


Pieces = dict[str, list[_Piece]]  # panel -> its pieces


def _worked_out(folder: Path, meta: dict, filters: dict[str, str]) -> tuple[list[Side], str]:
    """The sides, and why tables that read skims are missing in them (Index.no_skims)."""
    by = study_runs.by_draw(meta)
    order = _order(folder, by)
    own, pieces, there, no_skims = _tables(folder, [by[s][k] for s, k in order], [not k for _, k in order], filters)
    draws = {s: {k for i, (of, k) in enumerate(order) if of == s and k and i in there} for s in by}
    first = {order[i][0]: tables for i, tables in own.items()}
    wanted = sum(k > 0 for k in by[BASE])
    if (wanted and not draws[BASE]) or BASE not in first:
        raise NeedsSaving(_needs_saving(folder, meta, filters))

    shown = _shown(study_runs.run_folder(folder, study_runs.FIRST))
    for name in [n for n, p in shown.items() if p.groups]:
        for tables in first.values():
            if name in tables:
                tables[f"{name}/{GROUPS}"] = by_nest(shown[name], tables[name])
        if name in pieces:
            nests = [replace(piece, frame=_nests(shown[name], piece.frame, [RUN])) for piece in pieces[name]]
            pieces[f"{name}/{GROUPS}"] = nests
    by_name = {k: p for name, p in shown.items() for k in (name, f"{name}/{GROUPS}")}
    drawn = {name: {order[i][0] for piece in its for i in piece.runs if order[i][1]} for name, its in pieces.items()}
    first = {
        scenario: {
            name: table
            for name, table in tables.items()
            if name in by_name and (not draws[scenario] or scenario in drawn.get(name, ()) or table.why)
        }
        for scenario, tables in first.items()
    }
    base = {s: study_runs.base_of(meta.get("starts_from") or {}, s, first) for s in first}
    found, of_value = _ranges(first, base, pieces, order, by_name, inputs_of(folder))
    notes = []
    if len(draws[BASE]) < wanted:
        notes.append(
            f"{len(draws[BASE])} of its {wanted} draws were made with this segment, and the ranges are of these"
        )
    if gone := [s for s in by if s not in first]:
        notes.append(f"{', '.join(gone)}: no tables without draws for these filters")
    if any(_from_before(study_runs.run_folder(folder, name)) for name in by[BASE].values()):
        again = _again(folder, meta)
        notes.append(f"tables of models are missing, as its runs did not keep them; {again} makes runs that do")
    if no_skims:
        notes.append(no_skims)
    out = [
        Side(
            folder.name if scenario == BASE else f"{folder.name}: {scenario}",
            None if scenario == BASE else scenario,
            len(draws[scenario] & draws[base[scenario]]),
            tables,
            {name: df for name, df in found[scenario].items() if name in tables},
            {name: df for name, df in of_value[scenario].items() if name in tables},
            "; ".join(notes),
            None if base[scenario] == BASE else base[scenario],
        )
        for scenario, tables in first.items()
    ]
    return out, no_skims


def _order(folder: Path, by: Mapping[str, Mapping[int, str]]) -> list[Run]:
    """The runs of a study, those of the project first, each scenario's by their draws."""
    if 0 not in by[BASE]:
        raise SpecError(f"{folder.name}: its run of the project as it is has not finished, so there is nothing to show")
    return [(scenario, k) for scenario, names in by.items() for k in sorted(names)]


def _tables(
    folder: Path, names: Sequence[str], whole: Sequence[bool], filters: dict[str, str]
) -> tuple[dict[int, Tables], Pieces, set[int], str]:
    """The tables of the runs with these names, of those that have them: counted from its rows when a run keeps them, else
    those it left when it ended. They are the tables of the runs that are asked for `whole`, the pieces of every run,
    which runs have them, and why those that read skims are missing. A run is called by its place in the names."""
    own: dict[int, Tables] = {}
    pieces: Pieces = {}
    there: set[int] = set()
    have: dict[int, results_only_runs.Found] = {}
    before: dict[int, Path] = {}  # made before a run left its tables: it has its numbers
    no_skims = ""
    for i, name in enumerate(names):
        run = study_runs.run_folder(folder, name)
        if Layout(run).world.is_dir():
            index = opened(run)
            tables, no_skims = index.tables(index.masks(filters)), no_skims or index.no_skims
            for panel, table in tables.items():
                if table.why:
                    continue
                piece = _Piece([i], table.frame.with_columns(pl.lit(i, pl.Int64).alias(RUN)))
                pieces.setdefault(panel, []).append(piece)
            there.add(i)
            if whole[i]:
                own[i] = tables
        elif results_only_runs.left(run):
            if (left := results_only_runs.found(run, filters)) is not None:
                have[i] = left
        elif not filters and study_runs.has_numbers(run):
            before[i] = run / study_runs.NUMBERS
    own |= {i: found.tables() for i, found in have.items() if whole[i]}
    for more in (_together(have), _from_numbers(before)):
        for panel, its in more.items():
            pieces.setdefault(panel, []).extend(its)
    for i in before:
        if whole[i]:
            of = {
                n: piece.frame.filter(pl.col(RUN) == i).drop(RUN)
                for n, (piece,) in _from_numbers({i: before[i]}).items()
            }
            own[i] = {name: Table(frame) for name, frame in of.items()}
    return own, pieces, {*there, *have, *before}, no_skims


def _from_before(run: Path) -> bool:
    """Whether a run has neither its rows nor the tables it would leave today."""
    return not Layout(run).world.is_dir() and not results_only_runs.left(run)


def _together(runs: Mapping[int, results_only_runs.Found]) -> Pieces:
    """The tables that runs left, those of a panel put together: the files that have the same columns are read as one."""
    out: Pieces = {}
    alike: dict[tuple, list[int]] = {}
    for i, found in runs.items():
        alike.setdefault(tuple(c.dtype for c in found.columns), []).append(i)
    for its in alike.values():
        parts: list[pl.DataFrame] = []
        places: dict[tuple, list[tuple[int, int, int]]] = {}
        start = 0  # of the run's rows, among those of all of them
        for i in its:
            mine = runs[i].places
            first = min((p.at for p in mine.values()), default=0)
            last = max((p.at + p.height for p in mine.values()), default=0)
            parts.append(pl.DataFrame([c.slice(first, last - first) for c in runs[i].columns]))
            for panel, p in mine.items():
                places.setdefault((panel, *p.columns.items()), []).append((i, start + p.at - first, p.height))
            start += last - first
        body = pl.concat(parts, rechunk=True)
        for (panel, *columns), each in places.items():
            rows = np.concatenate([np.arange(at, at + height) for _, at, height in each])
            whose = np.repeat([i for i, _, _ in each], [height for _, _, height in each])
            its_own = [body.to_series(k).gather(rows).alias(c) for c, k in columns]
            out.setdefault(panel, []).append(
                _Piece([i for i, _, _ in each], pl.DataFrame([*its_own, pl.Series(RUN, whose)]))
            )
    return out


def _from_numbers(files: Mapping[int, Path]) -> Pieces:
    """The summaries of runs, for everyone, from the numbers that a study read of them (core.saved.study_ranges.numbers)."""
    out: Pieces = {}
    if not files:
        return out
    each = [pl.scan_parquet(path).select(pl.lit(i, pl.Int64).alias(RUN), pl.all()) for i, path in files.items()]
    for (table,), long in pl.concat(each).collect().partition_by("table", as_dict=True, include_key=False).items():
        if table in (TOTALS, "roads", "transit"):  # no summaries
            continue
        wide = long.pivot("value", index=[RUN, ROW], values="number", maintain_order=True)
        rows = wide[ROW].unique(maintain_order=True)
        names = pl.DataFrame([json.loads(r) for r in rows], infer_schema_length=None, strict=False)
        names = names.drop(ROW, strict=False).cast({c: pl.Float64 for c in ("lo", "hi") if c in names.columns})
        wide = wide.join(names.with_columns(rows), on=ROW, how="left", maintain_order="left").drop(ROW)
        frame = wide.select(*names.columns, pl.exclude(names.columns))
        out[str(table)] = [_Piece(wide[RUN].unique().to_list(), frame)]
    return out


def _shown(run: Path) -> dict[str, Panel]:
    """The panels of a run, from what its config/ declares."""
    meta = saved_runs.read(run)
    decl = ProjectDecl.load(saved_runs.project_of(run, meta), run / saved_runs.CONFIG, flow=meta.get("flow"))
    return panels(decl.declarations(meta["packages"]), meta["packages"]).shown


def by_nest(panel: Panel, table: Table) -> Table:
    """A model's table added up by the nests of its alternatives: group, count and share. An alternative in no nest is
    not among them, and counts in the whole that the shares are of."""
    return Table(_nests(panel, table.frame, []), table.rows, table.narrowed)


def _nests(panel: Panel, frame: pl.DataFrame, by: list[str]) -> pl.DataFrame:
    """group, count and share of the nests, for each run (by) when there are several."""
    column, groups = str(panel.summary.share_of), {str(a): g for a, g in panel.groups.items()}
    nest = pl.col(column).cast(pl.String).replace_strict(groups, default=None, return_dtype=pl.String)
    whole = pl.col("count").sum().over(by) if by else pl.col("count").sum()
    of = frame.with_columns(group=nest, share=pl.col("count") / whole)
    return of.group_by(*by, "group").agg(pl.col("count", "share").sum()).drop_nulls("group").sort(*by, "group")


def _needs_saving(folder: Path, meta: dict, filters: dict[str, str]) -> str:
    """What to do so that the study has tables for these filters."""
    try:
        chain = ProjectDecl.load(saved_runs.project_of(folder, meta), flow=meta.get("flow")).chain
        name = next((n for n, s in segments.read(chain).items() if segments.same(s.filters, filters)), None)
    except SpecError:  # the project was edited, or is gone
        name = None
    if name is not None:
        return (
            f"{folder.name} has no tables for the segment {name}, which was saved or changed after its runs were made: "
            f"{_again(folder, meta)} makes them again with it"
        )
    return (
        f"the runs of {folder.name} keep their tables only for everyone and for the segments that were saved when they "
        f"ran: save these filters as a segment, then {_again(folder, meta)} works it out"
    )


def _again(folder: Path, meta: dict) -> str:
    flow = meta.get("flow")
    study = folder.name.removesuffix(f".{flow}")
    return f"`choicegraph study {study}{f' --flow {flow}' if study != folder.name else ''} --again`"


# --------------------------------------------------------------------------- the ranges
@dataclass(frozen=True)
class _Rows:
    """The shown value of one panel in every run."""

    keys: pl.DataFrame  # the key columns of each row that any run has; PLACE for rows without a name
    value: str
    number: np.ndarray  # rows x runs; NaN in a run without the panel, or without a row that is no count, sum or share
    has: np.ndarray  # which runs have the panel
    whole: np.ndarray  # which of the rows share out one whole: the number of its group


PLACE = "__place"


def _ranges(
    first: Mapping[str, Tables],
    base: Mapping[str, str],
    pieces: Pieces,
    order: Sequence[Run],
    panels: Mapping[str, Panel],
    inputs: pl.DataFrame | None,
) -> tuple[dict[str, dict[str, pl.DataFrame]], dict[str, dict[str, pl.DataFrame]]]:
    """scenario -> panel -> its key columns, low, high and moved_by (see Side.ranges), and for a scenario the same of its
    value (Side.of_value). first: scenario -> the tables of its run without draws; base: scenario -> what it stands beside."""
    each: dict[str, _Rows] = {}
    alike: dict[bytes, list[str]] = {}  # the panels that the same runs have, whose ranges are found at once
    for name in first[BASE]:
        tables = [of[name].frame for of in first.values() if name in of and not of[name].why]
        nobody = _counts_nobody(panels[name], pieces.get(name.removesuffix(f"/{GROUPS}"), []))
        rows = _in_every_run(panels[name], name, tables, pieces.get(name, []), len(order), nobody) if tables else None
        if rows is not None:
            each[name] = rows
            alike.setdefault(rows.has.tobytes(), []).append(name)
    out: dict[str, dict[str, pl.DataFrame]] = {scenario: {} for scenario in first}
    of_value: dict[str, dict[str, pl.DataFrame]] = {scenario: {} for scenario in first}
    for names in alike.values():
        places = pl.concat(
            pl.DataFrame({"row": np.arange(each[n].keys.height)}).select(
                pl.lit(n).alias("table"),
                pl.col("row").cast(pl.String),
                pl.lit(each[n].value).alias("value"),
                pl.Series(WHOLE, [f"{n} {k}" for k in each[n].whole], pl.String),
            )
            for n in names
        )
        number, has = np.concatenate([each[n].number for n in names]), each[names[0]].has
        grids: dict[str, Grid] = {}
        for scenario in first:
            at = [i for i, (s, _) in enumerate(order) if s == scenario and has[i]]
            grids[scenario] = Grid(places, [order[i][1] for i in at], number[:, at])
        for scenario, grid in grids.items():
            both = grid if scenario == BASE else changes(grid, grids[base[scenario]])
            if drawn := [k for k in both.runs if k]:
                out[scenario].update(_by_panel(ranges(both, given(inputs, drawn)), each))
            if scenario != BASE and any(grid.runs):
                values = _by_panel(ranges(grid, {}), each)
                of_value[scenario].update({name: df.drop("moved_by") for name, df in values.items()})
    return out, of_value


# --------------------------------------------------------------------------- one panel in every run
@dataclass(frozen=True)
class EveryRun:
    """The shown value of one panel in each run of a study."""

    runs: list[tuple[str, int, str]]  # the scenario of each, its draw, and its name in the study's folder
    keys: pl.DataFrame  # what names each row
    value: str
    number: np.ndarray  # rows x runs; NaN where a run has no such number


def every_run(folder: str | Path, filters: dict[str, str], name: str) -> EveryRun | None:
    """The panel (or `<panel>/groups`, its nests) in every run that has it under these filters; None when none has."""
    folder = Path(folder)
    by = study_runs.by_draw(study_runs.read(folder))
    order, (called, nests, _) = _order(folder, by), name.partition(f"/{GROUPS}")
    panel = _shown(study_runs.run_folder(folder, study_runs.FIRST)).get(called)
    own, pieces, _, _ = _tables(folder, [by[s][k] for s, k in order], [not k for _, k in order], filters)
    its = pieces.get(called, [])
    if panel is None or not its:
        return None
    first = [t[called] for t in own.values() if called in t and not t[called].why]
    nobody = _counts_nobody(panel, its)
    if nests:
        its = [replace(piece, frame=_nests(panel, piece.frame, [RUN])) for piece in its]
        first = [by_nest(panel, table) for table in first]
    rows = _in_every_run(panel, name, [t.frame for t in first], its, len(order), nobody) if first else None
    if rows is None:
        return None
    at = [i for i in range(len(order)) if rows.has[i]]
    return EveryRun([(*order[i], by[order[i][0]][order[i][1]]) for i in at], rows.keys, rows.value, rows.number[:, at])


def _in_every_run(
    panel: Panel, name: str, first: Sequence[pl.DataFrame], pieces: Sequence[_Piece], runs: int, nobody: set[int]
) -> _Rows | None:
    """The panel's shown value in each of so many runs, its rows matched by their key columns. None for one that has no value.
    nobody: the runs in which its shares are of nobody, which are as if they did not have it."""
    s = panel.summary
    nests = name.endswith(f"/{GROUPS}")
    keys = ["group"] if nests else key_columns(None if s.kind == "python" else s, *first)
    values = [c for c in first[0].columns if c not in keys and first[0][c].dtype.is_numeric()]
    if not values:
        return None
    value = value_shown(values, s.stat)
    have = [piece for piece in pieces if {*keys, value} <= set(piece.frame.columns)]
    if not have:
        return None
    every = pl.concat([piece.frame.select(RUN, *keys, value) for piece in have], how="vertical_relaxed")
    if not keys:
        keys = [PLACE]
        every = every.with_columns(pl.int_range(pl.len()).over(RUN).alias(PLACE))
    rows = every.select(keys).unique(maintain_order=True)
    at = every.join(rows.with_row_index("__at"), on=keys, how="left", nulls_equal=True, maintain_order="left")["__at"]
    number = np.full((rows.height, runs), np.nan)
    number[at.to_numpy(), every[RUN].to_numpy()] = every[value].cast(pl.Float64).fill_null(np.nan).to_numpy()
    has = np.zeros(runs, bool)
    has[[i for piece in have for i in piece.runs if i not in nobody]] = True
    of = [] if nests else within(s)
    whole = groups_of(rows.select(of).rows()) if of else np.zeros(rows.height, int)
    if value in SUMS:
        number[:, has] = zero_where_missing(number[:, has], np.full(rows.height, value == "share"), whole)
    return _Rows(rows, value, number, has, whole)


def _counts_nobody(panel: Panel, pieces: Sequence[_Piece]) -> set[int]:
    """The runs whose table shares out nobody, as the filters keep none of the rows it counts there."""
    if panel.summary.kind not in ("share_of", "bins"):
        return set()
    some = {i for p in pieces for i in p.frame.filter(pl.col("count") > 0)[RUN].unique()}
    return {i for p in pieces for i in p.runs} - some


def _by_panel(found: Found, rows: Mapping[str, _Rows]) -> dict[str, pl.DataFrame]:
    """The ranges of each panel, with its key columns in place of `row`."""
    out = {}
    for (name, *_), df in found.ranges.drop_nulls("low").partition_by("table", as_dict=True).items():
        keys = rows[str(name)].keys[df["row"].cast(pl.Int64).to_list()]
        frame = keys.hstack(df.select("low", "high", "moved_by"))
        out[str(name)] = frame.drop(PLACE, strict=False)
    return out


def inputs_of(folder: Path) -> pl.DataFrame | None:
    """What every draw gave the inputs (inputs.csv). None when the study has not written it."""
    path = folder / study_runs.INPUTS
    return pl.read_csv(path, infer_schema_length=None) if path.is_file() else None


def given(inputs: pl.DataFrame | None, draws: list[int]) -> dict[str, np.ndarray]:
    """input -> its value in each of these draws; none when the file does not have them all."""
    if inputs is None or not set(draws) <= set(inputs["draw"]):
        return {}
    at = pl.DataFrame({"draw": draws}).join(inputs, on="draw", how="left", maintain_order="left")
    return {name: np.asarray(at[name].to_list()) for name in at.columns if name != "draw"}


# --------------------------------------------------------------------------- the file of the sides
def _write(path: Path, all_sides: list[Side], no_skims: str) -> None:
    """Keep the sides, for the next time."""
    sets: list[tuple[str, dict[str, str], dict[str, Table | None]]] = []
    about = []
    for side in all_sides:
        sets.append(("tables", {}, dict(side.tables)))
        for ranges_ in (side.ranges, side.of_value):
            sets.append(("ranges", {}, {name: Table(df) for name, df in ranges_.items()}))
        wide = [name for name, table in side.tables.items() if not table.narrowed]
        said = {k: getattr(side, k) for k in ("name", "scenario", "draws", "note", "beside")}
        about.append({**said, "not_narrowed": wide})
    new = path.with_name(f"{path.name}.{secrets.token_hex(4)}.new")
    try:
        results_only_runs.write_sets(new, sets, {"sides": about, "no_skims": no_skims})
        new.replace(path)
    finally:
        new.unlink(missing_ok=True)


def _tidy(folder: Path, state: str) -> None:
    """Take out what is of an earlier state of the study, and all but the files used last."""
    files = [p for p in folder.iterdir() if p.suffix == ".parquet"]
    now = sorted((p for p in files if p.stem.endswith(f"-{state}")), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in {*files} - {*now[:HELD]}:
        path.unlink()


def _read(path: Path) -> tuple[list[Side], str]:
    head = results_only_runs.read_head(path)
    sets = results_only_runs.read_sets(path, head)
    out = []
    for about, tables, *found in zip(head["sides"], sets[::3], sets[1::3], sets[2::3], strict=True):
        wide = set(about.pop("not_narrowed"))
        own = {name: replace(t, narrowed=name not in wide) for name, t in tables.tables().items()}
        ranges_, of_value = ({name: t.frame for name, t in f.tables().items()} for f in found)
        out.append(Side(**about, tables=own, ranges=ranges_, of_value=of_value))
    return out, head["no_skims"]
