"""What a step sees: StepContext, the rows a model step prepares and the declared views of the world."""

from __future__ import annotations

import ast
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ...compact_columns import WEIGHT, narrow_frame, weighted, widen, without_int128
from ...data import DataContext
from ...engine import CompiledModel, compile_model
from ...errors import DataError, SpecError
from ...kept_logsums import KeptLogsums
from ...random_draws import RandomStreams
from ...spec import ChoiceModel, Lookup
from ...time_windows import Timetable
from ..choices.choice import ChoiceResult, ChoiceSummary, run_prepared
from ..choices.choice_rounds import timetable_for
from ..choices.chunks import all_at_once, bound_chunks, model_chunks, row_chunks
from ..packages.declarations import Declarations, PackageDecl, StepDecl
from ..packages.reads_and_writes import LOG, LOG_IS_READ, Contract
from ..tables import table_formulas as cexpr
from ..tables.matrices import OdMatrices
from ..world.choice_log import LOOP_COLUMNS, ChoiceLog
from ..world.links import partitioned_entities
from ..world.run_folder_layout import Layout
from ..world.run_tables import World
from ..world.table_views import aligned
from .block_processes import BlockTeam, Team
from .loop import LoopState
from .step_checks import not_to_hide
from .steps import ONE_FOR_ALL, OWN_LAST_KEY, ModelStep

if TYPE_CHECKING:
    from ..project import Project


PATH_COLUMNS_MB = 32  # the link paths one batch of derived formulas reads, held at once, in megabytes


def _in_groups(layer: list[tuple[str, Any]], budget: int) -> Iterator[tuple[list[tuple[str, Any]], list[str]]]:
    """The formulas of a layer in batches that read at most `budget` distinct link paths between them
    (one formula at least), with the paths of each batch."""
    group: list[tuple[str, Any]] = []
    paths: set[str] = set()
    for n, tree in layer:
        more = set(cexpr.paths(tree))
        if group and len(paths | more) > budget:
            yield group, sorted(paths)
            group, paths = [], set()
        group.append((n, tree))
        paths |= more
    if group:
        yield group, sorted(paths)


