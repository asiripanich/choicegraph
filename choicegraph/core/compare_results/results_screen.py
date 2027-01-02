"""Several runs beside a base, under one set of filters: what the Results screen shows and `choicegraph compare A,B` prints.

`Board.view` answers one question at a time, as plain values for JSON:

    base, columns         what is beside each other: the base's name, and each run beside it, in the order they were asked for;
                          `range` of a column says what the ranges of its changes are worked out from, None where it has none,
                          and `beside` which run its changes are from: the base, or one that it was given instead
    refused, cannot       run -> why it is not there: it is of other people (ask for it `anyway`), or it can't be shown at all
    warned                run -> what to know of one that is there all the same
    other_households      the runs that have other households than what they stand beside, and `says`, what to know of it in words
    filters, segment      the filters it is under, table -> expression, and the saved segment they are, if they are one
    segments              the saved ones
    studies               what each study among the runs takes as uncertain (core.compare_results.range_over_runs)
    levels                a table of households each, from the top: its rows, how many the filters keep in the base, its own
                          filter, and how many they keep in each column (values and changes, as a panel's row has them).
                          Not in the column of a run that keeps no tables, or of a study: a summary that counts the
                          table's rows is among the heads then
    heads, panels         the tables of one number, and the others: `_what` here, and their rows in core.compare_results.rows
    left_out              model or summary -> why it has no panel
    command               the command that prints the same; None when the filters have no name yet
    tabs                  each panel -> `could` and `map` -> why the base can't show what its choosers could choose, or the panel on a
                          map, and `shadow` -> why none of the runs can show its shadow pricing; "" where it may
    network               each run beside another -> roads and transit, those that both have -> the distance driven and the boardings
                          of the whole day, [there, in the run]

A run is one of three kinds: one run, a folder of seeds (`run --seeds`), taken seed by seed, or a study (`choicegraph
study`), which stands in several columns: the project as it is, and each scenario it ran, with the ranges of its draws. A run
that keeps no tables (`save: {state: false}`) has the panels it worked out as it ended: for everyone, and for each segment
saved then. A study can't be the base; its own run of the project as it is, which keeps its tables, can (NAME/base_000).

Households that any of the runs skipped are left out of all of them, so that every column is of the same people.

A run may stand beside another run than the base (`bases`), as a policy in 2050 does beside 2050, and 2050 beside today: each change is then
from the run that it is a change of. That other run is a column itself, or its values alone are in the rows, under its name.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import TypeVar

import numpy as np
import polars as pl

from ...errors import DataError, SpecError
from ..packages.declarations import Declarations
from ..result_tables import by_zone, results_only_runs
from ..result_tables.by_zone import Areas
from ..result_tables.distance_bands import Bands, can_be_cut
from ..result_tables.filter_reach import Level, above, levels
from ..result_tables.index import Index, Table
from ..result_tables.index_files import FolderGone
from ..result_tables.tables_shown import Panel, Panels, panels
from ..saved import runs as saved_runs, seeds, study_runs
from ..saved.compare_two_runs import (
    OtherPeople,
    other_households,
    other_people,
    retyped,
    said_of_households,
    told_differently,
    types_in_all,
)
from ..saved.default_base_run import nearest
from ..saved.results import Results
from ..saved.study_ranges import FEW as FEW_DRAWS
from ..settings import extends, segments
from ..settings.local import runs_folder
from ..settings.project_settings import ProjectDecl
from ..steps.package_files import own_summaries
from ..tables.summaries import Summary
from ..world.run_folder_layout import Layout
from . import benefits, could_choose, network, range_over_runs, shadow_pricing, studies, where_it_changed, who_gains
from .row_kinds import About, ratio
from .rows import FEW, Column, Shown, alike, each_table, keys_for, made, one_row, usable
from .run_to_count import opened

OPEN = 24  # runs that stay open for the next question
KEPT = 96  # answers of single runs (their tables under some filters) kept for the next question
RUN, SEEDS, STUDY = "run", "seeds", "study"  # the kinds
ONE_RUN = "run its scenario on its own to see where it changes something"
HOUSEHOLDS = "its households"  # what the ranges of a run are worked out from that has too few seeds to tell
WRONG = (SpecError, DataError, OSError, pl.exceptions.PolarsError)  # what reading a run that is not whole raises

T = TypeVar("T")
Edges = tuple[float, ...]
Counts = Mapping[str, tuple[int, int]]  # table -> how many of its rows the filters keep, and all


@dataclass(frozen=True)
class Run:
    """A run by the name a person gave: its folder, or the folder of each of its seeds."""

    name: str
    kind: str
    folder: Path
    each: dict[int, Results]  # seed -> that run; of a study, the run of the project as it is

    @property
    def first(self) -> Results:
        return next(iter(self.each.values()))


@dataclass(frozen=True)
class _Seen:
    """What one run says under some filters."""

    panels: Panels
    decl: Declarations
    tables: dict[str, Table]
    folder: Path
    tree: dict[str, Level]
    rows: Counts = field(default_factory=dict)  # {}: not known, of a run that keeps no tables
    lots: Mapping[str, np.ndarray] = field(
        default_factory=dict
    )  # table -> how many of them each lot adds (core.result_tables.chance_margin)
    kept_only: bool = False  # the run keeps no tables, only what it worked out as it ended
    no_skims: str = ""  # why panels that read skims are missing (Index.no_skims): asked again, they may be there

    @property
    def note(self) -> str:
        """What to know of its tables."""
        names = [n for n, why in self.panels.left_out.items() if why == self.no_skims]
        return f"no {', '.join(names)}: {self.no_skims}" if names else ""


@dataclass
class Beside:
    """A run beside the base, or beside another run: that one's run and its own, for each seed."""

    base: Run
    run: Run
    pairs: list[tuple[Results, Results]]
    notes: list[str]
    anyway: bool = False  # it is of other people, and was asked for all the same


@dataclass(frozen=True)
class View:
    """An answer: what `Board.view` gives (`said`), the runs behind it, and the tables that stand in its panels."""

    said: dict
    base: Run
    ours: list[Results]  # the base's runs that its tables are of
    beside: dict[str, Beside]  # each with the run that it stands beside, which may be another than the base
    without: frozenset[int]  # the households left out of every run
    notes: dict[str, list[str]]  # run -> what to know of it (said["warned"], one by one)
    shown: list[Shown]
    panels: dict[
        str, dict
    ]  # each of `shown` as said["heads"] and said["panels"] have it, and those that they leave out


