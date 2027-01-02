"""The dashboard's tables of a run that keeps its results only (`save: {state: false}`), as the drawn runs of a study do.

The rows of such a run are gone once it has ended, so no filter can reach them later. It leaves its tables as it ends: every
panel for everyone, and every panel for each segment of the project's segments.yaml, with the filters the segment had then.

    outputs/panels.parquet      the rows of all these tables, one table after another
      its metadata              for everyone and each segment: its filters, and the rows and columns of each panel

A run that a batch makes (core.extra_runs) keeps its rows until the batch has read them. Its tables have
what each lot of households adds to the value of the row (LOTS_OF, core.result_tables.chance_margin) and to the count behind a share
(COUNTS_OF), so its changes have a range of chance too.

A filter that is not one of these segments needs a new run (`choicegraph study NAME --again`), or one that keeps its state.

A run in blocks leaves the same file. Each block adds up its own households (`write_part`), and the combine phase puts the
shares together (`write`). What a block cannot add up it works out itself, from the columns that `reads` names: a table or
a filter that reads skims, which the last road assignment may change after the blocks, or columns of the whole region.

A table that cannot be worked out is left out, and the run's log says why: a finished run is never lost for one.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ...errors import DataError, SpecError
from ..packages.declarations import Declarations
from ..reporting import run_log
from ..saved import runs
from ..settings import segments as saved_segments
from ..settings.options import STATE_OPTION
from ..settings.project_settings import ProjectDecl
from ..settings.segments import Segment
from ..tables.summaries import Summary, compute, merged, whole_region
from ..world.links import partitioned_entities
from ..world.run_folder_layout import Layout
from . import chance_margin
from .filter_reach import levels
from .index import Index, Table, none_of
from .tables_shown import Panel, Panels, panels

if TYPE_CHECKING:
    from ..project import Project

FILE = runs.PANELS
EVERYONE = ""  # the name of the set of tables without filters, as no segment can be called
LOTS_OF, COUNTS_OF = "lots", "counts"  # the columns of what each lot adds; the others are called by their number
Filters = Mapping[str, str]  # table -> the rows it keeps, as an expression
Masks = Mapping[str, "np.ndarray | None"]  # table -> which of its rows the filters keep (None: all of them)
Parts = Mapping[str, Mapping[str, list[Table]]]  # segment -> panel -> what each block adds to it


@dataclass(frozen=True)
class Kept:
    """The tables a run left."""

    everyone: dict[str, Table]  # panel -> its table
    segments: dict[str, tuple[dict[str, str], dict[str, Table]]]  # segment -> its filters then, and its tables
    reached: dict[str, Reached] = field(default_factory=dict)  # segment -> the rows it reaches, where the run says


@dataclass(frozen=True)
class Reached:
    """How many rows of each table the filters keep."""

    rows: dict[str, tuple[int, int]]  # table -> those kept, and all
    lots: dict[str, np.ndarray]  # table -> what each lot of households adds to those kept


# --------------------------------------------------------------------------- before the run
def to_keep(decl: ProjectDecl, declarations: Declarations, options: Mapping[str, Any]) -> dict[str, Segment] | None:
    """The segments whose tables a run with these options works out as it ends; None for a run that keeps its state,
    whose rows can be counted at any time. A mistake in segments.yaml is an error here, before the first step."""
    if decl.save.keeps_state(options.get(STATE_OPTION)):
        return None
    return checked(decl, declarations)


def checked(decl: ProjectDecl, declarations: Declarations) -> dict[str, Segment]:
    """The segments of the project; an error when one of them is not right."""
    out = saved_segments.read(decl.chain)
    wrong = [line for segment in out.values() for line in saved_segments.problems(segment, declarations)]
    if wrong:
        raise SpecError("\n  - ".join([f"{saved_segments.FILE} is not right, so nothing was run:", *wrong]))
    return out


# --------------------------------------------------------------------------- at the end of a run
def write(
    project: Project,
    segments: Mapping[str, Segment],
    folder: str | Path,
    parts: Parts | None = None,
    done: Mapping[str, Mapping[str, pl.DataFrame]] | None = None,
) -> None:
    """Leave the tables of a run that has ended in its folder.
    parts: of a run in blocks, what the blocks added up (`read_parts`). done: package -> name -> the summaries worked
    out already, of which the Python ones are not worked out again."""
    shown = panels(project.declarations, project.packages).shown
    parts = parts or {}
    every = Index(project, Panels(shown, {}))
    reached = {name for name, p in shown.items() if every.reached(p)}
    # what the blocks did not count, in one index: it reads each table once for all the segments
    rest = {n for n in shown if any(n not in parts.get(name, {}) for name, _ in _sets(segments))}
    index = Index(project, Panels({n: p for n, p in shown.items() if n in rest and p.summary.kind != "python"}, {}))
    sets: list[tuple[str, Filters, Mapping[str, Table | None]]] = []
    for name, filters in _sets(segments):
        given = {} if name else done or {}
        some = {n: p if not filters or n in reached else None for n, p in shown.items()}
        tables = _worked_out(project, index, some, name, filters, parts.get(name, {}), given)
        if tables is not None:
            sets.append((name, filters, tables))
    write_sets(Layout(folder).outputs / FILE, sets)


def write_with_lots(index: Index, segments: Mapping[str, Segment], folder: str | Path) -> None:
    """Leave in the folder of a saved run that still has its rows, open as `index`, all that a page of changes asks of them:
    the tables for everyone and for each segment, and what each lot of households adds to every row."""
    sets: list[tuple[str, Filters, Mapping[str, Table | None]]] = []
    reached: dict[str, dict] = {}
    for name, filters in _sets(segments):
        try:
            masks = index.masks(filters)
        except (SpecError, DataError, pl.exceptions.PolarsError):  # a word for a column of numbers: no such rows
            continue
        found = index.tables(masks)
        sets.append((name, filters, {p: t if t.narrowed or not filters else None for p, t in found.items()}))
        added = {table: [round(float(x), 6) for x in its] for table, its in index.in_lots(masks).items()}
        reached[name] = {"rows": index.rows(masks), "lots": added}
    write_sets(Layout(folder).outputs / FILE, sets, {"reached": reached}, with_lots=True)


def _worked_out(
    project: Project,
    index: Index,
    shown: Mapping[str, Panel | None],
    segment: str,
    filters: Filters,
    parts: Mapping[str, list[Table]],
    done: Mapping[str, Mapping[str, pl.DataFrame]],
) -> dict[str, Table | None] | None:
    """panel -> its table of the rows the filters keep, in the order of `shown`, where a panel that the filters do not
    reach is None. One that cannot be worked out is not there, but for a summary whose Python code cannot do with the rows
    they keep, whose table says why. The log says of each why, and None is for filters that fail.
    index: of the panels that the parts do not have."""
    lost: dict[str, str] = {}
    reached = {name: p for name, p in shown.items() if p is not None}
    rest = [name for name, p in reached.items() if p.summary.kind != "python" and name not in parts]
    try:
        masks: Masks = index.masks(filters) if filters and rest else {}
    except Exception as exc:  # whatever it is, the run has ended well
        run_log.say(f"dashboard: no tables of the segment {segment}: {_first_line(exc)}", show=False)
        return None
    counted = {**parts, **{name: [t] for name, t in _partial(index, rest, masks, lost).items()}}
    found: dict[str, Table] = {}

    def one(panel: Panel) -> pl.DataFrame:
        """The panel's table, after those of the summaries it is worked out from."""
        s = panel.summary
        if panel.name in found:
            return found[panel.name].frame
        if s.kind != "python":
            if panel.name not in counted:
                raise SpecError(lost.get(panel.name, "it could not be counted"))
            pieces = counted[panel.name]
            frame, rows = merged(s, [t.frame for t in pieces]), sum(t.rows or 0 for t in pieces)
        elif (given := done.get(panel.package, {}).get(s.name)) is not None:
            frame, rows = given, None
        else:
            made = {name: one(_summary(reached, panel.package, name)) for name in s.summaries}
            declarations = project.declarations
            package, skims = declarations.packages[panel.package], project.world.current_skims()
            frame, rows = compute(s, package, project._summary_table, skims, made, declarations.constants), None
        found[panel.name] = Table(frame, rows)
        return frame

    out: dict[str, Table | None] = {}
    for name, panel in shown.items():
        if panel is None:
            out[name] = None
            continue
        try:
            one(panel)
            out[name] = found[name]
        except Exception as exc:  # also the errors of a summary's own Python
            of = f" of the segment {segment}" if segment else ""
            run_log.say(f"dashboard: no table {name}{of}: {_first_line(exc)}", show=False)
            if segment and panel.summary.kind == "python":
                out[name] = none_of(exc)
    return out


