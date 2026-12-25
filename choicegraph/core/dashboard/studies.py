"""What a study of many runs (`choicegraph study`) shows on the dashboard: its project as it is, and each of its scenarios, with
the range of every table over the drawn runs and the input that moves each row most.

    sides(folder, {})                                   for everyone
    sides(folder, {"households": "income < 50000"})     for a segment that its runs worked out as they ended

A drawn run keeps no rows (keep: results), so its tables are those it left (core.dashboard.kept). Which segment a run has
is asked by its filters and never by its name: a table is of these filters, or it is not there. A study that says keep:
runs answers any filter, from the rows of its runs. A study made before runs left their tables has the project's
summaries for everyone, and no tables of models.

The ranges, and what moves a row, are those of `ranges/` in the study's folder (core.study_results). They are worked out
the first time they are asked for and kept in `panels/`, until a run of the study is made or made again.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import polars as pl

from ...errors import SpecError
from ..saved import runs as saved_runs, study_runs
from ..saved.results import key_columns, value_shown
from ..settings import segments
from ..settings.project_decl import ProjectDecl
from ..settings.studies import BASE
from ..study_results import ROW, SUMS, TOTALS, Found, Grid, changes, ranges
from ..world.layout import Layout
from . import kept
from .index import Index, Table
from .panels import Panel, panels

FOLDER = "panels"  # in a study's folder: the sides worked out so far, a file for each set of filters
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
    # they are those of the value; for a scenario those of its change from the project, taken draw by draw
    ranges: dict[str, pl.DataFrame] = field(default_factory=dict)
    note: str = ""  # what a reader should know: tables that are missing, draws that do not have the segment


def sides(folder: str | Path, filters: dict[str, str]) -> list[Side]:
    """The study in `folder` under these filters: the project as it is first, then each scenario. NeedsSaving when its runs
    have no tables for them."""
    folder = Path(folder)
    if not study_runs.is_study(folder):
        raise SpecError(f"{folder} is not a study")
    meta = study_runs.read(folder)
    state = _digest([meta.get("started"), {n: meta["runs"][n] for n in study_runs.finished(meta)}, meta.get("wanted")])
    file = folder / FOLDER / f"{_digest(sorted(filters.items()))}.parquet"
    if file.is_file() and (head := kept.read_head(file)).get("state") == state:
        return _read(file, head)
    out = _worked_out(folder, meta, filters)
    _write(file, out, state)
    return out


def _digest(what: object) -> str:
    return hashlib.sha256(json.dumps(what).encode()).hexdigest()[:16]


def segments_of(folder: str | Path, meta: dict | None = None) -> list[dict]:
    """The segments that the runs of a study left tables for: name, filters, and runs, how many of them did. A name whose
    filters changed while the study went on is there for each of its meanings. meta: its study.json."""
    out: list[dict] = []
    for run in study_runs.finished(meta or study_runs.read(folder)):
        for name, filters in kept.filters_of(study_runs.run_folder(folder, run)).items():
            known = next((s for s in out if s["name"] == name and kept.same(s["filters"], filters)), None)
            if known is None:
                out.append({"name": name, "filters": filters, "runs": 1})
            else:
                known["runs"] += 1
    return out


# --------------------------------------------------------------------------- the runs' tables
Tables = dict[str, Table]  # panel -> table, of one run
Run = tuple[str, int]  # its scenario and its draw
RUN = "__run"


def _worked_out(folder: Path, meta: dict, filters: dict[str, str]) -> list[Side]:
    by = study_runs.by_draw(meta)
    if 0 not in by[BASE]:
        raise SpecError(f"{folder.name}: its run of the project as it is has not finished, so there is nothing to show")

    drawn = _tables(folder, {(s, k): name for s, names in by.items() for k, name in names.items() if k}, filters)
    of_base, wanted = [k for s, k in drawn if s == BASE], sum(k > 0 for k in by[BASE])
    own = _tables(folder, {(s, 0): names[0] for s, names in by.items() if 0 in names}, filters)
    if (wanted and not of_base) or (BASE, 0) not in own:
        raise NeedsSaving(_needs_saving(folder, meta, filters))
    runs: dict[str, dict[int, Tables]] = {scenario: {} for scenario in by}
    for (scenario, k), tables in {**own, **drawn}.items():
        runs[scenario][k] = tables
    shown = _shown(study_runs.run_folder(folder, study_runs.FIRST))
    for each in (tables for of_scenario in runs.values() for tables in of_scenario.values()):
        for name, panel in shown.items():
            if panel.groups and name in each:
                each[f"{name}/{GROUPS}"] = by_nest(panel, each[name])
    by_name = {k: p for name, p in shown.items() for k in (name, f"{name}/{GROUPS}")}
    there = {
        scenario: {
            name: tables
            for name, tables in of_scenario[0].items()
            if name in by_name and (len(of_scenario) == 1 or any(name in t for k, t in of_scenario.items() if k))
        }
        for scenario, of_scenario in runs.items()
        if 0 in of_scenario
    }
    found = _ranges({s: runs[s] for s in there}, by_name, _inputs(folder))
    notes = []
    if len(of_base) < wanted:
        notes.append(f"{len(of_base)} of its {wanted} draws were made with this segment, and the ranges are of these")
    if gone := [s for s in by if s not in there]:
        notes.append(f"{', '.join(gone)}: no tables without draws for these filters")
    if any(p.step is not None and name in shown and name not in there[BASE] for name, p in shown.items()):
        again = _again(folder, meta)
        notes.append(f"tables of models are missing, as its runs did not keep them; {again} makes runs that do")
    return [
        Side(
            folder.name if scenario == BASE else f"{folder.name}: {scenario}",
            None if scenario == BASE else scenario,
            sum(k in runs[scenario] for k in of_base),
            tables,
            {name: df for name, df in found[scenario].items() if name in tables},
            "; ".join(notes),
        )
        for scenario, tables in there.items()
    ]


def _tables(folder: Path, names: Mapping[Run, str], filters: dict[str, str]) -> dict[Run, Tables]:
    """The tables of each of these runs, of those that have them: counted from its rows when it keeps them, else those it
    left when it ended."""
    out: dict[Run, Tables] = {}
    before: dict[Run, Path] = {}  # made before a run left its tables: it has its numbers
    for at, name in names.items():
        run = study_runs.run_folder(folder, name)
        if Layout(run).world.is_dir():
            index = Index.open(run)
            out[at] = index.tables(index.masks(filters))
        elif kept.left(run):
            if (tables := kept.under(run, filters)) is not None:
                out[at] = tables
        elif not filters and study_runs.has_numbers(run):
            before[at] = run / study_runs.NUMBERS
    return {**out, **_from_numbers(before)}


def _from_numbers(files: Mapping[Run, Path]) -> dict[Run, Tables]:
    """The summaries of runs, for everyone, from the numbers that a study read of them (core.study_results.numbers)."""
    out: dict[Run, Tables] = {at: {} for at in files}
    if not files:
        return out
    each = [pl.scan_parquet(path).select(pl.lit(i).alias(RUN), pl.all()) for i, path in enumerate(files.values())]
    order = list(files)
    for (table,), long in pl.concat(each).collect().partition_by("table", as_dict=True, include_key=False).items():
        if table in (TOTALS, "roads", "transit"):  # no summaries
            continue
        wide = long.pivot("value", index=[RUN, ROW], values="number", maintain_order=True)
        rows = wide[ROW].unique(maintain_order=True)
        names = pl.DataFrame([json.loads(r) for r in rows], infer_schema_length=None, strict=False)
        names = names.drop(ROW, strict=False).cast({c: pl.Float64 for c in ("lo", "hi") if c in names.columns})
        wide = wide.join(names.with_columns(rows), on=ROW, how="left", maintain_order="left").drop(ROW)
        for (i,), df in wide.partition_by(RUN, as_dict=True, include_key=False, maintain_order=True).items():
            out[order[int(str(i))]][str(table)] = Table(df.select(*names.columns, pl.exclude(names.columns)))
    return out


def _shown(run: Path) -> dict[str, Panel]:
    """The panels of a run, from what its config/ declares."""
    meta = saved_runs.read(run)
    decl = ProjectDecl.load(saved_runs.project_of(run, meta), run / saved_runs.CONFIG, flow=meta.get("flow"))
    return panels(decl.declarations(meta["packages"]), meta["packages"]).shown


def by_nest(panel: Panel, table: Table) -> Table:
    """A model's table added up by the nests of its alternatives: group, count and share. An alternative in no nest is
    not among them, and counts in the whole that the shares are of."""
    column, groups = str(panel.summary.share_of), {str(a): g for a, g in panel.groups.items()}
    nest = pl.col(column).cast(pl.String).replace_strict(groups, default=None, return_dtype=pl.String)
    whole = table.frame["count"].sum()
    frame = table.frame.group_by(group=nest).agg(pl.col("count").sum()).drop_nulls("group").sort("group")
    return Table(frame.with_columns(share=pl.col("count") / whole), table.rows, table.narrowed)


def _needs_saving(folder: Path, meta: dict, filters: dict[str, str]) -> str:
    """What to do so that the study has tables for these filters."""
    try:
        chain = ProjectDecl.load(saved_runs.project_of(folder, meta), flow=meta.get("flow")).chain
        name = next((n for n, s in segments.read(chain).items() if kept.same(s.filters, filters)), None)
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


PLACE = "__place"


def _ranges(
    runs: Mapping[str, Mapping[int, Tables]], panels: Mapping[str, Panel], inputs: pl.DataFrame | None
) -> dict[str, dict[str, pl.DataFrame]]:
    """scenario -> panel -> its key columns, low, high and moved_by (see Side.ranges)."""
    order: list[Run] = [(scenario, k) for scenario, of in runs.items() for k in sorted(of)]
    found = {name: _together(panels[name], name, runs, order) for name in runs[BASE][0] if name in panels}
    each = {name: rows for name, rows in found.items() if rows is not None}
    alike: dict[bytes, list[str]] = {}  # the panels that the same runs have, whose ranges are found at once
    for name, rows in each.items():
        alike.setdefault(rows.has.tobytes(), []).append(name)
    out: dict[str, dict[str, pl.DataFrame]] = {scenario: {} for scenario in runs}
    for names in alike.values():
        places = pl.concat(
            pl.DataFrame({"row": np.arange(each[n].keys.height)}).select(
                pl.lit(n).alias("table"), pl.col("row").cast(pl.String), pl.lit(each[n].value).alias("value")
            )
            for n in names
        )
        number, has = np.concatenate([each[n].number for n in names]), each[names[0]].has
        grids: dict[str, Grid] = {}
        for scenario in runs:
            at = [i for i, (s, _) in enumerate(order) if s == scenario and has[i]]
            grids[scenario] = Grid(places, [order[i][1] for i in at], number[:, at])
        for scenario, grid in grids.items():
            both = grid if scenario == BASE else changes(grid, grids[BASE])
            if drawn := [k for k in both.runs if k]:
                out[scenario].update(_by_panel(ranges(both, _given(inputs, drawn)), each))
    return out


def _together(panel: Panel, name: str, runs: Mapping[str, Mapping[int, Tables]], order: Sequence[Run]) -> _Rows | None:
    """The panel's shown value in every run, its rows matched by their key columns. None for one that has no value."""
    tables = [runs[scenario][k].get(name) for scenario, k in order]
    first = [t.frame for t, (_, k) in zip(tables, order, strict=True) if t is not None and not k]
    s = panel.summary
    nests = name.endswith(f"/{GROUPS}")
    keys = ["group"] if nests else key_columns(None if s.kind == "python" else s, *first)
    values = [c for c in first[0].columns if c not in keys and first[0][c].dtype.is_numeric()]
    if not values:
        return None
    value = value_shown(values, s.stat)
    frames = [None if t is None or not {*keys, value} <= set(t.frame.columns) else t.frame for t in tables]
    have = [(i, df) for i, df in enumerate(frames) if df is not None]
    heights = [df.height for _, df in have]
    every = pl.concat([df.select(*keys, value) for _, df in have], how="vertical_relaxed")
    if not keys:
        keys = [PLACE]
        every = every.with_columns(pl.Series(PLACE, np.concatenate([np.arange(h) for h in heights])))
    rows = every.select(keys).unique(maintain_order=True)
    at = every.join(rows.with_row_index("__at"), on=keys, how="left", nulls_equal=True, maintain_order="left")["__at"]
    number = np.full((rows.height, len(order)), np.nan)
    column = np.repeat([i for i, _ in have], heights)
    number[at.to_numpy(), column] = every[value].cast(pl.Float64).fill_null(np.nan).to_numpy()
    has = np.array([df is not None for df in frames])
    if value in SUMS:
        number[:, has] = np.nan_to_num(number[:, has])
    return _Rows(rows, value, number, has)


