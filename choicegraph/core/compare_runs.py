"""Which runs are compared and with which base, for `choicegraph compare` and for `choicegraph.compare`, which gives the
tables of core.compare_many as data frames.

    choose    the runs as they were named ──> their folders, the base of each, and the board that reads them
    compare   the same, and every table of all the runs in one RunComparison, with a column `run`
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import polars as pl

from ..errors import SpecError
from .compare_many import Compared, compare_many, study_tables
from .compare_results.results_screen import Board
from .reporting.colour import bare
from .saved import odd_results, runs, seeds, study_runs
from .saved.default_base_run import nearest, read_against

if TYPE_CHECKING:
    from .compare import Comparison


class Saved(Protocol):
    """What a run or a study gave back: a RunResult or a StudyResult."""

    @property
    def folder(self) -> Path | None: ...


Named = str | Path | Saved  # a run by its name, its folder or its result


@dataclass(frozen=True)
class Chosen:
    """The runs to compare, each by the name that it has in the tables."""

    board: Board
    base: str
    runs: list[str]
    own: dict[str, str]  # run -> the run that it stands beside, where that is not the base
    models: bool  # whether what every model chose is there too
    findings: list[tuple[str, str]]  # (run, what looks wrong in it), of the bases too

    def compared(self, segment: str | None = None, anyway: bool = False) -> Compared:
        return compare_many(self.board, self.base, self.runs, segment, anyway, self.own)


def choose(
    asked: Iterable[str | Path], project: str | Path | None, base: str | Path | None = None, models: bool | None = None
) -> Chosen:
    """These runs, each beside the base, or without one beside the run that it belongs to (core.saved.default_base_run). models: whether
    to show what every model chose; None: of several runs, and of a study."""
    folders: dict[Path, str] = {}
    for text in asked:
        folders.setdefault(runs.resolve_run(text, project).resolve(), str(text))
    if not folders:
        raise SpecError("name the runs to compare, such as dearer_driving,fast_transit")
    if base is not None:
        first = runs.resolve_run(base, project).resolve()
        of = dict.fromkeys(folders, first)
    else:
        of = _own_bases(folders)
        first = next((b for b in of.values() if b not in folders), next(iter(of.values())))
    if first in folders:
        raise SpecError(f"{first} is the run itself; give --base another run, or leave {folders[first]} out")
    names = {folder: runs.called(folder) for folder in (first, *folders, *of.values())}
    if len(set(names.values())) < len(names):  # runs of two projects may have one name
        names = {folder: str(folder) for folder in names}
    one = next(iter(seeds.finished(first).values()), first) if seeds.is_seeds(first) else first
    root = project or runs.project_of(one, runs.read(one))
    if models is None:
        models = len(folders) > 1 or any(map(study_runs.is_study, folders))
    return Chosen(
        Board(root, {name: folder for folder, name in names.items()}, models),
        names[first],
        [names[f] for f in folders],
        {names[f]: names[b] for f, b in of.items() if b != first},
        models,
        [
            (names[folder], found.text)
            for folder in dict.fromkeys((first, *of.values(), *folders))
            for found in odd_results.findings(folder)
        ],
    )


def _own_bases(folders: Mapping[Path, str]) -> dict[Path, Path]:
    """The run that each of these runs, {folder: how it was given}, is compared with when nobody says which."""
    out = {}
    for folder, given in folders.items():
        base = nearest(folder)
        if base is None:
            where = " or ".join(map(str, read_against(folder)))
            raise SpecError(f"there is no base run at {where} to compare {given} with: run it, or give --base")
        if base == folder:
            raise SpecError(f"{folder} is the run itself; give --base another run, or leave {given} out")
        out[folder] = base
    return out


# --------------------------------------------------------------------------- from Python
@dataclass(frozen=True)
class RunComparison:
    """Runs beside their base, as tables (Polars data frames). Every table has a column `run`, so that several runs stand under
    each other, and its values as `<value>_base`, `<value>_scenario` and `<value>_change` (`base`, `scenario` and `change` in
    `totals`, `trips`, `roads`, `transit` and `costs`). `<value>_low` and `<value>_high` hold the range of the change that
    chance gives, where there is one. A table that no run has is None."""

    bases: dict[str, str]  # run -> the run that it is compared with
    totals: pl.DataFrame | None  # run, measure: the one-number results, such as vehicle distance
    summaries: dict[str, pl.DataFrame]  # each summary of the project, by name
    models: dict[str, pl.DataFrame]  # what each model chose, by name
    trips: pl.DataFrame | None  # the total of each trip matrix
    roads: pl.DataFrame | None  # vehicle distance and hours by period
    transit: pl.DataFrame | None  # boardings, passenger hours and distance by period and line type
    costs: pl.DataFrame | None  # time, memory, households skipped and loop passes
    seeds: pl.DataFrame | None  # the totals of each seed, of runs with several
    notes: dict[str, list[str]]  # run -> what to know before its numbers are used


def compare(
    project: str | Path,
    runs: Named | Iterable[Named],
    *,
    base: Named | None = None,
    segment: str | None = None,
    models: bool = True,
    anyway: bool = False,
) -> RunComparison:
    """Put saved runs of a project beside their base, as `choicegraph compare` does, and give the tables: nothing is printed or
    written. `compare("demo", ["dearer_driving", "free_transit"])`.

    runs: a run, or a list of them: each a name in the project's runs, a folder, or what `choicegraph.run` gave back.
    base: the run to compare them with; left out, each has its own, which is the project's run `base` for most.
    segment: only the people of this segment of segments.yaml. models: also what every model chose, which takes longer.
    anyway: compare runs of other households or seeds too, which is refused otherwise."""
    chosen = choose(
        _each(runs),
        Path(project).absolute(),
        None if base is None else _given(base),
        models,
    )
    found = chosen.compared(segment, anyway)
    said = found.view.said
    if why := {**said["refused"], **said["cannot"]}:
        hint = "; anyway=True compares them all the same" if said["refused"] else ""
        raise SpecError("; ".join(f"{name}: {text}" for name, text in why.items()) + hint)
    return _as_tables(chosen, found)


def _each(given: Named | Iterable[Named]) -> list[str | Path]:
    """One run or several, as a command would name them."""
    if not isinstance(given, str) and isinstance(given, Iterable):
        return [_given(run) for run in given]
    return [_given(given)]


def _given(run: Named) -> str | Path:
    if isinstance(run, str | Path):
        return run
    if run.folder is None:
        raise SpecError("a run that was not saved cannot be compared")
    return run.folder


def _as_tables(chosen: Chosen, found: Compared) -> RunComparison:
    each = found.each
    parts = {"summaries": {n: c.summaries for n, c in each.items()}, "models": {n: c.models for n, c in each.items()}}
    for name in found.view.beside:
        if name not in each:
            for kind, tables in study_tables(found, name).items():
                parts[kind][name] = tables
    notes: dict[str, list[str]] = {}
    for name, text in [*chosen.findings, *((n, t) for n in found.view.beside for t in _told(found, n))]:
        if bare(text) not in notes.setdefault(name, []):
            notes[name].append(bare(text))
    by_seed = {
        n: pl.concat([df.select(pl.lit(k).alias("seed"), pl.all()) for k, df in c.by_seed.items()])
        for n, c in each.items()
        if c.by_seed
    }
    return RunComparison(
        bases={name: b.base.name for name, b in found.view.beside.items()},
        totals=_stacked({n: c.totals for n, c in each.items()}),
        summaries=_by_table(parts["summaries"], chosen.runs),
        models=_by_table(parts["models"], chosen.runs),
        trips=_stacked({n: c.trips for n, c in each.items()}),
        roads=_stacked({n: c.roads for n, c in each.items()}),
        transit=_stacked({n: c.transit for n, c in each.items()}),
        costs=_stacked({n: c.costs for n, c in each.items()}),
        seeds=_stacked(by_seed),
        notes=notes,
    )


def _told(found: Compared, name: str) -> list[str]:
    """What the command prints of a run besides its numbers."""
    c: Comparison | None = found.each.get(name)
    return [*found.view.notes.get(name, []), *(c.told if c is not None else [])]


def _by_table(of: Mapping[str, Mapping[str, pl.DataFrame]], order: Sequence[str]) -> dict[str, pl.DataFrame]:
    """{run: {table: rows}} as {table: the rows of every run}."""
    names = dict.fromkeys(table for run in order for table in of.get(run, {}))
    stacked = {t: _stacked({run: of[run].get(t) for run in order if run in of}) for t in names}
    return {t: df for t, df in stacked.items() if df is not None}


def _stacked(of: Mapping[str, pl.DataFrame | None]) -> pl.DataFrame | None:
    """{run: its rows} as one table with the column `run` in front; None when no run has any."""
    named = {run: df.rename({"run": "run_"}) if "run" in df.columns else df for run, df in of.items() if df is not None}
    there = [df.select(pl.lit(run).alias("run"), pl.all()) for run, df in named.items() if df.height]
    return pl.concat(there, how="diagonal_relaxed") if there else None