def _partial(index: Index, names: Sequence[str], masks: Masks, lost: dict[str, str]) -> dict[str, Table]:
    """panel -> its counts and sums over the rows the masks keep (Index.partial): all at once or, when one of them
    fails, one by one, so that only that one is lost. lost: panel -> why, filled here."""
    if not names:
        return {}
    try:
        found = index.partial(masks)
        lost.update(index.shown.left_out)
        return {name: found[name] for name in names if name in found}
    except Exception as exc:  # whatever it is, the run has ended well
        if len(names) == 1 == len(index.shown.shown):
            lost[names[0]] = _first_line(exc)
            return {}
    each = ((Index(index.project, Panels({n: index.shown.shown[n]}, {})), n) for n in names)
    return {name: t for alone, n in each for name, t in _partial(alone, [n], masks, lost).items()}


def _summary(shown: Mapping[str, Panel], package: str, name: str) -> Panel:
    return next(p for p in shown.values() if p.step is None and (p.package, p.summary.name) == (package, name))


def _first_line(exc: BaseException) -> str:
    return (str(exc).splitlines() or [""])[0] or type(exc).__name__


# --------------------------------------------------------------------------- a run in blocks
def write_part(project: Project, segments: Mapping[str, Segment], save: str | Path) -> None:
    """A block's share, in its save: what its households add to each table that blocks can add up."""
    decl = project.declarations
    divided = partitioned_entities(decl)
    shown = {
        name: p for name, p in panels(decl, project.packages).shown.items() if _by_blocks(p.summary, decl, divided)
    }
    index = Index(project, Panels(shown, {}))
    sets: list[tuple[str, Filters, Mapping[str, Table | None]]] = []
    for name, filters in _sets(segments):
        if not all(_by_blocks(_filter(t, text), decl, divided) for t, text in filters.items()):
            continue
        try:
            masks: Masks = index.masks(filters) if filters else {}
        except Exception:  # it fails in the combine phase too, which says why
            continue
        sets.append((name, filters, dict(_partial(index, list(shown), masks, {}))))
    write_sets(_part_file(save), sets)