class Board:
    """The runs of one project. It keeps what it has read, so a second question about them is quick, and several threads may
    ask at once.

    folders: runs that are not in the project's runs folder, by the name they are asked for. models: whether what each model
    chose is shown, beside the project's summaries."""

    def __init__(self, root: str | Path, folders: Mapping[str, Path] | None = None, models: bool = True) -> None:
        self.root = Path(root)
        self.models = models
        self.larger: str | None = (
            None  # the column of the zones that a map starts with, when its shapes are of larger zones
        )
        self._elsewhere = dict(folders or {})
        self._reading: Path | None = None  # the run whose tables are being worked out
        self._runs: dict[Path, bool] = {}  # the runs of the question being answered -> whether it came to them yet
        self._lock = threading.RLock()  # one thread at a time reads runs: an open run is not made to be shared
        self._open: OrderedDict[tuple, Index] = OrderedDict()
        self._seen: OrderedDict[tuple, _Seen] = OrderedDict()
        self._told: OrderedDict[tuple, list[str]] = OrderedDict()
        self._others: OrderedDict[tuple, bool] = OrderedDict()  # whether two runs are of other households
        self._abouts: OrderedDict[tuple, About] = OrderedDict()
        self._tells: dict[tuple, bool] = {}  # whether a run can tell who gains (no lock: the list of runs never waits)
        self._summaries: tuple[object, dict[tuple[str, str], Summary]] = (None, {})  # what the files were, and hold

    def also(self, name: str, folder: Path) -> None:
        """Know one more run that is not in the project's runs folder."""
        self._elsewhere[name] = folder

    # ---------------------------------------------------------------- questions
    def runs(self) -> list[dict]:
        """Every finished run of the project: its name, its kind (run, seeds or study), its scenario and what it is of. After
        a study stands its run of the project as it is, whose `study` names it: a base for what stands beside it."""
        folder = runs_folder(self.root)
        out = []
        for name in sorted(p.name for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []:
            try:
                run = self._run(name)
                out.append({**self._about(run), "study": None})
                if run.kind == STUDY and Layout(run.first.folder).world.is_dir():
                    own = self._about(self._run(f"{name}/{study_runs.FIRST}"))
                    out.append({**own, "study": name})
            except (*WRONG, ValueError, KeyError):
                continue  # it is not finished, or not a run
        return out

    def singles(self) -> list[dict]:
        """The runs that keep their tables, as `runs` has them, to look at one of them: a folder of seeds is each of its seeds,
        NAME/seed_K. The newest comes first."""
        out = []
        for about in self.runs():
            if about["filters"] and about["kind"] == SEEDS:
                each = (r.folder.name for r in self._run(about["name"]).each.values())
                out += [{**about, "name": f"{about['name']}/{name}", "kind": RUN} for name in each]
            elif about["filters"]:
                out.append(about)
        return sorted(out, key=lambda about: str(about["ended"] or ""), reverse=True)

    def folder(self, name: str) -> Path:
        """Where the run of this name is; of several, the first."""
        return self._run(name).first.folder

    def view(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str] | None = None,
        anyway: Collection[str] = (),
        bases: Mapping[str, str] | None = None,
        bands: Mapping[str, Bands] | None = None,
    ) -> dict:
        """These runs beside the base, under the filters (table -> expression). bases: run -> the run that it stands beside instead,
        for those that have one of their own. bands: as for `look`."""
        seen = self.look(base, runs, filters, anyway, bases=bases, bands=bands)
        whole = {n: network.in_all(b.pairs) for n, b in seen.beside.items() if b.run.kind != STUDY}
        return {
            **seen.said,
            "tabs": self._tabs(seen, [p["name"] for p in seen.said["panels"]]),
            "network": whole,
        }

    def look(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str] | None = None,
        anyway: Collection[str] = (),
        sums: Mapping[str, Mapping[str, float]] | None = None,
        counts: bool = False,
        bases: Mapping[str, str] | None = None,
        bands: Mapping[str, Bands] | None = None,
    ) -> View:
        """`view`, with the runs and the tables that it is made from. sums: columns to show in place of the runs', each the changes of
        some of them, times a number, added up (core.compare_results.effect_of_each_change); all the runs then have to be there. counts: a panel of shares
        shows how many instead; not of a study. bands: a model that chooses a zone ->
        the bands its distances are shown in, where a person picked some; a run that keeps no tables can't be shown so."""
        asked = segments.parse("filter", dict(filters)).filters if filters else {}
        known = {base: _as_base(self._run(base))}
        first = known[base]

        def read(name: str) -> Run:
            if name not in known:
                known[name] = self._run(name)
            return known[name]

        beside: dict[str, Beside] = {}
        refused: dict[str, str] = {}
        cannot: dict[str, str] = {}
        for name in dict.fromkeys(runs):
            if name == base:
                continue
            try:
                against = _as_base(read((bases or {}).get(name, base)))
                beside[name] = self._pair(against, read(name), name in anyway)
            except OtherPeople as exc:
                refused[name] = exc.why
            except WRONG as exc:
                cannot[name] = _said(exc)
        folders = [a.folder for b in beside.values() for a, _ in b.pairs] or [r.folder for r in first.each.values()]
        for b in beside.values():
            folders += [b.run.folder] if b.run.kind == STUDY else [r.folder for _, r in b.pairs]
        self._runs = dict.fromkeys(folders, False)
        without = self._agree(first, beside, asked, cannot)

        used = {str(a.folder) for b in beside.values() for a, _ in b.pairs}

        def shown_of(run: Run) -> list[Results]:
            """The runs of a base that something stands beside."""
            return [r for r in run.each.values() if str(r.folder) in used]

        ours = shown_of(first) or list(first.each.values())
        cut = {} if _stateless(ours[0]) else {name: its.edges for name, its in (bands or {}).items()}
        own = [self._see(r, asked, without, cut) for r in ours]
        lone = {b.base.name: b.base for b in beside.values() if b.base.name not in (base, *beside)}
        others = {name: [self._see(r, asked, without, cut) for r in shown_of(run)] for name, run in lone.items()}
        warned = {n: notes for n, b in beside.items() if (notes := self._notes(b, without, len(shown_of(b.base))))}
        top = own[0]
        if _stateless(ours[0]):
            gone = saved_runs.why_no_state(ours[0].meta)
            warned[base] = [f"it keeps no tables ({gone}), so the rows of each table are not known"]
        elif asked:
            with self._lock:
                if meant := self._ask(ours[0], lambda index: index.notes(asked)):
                    warned[base] = meant
        if top.note:
            warned.setdefault(base, []).append(top.note)
        columns, sides = self._columns(beside, asked, without, cut)
        strangers = self._other_households([side.first for side in sides])
        if sums is not None:
            if why := {**refused, **cannot}:
                raise SpecError("; ".join(f"{name}: {said}" for name, said in why.items()))
            columns, sides = _summed(columns, sides, sums)
        shown, left_out, unlike = _panels(base, own, sides, others, self._about_rows, cut)
        for name, note in dict.fromkeys([*((s.run, s.note) for s in sides if s.note), *unlike]):
            warned.setdefault(name, []).append(note)

        try:
            have = segments.read(extends.chain_of(self.root)[0])
        except SpecError as exc:  # what is wrong in the project now is no reason not to look at its runs
            have = {}
            warned.setdefault(base, []).append(f"{_said(exc)}, so no segment is listed")
        named = next((n for n, s in have.items() if segments.same(s.filters, asked)), None) if asked else None
        shown = [replace(s, counts=counts) for s in shown]
        rows = _rows(shown, top, asked, left_out)
        heads, panels_ = _heads(rows, shown, own, sides)
        said = {
            "base": base,
            "columns": columns,
            "refused": refused,
            "cannot": cannot,
            "warned": {name: "; ".join(notes) for name, notes in warned.items()},
            "other_households": strangers,
            "filters": asked,
            "segment": named,
            "segments": [{"name": n, "description": s.description, "filters": s.filters} for n, s in have.items()],
            "studies": [range_over_runs.inputs(b.run.folder) for b in beside.values() if b.run.kind == STUDY],
            "levels": _levels(own, sides, others, asked),
            "heads": heads,
            "panels": panels_,
            "left_out": left_out,
            "command": _command(beside, asked, named),
        }
        return View(said, first, ours, beside, without, warned, shown, rows)

    def _tabs(self, seen: View, panels: Sequence[str]) -> dict[str, dict[str, str]]:
        """Each panel -> `could` and `map` -> why the base can't show the panel there, and `shadow` -> why none of the runs can; "" where it
        may."""
        run = seen.ours[0]
        runs = [run, *(b.run.first for b in seen.beside.values() if b.run.kind != STUDY)]
        none = "no run has shadow prices of it"
        priced = {name: "" if any(shadow_pricing.has(r, name) for r in runs) else none for name in panels}
        if _stateless(run):
            gone = "the run keeps no tables"
            return {name: {"could": gone, "map": gone, "shadow": priced[name]} for name in panels}
        with self._lock:
            asked, placed = self._ask(run, lambda index: (index.no_choice_sets(), where_it_changed.cannot(index)))
        gone = f"{run.name} does not have it"
        return {
            name: {"could": asked.get(name, gone), "map": placed.get(name, gone), "shadow": priced[name]}
            for name in panels
        }

    def pair(self, base: str, name: str, anyway: bool = False) -> tuple[Run, Beside]:
        """The base, and a run beside it as `look` puts it there, without their tables."""
        first = self._run(base)
        return first, self._pair(first, self._run(name), anyway)

    def households(self, base: str, run: str, anyway: bool = False) -> str:
        """What to know of the households of a run beside another, where they are others; else ""."""
        return self._other_households([self.pair(base, run, anyway)[1].pairs[0]])["says"]

    def _other_households(self, pairs: Iterable[tuple[Results, Results]]) -> dict:

        def other(a: Results, b: Results) -> bool:
            return _keep(self._others, (_key(a), _key(b)), KEPT, partial(other_households, a, b))

        with self._lock:
            those = [pair for pair in pairs if other(*pair)]
            return {"runs": [b.name for _, b in those], "says": said_of_households(those)}

    def spread(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str] | None,
        anyway: Collection[str],
        panel: str,
        key: Sequence[object],
        nest: bool = False,
        bases: Mapping[str, str] | None = None,
        bands: Mapping[str, Bands] | None = None,
    ) -> dict:
        """One row of a panel of `view` in every seed and every draw behind it (core.compare_results.range_over_runs). key: as the row has
        it; nest: it is one of the panel's `groups`."""
        view = self.look(base, runs, filters, anyway, bases=bases, bands=bands)
        shown = next((s for s in view.shown if s.panel.name == panel), None)
        if shown is None:
            raise SpecError(f"there is no panel {panel!r} of these runs")
        own, pairs = each_table(shown, key, nest)
        ours = [_seed_of(view.base, r) for r in view.ours]
        out: dict = {"base": range_over_runs.points(ours, [(None, x) for x in own]) if len(ours) == len(own) else []}
        columns: dict[str, dict] = {}
        for name, b in view.beside.items():
            if b.run.kind != STUDY:
                if name in pairs:
                    columns[name] = {
                        "points": range_over_runs.points([_seed_of(b.run, r) for _, r in b.pairs], pairs[name])
                    }
                continue
            was = pairs[name][0][0] if name in pairs else None  # what the project as it is stands beside
            its = {c["name"]: c for c in view.said["columns"] if c["run"] == name}
            before = {c["scenario"]: its[c["beside"]]["scenario"] for c in its.values() if c["beside"] in its}
            with self._lock:
                found = range_over_runs.of_study(b.run.folder, view.said["filters"], shown, key, nest, was, before)
            columns |= {n: found[c["scenario"]] for n, c in its.items() if n in pairs and c["scenario"] in found}
        return {**out, "columns": columns}

    def told(self, b: Beside) -> list[str]:
        """What the run was told differently than the base, in any of its seeds."""
        out: list[str] = []
        for a, r in b.pairs:
            with self._lock:
                told = _keep(self._told, (_key(a), _key(r)), KEPT, partial(told_differently, a, r))
            out += told
        return list(dict.fromkeys(out))

    def reading(self) -> tuple[Path | None, int, int]:
        """The run whose tables are being worked out, for a page that waits to say so, and how many of the question's runs it
        came to, of how many."""
        return self._reading, sum(self._runs.values()), len(self._runs)

    def columns(self, run: str, table: str) -> list[dict]:
        """What a filter on this table can be on, as the run has it: `Index.columns`."""
        return self.of_table(run, table, lambda index: index.columns(table))

    def distinct(self, run: str, table: str, columns: Sequence[str]) -> dict[str, int]:
        """How many different values each column holds in the run: `Index.distinct`."""
        return self.of_table(run, table, lambda index: {c: index.distinct(table, c) for c in columns})

    def values(self, run: str, table: str, column: str, filters: Mapping[str, str] | None = None) -> dict:
        """What the column holds in the rows the filters keep: `Index.values`."""
        return self.of_table(run, table, lambda i: i.values(table, column, i.masks(dict(filters or {}))))

    def rows(self, run: str, table: str, filters: Mapping[str, str] | None = None) -> tuple[int, int]:
        """How many rows of the table the filters keep in the run, and how many it has."""
        return self.of_table(run, table, lambda i: i.rows(i.masks(dict(filters or {})))[table])

    def kept(self, run: str, table: str, filters: Mapping[str, str]) -> tuple[pl.Series, pl.Series]:
        """The keys of the rows of the table that the filters keep in the run, and those of the households they are of."""

        def ask(index: Index) -> tuple[pl.Series, pl.Series]:
            mask = index.masks(segments.parse("filter", dict(filters)).filters).get(table)
            rows = np.arange(index.heights[table]) if mask is None else np.flatnonzero(mask)
            homes = index.households_of(table)[rows]
            top = next(name for name, level in index.tree.items() if level.parent is None)
            return index.keys(table)[rows], index.keys(top)[homes[homes >= 0]]

        return self.of_table(run, table, ask)

    def notes(self, run: str, filters: Mapping[str, str]) -> list[str]:
        """What a person may not have meant in filters that can be read, as the run has it: `Index.notes`."""
        with self._lock:
            return self._ask(self._run(run).first, lambda index: index.notes(filters))

    def could(
        self,
        run: str,
        panel: str = "",
        filters: Mapping[str, str] | None = None,
        by: tuple[str, str] | None = None,
        likely: int = 0,
    ) -> dict:
        """What the choosers of a decision could choose in the run (of several seeds, the first), beside what they chose
        (core.compare_results.could_choose)."""
        first, asked = self._run(run).first, segments.parse("filter", dict(filters)).filters if filters else {}
        if _stateless(first):
            raise SpecError(
                f"{run} kept its results only ({saved_runs.why_no_state(first.meta)}), so what its people could choose can't be worked "
                "out: run it again with --option save.state=true"
            )
        with self._lock:
            still = saved_runs.claim(first.folder)
            found = self._ask(
                first, lambda i: could_choose.could(i, self._about_rows(i.decl), panel, asked, by, likely)
            )
            still()
            return {"run": run, **found}

    def shadow(self, runs: Sequence[str], panel: str) -> dict:
        """The shadow pricing of a model in each of these runs (of several seeds, in the first), which no filter reaches
        (core.compare_results.shadow_pricing)."""
        kinds = {name: self._run(name) for name in dict.fromkeys(runs)}
        without = {
            name: "a study keeps none of its runs' shadow prices" for name, r in kinds.items() if r.kind == STUDY
        }
        its = {name: r.first for name, r in kinds.items() if r.kind != STUDY}
        if not any(shadow_pricing.has(r, panel) for r in its.values()):
            raise SpecError(f"none of these runs has shadow prices of {panel!r}")
        out = shadow_pricing.side_by_side(panel, its, without)
        seeded = [name for name in out["runs"] if kinds[name].kind == SEEDS]
        kept = next((r for name, r in its.items() if name in out["runs"] and not _stateless(r)), None)
        about, says = {"among": "zones", "column": None}, dict[str, str]()
        if kept is not None:
            with self._lock:
                about, says = self._ask(kept, lambda index: shadow_pricing.about(index, panel))
        named = [[{"value": s, "label": says.get(s, s)} for s in group] for group in out["segments"]]
        return {**out, **about, "segments": named, "seeded": seeded}

    def everyone(self, run: str) -> list[tuple[Panel, Table]]:
        """Each panel of the run (of several seeds, the first) with its table under no filter: `Index.tables`."""
        with self._lock:
            return self._ask(self._run(run).first, lambda i: [(i.shown.shown[n], t) for n, t in i.tables({}).items()])

    def worked_out(self, run: str, summary: Summary) -> pl.DataFrame:
        """The table of any summary, one of the project or not, of the run's every row: `Index.worked_out`."""
        with self._lock:
            return self._ask(self._run(run).first, lambda index: index.worked_out(summary))

    def where(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str] | None = None,
        anyway: Collection[str] = (),
        run: str = "",
        panel: str = "",
        key: str = "",
        nest: bool = False,
        at: str = "",
        by: str | None = None,
        bases: Mapping[str, str] | None = None,
    ) -> dict:
        """Where one of the runs of `view` differs from what it stands beside: the change of one decision, zone by zone or by larger
        areas (core.compare_results.where_it_changed). run: "" for the base on its own. The others of the runs count as in `view`: a household that any
        of them skipped is left out."""
        view = self.look(base, runs, filters, anyway, bases=bases)
        b = view.beside.get(run)
        base = b.base.name if b is not None else base
        if run and b is None:
            why = {**view.said["refused"], **view.said["cannot"]}.get(run, f"it does not stand beside {base}")
            raise SpecError(f"{run} can't be shown on a map: {why}")
        if b is not None and b.run.kind == STUDY:
            raise SpecError(f"{run} is a study, whose runs keep no tables, so it can't be shown on a map; {ONE_RUN}")
        pairs = b.pairs if b is not None else [(r, r) for r in view.ours]
        for one in {str(r.folder): r for pair in pairs for r in pair}.values():
            if _stateless(one):
                raise SpecError(
                    f"{one.name} kept its results only ({saved_runs.why_no_state(one.meta)}), so where its rows are can't be told: run "
                    "it again with --option save.state=true"
                )
        filters = view.said["filters"]
        with self._lock:
            whys = self._ask(pairs[0][0], where_it_changed.cannot)
            if len({self._ask(one, where_it_changed.zones) for one in pairs[0]}) > 1:
                why = f"{run} has other zones than {base}, so there is nothing to compare zone by zone"
                return {"run": run, "base": base, "panel": panel, "panels": dict.fromkeys(whys, why), "why": why}
            panel = panel or where_it_changed.first(view.panels, whys, run)
            if whys.get(panel, "") or panel not in view.panels:
                why = whys.get(panel) or "there is no such decision in these runs"
                return {"run": run, "base": base, "panel": panel, "panels": whys, "why": why}
            asked = self._ask(
                pairs[0][0],
                lambda i: where_it_changed.asked(i, view.panels[panel], key, nest, at, by, run, self.larger),
            )

            def count(one: Results) -> pl.DataFrame:
                return self._ask(one, lambda index: where_it_changed.counted(index, asked, filters, view.without))

            own = [count(a) for a, _ in pairs]
            found = None
            if b is not None:
                homes = [tuple(self._ask(one, lambda index: index.homes) for one in pair) for pair in pairs]
                found = where_it_changed.change(list(zip(own, map(count, (r for _, r in pairs)))), homes, asked.n)
            return {
                "run": run,
                "base": base,
                "why": "",
                **where_it_changed.said(asked, whys, where_it_changed.alone(own, asked.n), found),
            }

    def gains(
        self,
        base: str,
        runs: Sequence[str],
        filters: Mapping[str, str] | None = None,
        anyway: Collection[str] = (),
        run: str = "",
        by: tuple[str, str] | None = None,
        on_map: bool = False,
        area: str | None = None,
        given_up: Callable[[], bool] = lambda: False,
        bases: Mapping[str, str] | None = None,
    ) -> dict | None:
        """What one of the runs of `view` is worth to the people of what it stands beside, in money and minutes: for everyone, and for
        each group of a column or by where they live (core.compare_results.who_gains). None once `given_up` says that nobody waits for it any more."""
        of = {name: (bases or {}).get(name, base) for name in (*runs, run)}
        first, b = self.pair(of[run], run, run in anyway)
        head = {"run": run, "base": first.name}
        if STUDY in (first.kind, b.run.kind):
            return {**head, "why": f"a study's runs keep no tables, so nothing says who gains; {ONE_RUN}"}
        if why := next((why for pair in b.pairs if (why := benefits.why_not(*pair))), ""):
            return {**head, "why": why}
        asked = segments.parse("filter", dict(filters)).filters if filters else {}
        found = []
        for a, r in b.pairs:  # outside the lock: it takes long the first time, and reads the runs on its own
            try:
                found.append(benefits.people(a, r, given_up))
            except SpecError as exc:
                return {**head, "why": _said(exc)}
        pairs = [f for f in found if f is not None]
        if len(pairs) < len(found):
            return None
        if why := who_gains.nothing_counted(pairs):
            return {**head, "why": why}
        more = [name for name in dict.fromkeys(runs) if name not in (base, run)]
        beside = [b, *(self.pair(of[name], name, name in anyway)[1] for name in more)]
        without = frozenset().union(*(one.skipped() for each in beside for pair in each.pairs for one in pair))
        ours = b.pairs[0][0]
        model = benefits.model_of(ours.declarations) if ours.declarations is not None else None
        assert model is not None and model[2].benefits is not None  # why_not looked
        about = model[2].benefits
        with self._lock:
            still = saved_runs.claim(ours.folder)
            theirs = self._changed_alone(b.pairs[0][1])
            said = self._ask(
                ours, lambda i: who_gains.said(i, about, pairs, asked, without, by, on_map, area, theirs, self.larger)
            )
            still()
        return {**head, "why": "", **said}

    def _changed_alone(self, run: Results) -> dict[str, dict[str, str]]:
        """The segments that the run's scenario changes something for alone, with their filters; none where the project does not have
        them any more."""
        names = run.meta.get("scenario_groups") or ()
        try:
            have = segments.read(extends.chain_of(self.root)[0]) if names else {}
        except SpecError:
            return {}
        return {n: have[n].filters for n in names} if have.keys() >= set(names) else {}

    def on_network(self, base: str, run: str = "", anyway: bool = False) -> network.Runs:
        """The base, and the run beside it, for what they put on roads and lines: of several seeds those that both have. run: ""
        for the base on its own."""
        if not run:
            return {base: list(self._run(base).each.values())}
        first, b = self.pair(base, run, anyway)
        for one in (first, b.run):
            if one.kind == STUDY:
                raise SpecError(f"{one.name} is a study, whose runs keep no roads or lines; {ONE_RUN}")
        return {base: [a for a, _ in b.pairs], run: [r for _, r in b.pairs]}

    def zones(self, run: str) -> tuple[list, list[tuple[Areas, Mapping[object, str]]]]:
        """The zones of a run (of several seeds, the first), and the columns that put them together, each with what its values stand for."""

        def ask(index: Index) -> tuple[list, list[tuple[Areas, Mapping[object, str]]]]:
            found = by_zone.areas(index.decl, index.zones, lambda name: index.stored(index.zones, name))
            return index.keys(index.zones).to_list(), [(a, index.meaning(index.zones, a.column)) for a in found]

        with self._lock:
            return self._ask(self._run(run).first, ask)

    def of_table(self, run: str, table: str, question: Callable[[Index], T]) -> T:
        """What the run (of several seeds, the first) answers about a table that filters reach."""

        def ask(index: Index) -> T:
            if table not in index.tree:
                raise SpecError(f"no filter reaches {table!r}: it belongs to no household; try {', '.join(index.tree)}")
            return question(index)

        with self._lock:
            return self._ask(self._run(run).first, ask)

    # ---------------------------------------------------------------- which runs, and whether they can stand together
    def _run(self, name: str) -> Run:
        """The finished run or runs of this name: runs/NAME, or runs/NAME/seed_K for one seed."""
        head, _, seed = name.partition("/")
        folder = self._elsewhere.get(name) or saved_runs.run_folder(self.root, head)
        if seed and name not in self._elsewhere:
            saved_runs.check_name(seed)
            folder = study_runs.run_folder(folder, seed) if study_runs.is_study(folder) else folder / seed
        if study_runs.is_study(folder):
            own = study_runs.run_of(folder, study_runs.run_name("base", 0))
            return Run(name, STUDY, folder, {0: self._results(own, name)})
        if seeds.is_seeds(folder):
            done = {k: self._results(f, name) for k, f in seeds.finished(folder).items()}
            if not done:
                raise SpecError(f"no seed of {name} has finished yet")
            return Run(name, SEEDS, folder, done)
        if not saved_runs.is_run(folder):
            raise SpecError(f"there is no saved run {name!r}")
        run = self._results(folder, name)
        return Run(name, RUN, folder, {int(run.meta.get("seed") or 0): run})

    @staticmethod
    def _results(folder: Path, name: str) -> Results:
        """A finished run, called as it was asked for."""
        run = Results.of(folder, "compare")
        return Results(run.folder, {**run.meta, "name": name})

    def _about(self, run: Run) -> dict:
        meta = run.first.meta
        rates = {t: r for t, r in (meta.get("sample_rates") or {}).items() if r != 1}
        whole = ", ".join(f"{100 * r:.3g}% of {t}" for t, r in rates.items()) or "all households"
        luck, reached = f"seed {meta.get('seed')}", all(r.meta.get("saved_run", True) for r in run.each.values())
        scenarios: list[str] = []
        if run.kind == SEEDS:
            luck = f"{len(run.each)} seeds"
        if run.kind == STUDY:
            study = study_runs.read(run.folder)
            luck, reached = _several(_draws(study), "draw"), False
            meta = {
                **meta,
                "scenario": None,
                "scenario_extends": None,
                "scenario_groups": None,
                "base_run": None,
                "ended": study.get("ended"),
            }
            scenarios = [s for s, draws in study_runs.by_draw(study).items() if s != study_runs.BASE and 0 in draws]
        return {
            "name": run.name,
            "kind": run.kind,
            "scenario": meta.get("scenario"),
            "extends": list(meta.get("scenario_extends") or ()),  # the scenarios that it starts from, the nearest first
            "groups": list(meta.get("scenario_groups") or ()),  # the segments that it changes something for alone
            # the run that run --base gave it instead, by its name here
            "base_run": str(meta.get("base_run") or "").removeprefix(f"{saved_runs.RUNS}/"),
            "scenarios": scenarios,  # of a study: those that have a column each, beside that of its project as it is
            "ended": meta.get("ended"),
            "about": f"{whole}, {luck}",
            "network": [] if run.kind == STUDY else network.carried(run.first),  # what it put its trips on
            "benefits": run.kind != STUDY and self._tells_who_gains(run.first),
            "filters": reached,  # whether any filter reaches it; else only the segments worked out as it ended
        }

    def _tells_who_gains(self, run: Results) -> bool:
        """Whether a model of the run says what a dollar or a minute is worth."""
        key = _key(run)
        if key not in self._tells:
            self._tells[key] = benefits.told_by(run)
        return self._tells[key]

    def _pair(self, base: Run, run: Run, anyway: bool) -> Beside:
        """Each of the run's seeds with the base's run of that seed. Runs without a common seed are of other people, and
        stand in their order when they are asked for anyway."""
        both = [k for k in base.each if k in run.each]
        notes = []
        if both:
            pairs = [(base.each[k], run.each[k]) for k in both]
            if len(both) < len(
                {k for r in (base, run) for k in (seeds.read(r.folder)["seeds"] if r.kind == SEEDS else r.each)}
            ):
                which = f"seed {both[0]} is" if len(both) == 1 else f"seeds {', '.join(map(str, both))} are"
                notes.append(
                    f"only {which} in both {base.name} and {run.name}, so the change is of {_these(both, 'it')} alone"
                )
        else:
            pairs = list(zip(base.each.values(), run.each.values()))
        why = next((said for a, b in pairs if (said := other_people(a, b))), "")
        if why and not anyway:
            raise OtherPeople(why)
        return Beside(base, run, pairs, [why, *notes] if why else notes, bool(why))

    def _agree(
        self, base: Run, beside: dict[str, Beside], asked: Mapping[str, str], cannot: dict[str, str]
    ) -> frozenset[int]:
        """The households to leave out of every run: those that any of them skipped. A run that can't be shown without them,
        or under these filters, goes from `beside` to `cannot`, and its own skipped households then count for nothing."""
        while True:
            pairs = [pair for b in beside.values() for pair in b.pairs]
            of = {str(r.folder): r for pair in pairs for r in pair} or {str(r.folder): r for r in base.each.values()}
            skipped = {name: r.skipped() for name, r in of.items()}
            without = frozenset().union(*skipped.values()) if pairs else frozenset()
            gone: dict[str, str] = {}
            for name, b in beside.items():
                for a, r in b.pairs:
                    if _stateless(a) and (extra := skipped[str(r.folder)] - skipped[str(a.folder)]):
                        gone[name] = f"{_cannot_leave_out(a, len(extra))} that {name} skipped"
                    elif b.run.kind != STUDY:
                        try:
                            self._see(r, asked, without)
                        except WRONG as exc:
                            gone[name] = _said(exc)
                if b.run.kind == STUDY and name not in gone:
                    try:
                        self._sides(b.run, asked)
                    except WRONG as exc:
                        gone[name] = _said(exc)
            if not gone:
                return without
            cannot.update(gone)
            for name in gone:
                del beside[name]

    def _notes(self, b: Beside, without: frozenset[int], used: int) -> list[str]:
        """What to know of a run that is shown: that it is of other people, that some seeds or households are left out of
        it, and what it was told differently than the base. used: the seeds of its base that are shown."""
        out = list(b.notes)
        if not out and len(b.pairs) < used:
            out.append(f"{b.run.name} is beside {len(b.pairs)} of the {used} seeds of {b.base.name} here")
        skipped = {r.name: len(r.skipped()) for pair in b.pairs for r in pair}
        by = [f"{n} by {name}" for name, n in skipped.items() if n]
        if by and b.run.kind == STUDY:
            out.append(f"some runs skipped households ({', '.join(by)}), and the study's own numbers are with them")
        elif by:
            out.append(
                f"the households that a run skipped are left out of all ({', '.join(by)}), but for the trips in the "
                "matrices, roads and transit"
            )
        return list(dict.fromkeys([*out, *self.told(b)]))

    # ---------------------------------------------------------------- what the runs say
    def _ask(self, run: Results, question: Callable[[Index], T]) -> T:
        """What the open run answers. A run that was made again since is another run; one whose index lost its files, or that
        can have more than when it was opened, is opened again."""
        key = _key(run)
        if key in self._open and self._open[key].outdated:
            del self._open[key]

        def index() -> Index:
            found = _keep(self._open, key, OPEN, lambda: opened(run.folder))
            found.also(self._own_summaries())
            return found

        try:
            return question(index())
        except FolderGone:
            self._open.pop(key, None)
            return question(index())

    def _own_summaries(self) -> dict[tuple[str, str], Summary]:
        """The summaries that the project's own files say now, so that one that is new counts the runs that are there."""
        files = sorted((self.root / "packages").glob("*/models/summaries.yaml"))
        stamp = [(f, (s := f.stat()).st_mtime_ns, s.st_size) for f in files]
        if stamp != self._summaries[0]:
            try:
                folders = [layer.folder for layer in extends.chain_of(self.root)[0]]
            except SpecError:
                folders = [self.root]
            self._summaries = stamp, own_summaries(folders, [f.parents[1].name for f in files])
        return self._summaries[1]

    def _see(
        self, run: Results, asked: Mapping[str, str], without: frozenset[int], cut: Mapping[str, Edges] | None = None
    ) -> _Seen:
        """The run's tables under the filters. cut: a model that chooses a zone -> where its distances are cut into bands, for those that
        are not shown in the usual ones."""
        if cut and not _stateless(run):
            return self._in_bands(run, asked, without, cut)
        key = (_key(run), tuple(sorted(asked.items())), without, repr(self._own_summaries()))

        self._comes_to(run.folder)

        def look() -> _Seen:
            self._reading = run.folder
            still = saved_runs.claim(run.folder)
            try:
                found = self._look(run, asked, without)
            except Exception:
                still()  # the files are another run's by now, or gone: that says more than what could not be read
                raise
            finally:
                self._reading = None
            still()
            return found

        with self._lock:
            found = _keep(self._seen, key, KEPT, look)
            if found.no_skims:
                self._seen.pop(key, None)
            return found

    def _in_bands(
        self, run: Results, asked: Mapping[str, str], without: frozenset[int], cut: Mapping[str, Edges]
    ) -> _Seen:
        seen = self._see(run, asked, without)
        its = {
            name: edges for name, edges in cut.items() if name in seen.tables and can_be_cut(seen.panels.shown[name])
        }

        def work_out(index: Index) -> dict[str, Table | str]:
            masks = index.masks(asked, without)
            return {name: index.in_bands(name, edges, masks) for name, edges in its.items()}

        with self._lock:
            still = saved_runs.claim(run.folder)
            found = self._ask(run, work_out) if its else {}
            still()
        why = {name: t for name, t in found.items() if isinstance(t, str)}
        shown = {name: p for name, p in seen.panels.shown.items() if name not in why}
        for name in its.keys() - why.keys():
            shown[name] = replace(shown[name], summary=replace(shown[name].summary, bins=its[name]))
        tables = {name: t for name, t in {**seen.tables, **found}.items() if not isinstance(t, str)}
        return replace(seen, panels=Panels(shown, {**seen.panels.left_out, **why}), tables=tables)

    def _look(self, run: Results, asked: Mapping[str, str], without: frozenset[int]) -> _Seen:
        if self.models or asked or without:
            seen = self._look_at_all(run, asked, without)
        else:
            seen = self._look_at_written(run)
        if self.models:
            return seen
        summaries = {name: p for name, p in seen.panels.shown.items() if p.step is None}
        return replace(seen, panels=replace(seen.panels, shown=summaries))

    def _look_at_written(self, run: Results) -> _Seen:
        """The project's summaries as the run wrote them, with what its lots of households say of their ranges where its rows
        can be counted."""
        shown, decl = _declared(run, of_models=False)
        written = results_only_runs.from_summaries(run.folder)
        try:
            seen = self._look_at_all(run, {}, frozenset())
        except FolderGone:
            raise
        except Exception:  # Python code of the project may stop for any reason, and what the run wrote is there
            return _Seen(shown, decl, written, run.folder, levels(decl))
        its = {name: replace(t, lots=_lots_for(t.frame, seen.tables.get(name))) for name, t in written.items()}
        # what the project has got or changed since the run wrote its own
        later = {n: p for n, p in seen.panels.shown.items() if p.step is None and _since(p, shown.shown.get(n))}
        its |= {name: seen.tables[name] for name in later}
        left_out = {n: why for n, why in seen.panels.left_out.items() if n not in shown.shown} | shown.left_out
        return replace(seen, panels=Panels({**shown.shown, **later}, left_out), tables=its)

    def _look_at_all(self, run: Results, asked: Mapping[str, str], without: frozenset[int]) -> _Seen:
        if _stateless(run):
            return self._look_kept(run, asked, without)

        def seen(index: Index) -> _Seen:
            masks = index.masks(asked, without)
            tables, rows = index.tables(masks), index.rows(masks)
            lots = index.in_lots(masks)
            return _Seen(index.shown, index.decl, tables, run.folder, index.tree, rows, lots, no_skims=index.no_skims)

        return self._ask(run, seen)

    def _look_kept(self, run: Results, asked: Mapping[str, str], without: frozenset[int]) -> _Seen:
        """What a run that keeps no tables worked out as it ended."""
        extra = without - run.skipped()
        if extra:
            raise SpecError(f"{_cannot_leave_out(run, len(extra))} that other runs skipped")
        have = results_only_runs.read(run.folder)
        sets = {results_only_runs.EVERYONE: ({}, have.everyone), **have.segments}
        name = next((n for n, (f, _) in sets.items() if segments.same(f, asked)), None)
        if name is None:
            raise SpecError(
                f"{run.name} keeps no tables ({saved_runs.why_no_state(run.meta)}), so a filter reaches it only as a segment that was "
                "saved before it ran: save this filter as a segment, and run it again"
            )
        shown, decl = _declared(run)
        reached = have.reached.get(name, results_only_runs.Reached({}, {}))
        return _Seen(shown, decl, sets[name][1], run.folder, levels(decl), reached.rows, reached.lots, kept_only=True)

    def _sides(self, study: Run, asked: Mapping[str, str]) -> list:
        """The study's columns: the project as it is, then each scenario it ran."""
        with self._lock:
            self._comes_to(study.folder)
            self._reading = study.folder
            try:
                return studies.sides(study.folder, dict(asked))
            finally:
                self._reading = None

    def _comes_to(self, folder: Path) -> None:
        if folder in self._runs:
            self._runs[folder] = True

    def _about_rows(self, decl: Declarations) -> About:
        with self._lock:  # an About holds its declarations, so no others have their id while it is here
            return _keep(self._abouts, (id(decl),), OPEN, lambda: About.of(decl))

    def _columns(
        self,
        beside: Mapping[str, Beside],
        asked: Mapping[str, str],
        without: frozenset[int],
        cut: Mapping[str, Edges],
    ) -> tuple[list[dict], list["_Side"]]:
        """What stands beside the base: a column for each run, and several for a study, as JSON says them and with their
        tables."""
        columns, sides = [], []
        for name, b in beside.items():
            about = self._about(b.run)
            said = {"run": name, "beside": b.base.name, "kind": b.run.kind}
            said |= {"scenario": about["scenario"], "about": about["about"]}
            if b.run.kind != STUDY:
                seen = [(self._see(a, asked, without, cut), self._see(r, asked, without, cut)) for a, r in b.pairs]
                n = len(b.pairs)
                known = all(s.lots for pair in seen for s in pair)
                held = f"its {n} seeds" if n >= seeds.FEWEST else HOUSEHOLDS if known else None
                columns.append({"name": name, **said, "n": n, "range": held})
                tables, rows = [(a.tables, r.tables) for a, r in seen], [(a.rows, r.rows) for a, r in seen]
                one, lots = seen[0][1], [(a.lots, r.lots) for a, r in seen]
                sides.append(_Side(name, name, b.pairs[0], one.panels, one.decl, tables, rows, lots, note=one.note))
                continue
            shown, decl = _declared(b.run.first)
            found = {side.scenario: side for side in self._sides(b.run, asked)}
            undrawn = {s: self._undrawn(b.run, side) for s, side in found.items()}
            for scenario, side in found.items():
                before = found[side.beside]  # the project of the study as it is, for that itself too
                drawn = {"n": side.draws, "range": _held(side.draws) if side.ranges else None}
                columns.append({"name": side.name, **said, "scenario": scenario, **drawn})
                if side.beside is not None:
                    columns[-1]["beside"] = before.name
                changed = side is not before
                first = (undrawn[side.beside], undrawn[scenario]) if changed else b.pairs[0]
                pair = (before if changed else self._see(first[0], asked, without)).tables, side.tables
                ranges = side.ranges, changed, side.of_value
                sides.append(_Side(side.name, name, first, shown, decl, [pair], [], [], *ranges, side.note))
        return columns, sides

    def _undrawn(self, study: Run, side: studies.Side) -> Results:
        """The run behind a column of a study in which nothing is drawn, called as the column."""
        run = study_runs.run_name(side.scenario or study_runs.BASE, 0)
        return self._results(study_runs.run_folder(study.folder, run), side.name)


