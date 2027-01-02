"""A run's rows, ready to be counted under any filter.

index = opened(folder)                                   # of a saved run (core.compare_results.run_to_count)
masks = index.masks({"households": "income < 50000"})    # which rows of each table the filters keep
index.tables(masks)["tour_mode_choice"].frame            # as models/summaries.yaml's tables are, of those rows

The first time a run is opened, the columns that the panels read are turned into numbers (core.result_tables.columns) and each panel into a code
for each row (core.result_tables.row_codes), which are kept in the run's folder (core.result_tables.index_files). From then on a question reads
those files alone, and of the run's tables only a column that no filter has named before.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import hashlib
import json
from collections import OrderedDict
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from functools import cached_property, partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar, cast

import numpy as np
import polars as pl

from ..._closest_name import near
from ...compact_columns import WEIGHT
from ...data import Skims
from ...errors import DataError, SpecError
from ..packages.declarations import HOUSEHOLDS
from ..packages.step_dependencies import read_by, stored, to_load
from ..settings.segments import compared_with, filter_tree
from ..tables import table_formulas as cexpr
from ..tables.summaries import Summary, compute, merged
from ..world.run_folder_layout import Layout
from . import (
    by_zone,
    chance_margin,
    choice_sets,
    columns,
    counting,
    filter_choices,
    index_files,
    row_codes,
    run_columns,
    value_names,
)
from .choice_sets import Group, Sets
from .columns import Columns
from .filter_reach import Hung, Level, above, hung, levels, narrow
from .index_files import Arrays, InFolder, InMemory, OnTop
from .row_codes import Coded
from .tables_shown import Panel, Panels, panels
from .value_names import Meanings

if TYPE_CHECKING:
    from ..project import Project

T = TypeVar("T")

HELD = 24  # filters whose answers are kept: as bits, a byte for eight rows
ASKED = 48  # questions whose tables are kept
CUT = 8  # distances cut into bands of a person's own that are kept (`in_bands`)
LONG = 200  # the letters of a filter that a message about it repeats
LOOKED = 20  # the values that a filter names for a column that are looked up in the run, for a note
SAID = 3  # of those that no row has
COUNTS = "#counts"  # after a panel's name: the lots of the counts behind its shares
STEP = 1e-4  # how far a number is moved, as a share of it, to see what moves with it
_CANNOT = (DataError, SpecError, pl.exceptions.PolarsError)  # why a run has no table for a panel


class Masks(dict[str, "np.ndarray | None"]):
    """table -> which of its rows are kept (None: all of them)."""

    asked: tuple = ()  # the filters and the households left out that these are the answer to, when an index gave them


@dataclass(frozen=True)
class Table:
    """One panel of one run under some filters."""

    frame: pl.DataFrame  # as core.tables.summaries.compute makes it
    rows: int | None = None  # how many rows it counts, whatever their weight; None for a Python summary
    narrowed: bool = True  # False: the filters do not reach it, so it is that of everyone
    why: str = ""  # why there is none for the rows that the filters keep; the frame is empty then
    lots: np.ndarray | None = field(
        default=None, repr=False, compare=False
    )  # of its value shown (core.result_tables.chance_margin)
    count_lots: np.ndarray | None = field(default=None, repr=False, compare=False)  # of the counts behind its shares


@dataclass(frozen=True)
class CouldChoose:
    """What the choosers of one panel's model could choose, under some filters (`Index.choice_sets`)."""

    panel: Panel
    sets: Sets
    by: tuple[str, str] | None  # the table and the column of the groups
    groups: list[Group]
    lines: list[choice_sets.Counted]  # everyone, then each group
    nests: list[choice_sets.Counted]


@dataclass
class _Made:
    """What is worked out once of a run. Arrays go by their names."""

    panels: dict[str, Coded] = field(default_factory=dict)  # but the Python ones
    everyone: dict[str, pl.DataFrame] = field(default_factory=dict)  # each panel's table under no filter
    counts: dict[str, int] = field(default_factory=dict)  # the rows that each panel but the Python ones counts then
    left_out: dict[str, str] = field(default_factory=dict)  # a panel that this run cannot have -> why
    heights: dict[str, int] = field(default_factory=dict)  # table -> its rows
    weights: dict[str, str] = field(default_factory=dict)  # table -> the weight of each row, where they differ
    hangs: dict[str, dict[str, str]] = field(default_factory=dict)  # level -> parent, row and other of its Hung
    lots: dict[str, str] = field(default_factory=dict)  # level -> the lot of each row's household
    apart: dict[str, str] = field(default_factory=dict)  # panel -> what each lot adds to its table under no filter
    offered: dict[str, list[dict]] = field(default_factory=dict)  # level -> what its filters can be on, once asked for
    no_skims: str = ""  # why the panels that read skims are left out, where some are and that is why