def read_parts(saves: Sequence[Path]) -> dict[str, dict[str, list[Table]]]:
    """segment -> panel -> what each block adds, of the tables that every block added up."""
    files = [_part_file(save) for save in saves]
    if not files or not all(f.is_file() for f in files):  # the last steps ran in no block
        return {}
    each = [{s.name: s.tables() for s in read_sets(f)} for f in files]
    return {
        name: {p: [e[name][p] for e in each] for p in tables if all(p in e.get(name, {}) for e in each)}
        for name, tables in each[0].items()
    }


def reads(
    decl: Declarations, packages: Sequence[str], segments: Mapping[str, Segment], parts: Parts
) -> list[tuple[str, set[str]]]:
    """(table, columns) that `write` reads of a run whose blocks added up `parts`: those of the tables left to it, and
    of the filters over them, with the links by which a filter reaches down."""
    tree = levels(decl)
    shown = [p for p in panels(decl, list(packages)).shown.values() if p.summary.kind != "python"]
    out: list[tuple[str, set[str]]] = []
    for name, filters in _sets(segments):
        added = parts.get(name, {})
        rest = [p.summary for p in shown if p.name not in added and (not filters or p.summary.table in tree)]
        out += [(str(s.table), set(s.columns())) for s in rest]
        if filters and rest:
            out += [(t, set(_filter(t, text).columns())) for t, text in filters.items()]
            out += [(level.entity, {level.any_of} if level.any_of else set()) for level in tree.values()]
    return out


def left_to_combine(decl: Declarations, packages: Sequence[str], segments: Mapping[str, Segment]) -> int:
    """How many tables the combine phase counts from every household's rows, as no block can add them up."""
    divided = partitioned_entities(decl)
    counted = [p.summary for p in panels(decl, list(packages)).shown.values() if p.summary.table in divided]
    out = 0
    for _, filters in _sets(segments):
        by_blocks = all(_by_blocks(_filter(t, text), decl, divided) for t, text in filters.items())
        out += sum(not (by_blocks and _by_blocks(s, decl, divided)) for s in counted)
    return out