@dataclass(frozen=True)
class _Side:
    """One column's tables."""

    name: str
    run: str  # the name it was asked for
    first: tuple[Results, Results]  # what it stands beside, and its own run: the first seed's, or that without draws
    panels: Panels
    decl: Declarations
    pairs: Sequence[
        tuple[Mapping[str, Table], Mapping[str, Table]]
    ]  # what the change is from, and its own: name -> table
    rows: Sequence[tuple[Counts, Counts]]  # table -> its rows, as _Seen has them
    lots: Sequence[
        tuple[Mapping[str, np.ndarray], Mapping[str, np.ndarray]]
    ]  # and what each lot of households adds to them
    ranges: Mapping[str, pl.DataFrame] = field(default_factory=dict)  # of a study, also of a model's nests
    of_change: bool = False
    of_value: Mapping[str, pl.DataFrame] = field(default_factory=dict)
    note: str = ""  # what to know of its tables
    weights: Sequence[float] | None = None  # as a Column has them

    def counted(self, table: str) -> bool:
        """Whether it is known how many of the table's rows the filters keep, in every run of the column. Not of a run
        that keeps no tables, nor of a study."""
        return bool(self.rows) and all(table in rows for pair in self.rows for rows in pair)


def _summed(
    columns: list[dict], sides: list[_Side], sums: Mapping[str, Mapping[str, float]]
) -> tuple[list[dict], list[_Side]]:
    """The columns that are asked for in place of those of the runs."""
    of, about = {side.name: side for side in sides}, {c["name"]: c for c in columns}
    out: tuple[list[dict], list[_Side]] = [], []
    for name, weights in sums.items():
        its = [of[run] for run, x in weights.items() if x]
        each = [about[side.name] for side in its]
        known = all(c["range"] for c in each)
        out[0].append({**each[0], "name": name, "run": name, "scenario": None, "range": HOUSEHOLDS if known else None})
        pairs, rows, lots = ([x for side in its for x in getattr(side, what)] for what in ("pairs", "rows", "lots"))
        numbers = [weights[side.name] / len(side.pairs) for side in its for _ in side.pairs]  # of each seed as much
        out[1].append(replace(its[0], name=name, run=name, pairs=pairs, rows=rows, lots=lots, note="", weights=numbers))
    return out