class Index:
    """What a run's panels hold under any filter. One thread at a time asks it; what it asks for is worked out on several."""

    def __init__(self, project: Project, shown: Panels | None = None) -> None:
        """Of a run in memory. Its rows are made into codes when they are first asked for, and stay in memory with it."""
        self.project = project
        self.decl = project.declarations
        self.tree: dict[str, Level] = levels(self.decl)
        self._asked_for = shown or panels(self.decl, project.packages)
        self._folder: Path | None = None  # of a saved run, whose project then holds no table
        self._arrays: Arrays = InMemory()
        self._read_skims: run_columns.SkimsOfRun | None = None  # those of a saved run
        self._columns = Columns(self.decl, run_columns.OfProject(project), self._arrays, self._skims)
        self._filters: OrderedDict[tuple[str, str], np.ndarray] = OrderedDict()  # the rows each kept, as bits
        self._answers: OrderedDict[tuple, dict[str, Table]] = OrderedDict()
        self._sets: dict[str, Sets] = {}  # panel -> what its choosers could choose, once asked for
        self._no_sets: dict[str, str] = {}  # panel -> why there are none (`no_choice_sets`)
        self._own: tuple[Panels, _Made] | None = None  # what the run's own project asks for, once there is more
        self._later: dict[str, Panel] = {}  # the summaries that the project has got or changed since (`also`)
        self._cut: OrderedDict[tuple, Index] = OrderedDict()  # a panel and its edges -> what counts it so (`in_bands`)
        self._grouped_by: dict[str, tuple[str, str] | None] = {}  # panel -> how to group them where nobody says

    @classmethod
    def of_saved(cls, project: Project, folder: Path, meta: Mapping[str, Any]) -> Index:
        """Of the saved run in this folder, whose run.json is `meta` and whose project was loaded without its tables
        (core.compare_results.run_to_count): read from the folder, and made there the first time."""
        skims = run_columns.SkimsOfRun.given_to(project, meta.get("state") or {})
        index = cls(project)
        index._read_skims = skims
        index._take(folder, meta)
        return index

    def _take(self, folder: Path, meta: Mapping[str, Any]) -> None:
        """Read what was worked out of the saved run in this folder, or work it out."""
        self._folder = folder
        of = {"run": [meta.get(k) for k in ("run_id", "ended", "key")], "columns": self._digest()}
        files = self._arrays = InFolder(folder, of)
        saved = run_columns.OfFolder(folder, self.project)
        self._columns = Columns(self.decl, saved, files, self._skims)
        shown = [(name, p.package, repr(p.summary)) for name, p in self._asked_for.shown.items()]
        steps = [repr(s) for p in self.project.packages for s in self.decl.packages[p].steps]
        code = [Path(m.__file__ or "").read_text(encoding="utf-8") for m in (value_names, filter_choices)]
        for place in (folder, Path(__file__).parents[2]):  # a run that is copied elsewhere takes its index along
            for written in (str(place), place.as_posix(), repr(str(place))[1:-1]):  # as a repr writes one of Windows
                steps = [text.replace(written, "") for text in steps]
        of["panels"] = _digest([shown, steps, {t: repr(e.attrs) for t, e in self.decl.entities.items()}, code])
        try:
            if not self._there(files, of):
                with files.alone():
                    if not self._there(files, of):  # another process may have made it while this one waited
                        self._work_out()
                        saved.check()
                        loose = self._columns.loose()
                        files.write({"of": of, **_said(self._made)}, _tables(self._made), _arrays(self._made), loose)
                        self._columns.forget(loose)
        except OSError:  # a folder that cannot be written, a full disk: it is in memory, for as long as this index is
            if "_made" not in self.__dict__:
                self._work_out()
            saved.check()

    def _there(self, files: InFolder, of: Mapping[str, Any]) -> bool:
        """Take what the folder holds of this run, unless it is to be made. One that was made without the run's skims
        is made again when they are back."""
        found = files.read(of)
        if found is None:
            return False
        made = _read(*found)
        if made.no_skims and made.no_skims != self._why_no_skims():
            return False
        self._made = made
        return True

    def _why_no_skims(self) -> str:
        return "" if self._read_skims is None else self._read_skims.why_not()

    @property
    def no_skims(self) -> str:
        """Why panels that read skims are left out, where they are for that: they can be back when the run is opened again."""
        return self._made.no_skims

    @property
    def outdated(self) -> bool:
        """Whether opening the run again gives more: the skims it was made without are back."""
        return bool(self.no_skims) and self.no_skims != self._why_no_skims()

    def _digest(self) -> str:
        """What the run's columns depend on besides its tables: the formulas and links of the tables, the constants, and the
        code that makes them."""
        derived = {e.name: e.derived for e in self.decl.entities.values()}
        links = [dataclasses.astuple(level) for level in self.tree.values()]
        code = [
            Path(m.__file__ or "").read_text(encoding="utf-8")
            for m in (index_files, row_codes, columns, chance_margin, run_columns)
        ]
        return _digest([derived, links, repr(self.decl.constants), code])

    @cached_property
    def _meanings(self) -> Meanings:
        return Meanings(self.decl, self.project.packages)

    @property
    def _skims(self) -> Skims | None:
        return self.project.world.current_skims()

    # ---------------------------------------------------------------- working it out
    @cached_property
    def _made(self) -> _Made:
        return self._make()

    def _make(self) -> _Made:
        """Every panel's rows as codes, a table at a time."""
        out = _Made()
        by_table: dict[str, list[tuple[str, Panel]]] = {table: [] for table in self.tree}
        for name, panel in self._asked_for.shown.items():
            if panel.summary.kind != "python":
                by_table.setdefault(str(panel.entity), []).append((name, panel))
        for table, its in by_table.items():
            self._make_table(out, table, its)
        return out

    def _work_out(self) -> None:
        """Everything that is kept in the run's folder."""
        self._made = self._make()
        self.tables({})
        for table in self.tree:
            self.columns(table)
        if self._read_skims is not None:
            self._made.no_skims = self._read_skims.refused

    def _make_table(self, out: _Made, table: str, its: list[tuple[str, Panel]]) -> None:
        read, put, level = self._columns, self._arrays.put, self.tree.get(table)
        out.heights[table] = read.height(table)
        weight = read.source.stored(table, WEIGHT)
        if weight is not None and not (weight == 1.0).all():
            out.weights[table] = put(weight.cast(pl.Float64).to_numpy())
        if level is not None and level.parent is not None:
            at = hung(self.decl, read, level)
            sides = {"parent": at.parent, "row": at.row, "other": at.other}
            out.hangs[table] = {k: put(a) for k, a in sides.items() if a is not None}
        self._code(out, its)

    def _code(self, out: _Made, its: list[tuple[str, Panel]]) -> None:
        for name, panel in its:
            try:
                out.panels[name] = row_codes.coded(
                    panel.summary, self._columns, name, self._arrays, self._skims, self.decl.constants
                )
            except _CANNOT as exc:
                out.left_out[name] = _line(exc)
        self._columns.rest()

    def _of_everyone(self, panel: Panel) -> pl.DataFrame:
        """The panel's table under no filter."""
        made, name = self._made, panel.name
        if name not in made.everyone and panel.summary.kind != "python":
            for each, t in self.partial({}).items():
                made.everyone[each] = merged(self._asked_for.shown[each].summary, [t.frame])
                made.counts[each] = t.rows or 0
            apart = self._apart({name: made.everyone[name] for name in made.panels}, {})
            made.apart = {each: self._arrays.put(a) for each, a in apart.items()}
        if name not in made.everyone:
            made.everyone[name] = self._python_of_everyone(panel)
            if (own := self._python_apart(panel, made.everyone[name], self._under_none)) is not None:
                made.apart[name] = self._arrays.put(own)
        return made.everyone[name]

    def _python_of_everyone(self, panel: Panel) -> pl.DataFrame:
        """A Python summary under no filter. One that reads tables is taken as the run wrote it, where it did."""
        s = panel.summary
        if not s.reads:
            return self._python(panel, self._of_everyone, self.project)
        if self._folder is not None:
            written = Layout(self._folder).summaries(panel.package) / f"{s.name}.csv"
            if written.is_file():
                return pl.read_csv(written, infer_schema_length=None)
        project = self.project
        if self._folder is not None:
            project = type(project)._load(self._folder, only=to_load(self.decl, {t: s.wanted(t) for t in s.tables()}))
            project.world.skim_catalog = self.project.world.skim_catalog
        return self._python(panel, self._of_everyone, project)

    def _python(self, panel: Panel, of: Callable[[Panel], pl.DataFrame], project: Project) -> pl.DataFrame:
        """What a Python summary makes of the summaries it takes, `of` each, and of the project's tables."""
        s, package = panel.summary, self.decl.packages[panel.package]
        done = {name: of(self._summaries[panel.package, name]) for name in s.summaries}
        return compute(s, package, project._summary_table, project.world.current_skims(), done, self.decl.constants)

    @property
    def shown(self) -> Panels:
        """The panels of this run: those of its project, without the few whose columns the run does not have."""
        made = self._made
        there = {name: p for name, p in self._asked_for.shown.items() if name not in made.left_out}
        return Panels(there, {**self._asked_for.left_out, **made.left_out})

    def also(self, its: Mapping[tuple[str, str], Summary]) -> None:
        """Have these summaries too, (package, name) -> what the project says of it now. One of a name that the run's own project
        had takes the place of that one, unless it is Python's or a Python summary takes it. They stay in memory: the
        run's folder holds the panels of its own project."""
        if self._own is None:
            self._own = self._asked_for, self._made
        asked_for, made = self._own
        taken = {name for p in asked_for.shown.values() for name in p.summary.summaries}
        had = {name: p for name, p in asked_for.shown.items() if p.step is None}
        models = asked_for.shown.keys() - had.keys()
        want: dict[str, Panel] = {}
        for (package, _), s in its.items():
            told = package in self.project.packages and s.table in self.decl.entities
            if not told or s.kind == "python" or s.name in taken | models:
                continue
            if s.name not in had or repr(had[s.name].summary) != repr(s):  # with what it says of itself
                text = self.meaning(str(s.table), s.share_of) if s.share_of else {}
                want[s.name] = Panel(s.name, package, s, text=text)
        if repr(want) == repr(self._later):
            return
        if not isinstance(self._arrays, OnTop):
            self._arrays = OnTop(self._arrays)
        self._later, self._asked_for = want, Panels({**asked_for.shown, **want}, asked_for.left_out)
        self._made = out = dataclasses.replace(
            made,
            panels=_without(made.panels, want),
            everyone=_without(made.everyone, want),
            counts=_without(made.counts, want),
            left_out=_without(made.left_out, want),
            apart=_without(made.apart, {*want, *(name + COUNTS for name in want)}),
        )
        self._answers.clear()
        self.__dict__.pop("_summaries", None)
        for name, panel in want.items():
            table = str(panel.entity)
            if table not in out.heights:  # no table that hangs on the households, and no panel was of it
                self._make_table(out, table, [(name, panel)])
            else:
                self._code(out, [(name, panel)])
            if name in out.left_out:
                continue
            t = self._counted(table, [panel], None)[name]
            out.everyone[name], out.counts[name] = merged(panel.summary, [t.frame]), t.rows or 0
            apart = self._apart({name: out.everyone[name]}, {})
            out.apart |= {each: self._arrays.put(a) for each, a in apart.items()}

    # ---------------------------------------------------------------- filters
    def masks(self, filters: Mapping[str, str], without: Collection[int] = ()) -> Masks:
        """table -> which of its rows the filters keep. without: households to leave out, with everything of theirs."""
        own = {table: self._kept(table, text) for table, text in filters.items()}
        if without:
            keys = self._columns.source.stored(HOUSEHOLDS, self.decl.entities[HOUSEHOLDS].key)
            assert keys is not None
            there = ~np.isin(keys.to_numpy(), np.fromiter(without, np.int64, len(without)))
            own[HOUSEHOLDS] = there & own[HOUSEHOLDS] if HOUSEHOLDS in own else there
        out = Masks(narrow(self.tree, self._hung, own))
        out.asked = (tuple(sorted((t, cexpr.one_line(text)) for t, text in filters.items())), frozenset(without))
        return out

    def _hung(self, table: str) -> Hung:
        return Hung(**{side: self._arrays.get(name) for side, name in self._made.hangs[table].items()})

    def _kept(self, table: str, text: str) -> np.ndarray:
        """The rows of its own table that a filter keeps."""
        if table not in self.tree:
            raise SpecError(f"no filter reaches {table!r}: it belongs to no household; try {', '.join(self.tree)}")
        at, n = (table, cexpr.one_line(text)), self._made.heights[table]
        if at in self._filters:
            self._filters.move_to_end(at)
            return np.unpackbits(self._filters[at], count=n).view(bool)
        kept = self._work_out_filter(table, text)
        self._filters[at] = np.packbits(kept)
        while len(self._filters) > HELD:
            self._filters.popitem(last=False)
        return kept

    def _work_out_filter(self, table: str, text: str) -> np.ndarray:
        where = f"{table}: {text if len(text) <= LONG else text[:LONG] + '...'}"
        tree = filter_tree(text, f"{table}:")
        if cexpr.aggregates(tree):
            raise SpecError(
                f"{where}: a filter reads the columns of its own rows and those that links lead to, so it cannot count "
                "or add up other rows; make that a column of the table in entities.yaml, and name the column"
            )
        kept = self._columns.kept(table, tree, where)
        self._columns.rest()
        return kept

    def rows(self, masks: Mapping[str, np.ndarray | None]) -> dict[str, tuple[int, int]]:
        """table -> how many of its rows the masks keep, and how many it has."""
        out = {}
        for table in self.tree:
            n, mask = self._made.heights[table], masks.get(table)
            out[table] = (n if mask is None else int(np.count_nonzero(mask)), n)
        return out

    # ---------------------------------------------------------------- what a filter can be on
    def columns(self, table: str) -> list[dict]:
        """The columns a filter on this table can be on (core.result_tables.filter_choices), and `cannot`: why it can't be on this one now."""
        if table not in self._made.offered:
            zones = str(self.project.world.zones)
            for each in self.tree:
                self._made.offered[each] = filter_choices.of_table(
                    self._meanings, self._writers, self._asked_for, self._columns.source, each, zones
                )
        why = self._why_no_skims()
        return [
            {**c, "cannot": why if why and self._wants_skims(table, c["name"]) else ""}
            for c in self._made.offered[table]
        ]

    def distinct(self, table: str, name: str) -> int:
        """How many different values a column holds; 0 where there are too many to list."""
        column = self._columns.of(table, name)
        n = 0 if column is None or column.values is None else int(column.values.drop_nulls().n_unique())
        self._columns.rest()
        return n

    def _wants_skims(self, table: str, name: str) -> bool:
        """Whether the column can only be had by reading skims: it is not among those that were worked out."""
        read = stored(self.decl, read_by(self.decl, table, cexpr.parse(name)))
        return any(where == "skims" for where, _ in read) and not self._columns.has(table, name)

    def values(self, table: str, column: str, masks: Mapping[str, np.ndarray | None]) -> dict:
        """What the column holds in the rows the masks keep (core.result_tables.filter_choices)."""
        found = filter_choices.held(self._meanings, self._columns, self._arrays, table, column, masks.get(table))
        self._columns.rest()
        return found

    def notes(self, filters: Mapping[str, str]) -> list[str]:
        """What a person may not have meant in filters that can be read: a value that no row of the table has, and that
        entities.yaml does not list as a code of the column."""
        out = []
        for table, text in filters.items():
            named: dict[str, list[object]] = {}
            for path, value in dict.fromkeys(compared_with(filter_tree(text, f"{table}:"))):
                named.setdefault(path, []).append(value)
            for path, values in named.items():
                of = cexpr.parse(path)
                if cexpr.constants_read(of):
                    continue
                codes = self.decl.codes_of(*value_names.way(self.decl, table, path)[-1])
                looked = [v for v in values if v not in codes][:LOOKED]
                gone = [v for v in looked if not self._has(table, of, v)]
                out += [f"no {table} have {path} {v!r}{self._instead(table, path, v)}" for v in gone[:SAID]]
                if len(gone) > SAID:
                    out.append(f"no {table} have some more of the values that {path} is compared with")
        self._columns.rest()
        return out

    def _has(self, table: str, column: ast.AST, value: object) -> bool:
        is_it = ast.Compare(cast(ast.expr, column), [ast.Eq()], [ast.Constant(cast(Any, value))])
        return bool(self._columns.kept(table, is_it, f"{table}: {ast.unparse(column)}").any())

    def _instead(self, table: str, path: str, value: object) -> str:
        """What may be meant by a value that the column does not hold."""
        held = self.values(table, path, {})
        have = [v["value"] for v in held.get("values", ()) if isinstance(v["value"], str)]
        found = near(value, have) if isinstance(value, str) else ""
        none = f"; {held['empty']:,} have no value there, which isnull({path}) asks for" if held["empty"] else ""
        return found or none

    # ---------------------------------------------------------------- tables
    def tables(self, masks: Mapping[str, np.ndarray | None]) -> dict[str, Table]:
        """name -> the panel's table of the rows the masks keep."""
        asked = getattr(masks, "asked", None)
        if asked is not None and asked in self._answers:
            self._answers.move_to_end(asked)
            return dict(self._answers[asked])
        out: dict[str, Table] = {}
        filtered = any(m is not None for m in masks.values())
        if filtered:
            for name, t in self.partial(masks).items():
                out[name] = Table(merged(self._asked_for.shown[name].summary, [t.frame]), t.rows, t.narrowed)
            its = self._apart({name: t.frame for name, t in out.items()}, masks)
            for name in out:
                out[name] = dataclasses.replace(out[name], lots=its.get(name), count_lots=its.get(name + COUNTS))
        for name, panel in self._asked_for.shown.items():
            if name not in out and name not in self._made.left_out:
                try:
                    out[name] = self._python_under(panel, out) if filtered else self._under_none(panel)
                except Exception as exc:  # Python code of the project may stop for any reason
                    self._made.left_out[name] = _line(exc)
        found = {name: out[name] for name in self._asked_for.shown if name in out}
        if asked is not None:
            self._answers[asked] = found
            while len(self._answers) > ASKED:
                self._answers.popitem(last=False)
        return dict(found)

    def in_bands(self, name: str, edges: tuple[float, ...], masks: Mapping[str, np.ndarray | None]) -> Table | str:
        """The table of a panel of distances, cut at these edges and not at its own, of the rows the masks keep; or why there is
        none. Nothing of it is written to the run's folder."""
        at = name, edges
        if at not in self._cut:
            panel, one = self._asked_for.shown[name], copy.copy(self)
            panel = dataclasses.replace(panel, summary=dataclasses.replace(panel.summary, bins=edges))
            one._arrays, one._asked_for = OnTop(self._arrays), Panels({name: panel}, {})
            one._answers, one._cut, lots = OrderedDict(), OrderedDict(), dict(self._made.lots)
            one._made = dataclasses.replace(
                self._made, panels={}, everyone={}, counts={}, left_out={}, apart={}, lots=lots
            )
            one._code(one._made, [(name, panel)])
            if why := one._made.left_out.get(name):
                return why  # asked again, its skims may be back
            self._cut[at] = one
            while len(self._cut) > CUT:
                self._cut.popitem(last=False)
        self._cut.move_to_end(at)
        return self._cut[at].tables(masks)[name]

    def _under_none(self, panel: Panel) -> Table:
        frame, made = self._of_everyone(panel), self._made
        its = (made.apart.get(name) for name in (panel.name, panel.name + COUNTS))
        lots_, counts = (None if a is None else np.array(self._arrays.get(a)) for a in its)
        return Table(frame, made.counts.get(panel.name), lots=lots_, count_lots=counts)

    def _python_under(self, panel: Panel, under: Mapping[str, Table]) -> Table:
        """A Python summary under filters. under: the panels that are not Python."""

        def one(other: Panel) -> pl.DataFrame:
            return under[other.name].frame if other.name in under else self._python(other, one, self.project)

        if not self.reached(panel):
            return Table(self._of_everyone(panel), narrowed=False)
        try:
            frame = one(panel)
            its = self._python_apart(panel, frame, lambda p: under.get(p.name) or self._python_under(p, under))
            return Table(frame, lots=its)
        except Exception as exc:  # code that cannot do with so few rows, or none
            return none_of(exc)

    def partial(self, masks: Mapping[str, np.ndarray | None]) -> dict[str, Table]:
        """What a block of households adds to each panel that is not Python: `core.tables.summaries.partial` of the rows the masks
        keep, which `merged` puts together with the other blocks' (the rows are added)."""
        by_table: dict[str, list[Panel]] = {}
        for name in self._made.panels:
            panel = self._asked_for.shown[name]
            by_table.setdefault(str(panel.entity), []).append(panel)
        found = {table: self._counted(table, its, masks.get(table)) for table, its in by_table.items()}
        return {name: found[str(self._asked_for.shown[name].entity)][name] for name in self._made.panels}

    def _counted(self, table: str, its: list[Panel], keep: np.ndarray | None) -> dict[str, Table]:
        """These panels, all of one table, of the rows that `keep` says."""
        made, get = self._made, self._arrays.get
        weight = get(made.weights[table]) if table in made.weights else None
        asked: dict[tuple, counting.Asked] = {}  # two panels may ask for the same
        for panel in its:
            c = made.panels[panel.name]
            if c.codes is not None:
                values = None if c.values is None else get(c.values)
                extremes = c.values is not None and panel.summary.stat in ("min", "max")
                asked[c.codes, c.values, extremes] = counting.Asked(get(c.codes), len(c.groups), values, extremes)
        found = dict(zip(asked, counting.counted(list(asked.values()), keep, weight), strict=True))
        out = {}
        for panel in its:
            c, s = made.panels[panel.name], panel.summary
            if c.codes is None:
                counts = counting.every_row(made.heights[table], keep, weight)
            else:
                counts = found[c.codes, c.values, c.values is not None and s.stat in ("min", "max")]
            out[panel.name] = Table(row_codes.share(s, c.groups, counts), int(counts.rows.sum()), self.reached(panel))
        return out

    def _apart(
        self, frames: Mapping[str, pl.DataFrame], masks: Mapping[str, np.ndarray | None]
    ) -> dict[str, np.ndarray]:
        """What each lot of households adds to the tables of these panels under the masks (core.result_tables.chance_margin), of those that
        it can be told of; under the panel's name and COUNTS, to the counts behind its shares."""
        made, get, out, homes = self._made, self._arrays.get, dict[str, np.ndarray](), self.homes
        for table in self.tree:
            its = [self._asked_for.shown[name] for name in frames if self._asked_for.shown[name].entity == table]
            its = [
                p for p in its if chance_margin.has(p.summary) and len(made.panels[p.name].groups) <= chance_margin.MOST
            ]
            out.update(
                {p.name: np.zeros((chance_margin.LOTS, frames[p.name].height)) for p in its if not self._by_chance(p)}
            )
            shares = [p.name for p in its if p.name in out and p.summary.kind in ("share_of", "bins")]
            out.update({name + COUNTS: out[name] for name in shares})
            its = [p for p in its if p.name not in out]
            if not its:
                continue
            asked: dict[tuple, counting.Asked] = {}
            for c in (made.panels[p.name] for p in its):
                codes = np.ones(made.heights[table], np.uint8) if c.codes is None else get(c.codes)
                values = None if c.values is None else get(c.values)
                asked[c.codes, c.values] = counting.Asked(codes, len(c.groups), values)
            weight = get(made.weights[table]) if table in made.weights else None
            counted = counting.counted(list(asked.values()), masks.get(table), weight, self._lots(table))
            found = dict(zip(asked, counted, strict=True))
            for p in its:
                c = made.panels[p.name]
                if (
                    a := chance_margin.apart(p.summary, c, frames[p.name], found[c.codes, c.values], homes)
                ) is not None:
                    out[p.name], counts = a
                    if counts is not None:
                        out[p.name + COUNTS] = counts
        return out

    def _python_apart(self, panel: Panel, frame: pl.DataFrame, of: Callable[[Panel], Table]) -> np.ndarray | None:
        """What each lot adds to a number that Python code works out of other single numbers, such as the miles per person: how
        fast it goes with each of them, times what the lot adds to that one. None for any other. of: the tables it takes."""
        s = panel.summary
        if (
            s.kind != "python"
            or s.reads
            or not s.summaries
            or frame.shape != (1, 1)
            or not frame.dtypes[0].is_numeric()
        ):
            return None
        parts = {name: of(self._summaries[panel.package, name]) for name in s.summaries}
        if any(t.frame.height != 1 or t.lots is None for t in parts.values()):
            return None
        first, out = float(frame.item()), np.zeros((chance_margin.LOTS, 1))
        for name, t in parts.items():
            shown = chance_margin.value_shown(t.frame.columns, self._summaries[panel.package, name].summary.stat)
            for column in t.frame.columns:
                moved = t.frame.with_columns(pl.col(column) * (1 + STEP))
                given = {n: moved if n == name else p.frame for n, p in parts.items()}
                try:
                    found = self._python(panel, partial(_given, given), self.project).item()
                    by = (float(found) - first) / (STEP * float(t.frame[column][0]))
                except Exception:  # Python code of the project may stop for any reason
                    return None
                if not np.isfinite(by) or (by and column != shown):  # the lots say nothing of its other columns
                    return None
                if column == shown:
                    out += by * np.asarray(t.lots, float)
        return out.astype(np.float32)

    def _by_chance(self, panel: Panel) -> bool:
        """Whether a step of the run made what the panel counts. The rest was read from files, where no chance is: how many
        persons there are, and their ages."""
        s, table = panel.summary, str(panel.entity)
        read = set().union(*(read_by(self.decl, table, cexpr.parse(name)) for name in s.columns()))
        made = self._writers
        return (table, filter_choices.ALL) in made or any(
            at[0] == "skims" or at in made for at in stored(self.decl, read)
        )

    @cached_property
    def _writers(self) -> dict[tuple[str, str], list[str]]:
        return filter_choices.writers_of(self.decl, self.project.graph.touched)

    def in_lots(self, masks: Mapping[str, np.ndarray | None]) -> dict[str, np.ndarray]:
        """table -> how much each lot of households adds to the number of its rows that the masks keep."""
        out = {}
        for table in self.tree:
            if (table, filter_choices.ALL) not in self._writers and not any(m is not None for m in masks.values()):
                out[table] = np.zeros(chance_margin.LOTS)
                continue
            every = counting.Asked(np.ones(self._made.heights[table], np.uint8), 1)
            out[table] = counting.counted([every], masks.get(table), None, self._lots(table))[0].rows
            out[table] = chance_margin.beyond(out[table][:, None], self.homes)[:, 0]
        return {table: its.round(6) for table, its in out.items()}

    @cached_property
    def homes(self) -> np.ndarray:
        """How many households each lot has."""
        return (
            np.bincount(self._lots(HOUSEHOLDS), minlength=chance_margin.LOTS)
            if self.tree
            else np.zeros(chance_margin.LOTS)
        )

    def _lots(self, table: str) -> np.ndarray:
        """The lot of each row's household."""
        made, level = self._made, self.tree[table]
        if table not in made.lots:
            if level.parent is None:
                keys = self._columns.source.stored(table, self.decl.entities[table].key)
                assert keys is not None
                its = chance_margin.lots_of(keys.to_numpy())
            else:
                its = chance_margin.under(self._lots(level.parent), self._hung(table).parent)
            made.lots[table] = self._arrays.put(its)
        return self._arrays.get(made.lots[table])

    def worked_out(self, s: Summary) -> pl.DataFrame:
        """The table of a summary that is none of the run's panels, and no Python one, of every row. Nothing of it is kept."""
        kept, table = OnTop(self._arrays), str(s.table)
        if table not in self._made.heights:
            raise SpecError(f"the run has no table {table!r}; try {', '.join(self._made.heights)}")
        c = row_codes.coded(s, self._columns, s.name, kept, self._skims, self.decl.constants)
        self._columns.rest()
        weight = self._arrays.get(self._made.weights[table]) if table in self._made.weights else None
        if c.codes is None:
            counts = counting.every_row(self._made.heights[table], None, weight)
        else:
            values = None if c.values is None else kept.get(c.values)
            extremes = values is not None and s.stat in ("min", "max")
            asked = counting.Asked(kept.get(c.codes), len(c.groups), values, extremes)
            counts = counting.counted([asked], None, weight)[0]
        return merged(s, [row_codes.share(s, c.groups, counts)])

    def reached(self, panel: Panel) -> bool:
        """Whether filters narrow the panel: it counts rows of a table that belongs to households, or is worked out in
        Python from such tables only. Python code that reads tables itself may do anything with them."""
        s = panel.summary
        if s.kind != "python":
            return s.table in self.tree
        return not s.reads and all(self.reached(self._summaries[panel.package, name]) for name in s.summaries)

    # ---------------------------------------------------------------- where the rows are (core.result_tables.by_zone)
    @property
    def zones(self) -> str:
        """The table of the zones."""
        return str(self.project.world.zones)

    def keys(self, table: str) -> pl.Series:
        """The key of each row of a table."""
        found = self._columns.source.stored(table, self.decl.entities[table].key)
        return pl.Series([], dtype=pl.Int64) if found is None else found

    def stored(self, table: str, column: str) -> pl.Series | None:
        """A column of a table as the run saved it."""
        return self._columns.source.stored(table, column)

    @property
    def heights(self) -> Mapping[str, int]:
        return self._made.heights

    def weights(self, table: str) -> np.ndarray | None:
        """The weight of each row; None where all count 1."""
        name = self._made.weights.get(table)
        return None if name is None else self._arrays.get(name)

    def coded_rows(self, name: str) -> tuple[np.ndarray | None, pl.DataFrame, np.ndarray | None]:
        """The rows of a panel's table as it counts them (core.result_tables.row_codes): the code of each (None: all are of the one group),
        the groups that the codes from 1 stand for, and the value of each row where it has one of its own."""
        c = self._made.panels.get(name)
        if c is None:
            raise SpecError(
                f"there is no {name!r} in this run: {self._made.left_out.get(name, 'its project has none')}"
            )
        codes, values = (None if array is None else self._arrays.get(array) for array in (c.codes, c.values))
        return codes, c.groups, values

    def numbered(self, table: str, path: str, numbers: Mapping[object, int], none: int) -> np.ndarray:
        """For each row, the number that `numbers` has for what it holds in a column; `none` where it has none."""
        column = self._columns.of(table, path)
        if column is None:
            raise SpecError(self._columns.none(table, path))
        if column.values is not None:
            each = np.array([none, *(numbers.get(v, none) for v in column.values.to_list())], np.int32)
            out = each[self._arrays.get(column.array)]
        else:
            held = self._columns.some(column, 0, self._made.heights[table])
            out = held.replace_strict(dict(numbers), default=none, return_dtype=pl.Int32).fill_null(none).to_numpy()
        self._columns.rest()
        return out

    def households_of(self, table: str) -> np.ndarray:
        """The row of the household that each row of a table belongs to."""
        up = [self._hung(each).parent for each in above(self.tree, table)[:-1]]
        return by_zone.led_up(up) if up else np.arange(self._made.heights[table], dtype=np.int32)

    # ---------------------------------------------------------------- what they could choose
    def choice_sets(
        self, name: str, masks: Mapping[str, np.ndarray | None], by: tuple[str, str] | None = None, likely: int = 0
    ) -> CouldChoose:
        """What the choosers of a panel's model could choose, of the rows that the masks keep: everyone, then each group.
        by: the table and the column that the groups are of (None: the column whose groups differ most). likely: an option
        counts where it had a chance of at least this percent, one of choice_sets.LEASTS (0: wherever it was available)."""
        panel = self.shown.shown.get(name)
        if panel is None or panel.entity is None:
            raise SpecError(f"there is no decision {name!r} in this run")
        table, sets = panel.entity, self._sets_of(panel)
        rows = sets.rows["row"].to_numpy()
        keep = None if (mask := masks.get(table)) is None else mask[rows]
        by = by or self._differ_most(panel, sets)
        groups: list[Group] = []
        at = np.full(len(rows), choice_sets.NONE)
        if by is not None:
            groups, at = choice_sets.grouped(self.held_by(table, by, rows), self.meaning(*by))
        weight = self._arrays.get(self._made.weights[table])[rows] if table in self._made.weights else None
        self._columns.rest()
        lines, nests = (
            choice_sets.counted(sets.had(likely, nest), sets.took(nest), at, len(groups), keep, weight)
            for nest in (False, True)
        )
        return CouldChoose(panel, sets, by, groups, lines, nests)

    def no_choice_sets(self) -> dict[str, str]:
        """Each panel -> why what its choosers could choose can't be told; "" where it may."""
        for name, panel in self.shown.shown.items():
            if name not in self._no_sets:
                self._no_sets[name] = choice_sets.why_not(self.project, panel, self._columns.source)
        return {name: self._no_sets[name] for name in self.shown.shown}

    def _sets_of(self, panel: Panel) -> Sets:
        if panel.name not in self._sets:
            self._sets[panel.name] = choice_sets.worked_out(self.project, panel, self._columns.source, self._lend_skims)
        return self._sets[panel.name]

    def _lend_skims(self, part: Project) -> None:
        if self._read_skims is not None:
            part.world.skim_catalog = self._read_skims.catalog()

    def path(self, table: str, by: tuple[str, str]) -> str:
        """A column of a table that the rows belong to, by the links that lead there: person.household.cars."""
        of, column = by
        if table not in self.tree or of not in (way := above(self.tree, table)):
            raise SpecError(
                f"{table} can be grouped by their own columns and those of what they belong to, not of {of}"
            )
        return ".".join([*(str(self.tree[each].link) for each in way[: way.index(of)]), column])

    def held_by(self, table: str, by: tuple[str, str], rows: np.ndarray) -> pl.Series:
        """What these rows hold in a column of their own table or of one that they belong to."""
        found = self.at(table, self.path(table, by), rows)
        if found is None:
            raise SpecError(self._columns.none(*by))
        return found

    def has(self, table: str, path: str) -> bool:
        return self._columns.of(table, path) is not None

    def at(self, table: str, path: str, rows: np.ndarray) -> pl.Series | None:
        """What these rows hold in a column of their own table or at the end of a link path; None where there is none."""
        column = self._columns.of(table, path)
        return None if column is None else self._columns.at(column, rows).alias("value")

    def _differ_most(self, panel: Panel, sets: Sets) -> tuple[str, str] | None:
        """The column whose groups differ most in what they could choose, of those that were there before the model chose and
        that have a few values; None where everyone could choose the same."""
        if panel.name not in self._grouped_by:
            order = [(name, self.decl.packages[name].steps[k].label) for name, k in self.project.plan.steps]
            before = {label for _, label in order[: order.index((panel.package, str(panel.step)))]}
            had, rows = sets.had(), sets.rows["row"].to_numpy()
            best, most = None, 1e-9
            for table in above(self.tree, str(panel.entity)):
                for column in self.columns(table):
                    if (
                        column["more"]
                        or column["cannot"]
                        or column["group"] == "areas"
                        or not before.issuperset(column["steps"])
                    ):
                        continue
                    by = (table, column["name"])
                    values = self.held_by(str(panel.entity), by, rows)
                    if 2 <= values.n_unique() <= choice_sets.GROUPS:
                        groups, at = choice_sets.grouped(values)
                        if (far := choice_sets.apart(had, at, len(groups))) > most * 1.001:
                            best, most = by, far
            self._grouped_by[panel.name] = best
        return self._grouped_by[panel.name]

    def meaning(self, table: str, column: str) -> dict[object, str]:
        """A value of the column -> what the project says it stands for."""
        return self._meanings.of(table, column)

    @cached_property
    def _summaries(self) -> dict[tuple[str, str], Panel]:
        """(package, name) -> the panel of one of the project's summaries."""
        return {(p.package, p.summary.name): p for p in self._asked_for.shown.values() if p.step is None}