def _sets(segments: Mapping[str, Segment]) -> Iterator[tuple[str, Filters]]:
    """Everyone, and then each segment: its name and filters."""
    yield EVERYONE, {}
    for name, segment in segments.items():
        yield name, segment.filters


def _filter(table: str, text: str) -> Summary:
    """A filter as a summary that counts the rows it keeps, to ask of it what one can ask of a summary."""
    return Summary("", "stat", table=table, where=text, stat="count")


def _by_blocks(s: Summary, decl: Declarations, divided: frozenset[str]) -> bool:
    """Whether each block can work out its own households' share of the summary."""
    return s.kind != "python" and s.table in divided and whole_region(s, decl, divided) is None


def _part_file(save: str | Path) -> Path:
    return Path(save) / "sums" / FILE


# --------------------------------------------------------------------------- reading it back
def read(folder: str | Path) -> Kept:
    """The tables that the run in `folder` left. A run from before these were kept has its summaries, for everyone."""
    path = Layout(folder).outputs / FILE
    if not path.is_file():
        return Kept(from_summaries(folder), {})
    head = read_head(path)
    everyone, *others = read_sets(path, head)
    tables = everyone.tables()
    reached = {
        name: Reached({t: (n, of) for t, (n, of) in r["rows"].items()}, {t: np.array(x) for t, x in r["lots"].items()})
        for name, r in head.get("reached", {}).items()
    }
    return Kept(tables, {s.name: (s.filters, s.tables(tables)) for s in others}, reached)


def left(folder: str | Path) -> bool:
    """Whether the run left its tables: one that keeps its state did not, nor one from before these were kept."""
    return (Layout(folder).outputs / FILE).is_file()


def found(folder: str | Path, filters: Filters) -> Found | None:
    """Where the tables of one set of filters ({}: everyone) are, whatever the segment is called; None when the run left
    none for them. No table is made yet."""
    path = Layout(folder).outputs / FILE
    head = read_head(path)
    at = next((i for i, s in enumerate(head["sets"]) if saved_segments.same(s["filters"], filters)), None)
    if at is None:
        return None
    sets = read_sets(path, head)
    return Found(sets[at], sets[0])


def filters_of(folder: str | Path) -> dict[str, dict[str, str]]:
    """segment -> its filters, of those the run left tables for."""
    path = Layout(folder).outputs / FILE
    return {s["name"]: s["filters"] for s in read_head(path)["sets"] if s["name"]} if path.is_file() else {}


def from_summaries(folder: str | Path) -> dict[str, Table]:
    """panel -> the summary the run wrote, named as core.result_tables.tables_shown names them."""
    out: dict[str, Table] = {}
    for package in runs.read(folder).get("packages") or ():
        for path in sorted(Layout(folder).summaries(package).glob("*.csv")):
            name = path.stem if path.stem not in out else f"{package}.{path.stem}"
            out[name] = Table(pl.read_csv(path, infer_schema_length=None))
    return out


# --------------------------------------------------------------------------- the file
Sets = Sequence[tuple[str, Filters, Mapping[str, Table | None]]]  # name, filters, tables


def write_sets(path: Path, sets: Sets, about: Mapping[str, Any] | None = None, with_lots: bool = False) -> None:
    """Every table's rows one after another in one frame of few columns, as a file is read a column at a time: the first
    text column of each table is one of them, its second another, and so on for each type. The head says which of them
    each column of a table is. with_lots: what each lot adds to a row goes with it, in the last column."""
    head: list[dict] = []
    frames: list[pl.DataFrame] = []
    places: dict[tuple[pl.DataType, int], int] = {}  # (type, which one of that type in its table) -> column of the file
    for name, filters, tables in sets:
        listed: list[list] = []
        for panel, table in tables.items():
            if table is None:
                listed.append([panel, None, None, None])
                continue
            if table.why:
                listed.append([panel, None, 0, {}, table.why])
                continue
            types = table.frame.dtypes
            at = [places.setdefault((d, types[:i].count(d)), len(places)) for i, d in enumerate(types)]
            listed.append([panel, table.rows, table.frame.height, dict(zip(table.frame.columns, at, strict=True))])
            columns = [c.alias(str(k)) for c, k in zip(table.frame.get_columns(), at, strict=True)]
            for called, its in ((LOTS_OF, table.lots), (COUNTS_OF, table.count_lots)):
                if with_lots and its is not None and table.frame.height:
                    columns.append(pl.Series(called, its.T.astype(np.float32)))
            frames.append(pl.DataFrame(columns))
        head.append({"name": name, "filters": dict(filters), "tables": listed})
    body = pl.DataFrame()
    if frames:
        last = [c for c in (LOTS_OF, COUNTS_OF) if any(c in f.columns for f in frames)]
        body = pl.concat(frames, how="diagonal").select(*(str(k) for k in places.values()), *last)
    text = json.dumps({"sets": head, **(about or {})}, ensure_ascii=False, separators=(",", ":"))
    path.parent.mkdir(parents=True, exist_ok=True)
    body.write_parquet(path, compression="zstd", compression_level=10, statistics=False, metadata={"tables": text})