def _panels(
    called: str,
    own: list[_Seen],
    sides: list[_Side],
    others: Mapping[str, Sequence[_Seen]],
    about: Callable[[Declarations], About],
    cut: Collection[str] = (),
) -> tuple[list[Shown], dict[str, str], list[tuple[str, str]]]:
    """The panels of the base and of the runs beside it, the models first; model or summary -> why it has none; and (run,
    what to say of it) of its panels that count something else than the base's of the same name, or that it lacks. others: the runs
    that some of the sides are beside, which are no side themselves. cut: those whose distances are in bands that a person picked."""
    top = own[0]
    left_out = dict(top.panels.left_out)
    found: dict[str, tuple[Panel, Declarations]] = {n: (p, top.decl) for n, p in top.panels.shown.items()}
    for side in sides:
        left_out = {**side.panels.left_out, **left_out}
        for name, panel in side.panels.shown.items():
            found.setdefault(name, (panel, side.decl))
    shown: list[Shown] = []
    unlike: dict[str, list[str]] = {}
    lacks: dict[tuple[str, str], list[str]] = {}  # (run, why) -> the panels it has not, though others do
    for name, (panel, decl) in sorted(found.items(), key=lambda f: f[1][0].step is None):
        every = [seen.tables.get(name) for seen in own]
        every += [tables.get(name) for side in sides for pair in side.pairs for tables in pair]
        narrowed = any(t is not None and t.narrowed for t in every)
        whole = written(top.folder, panel) if panel.summary.kind == "python" else None
        ranged = [of[name] for side in sides for of in (side.ranges, side.of_value) if name in of]
        frames = [*(t.frame for t in every if t is not None), *ranged, *([] if whole is None else [whole])]
        types = types_in_all(frames)
        base = [t for seen in own if (t := usable(seen.tables.get(name), narrowed, types)) is not None]
        columns = []
        gone = {} if base else {called: _why(name, [seen.tables for seen in own])}
        for side in sides:
            theirs = side.panels.shown.get(name)
            pairs = [
                (usable(a.get(name), narrowed, types), usable(b.get(name), narrowed, types)) for a, b in side.pairs
            ]
            lost = [a is None or b is None for a, b in pairs]
            if theirs is None or (any(lost) if side.weights else all(b is None for _, b in pairs)):
                gone[side.run] = _why(name, [b for _, b in side.pairs])
                continue
            same = _same_columns([*base, *(t for pair in pairs for t in pair if t is not None)])
            if same and alike(panel, theirs):
                nests = f"{name}/groups"
                ranges, of_value = (
                    {n: retyped(of[n], types) for n in (name, nests) if n in of} for of in (side.ranges, side.of_value)
                )
                its = ranges.get(name), ranges.get(nests), side.of_change, of_value.get(name), of_value.get(nests)
                columns.append(Column(side.name, pairs, *its, side.weights, study=not side.rows))
            elif name not in unlike.setdefault(side.run, []):
                unlike[side.run].append(name)
        tables = base or [b for c in columns for _, b in c.pairs if b is not None]
        if not tables:
            none = "it can't be worked out for the rows that the filters keep"
            left_out.setdefault(name, next(filter(None, gone.values()), none))
            continue
        left_out.pop(name, None)
        for run, why in gone.items():
            if why:
                lacks.setdefault((run, why), []).append(name)
        whole = None if whole is None else retyped(whole, types)
        lone = {
            n: [t for s in seen if (t := usable(s.tables.get(name), narrowed, types)) is not None]
            for n, seen in others.items()
            if (theirs := seen[0].panels.shown.get(name)) is not None and alike(panel, theirs)
        }
        lone = {n: its for n, its in lone.items() if its and _same_columns([*tables, *its])}
        shown.append(Shown(panel, about(decl), keys_for(panel, tables, whole), base, columns, others=lone))
    notes = [(run, f"no {', '.join(names)}: {why}") for (run, why), names in lacks.items()]
    for run, those in unlike.items():
        if fixed := [name for name in those if name in cut]:
            notes.append(
                (run, f"no {', '.join(fixed)}: it keeps no tables, so it has the standard distance bands only")
            )
        if names := [name for name in those if name not in cut]:
            them = "it is" if len(names) == 1 else "they are"
            notes.append(
                (run, f"it works out {', '.join(names)} in another way than {called}, so {them} not beside it")
            )
    return shown, left_out, notes