def _by_panel(found: Found, rows: Mapping[str, _Rows]) -> dict[str, pl.DataFrame]:
    """The ranges of each panel, with its key columns in place of `row`."""
    out = {}
    for (name, *_), df in found.ranges.drop_nulls("low").partition_by("table", as_dict=True).items():
        keys = rows[str(name)].keys[df["row"].cast(pl.Int64).to_list()]
        frame = keys.hstack(df.select("low", "high", "moved_by"))
        out[str(name)] = frame.drop(PLACE, strict=False)
    return out


def _inputs(folder: Path) -> pl.DataFrame | None:
    """What every draw gave the inputs (inputs.csv). None when the study has not written it."""
    path = folder / study_runs.INPUTS
    return pl.read_csv(path, infer_schema_length=None) if path.is_file() else None


def _given(inputs: pl.DataFrame | None, draws: list[int]) -> dict[str, np.ndarray]:
    """input -> its value in each of these draws; none when the file does not have them all."""
    if inputs is None or not set(draws) <= set(inputs["draw"]):
        return {}
    at = pl.DataFrame({"draw": draws}).join(inputs, on="draw", how="left", maintain_order="left")
    return {name: np.asarray(at[name].to_list()) for name in at.columns if name != "draw"}


# --------------------------------------------------------------------------- the file of the sides
def _write(path: Path, all_sides: list[Side], state: str) -> None:
    """Keep the sides, for the next time. A folder that cannot be written to only costs time."""
    sets: list[tuple[str, dict[str, str], dict[str, Table | None]]] = []
    about = []
    for side in all_sides:
        sets.append(("tables", {}, dict(side.tables)))
        sets.append(("ranges", {}, {name: Table(df) for name, df in side.ranges.items()}))
        wide = [name for name, table in side.tables.items() if not table.narrowed]
        about.append({k: getattr(side, k) for k in ("name", "scenario", "draws", "note")} | {"not_narrowed": wide})
    new = path.with_name(f"{path.name}.{os.getpid()}.new")
    with contextlib.suppress(OSError, pl.exceptions.ComputeError):
        kept.write_sets(new, sets, {"state": state, "sides": about})
        new.replace(path)


def _read(path: Path, head: dict) -> list[Side]:
    sets = kept.read_sets(path, head)
    out = []
    for about, tables, found in zip(head["sides"], sets[::2], sets[1::2], strict=True):
        wide = set(about.pop("not_narrowed"))
        own = {name: replace(t, narrowed=name not in wide) for name, t in tables.tables().items()}
        out.append(Side(**about, tables=own, ranges={name: t.frame for name, t in found.tables().items()}))
    return out