def read_head(path: Path) -> dict:
    """What the file says of its tables, and `about`."""
    return json.loads(pl.read_parquet_metadata(path)["tables"])


@dataclass(frozen=True)
class Place:
    """Where a file has a table."""

    at: int  # its first row
    height: int
    columns: dict[str, int]  # its columns, and which one of the file each is


@dataclass(frozen=True)
class Set:
    """The tables for everyone or for one segment, in a file."""

    name: str
    filters: dict[str, str]
    listed: list[list]
    at: int  # the first of its rows
    columns: list[pl.Series]  # of the whole file

    def places(self) -> dict[str, Place | None]:
        """panel -> where the file has it; None for one that is everyone's."""
        out: dict[str, Place | None] = {}
        at = self.at
        for panel, _, height, columns, *_ in self.listed:
            out[panel] = None if height is None else Place(at, height, columns)
            at += height or 0
        return out

    def _lots(self, called: str, place: Place) -> np.ndarray | None:
        """What each lot adds to the rows of a table, a line for each lot; None where the file does not say."""
        its = next((c for c in self.columns[-2:] if c.name == called), None)
        if its is None or not place.height or its[place.at] is None:
            return None
        return its.slice(place.at, place.height).to_numpy().reshape(place.height, chance_margin.LOTS).T

    def tables(self, everyone: Mapping[str, Table] | None = None) -> dict[str, Table]:
        """panel -> its table. everyone: whose table a panel has that the filters do not reach."""
        out = {}
        for (panel, place), (_, rows, _, _, *why) in zip(self.places().items(), self.listed, strict=True):
            if why:
                out[panel] = Table(pl.DataFrame(), why=why[0])
            elif place is not None:
                mine = [self.columns[k].slice(place.at, place.height).alias(c) for c, k in place.columns.items()]
                its, counts = (self._lots(called, place) for called in (LOTS_OF, COUNTS_OF))
                out[panel] = Table(pl.DataFrame(mine), rows, lots=its, count_lots=counts)
            elif everyone is not None and panel in everyone:
                out[panel] = replace(everyone[panel], narrowed=False)
        return out


@dataclass(frozen=True)
class Found:
    """The tables of one set of filters, and those of everyone, which the filters may not reach."""

    of: Set
    everyone: Set

    def tables(self) -> dict[str, Table]:
        return self.of.tables(None if self.of is self.everyone else self.everyone.tables())

    @property
    def columns(self) -> list[pl.Series]:
        """Those of the whole file."""
        return self.of.columns

    @property
    def places(self) -> dict[str, Place]:
        """panel -> where the file has it, but for those that it has no table of."""
        wide = {} if self.of is self.everyone else self.everyone.places()
        each = {name: at or wide.get(name) for name, at in self.of.places().items()}
        return {name: at for name, at in each.items() if at is not None and at.columns}


def read_sets(path: Path, head: dict | None = None) -> list[Set]:
    """The sets of tables of a file, in their order. head: its `read_head`, when the caller has it."""
    listed = (head or read_head(path))["sets"]
    columns = pl.read_parquet(path).get_columns()
    starts = np.cumsum([0, *(sum(height or 0 for _, _, height, *_ in s["tables"]) for s in listed)]).tolist()
    return [Set(s["name"], s["filters"], s["tables"], at, columns) for s, at in zip(listed, starts)]