def _why(name: str, tables: Sequence[Mapping[str, Table]]) -> str:
    """Why a run has no table of this panel for the rows that the filters keep, when it says so."""
    return next((t[name].why for t in tables if name in t and t[name].why), "")


def _rows(shown: list[Shown], top: _Seen, asked: Mapping[str, str], left_out: dict[str, str]) -> dict[str, dict]:
    """name -> the panel as JSON has it."""
    out = {}
    for s in shown:
        rows = made(s)
        if isinstance(rows, str):
            left_out[s.panel.name] = rows
        else:
            out[s.panel.name] = {**_what(s, top, asked), **rows}
    named = {(s.panel.package, s.panel.summary.name): s.panel.name for s in shown if s.panel.step is None}
    for s in shown:
        if s.panel.summary.kind == "python" and (panel := out.get(s.panel.name)) and panel["one"]:
            parts = [named.get((s.panel.package, name), "") for name in s.panel.summary.summaries]
            panel.update(ratio([out[name] for name in parts if name in out], top.tree, asked))
    return out


def _heads(
    rows: Mapping[str, dict], shown: list[Shown], own: list[_Seen], sides: list["_Side"]
) -> tuple[list[dict], list[dict]]:
    """The panels of one number, and the others. How many rows a table of households has is not among them where the levels
    say it of the base and of every column, unless there is nothing else."""
    known = [t for t in own[0].tree if all(seen.rows for seen in own) and all(side.counted(t) for side in sides)]
    plain = {s.panel.name for s in shown if counts_a_level(s.panel, known)}
    one = {s.panel.name for s in shown if s.panel.name in rows and rows[s.panel.name].pop("one")}
    heads = [p for name, p in rows.items() if name in one]
    return [h for h in heads if h["name"] not in plain] or heads, [p for name, p in rows.items() if name not in one]