# ---------------------------------------------------------------- what is kept in the run's folder
def _without(its: dict[str, T], names: Collection[str]) -> dict[str, T]:
    return {name: x for name, x in its.items() if name not in names}


def _said(made: _Made) -> dict[str, Any]:
    """All of it but the tables, as plain values."""
    codes = {name: [c.codes, c.values] for name, c in made.panels.items()}
    plain = ("left_out", "counts", "heights", "weights", "hangs", "lots", "apart", "offered", "no_skims")
    return {"panels": codes, **{name: getattr(made, name) for name in plain}}


def _arrays(made: _Made) -> set[str]:
    """The names of its arrays."""
    codes = {name for c in made.panels.values() for name in (c.codes, c.values) if name is not None}
    own = {*made.weights.values(), *made.lots.values(), *made.apart.values()}
    return codes | own | {name for sides in made.hangs.values() for name in sides.values()}


def _tables(made: _Made) -> dict[str, pl.DataFrame]:
    groups = {f"groups/{name}": c.groups for name, c in made.panels.items()}
    return {**groups, **{f"everyone/{name}": df for name, df in made.everyone.items()}}


def _read(said: Mapping[str, Any], tables: Mapping[str, pl.DataFrame]) -> _Made:
    everyone = {name.removeprefix("everyone/"): df for name, df in tables.items() if name.startswith("everyone/")}
    codes = {name: Coded(tables[f"groups/{name}"], *names) for name, names in said["panels"].items()}
    rest = {f.name: said[f.name] for f in dataclasses.fields(_Made) if f.name not in ("panels", "everyone")}
    return _Made(codes, everyone, **rest)


def _given(tables: Mapping[str, pl.DataFrame], panel: Panel) -> pl.DataFrame:
    return tables[panel.summary.name]


def none_of(exc: Exception) -> Table:
    """What there is of a Python summary whose code stops when it is given the rows that filters keep."""
    return Table(pl.DataFrame(), why=f"its Python code stops for the rows that the filters keep: {_line(exc)}")


def _digest(said: object) -> str:
    return hashlib.sha256(json.dumps(said, sort_keys=True, default=str).encode()).hexdigest()


def _line(exc: Exception) -> str:
    """What stopped it, in a line."""
    return (str(exc).strip() or type(exc).__name__).splitlines()[0]