class _Formulas:
    """Formulas on the rows of a table, worked out for any slice of them, each after the ones it reads."""

    def __init__(self, project: "Project", snap, entity: str, trees: dict[str, Any], where: str):
        self.project, self.snap, self.entity = project, snap, entity
        self.layers: list[list[tuple[str, Any]]] = []  # each layer reads only the ones before
        pending = dict(trees)
        while pending:
            ready = [n for n, tree in pending.items() if not cexpr.names(tree) & set(pending)]
            if not ready:
                raise SpecError(f"{where}: derived columns {sorted(pending)} read each other in a loop")
            self.layers.append([(n, pending.pop(n)) for n in ready])
        # the counts and sums of other rows: by the rows, the calls by their text
        self._asked: dict[str, dict[str, ast.Call]] = {}
        for tree in trees.values():
            for agg in cexpr.aggregates(tree):
                self._asked.setdefault(agg.args[0].id, {})[ast.unparse(agg)] = agg  # type: ignore[attr-defined]
        self._owners: list[tuple[list[ast.Call], pl.DataFrame]] | None = None

    @property
    def counted(self) -> set[str]:
        """The tables whose rows the formulas count or sum."""
        return {self.project.declarations.rows_of(self.entity, rows)[1] for rows in self._asked}

    def _counts(self, df: pl.DataFrame, texts: set[str], table) -> list[pl.Series]:
        """These counts and sums of other rows for the rows of df. They are worked out for the whole table when a slice of
        it first asks, and kept, so the other rows are joined and grouped once however many slices there are."""
        if self._owners is None:
            self._owners = [
                (aggs, narrow_frame(owners, skip={"_owner"}))
                for asked in self._asked.values()
                for aggs, owners in self.snap.by_owner(self.entity, list(asked.values()), table)
            ]
        key, out = df[self.project.declarations.entities[self.entity].key], []
        for aggs, owners in self._owners:
            if mine := [agg for agg in aggs if ast.unparse(agg) in texts]:
                out += aligned(key, mine, owners)
        return out

    def over(self, df: pl.DataFrame, table=None) -> pl.DataFrame:
        """df with the formulas' columns. `table(name)`: a table a path ends in, with the columns that steps attached
        (Snapshot.path_values)."""
        skims, constants = self.project.world.current_skims(), self.project.declarations.constants
        # a few calls over many columns (a call costs the same whether the slice is large or small), but the
        # link paths held at once stay under PATH_COLUMNS_MB, so a whole table is not worked out with them all
        budget = max(int(PATH_COLUMNS_MB * 2**20 // (8 * max(df.height, 1))), 1)
        for layer in self.layers:
            for group, paths in _in_groups(layer, budget):
                counts = {ast.unparse(agg) for _, tree in group for agg in cexpr.aggregates(tree)}
                if paths:
                    df = df.with_columns(self.snap.path_values(self.entity, df, paths, table).values())
                if counts:
                    df = df.with_columns(self._counts(df, counts, table))
                df = df.with_columns([cexpr.to_polars(tree, skims, df.schema, constants).alias(n) for n, tree in group])
                if paths or counts:
                    df = df.drop(*paths, *counts)
        return without_int128(df)


class _Prepare:
    """How a model step makes its choosers' `prepare:` columns, a chunk of rows at a time.

    What is done once for the step (the python function, which sees the rows' own columns and works
    out its `adds:` for all of them) is done here; chunk() does the rest for any slice of the rows:
    the python adds, the derived formulas in the order they read each other, the values at the end of
    link paths, and a `probabilities:` lookup. A formula is row-wise, and an aggregate it reads, itself or behind a
    derived column, is worked out for the whole table, so a row's values do not depend on the chunk it is in.
    The positions the context finds are shared, so a related table's keys are indexed once per step."""

    def __init__(self, project: "Project", model: ChoiceModel, ctx: "StepContext", snap, rows, table):
        self.project, self.model, self.ctx, self.snap = project, model, ctx, snap
        # the rows and the tables the chooser reaches through links stay in their stored (narrow) types for the
        # whole step; a chunk is widened when it is cut (chunk()), and a value read through a link is widened
        # when it is gathered (DataContext.related). The zones and the alternatives are read column by column
        # by the engine, and are small: they are handed wide.
        self.rows = ctx.table(model.choosers, small=True) if rows is None else rows
        kept_narrow = {model.choosers, *(t for t, _ in snap.relations(model.choosers).values())} - {
            snap.world.zones,
            model.alternatives_from,
        }
        # every chunk's context reads the same tables: each is cut once for the step
        self._tables: dict[str, pl.DataFrame] = (
            {} if table is not None or rows is not None else {model.choosers: self.rows}
        )
        self._table = table or (lambda name: ctx.table(name, small=name in kept_narrow))
        self.key = project.declarations.entities[model.choosers].key
        self.positions: dict = {}  # the data contexts' row positions, shared by every chunk
        self._every: pl.DataFrame | None = None  # every row of the choosers, made ready (_looked_up)
        others = {snap.world.zones, model.alternatives_from, *(t for t, _ in snap.relations(model.choosers).values())}
        self._then: dict[str, tuple] = {}
        self._as_now(others & project.declarations.entities.keys())
        self.adds: pl.DataFrame | None = None
        self._compiled: CompiledModel | None = None
        p = model.prepare
        if p is None:
            return
        where = f"{model.name}.prepare"
        if (taken := not_to_hide(project.declarations, model)) is not None:
            raise SpecError(taken)
        trees = {n: cexpr.parse(src, f"{where}.derived.{n}") for n, src in p.derived.items()}
        self.derived = _Formulas(project, snap, model.choosers, trees, where)
        self._as_now(self.derived.counted)
        if p.python:
            self.adds = self._python(ctx, p.python, p.adds)
        # a column of the table with the name of one of these is hidden from the model, whether the step is given it or not
        self.rows = self.rows.drop(p.columns, strict=False)

    def _python(self, ctx: "StepContext", name: str, adds: tuple[str, ...]) -> pl.DataFrame:
        """The python function's key and adds for every row, kept in narrow types."""
        out = ctx.package.function(name)(replace(ctx, whole=True), widen(self.rows))  # a python function computes wide
        if not isinstance(out, pl.DataFrame) or set(out.columns) != {self.key, *adds}:
            got = list(out.columns) if isinstance(out, pl.DataFrame) else type(out).__name__
            raise SpecError(
                f"{self.model.name}.prepare: {name} must return {self.key} and {list(adds)} only, got {got}"
            )
        return narrow_frame(out, skip={self.key})

    def _as_now(self, tables: Collection) -> None:
        """Note how these other tables stand: one that the step changes from here on would be read beside rows from before."""
        self._then |= {str(t): self._stands(str(t)) for t in tables if t != self.model.choosers}

    def _stands(self, name: str) -> tuple[pl.DataFrame | None, pl.DataFrame | None]:
        """A table's stored rows and the columns made for the run; the same objects until one is written."""
        return self.project.world._rows.get(name), self.project._held.stamp(name)[0]

    def _unchanged(self, name: str) -> None:
        """Refuse to read a table that has changed since the rows were made ready: they hold its old values. A column
        that is new since then does not matter."""
        was, now = self._then.get(name), self._stands(name)
        if was is None or all(a is b for a, b in zip(was, now, strict=True)):
            return
        for old, new in zip(was, now, strict=True):
            if old is None or old is new:
                continue
            for c in old.columns:
                if new is None or c not in new.columns or not old[c].equals(new[c]):
                    raise SpecError(
                        f"{self.model.name}: {name}.{c} has changed since the step called prepare(), so the model would "
                        f"read old and new values together; prepare the model again after the change"
                    )
        self._then[name] = now

    def table(self, name: str) -> pl.DataFrame:
        self._unchanged(name)
        found = self._tables.get(name)
        if found is None:
            found = self._tables[name] = self._table(name)
        return found

    def _looked_up(self, name: str) -> pl.DataFrame:
        """A table as the data context reads it. Zones that choose among the zones (or start from one) are read column by
        column like the others, so they are wide and have their prepare: columns, every one of them in every chunk."""
        if name != self.model.choosers or name not in (self.snap.world.zones, self.model.alternatives_from):
            return self.table(name)
        if self._every is None:
            self._every = widen(self.table(name))  # what a probabilities: lookup's filter reads while they are made
            self._every = self.chunk(self.rows)
        return self._every

    def context(self, choosers: pl.DataFrame):
        """The data context of one chunk of prepared choosers. Its skims are those of now, as the prepare: formulas read
        them, not those of when the rows were prepared: a step may write a skim version between two runs. A derived column
        of a table that reads a skim is one of the rows' own values, and stays."""
        return self.snap.context(
            self.model.choosers,
            choosers=choosers,
            table=self._looked_up,
            positions=self.positions,
            also=self.model.alternatives_entity,
            skims=self.project.world.current_skims(),
            streams=self.ctx.streams,
        )

    def chunk(self, rows: pl.DataFrame) -> pl.DataFrame:
        """The rows, widened (integers as Int64, labels as text) and with their prepare: columns."""
        p = self.model.prepare
        df = rows = widen(rows)  # a no-op for rows a kind made wide
        if p is None:
            return rows
        if self.adds is not None:
            added = rows.select(self.key).join(self.adds, on=self.key, how="left", maintain_order="left")
            df = df.hstack(widen(added.drop(self.key)))
        for counted in self.derived.counted:
            self._unchanged(counted)
        df = self.derived.over(df, self.table)
        if p.lookup is not None:
            try:
                df = self._lookup(df)
            except LookupMismatch:
                if rows.height < self.rows.height:  # fail with the count over every row, not this chunk's
                    self.chunk(self.rows)
                raise
        return df

    def _lookup(self, df: pl.DataFrame) -> pl.DataFrame:
        model, lookup = self.model, self.model.prepare.lookup  # type: ignore[union-attr]
        assert lookup is not None
        where = f"{model.name}.probabilities"
        if model.filter is None:
            return lookup_probabilities(df, lookup, where, model.choosers)
        # only the rows the filter keeps need a table row; the rest get none
        if self._compiled is None:
            self._compiled = compile_model(model)
        keep = pl.Series("_keep", self._compiled.keeps(self.context(df), df))
        df = df.with_row_index("_row")
        found = lookup_probabilities(df.filter(keep), lookup, where, model.choosers)
        return df.join(found.select("_row", *lookup.columns), on="_row", how="left").sort("_row").drop("_row")


def handed(df: pl.DataFrame) -> pl.DataFrame:
    """A stored table as a step is given it: with its weight, and narrow integers are Int64 and labels
    text, because steps compute with what they are given and a narrow column wraps around silently."""
    return widen(weighted(df))


class PreparedRows:
    """A model's chooser rows made ready by StepContext.prepare(): run the model on them, or bind it chunk
    by chunk, as often as the kind needs. Each call prepares only its chunks."""

    def __init__(self, ctx: "StepContext", model: ChoiceModel, prep: _Prepare, rows: pl.DataFrame | None = None):
        self.ctx, self.model, self._prep = ctx, model, prep
        self.rows = prep.rows if rows is None else rows  # the chooser rows, before the prepare: columns

    def with_rows(self, rows: pl.DataFrame) -> "PreparedRows":
        """The same handle on other rows (a kind's rows with a column it changed, say): what was made once
        for the step (the python function's columns, the related tables) is shared. The rows keep the
        columns they had when the handle was made, except those the kind changed."""
        return PreparedRows(self.ctx, self.model, self._prep, rows)

    def only(self, keys) -> "PreparedRows":
        """The same handle on the rows whose key is in `keys`."""
        return self.with_rows(self.rows.filter(pl.col(self._prep.key).is_in(pl.Series(keys).implode())))

    def ready(
        self,
        rows: pl.DataFrame | None = None,
        *,
        replace: pl.DataFrame | None = None,
        after: Callable[[pl.DataFrame], pl.DataFrame] | None = None,
    ) -> tuple[pl.DataFrame, DataContext]:
        """(the prepared choosers, the data context that holds them) of some of the rows, all of them when left out:
        what a compiled model is bound to. replace: as in row_chunks(). after: adds columns to the prepared choosers
        (what the rounds before left, core.choices.choice_rounds)."""
        choosers = self._prep.chunk(self.rows if rows is None else rows)
        if after is not None:
            choosers = after(choosers)
        if replace is not None:
            key = self._prep.key
            choosers = choosers.drop(*(c for c in replace.columns if c != key), strict=False).join(
                replace, on=key, how="left", maintain_order="left"
            )
        return choosers, self._prep.context(choosers)

    def run(
        self,
        compiled,
        *,
        keep: tuple[str, ...] | list[str] = (),
        together: str | None = None,
        redraw=None,
        shadow=None,
        stream: str | None = None,
        kept: KeptLogsums | None = None,
    ) -> ChoiceResult:
        """StepContext.run() on these rows. kept: the logsums a kind that runs the model on them round after round
        hands from one round to the next (KeptLogsums)."""
        return run_prepared(
            compiled,
            self.ready,
            self.rows,
            streams=self.ctx.streams,
            kind=self.ctx.mode,
            keep=keep,
            entity=self.model.alternatives_entity,
            redraw=redraw,
            together=together,
            shadow=shadow,
            stream=stream,
            kept=kept,
        )

    def row_chunks(
        self, bytes_per_row: float, *, together: str | None = None, replace: pl.DataFrame | None = None
    ) -> Iterator:
        """The rows in chunks that fit the step's chunk_mb, for a kind whose memory is not one plain bind
        (`bytes_per_row` is what a row costs while its chunk is worked on), each chunk made ready:
        (its prepared choosers, the data context that holds them). `replace` is a frame of the key and
        columns that take the place of those columns in the prepared choosers, for every row (a column a kind
        has just chosen, which a prepare: formula must not overwrite)."""
        if not self.rows.height:  # one empty chunk, so a kind can bind its model to no rows
            yield self.ready(replace=replace)
            return
        for part in row_chunks(self.rows, bytes_per_row, together=together):
            yield self.ready(part, replace=replace)

    def model_chunks(
        self,
        compiled,
        *,
        together: str | None = None,
        keep: Sequence[str] = (),
        variants: Sequence[Mapping[str, Any]] = (),
        **bind,
    ) -> Iterator:
        """StepContext.model_chunks() on these rows."""
        return model_chunks(compiled, self.ready, self.rows, together=together, keep=keep, variants=variants, **bind)

    def columns(self, names: Sequence[str]) -> pl.DataFrame:
        """The key and the named columns of the rows with their prepare: columns (the ones named, or
        any a formula reads), made a chunk of rows at a time, for a kind that needs values the model
        spec works out for rows it does not bind the model to."""
        rows = self.rows
        key = self._prep.key
        if not rows.height:
            return self._prep.chunk(rows).select(key, *names)
        # what a chunk holds while it is prepared: its own columns and a few copies of them
        per = 3 * self._prep.chunk(rows.head(2)).estimated_size() / min(2, rows.height)
        parts = [self._prep.chunk(part).select(key, *names) for part in row_chunks(rows, per)]
        return parts[0] if len(parts) == 1 else pl.concat(parts)


@dataclass
class StepContext:
    """What a python step or a `then:` hook gets."""

    project: Project
    package: PackageDecl
    step: StepDecl
    mode: str
    contract: Contract | None = None  # what a python step or then: hook may touch; None for a model
    whole: bool = False  # a model step's python (prepare:) takes whole tables, not only the columns the spec reads
    stream: str = ""  # draws of its own: ends the name of every stream the step draws from (other_step)
    _tables: dict = field(default_factory=dict, repr=False, compare=False)  # (entity, whole, columns) -> (stamp, table)

    @property
    def options(self) -> dict[str, Any]:
        """The step's own settings: what its file gives it under ``with:``, checked and completed by the extension that
        ships its kind or step."""
        return self.step.own_options(self.project.declarations)

    @property
    def declarations(self) -> Declarations:
        """The tables, links, constants and packages the project declares: `step.declarations.entities["tours"].attrs`,
        `step.declarations.link("tours", "person")`."""
        return self.project.declarations

    def key(self, table: str) -> str:
        """The name of the table's key column."""
        return self.declarations.entities[table].key

    @property
    def outputs(self) -> Path:
        """The folder the step writes its files in: its package's, among the run's outputs. It is there when asked for.
        In a run in blocks, a step whose files the combine phase joins (`ExtensionStep.join`) writes to a folder of
        its block's own, and any other that every block runs is refused: no reader finds a block's files."""
        team, at = self.team, Layout(self.project.run_dir)
        if isinstance(team, BlockTeam):
            if not self.step.joins():
                raise SpecError(self._for_all_blocks("writes files (step.outputs)"))
            at = Layout(team.save_dir, flat=True)
        folder = at.of_package(self.package.name)
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    @property
    def world(self) -> World:
        if self.contract is not None:
            return DeclaredWorld(self.project.world, self.contract)  # type: ignore[return-value]
        return self.project.world

    @property
    def log(self) -> ChoiceLog:
        if self.contract is not None:
            return DeclaredLog(self.project.log, self.contract)  # type: ignore[return-value]
        return self.project.log

    @property
    def snapshot(self):
        return self.world.snapshot()

    def file(self, rel: str) -> Path | None:
        """A file the step's settings name, from the folder of the file they are in; None when the package has none."""
        return self.package.find(f"{self.step.folder}{rel}")

    @property
    def loop(self) -> str | None:
        """The name of the loop this step is running in; None outside one."""
        running = self.project._loop
        return None if running is None else running.loop.name

    @property
    def team(self) -> Team:
        """The processes that run the project together, each with a share of the households. What every household
        counts in is added up over them: `step.team.sum("demand by zone", demand)`. The step gets the array back when it
        runs alone, so it need not ask how it runs."""
        return self.project._team

    @property
    def streams(self) -> RandomStreams:
        """The run's random numbers, one stream per name: step.streams.step(name).uniform(keys). A kind names its
        streams after its model; draw() is shorter for a python step."""
        return self.project.streams.apart(f"#{self.stream}") if self.stream else self.project.streams

    def other_step(self, name: str, stream: str = "") -> tuple[StepContext, Any, Any]:
        """Another model step of the project, to run inside this one: its context, its model and the model compiled.
        `other.run(model, compiled, rows)` chooses for the rows given and logs nothing; `record()` logs a result, under
        a name of its own when the step itself has run. name: the step's name, or package.name.
        stream: a name for draws of their own. A step draws the same number for a chooser each time it runs, so one that
        chooses again for the same rows names them (stream="retry1"), or it chooses the same."""
        pkg, step = self.project._step(name)
        assert isinstance(step, ModelStep)  # _step finds models only
        return (StepContext(self.project, pkg, step, self.mode, stream=stream), *self.project._compiled(step))

    def sandbox(self) -> Project:
        """A project with the same packages, seed and skims and an empty world: add made-up rows to its `world`, then
        compute with its models (`sandbox.model(name, sample="all").logsums()`). This run's tables and log stay as
        they are."""
        return self.project._sandbox()

    def table(self, entity: str, columns: Collection[str] | None = None, *, small: bool = False) -> pl.DataFrame:
        """The entity's table. A python step or hook that reads the table gets every column; one that names
        columns (reads: [persons.age]) and a model step get the columns they read by name (describe lists
        them), with the key, the links and the weight, and no others. Integers are Int64 and labels text.
        columns: only these of them, with the key, the links and the weight. No other derived column is worked out, so
        a step that reads a large table whole and computes with a few of its columns names them here.
        small=True (core's own reads, which widen the rows they compute with): as stored, narrow integers
        and labels as Enum; a computation that reads it widens first (choicegraph.compact_columns)."""
        whole = self.whole
        if self.contract is not None:
            self.contract.read(entity)
            whole = self.contract.columns_read(entity) is None
        p = self.project
        if columns is not None:
            wanted = frozenset(columns)
            given = None if whole else p._step_reads.given(self.step, entity)[1]
            return p.view(entity, columns=wanted if given is None else wanted & given, wide=not small)
        # a step reads the same table many times: it is cut once, until the world, its skims, the choices made
        # or the columns attached change. Only the narrow table is kept (a few bytes a value):
        # a wide one is made for the caller and is gone when the caller is.
        stamp = (p.world.snapshot(), *p._held.stamp(entity))
        at = (entity, whole, self._cut(entity))
        found = self._tables.get(at)
        if found is not None and all(was is now for was, now in zip(found[0], stamp)):
            table = found[1]
        else:
            derived, columns = (None, None) if whole else p._step_reads.given(self.step, entity)
            table = p.view(entity, derived, columns, wide=False)
            self._tables[at] = (stamp, table)
        return table if small else widen(table)

    def rederive(
        self, entity: str, columns: Collection[str], changed: Collection[str], where: str
    ) -> Callable[[pl.DataFrame], pl.DataFrame]:
        """For a kind that sets columns of rows it holds and has not written them: what works out again the derived
        columns that read one of the `changed` columns, directly or through each other, on a frame of rows of
        `entity`. columns: those the frame has; `where` starts the message about a derived column that counts or sums
        other rows, which cannot be worked out from the frame."""
        derived = self.declarations.entities[entity].derived

        def reads(tree) -> set[str]:
            return cexpr.names(tree) | {path.split(".")[0] for path in cexpr.paths(tree)}

        trees: dict[str, Any] = {}
        todo = [n for n in derived if n in columns]
        while todo:  # the frame's derived columns and those they read
            trees |= {n: cexpr.parse(derived[n], f"{entity}.{n}") for n in todo}
            read = set().union(*(reads(trees[n]) for n in todo))
            todo = [n for n in derived if n in read and n not in trees]
        stale: dict[str, Any] = {}
        grew = True
        while grew:
            grew = False
            for n, tree in trees.items():
                moved = reads(tree) & {*changed, *stale}
                if n in stale or not moved:
                    continue
                if cexpr.aggregates(tree):
                    raise SpecError(
                        f"{where}: {entity}.{n} counts or sums other rows and reads {sorted(moved)}, which change from "
                        f"round to round; derive it from the chooser's own columns and links"
                    )
                stale[n], grew = tree, True
        return _Formulas(self.project, self.snapshot, entity, stale, where).over

    def _cut(self, entity: str) -> frozenset[str] | None:
        """The columns a python step or hook that reads the table by column is given (None: not by column),
        part of the key of the tables kept, so a hook's cut is not a model's."""
        return None if self.contract is None else self.contract.columns_read(entity)

    def new_keys(self, entity: str, parents, ordinals=None) -> np.ndarray:
        """Keys for new rows of `entity`, one per parent key (a tour's person, a trip's
        tour): the parent's key, this step's digit and the row's number under its parent
        (core.world.run_tables.child_keys). A row keeps its key from run to run whatever other rows
        are made, so a scenario's tours draw the random numbers the base run's did.
        ordinals: each row's number under its parent, 1 to 99; left out, rows are numbered
        in the order given. A key that a row of the table has stops the run, unless the step
        made that row when it ran before (a loop's last pass)."""
        if self.contract is not None:
            self.contract.rows_of(entity, "makes keys for")
        p = self.project
        keys = p.world.new_keys(entity, parents=parents, ordinals=ordinals, maker=p._key_maker(self.step, entity))
        if not p._ran_before(self.step) and len(taken := p.world._keys_there(entity, keys)):
            raise DataError(
                f"{self.step.package}.{self.step.label}: step.new_keys gives {len(taken):,} new row"
                f"{'s' if len(taken) > 1 else ''} of {entity} a key that a row has, such as {taken[0]}, whose place it would "
                f"take. Use keys above every key of the table, such as 10**9 + the parent's key"
            )
        return keys

    # A kind computes utilities in chunks that fit the step's chunk_mb, through run(), model_chunks(),
    # chunks() or row_chunks(), or all at once with a reason (all_at_once()); it never binds a model to
    # all its choosers itself.

    def prepare(self, model: ChoiceModel, rows: pl.DataFrame | None = None, *, table=None) -> "PreparedRows":
        """A model's chooser rows made ready to run on, for a kind that calls the model several times on the
        same rows (shadow prices, capacity rounds): the python prepare function, the related tables and the
        key indexes are made once here, and each run() or model_chunks() of the handle prepares only its
        chunks. `rows` default to the step's table of the model's choosers; a kind may pass rows that carry
        columns it worked out (the python prepare function sees them). `table(name)` gives the tables the
        data context and the link paths read (default: the step's)."""
        return PreparedRows(
            self, model, _Prepare(self.project, model, self, self.project.world.snapshot(), rows, table)
        )

    def run(
        self,
        model: ChoiceModel,
        compiled,
        rows: pl.DataFrame | None = None,
        *,
        table=None,
        **options,
    ) -> ChoiceResult:
        """Run the model on its choosers, one chunk at a time: ``prepare(model, rows, table=table).run(
        compiled, **options)``. `keep` names chooser columns (prepare: columns too) to hand back in
        `result.kept` with the key, for the rows chosen for. `together` names a column of `rows` whose runs
        of equal values stay in one chunk. `redraw`, `shadow` and `stream` are run_prepared's. A choice among the
        rows of a table is given as their keys (`result.alternatives` names it), so a step can move each chooser."""
        return self.prepare(model, rows, table=table).run(compiled, **options)

    def model_chunks(
        self,
        compiled,
        model: ChoiceModel,
        rows: pl.DataFrame | None = None,
        *,
        table=None,
        together: str | None = None,
        **bind,
    ) -> Iterator:
        """The model bound to the prepared choosers a chunk at a time, for a kind that binds it itself
        (rows, table and together as in run(); `bound.choosers` is the prepared chunk without the rows the
        spec's filter: leaves out, and `keep` names columns of the whole prepared chunk, filtered rows
        too, which come back as `bound.kept`; `variants` binds each chunk once for each mapping of column
        to value, set on the prepared chunk, so a chunk is prepared once however many ways the kind runs
        the model on it, and `bound.variant` is the mapping's number). Draws are keyed by chooser, so the
        choices are the same for any chunk size. Keep small arrays of each bound model, never the model."""
        return self.prepare(model, rows, table=table).model_chunks(compiled, together=together, **bind)

    def chunks(self, compiled, data, choosers: pl.DataFrame, *, together: str | None = None, **bind) -> Iterator:
        """The model bound to the choosers a chunk at a time, each chunk sized to fit the
        step's chunk_mb (core.choices.chunks.bound_chunks). Rows next to each other with the same
        `together` value (a household's persons) stay in one chunk. Draws are keyed by
        chooser, so the choices are the same for any chunk size. Keep small arrays of each
        bound model, never the model."""
        return bound_chunks(compiled, data, choosers, together=together, **bind)

    def row_chunks(self, frame: pl.DataFrame, bytes_per_row: float, *, together: str | None = None) -> Iterator:
        """The rows of `frame` in chunks that fit the step's chunk_mb, for a kind whose memory is
        not one plain bind: `bytes_per_row` is what one row costs while its chunk is worked on."""
        return row_chunks(frame, bytes_per_row, together=together)

    def all_at_once(self, reason: str):
        """A block that binds every row at once, past the step's chunk_mb, for a computation
        that needs them all together; `reason` (why) goes on the step's progress row."""
        return all_at_once(reason)

    @property
    def skims(self) -> "DeclaredSkims":
        """The skims this step names under skims:, and no others."""
        return DeclaredSkims(
            self.project.world.current_skims(),
            self.step.options.get("skims") or [],
            f"{self.package.name}.{self.step.label}",
        )

    def write_skims(self, zone_ids=None) -> "SkimVersionWriter":
        """A new skim version, holding the skims this step names as
        skims.NAME under writes:. Models after the step read it laid over the
        catalog's skims:

            with step.write_skims() as w:
                w.add("CAR_TIME", "AM", congested_minutes)
        """
        cat = self.project.world.skim_catalog
        base = cat.base()
        if zone_ids is None:
            if base is None:
                raise DataError(f"{self.package.name}.{self.step.label}: no skims; pass zone_ids")
            zone_ids = base.whole.zone_ids
        folder = Layout(self.project.run_dir).skims / f"iter_{cat.next_iteration():02d}"
        return SkimVersionWriter(self, folder, zone_ids)

    def matrices(self, name: str) -> OdMatrices:
        """The matrices an od_matrices step summed (inside a loop, their average
        over the iterations so far), named under reads: as od_matrices.NAME."""
        if self.contract is not None:
            self.contract.read(f"od_matrices.{name}")
        m = self.project._matrices.get(name)
        if m is None:
            raise DataError(f"{self.package.name}.{self.step.label}: no od_matrices step has summed {name!r}")
        return m

    def iteration_before(self, model: str) -> ChoiceSummary | None:
        """The result a model had in the running loop's iteration before this one; None in
        the first iteration and outside a loop."""
        state = self.project._loop
        if state is not None and state.block:
            raise SpecError(
                f"{self.package.name}.{self.step.label}: asks for the result {model!r} had in the pass before, which "
                f"a block of households does not hold; a step that does runs in the shared phase of a pass"
            )
        if state is None or state.iteration < 2:
            return None
        return self.project.results.get(model)

    @property
    def goes_on(self) -> bool:
        """Whether this is the first pass of a loop that may run more. Another is then sure to follow, so what the step
        finds is only for its models, and may be rougher than what the loop ends with."""
        state = self.project._loop
        return state is not None and state.goes_on

    def keep(self, value: Any) -> None:
        """Keep something of this step's own for the loop's next pass, such as a solution to start from: kept() has it
        there. In a run in blocks it goes from process to process, so keep plain values, arrays and tables."""
        self._passes("keep()").kept[self.package.name, self.step.label] = value

    def kept(self) -> Any:
        """What this step kept in the loop's last pass; None in the first pass, and outside a loop."""
        if self.project._loop is None:
            return None
        return self._passes("kept()").kept.get((self.package.name, self.step.label))

    def _passes(self, what: str) -> LoopState:
        state = self.project._loop
        if state is not None and not state.block and self.team.alone:
            return state
        if state is None:
            why = "has no other pass"
        elif state.block:
            why = "holds no more than this pass, in a block of households"
        else:
            why = "is one of the processes that share the step's households"
        raise SpecError(f"{self.package.name}.{self.step.label}: {what} is for the passes of a loop:, and this {why}")

    def record(self, result: ChoiceResult, model: str | None = None) -> None:
        """Put what `result` chose in the choice log, under the name `model` (left out: the result's own)."""
        if self.contract is not None:
            self.contract.record()
        if not self.project._keep_margin:  # save: margin:
            result = replace(result, margin=None)
        self.project.log._record(result, run=self.project.run_id, model=model)

    def record_shadow(self, model: str, method: str, rounds: list[dict]) -> None:
        """A model's shadow pricing rounds for the run log (log.shadow_rounds, shadow_rounds.parquet): one dict per
        round with round, zones_off, worst_gap and converged."""
        state = self.project._loop
        self.project.log._record_shadow(
            run=self.project.run_id,
            model=model,
            method=method,
            iteration=0 if state is None else int(state.iteration),
            rounds=rounds,
        )

    def report(self, **numbers: float) -> None:
        """Numbers for this loop iteration's summary row in log.loops, such as the
        assignment's final gap and vehicle hours: step.report(gap=3e-5, vehicle_hours=1.2e5)."""
        state = self.project._loop
        if state is None:
            raise SpecError(f"{self.package.name}.{self.step.label}: report() is for a step inside a loop:")
        if state.block:
            raise SpecError(self._for_all_blocks("gives numbers for the pass (step.report)"))
        for k, v in numbers.items():
            if not k.isidentifier() or k in LOOP_COLUMNS:
                raise SpecError(f"{self.step.label}: report() takes plain names other than {sorted(LOOP_COLUMNS)}")
            state.reported[k] = float(v)

    def _for_all_blocks(self, what: str) -> str:
        return f"{self.package.name}.{self.step.label} {what}, {ONE_FOR_ALL}"

    def attach(self, entity: str, df: pl.DataFrame) -> None:
        if self.contract is not None:
            self.contract.columns_of(entity, df, self.project.declarations.entities[entity].key, "attaches")
        self._write(entity, df)

    def keep_columns(self, model: ChoiceModel, keys, values: dict) -> None:
        """Keep columns of the choosers of `model` that a kind computed with its choice (a logsum), for the rows
        `keys`: a column the table declares is stored in it, any other is kept for the run."""
        self._write(model.choosers, pl.DataFrame({self.key(model.choosers): keys, **values}))

    def _write(self, entity: str, df: pl.DataFrame) -> None:
        """Set columns of an entity: those it declares, and the weight, in the world, so that the derived columns and
        the counts over them see them; any other for the rest of the run."""
        decl = self.project.declarations
        e = decl.entities[entity]
        for c in df.columns:
            if c in e.derived:
                raise SpecError(
                    f"{entity}.{c} is a derived column, which entities.yaml works out; give it another name"
                )
            if (link := decl.link(entity, c)) is not None:
                raise SpecError(f"{entity}.{c} is a link; set it with step.world.link({link.id!r}, sources, targets)")
        stored = [c for c in df.columns if c in e.attrs or c == WEIGHT]
        if stored:
            self.project.world.update(entity, df.select(e.key, *stored))
        rest = [c for c in df.columns if c not in stored and c != e.key]
        if rest:
            self.project.attach(entity, df.select(e.key, *rest))

    def timetable(self, owner: str, alternatives: str) -> Timetable:
        """The time windows of `owner` (e.g. persons) over the start-end table
        `alternatives` (e.g. tdd_alts): the windows scheduling models fill and read. A
        python step that adds or moves scheduled tours writes their footprints here
        (Timetable.assign), so later scheduling steps see them."""
        decl = self.project.declarations
        for name in (owner, alternatives):
            if name not in decl.entities:
                raise SpecError(f"{self.step.label}: timetable names {name!r}, which is not a table")
        alts = self.table(alternatives)
        owners = self.table(owner)[decl.entities[owner].key].to_numpy()
        found = timetable_for(
            self.project._held.timetables,
            (owner, alternatives),
            alts,
            decl.entities[alternatives].key,
            owners,
            self.step.label,
        )
        found.note_changes()  # what the step writes is in no model's choices: the project logs it (Project._run_step)
        return found

    def publish(self, measure: str, df: pl.DataFrame) -> None:
        if self.contract is not None:
            self.contract.publish(measure)
        if measure.split(".")[0] != self.package.name:
            raise DataError(f"package {self.package.name} cannot publish {measure}; a package publishes its own")
        self.world.publish(measure, df)

    def draw(self, name: str, keys) -> np.ndarray:
        """Keyed uniform draws for a python step (same rules as model draws)."""
        return self.streams.step(f"{self.package.name}.{name}").uniform(np.asarray(keys, np.int64))[:, 0]


class DeclaredWorld:
    """A python step's window on the world: only what its reads: and writes: name."""

    def __init__(self, world: World, c: Contract):
        self._w, self._c = world, c

    def __getattr__(self, name: str):  # decl, zones, draw: nothing that reads or writes a table
        if name.startswith("_"):
            raise SpecError(f"{self._c.where}: reaches into the world's {name}; use the step's calls")
        return getattr(self._w, name)

    def _key(self, table: str) -> str:
        return self._w._entity(table).key

    def add(self, name: str, df: pl.DataFrame) -> None:
        self._c.rows_of(name, "adds")
        self._w.add(name, df)

    def add_rows(self, name: str, rows: pl.DataFrame, links: Mapping[str, Any] | None = None) -> None:
        self._c.rows_of(name, "adds")  # a step that may add rows may link them (Contract.may_link)
        self._w.add_rows(name, rows, links)

    def new_keys(self, name: str, n: int) -> np.ndarray:
        """The next unused keys. Keys made from parent rows come from step.new_keys. A process that holds a share of the
        households has no last key to count on from in their tables; the plan of a run in blocks refuses what it sees."""
        self._c.rows_of(name, "makes keys for")
        if self._w._slice is not None and self._w._slice[1] > 1 and name in partitioned_entities(self._w.decl):
            raise SpecError(f"{self._c.where}: numbers new rows of {name} {OWN_LAST_KEY}")
        return self._w.new_keys(name, n)

    def remove(self, name: str, keys) -> None:
        self._c.rows_of(name, "removes")
        self._w.remove(name, keys)

    def update(self, name: str, df: pl.DataFrame) -> None:
        self._c.columns_of(name, df, self._key(name), "updates")
        self._w.update(name, df)

    def link(self, name: str, sources, targets) -> None:
        self._c.link(name)
        self._w.link(name, sources, targets)

    def unlink(self, name: str, sources) -> None:
        self._c.link(name)
        self._w.unlink(name, sources)

    def publish(self, measure: str, df: pl.DataFrame) -> None:
        self._c.publish(measure)
        self._w.publish(measure, df)

    def measure(self, measure: str) -> pl.DataFrame | None:
        self._c.read(measure)
        return self._w.measure(measure)

    def snapshot(self) -> "DeclaredSnapshot":
        return DeclaredSnapshot(self._w.snapshot(), self._c, self._w.decl)


class DeclaredSnapshot:
    """The world as it stands, read through a python step's reads:. A table the step reads by column
    (reads: [persons.age]) comes with those columns, the key, the links and the weight, and no others."""

    def __init__(self, snap, c: Contract, decl: Declarations):
        self._s, self._c, self._decl = snap, c, decl

    def __getattr__(self, name: str):
        return getattr(self._s, name)

    def _cut(self, name: str, df: pl.DataFrame) -> pl.DataFrame:
        """df as the step is given it: only the columns it names, when it reads the table by column."""
        named = self._c.columns_read(name)
        if named is None:
            return df
        keep = {self._decl.entities[name].key, WEIGHT, *(link.name for link in self._decl.one_links(name))} | named
        return df.select([c for c in df.columns if c in keep])

    def table(self, name: str) -> pl.DataFrame:
        self._c.read(name)
        named = self._c.columns_read(name)
        if named is None:
            return handed(self._s.table(name))
        derived = named & set(self._decl.entities[name].derived)
        return handed(self._cut(name, self._s.columns(name, derived)))

    def raw(self, name: str) -> pl.DataFrame:
        self._c.read(name)
        return widen(self._cut(name, self._s.raw(name)))

    def columns(self, name: str, need: set[str]) -> pl.DataFrame:
        self._c.read(name)
        return handed(self._cut(name, self._s.columns(name, need)))

    def links(self, name: str) -> pl.DataFrame:
        self._c.read(name.partition(".")[0])
        return self._s.links(name)


class DeclaredLog:
    """The choice log for a python step, read with log under reads:."""

    def __init__(self, log: ChoiceLog, c: Contract):
        self._l, self._c = log, c

    def __getattr__(self, name: str):
        if name == "record":
            raise SpecError(f"{self._c.where}: {LOG_IS_READ}")
        self._c.read(LOG)
        return getattr(self._l, name)


class SkimVersionWriter:
    """Writes a skim version for a step (StepContext.write_skims), one matrix at a
    time; on leaving the `with` block the version joins the skims."""

    def __init__(self, ctx: StepContext, folder: Path, zone_ids):
        from ...skimstore import SkimStoreWriter

        self._ctx = ctx
        self._w = SkimStoreWriter(folder, zone_ids, overwrite=True, source={"written_by": ctx.step.label})

    def add(self, name: str, period: str | None, array) -> None:
        if self._ctx.contract is not None:
            self._ctx.contract.write_skim(name)
        scaling = self._ctx.project.decl.scaling
        if scaling is not None and (problems := scaling.written([name], self._ctx.step.label)):
            raise SpecError(problems[0])  # check says so before a run; a project opened in Python is not checked
        state = self._ctx.project._loop
        if state is not None and period is not None:  # how far this skim moved, for the loop's summary
            skims = self._ctx.project.world.current_skims()
            now = None if skims is None else skims.whole
            if now is not None and now.has(name, period):
                moved = np.abs(np.asarray(array, np.float64) - now.matrix(name, period))
                if moved.size:
                    state.skim_change = max(state.skim_change or 0.0, float(np.nanmax(moved)))
        self._w.add(name, period, array)

    def __enter__(self) -> "SkimVersionWriter":
        return self

    def __exit__(self, exc_type, *_) -> None:
        if exc_type is not None:
            return
        folder = self._w.close()
        p = self._ctx.project
        keep = 2 if p._loop is None else p._loop.loop.keep_versions  # 2: the final version and the one before
        p.world.skim_catalog.add_version(folder, keep=keep)


class DeclaredSkims:
    """A python step's window on the skims: only the matrices it declared, so
    check, the graph and prefetching see every skim a step reads."""

    def __init__(self, skims, declared: list[str], where: str):
        self._s, self._declared, self._where = skims, list(declared), where

    def _check(self, name: str) -> None:
        if name not in self._declared:
            raise DataError(
                f"{self._where}: reads skim {name!r} without declaring it; add it under skims: "
                f"in this step's settings (declared: {self._declared or 'none'})"
            )
        if self._s is None:
            raise DataError(f"{self._where}: the project has no skims")
        if name not in self._s.names():
            raise DataError(f"{self._where}: skim {name!r} is declared but not in the skims")

    def names(self) -> set[str]:
        return set(self._declared) & (self._s.names() if self._s is not None else set())

    def periods(self) -> list[str]:
        return self._s.periods()

    @property
    def zone_ids(self) -> np.ndarray:
        return self._s.zone_ids

    @property
    def whole(self) -> "DeclaredSkims":
        """The skims that hold whole matrices: with two zone levels, between large zones."""
        return DeclaredSkims(None if self._s is None else self._s.whole, self._declared, self._where)

    def positions(self, zones) -> np.ndarray:
        return self._s.positions(zones)

    def block(self, name: str, period: str, orig, dest=None) -> np.ndarray:
        self._check(name)
        return self._s.block(name, period, orig, dest)

    def has(self, name: str, period: str) -> bool:
        self._check(name)
        return self._s.has(name, period)

    def matrix(self, name: str, period: str) -> np.ndarray:
        self._check(name)
        return self._s.matrix(name, period)

    def lookup(self, name: str, orig, dest, period) -> np.ndarray:
        self._check(name)
        return self._s.lookup(name, orig, dest, period)


class LookupMismatch(SpecError):
    """Some choosers match no row, or more than one, of a `probabilities:` table."""


def lookup_probabilities(df: pl.DataFrame, lookup: Lookup, where: str, choosers: str) -> pl.DataFrame:
    """df with each row's probability_<alternative> columns from the one table row it matches."""
    rows, keys = lookup.rows, lookup.keys
    missing = [k for k in keys if k not in df.columns]
    if missing:
        raise SpecError(f"{where}: {choosers} have no columns {missing} to match the table on")
    asked = df.select(pl.int_range(pl.len(), dtype=pl.UInt32).alias("_row"), *keys)
    for c in lookup.match:
        if df.schema[c] == pl.Null:  # as a table is that no step has given a row, in a block or a small sample
            asked = asked.with_columns(pl.col(c).cast(rows.schema[c]))
            continue
        try:
            rows = rows.with_columns(pl.col(c).cast(df.schema[c]))
        except pl.exceptions.PolarsError:
            raise SpecError(
                f"{where}: column {c} of {Path(lookup.table).name} does not read as {choosers}.{c} ({df.schema[c]})"
            ) from None
    # with no key to match, every row is beside every row of the table
    found = asked.join(rows, on=list(lookup.match), how="inner") if lookup.match else asked.join(rows, how="cross")
    for col, lo, hi in lookup.between:
        found = found.filter((pl.col(col) >= pl.col(lo)) & (pl.col(col) <= pl.col(hi)))
    counts = found.group_by("_row").len()
    if counts.height != df.height or (counts["len"] > 1).any():
        bad = (
            df.drop("_row", strict=False)
            .with_row_index("_row")
            .join(counts, on="_row", how="left")
            .filter(pl.col("len").fill_null(0) != 1)
        )
        first = bad.row(0, named=True)
        how = "no row" if not first["len"] else f"{first['len']} rows"
        raise LookupMismatch(
            f"{where}: {bad.height} of {df.height} {choosers} do not match exactly one row of "
            f"{Path(lookup.table).name} on {list(keys)}; the first, with "
            + ", ".join(f"{k} = {first[k]!r}" for k in keys)
            + f", matches {how}"
        )
    found = found.sort("_row")
    return df.with_columns(found.get_column(c) for c in lookup.columns)