def _what(shown: Shown, top: _Seen, asked: Mapping[str, str]) -> dict:
    """What a panel is: its name, what it counts, and how many rows are behind it."""
    panel = shown.panel
    s, tables = panel.summary, shown.base or [b for c in shown.columns for _, b in c.pairs if b is not None]
    counts = [t.rows for t in tables if t.rows is not None]
    rows = round(sum(counts) / len(counts)) if counts else None
    return {
        "name": panel.name,
        "package": panel.package,
        "step": panel.step,
        "stage": panel.stage,
        "table": s.table,
        "kind": s.kind,
        "says": s.description,
        "by": [*s.by, *([s.share_of] if s.share_of else [])],
        "rows": rows,
        "few": rows is not None and rows < FEW,
        "bins": shown.about.measured(panel),
        "cut": can_be_cut(panel)
        and bool(shown.base)
        and not top.kept_only,  # whether a person can pick the bands of its distances
        "divided_by": None,  # of a ratio: core.compare_results.row_kinds.ratio
        "narrowed": all(t.narrowed for t in tables),
        "not_narrowed_by": _not_by(panel, top, asked) if any(t.narrowed for t in tables) else list(asked),
    }


def _not_by(panel: Panel, seen: _Seen, asked: Mapping[str, str]) -> list[str]:
    """The tables whose filters do not reach the panel. A Python summary is reached by those that reach a summary it is
    worked out from, and by none when it reads tables itself."""

    def counted(p: Panel) -> set[str] | None:
        """The tables whose rows it counts; None when that can't be told."""
        s = p.summary
        if s.kind != "python":
            return {str(s.table)}
        if s.reads:
            return None
        own = {q.summary.name: q for q in seen.panels.shown.values() if q.step is None and q.package == p.package}
        found = [counted(own[name]) if name in own else None for name in s.summaries]
        return None if None in found else set().union(*(f for f in found if f is not None))

    reached = {up for t in counted(panel) or () if t in seen.tree for up in above(seen.tree, t)}
    return [t for t in asked if t not in reached]


def counts_a_level(panel: Panel, tree: Collection[str]) -> bool:
    """Whether the panel is how many rows a table of households has, and nothing else."""
    s = panel.summary
    return s.kind == "stat" and s.stat == "count" and s.where is None and not s.by and s.table in tree


def _levels(
    own: list[_Seen], sides: list[_Side], others: Mapping[str, Sequence[_Seen]], asked: Mapping[str, str]
) -> list[dict]:
    """The tables that belong to households, and how many of their rows the filters keep: the mean over the base's seeds. others: as
    `_panels` has them."""
    own = [seen for seen in own if seen.rows]  # a run that keeps no tables does not say
    if not own:
        return []
    top, out = own[0], []
    for table, level in top.tree.items():
        each = {side.name: [(a[table][0], b[table][0]) for a, b in side.rows] for side in sides if side.counted(table)}
        lots = {side.name: [(a[table], b[table]) for a, b in side.lots] for side in sides if side.name in each}
        kept = [seen.rows[table][0] for seen in own]
        lone = {n: [s.rows[table][0] for s in seen] for n, seen in others.items() if all(table in s.rows for s in seen)}
        out.append(
            {
                "table": table,
                "parent": level.parent,
                "kept": round(sum(kept) / len(own)),
                "rows": round(sum(seen.rows[table][1] for seen in own) / len(own)),
                "filter": asked.get(table),
                "narrowed_by": [t for t in above(top.tree, table)[1:] if t in asked],
                **one_row(kept, each, lots, {side.name: side.weights for side in sides}, lone),
            }
        )
    return out


def _command(beside: Mapping[str, Beside], asked: Mapping[str, str], segment: str | None) -> str | None:
    """The command that prints the same, a line for each run that others stand beside; one line without --base where each stands beside
    the run that the command itself would pick."""
    if not beside or (asked and segment is None):
        return None

    def line(names: Sequence[str], base: str | None) -> str:
        flags = [f"--segment {segment}"] if asked else []
        if not asked and len(names) == 1 and beside[names[0]].run.kind != STUDY:
            flags.append("--models")  # which several runs, a segment and a study have by themselves
        flags += ["--anyway"] if any(beside[n].anyway for n in names) else []
        return " ".join([f"choicegraph compare {','.join(names)}", *([f"--base {base}"] if base else []), *flags])

    of: dict[str, list[str]] = {}
    for name, b in beside.items():
        of.setdefault(b.base.name, []).append(name)
    if len(of) > 1 and all(_usual(b) for b in beside.values()):
        return line(list(beside), None)
    return "\n".join(line(names, base) for base, names in of.items())


def _usual(b: Beside) -> bool:
    """Whether a run stands beside the one that `choicegraph compare` compares it with when nobody says which."""
    try:
        found = nearest(b.run.folder)
    except WRONG:
        return False
    return found is not None and found == b.base.folder.resolve()


# --------------------------------------------------------------------------- small things
def written(folder: Path, panel: Panel) -> pl.DataFrame | None:
    """The table for everyone of one of the project's summaries, as the run in `folder` wrote it. None for a model."""
    path = Layout(folder).summaries(panel.package) / f"{panel.summary.name}.csv"
    return pl.read_csv(path, infer_schema_length=None) if panel.step is None and path.is_file() else None


def _as_base(run: Run) -> Run:
    """The run, as something stands beside it."""
    if run.kind == STUDY:
        raise SpecError(
            f"{run.name} is a study, which can't be the base: pick a run or a folder of seeds, or {run.name}/"
            f"{study_runs.FIRST}, its run of the project as it is"
        )
    return run


def _since(panel: Panel, own: Panel | None) -> bool:
    """Whether a summary is another than the one of its name that the run's own project had, or had none."""
    return own is None or repr(panel.summary) != repr(own.summary)


def _lots_for(frame: pl.DataFrame, counted: Table | None) -> np.ndarray | None:
    """What the lots add to the rows of a table as the run wrote it, when it holds the numbers that are counted now."""
    if counted is None or counted.lots is None or counted.frame.shape != frame.shape:
        return None
    for column, at in counted.frame.schema.items():
        if at.is_float():
            wrote = frame[column].cast(pl.Float64, strict=False) if column in frame.columns else pl.Series([None])
            ours, theirs = (x.cast(pl.Float64).fill_null(np.nan).to_numpy() for x in (counted.frame[column], wrote))
            if not np.allclose(ours, theirs, rtol=1e-6, equal_nan=True):
                return None
    return counted.lots


def _keep(held: "OrderedDict[tuple, T]", key: tuple, most: int, make: Callable[[], T]) -> T:
    """What was made for this key before, or made now. The `most` asked for last are held."""
    if key not in held:
        held[key] = make()
    held.move_to_end(key)
    while len(held) > most:
        held.popitem(last=False)
    return held[key]


def _seed_of(run: Run, one: Results) -> tuple[str, int]:
    """What one run of several seeds is called, and its seed."""
    seed = next((k for k, r in run.each.items() if r is one), int(one.meta.get("seed") or 0))
    return (f"{run.name}/{seeds.PREFIX}{seed}" if run.kind == SEEDS else run.name), seed


def _key(run: Results) -> tuple:
    """What tells a run from another in its folder: each has a key of its own (core.saved.runs)."""
    return str(run.folder), run.meta.get("key"), run.meta.get("ended")


def _stateless(run: Results) -> bool:
    return not run.meta.get("saved_run", True)


def _cannot_leave_out(run: Results, n: int) -> str:
    why = saved_runs.why_no_state(run.meta)
    return f"{run.name} keeps no tables ({why}), so it can't be shown without the {_several(n, 'household')}"


def _declared(run: Results, of_models: bool = True) -> tuple[Panels, Declarations]:
    """The panels of a run, from its own copy of the project."""
    config = run.folder / saved_runs.CONFIG
    root, meta = saved_runs.project_of(run.folder, run.meta), run.meta
    use = config if config.is_dir() else None
    scenario = meta.get("scenario") if use else saved_runs.scenario_of(run.folder, meta, root)
    decl = ProjectDecl.load(root, use, flow=meta.get("flow"), scenario=scenario).declarations(meta["packages"])
    return panels(decl, meta["packages"], of_models), decl


def _same_columns(tables: list[Table]) -> bool:
    return len({frozenset(t.frame.columns) for t in tables}) == 1


def _draws(study: dict) -> int:
    """How many draws of a study have finished."""
    return sum(
        name.startswith("base_") and name[5:].isdigit() and int(name[5:]) > 0 for name in study_runs.finished(study)
    )


def _held(draws: int) -> str:
    """How many of a study's runs lie in a range (core.saved.study_ranges)."""
    return f"all {_several(draws, 'run')}" if draws < FEW_DRAWS else f"9 in 10 of its {_several(draws, 'run')}"


def _several(n: int, what: str) -> str:
    return f"{n:,} {what}{'' if n == 1 else 's'}"


def _these(names: Collection, one: str = "it is") -> str:
    return one if len(names) == 1 else {"it": "them"}.get(one, "they are")


def _said(error: BaseException) -> str:
    """The first line of what went wrong."""
    return str(error.args[0] if error.args else error).splitlines()[0]
