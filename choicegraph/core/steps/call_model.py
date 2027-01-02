"""Call one model on its own: what it would compute utilities for on the tables as they stand now.

    cg = choicegraph.open("examples/mtc/loop")
    cg.run_until("tour_mode_choice")           # the steps before it, nothing after
    m = cg.model("tour_mode_choice")           # a ModelCall
    m.probabilities()                          # key, alternative, prob
    m.shares(by="tour_type")                   # sum of weight x prob, share within each tour type

A call reuses the functions a run uses up to the point where the run draws a choice, so it
computes exactly the utilities a run computes, and then stops: nothing is drawn, logged or written to
the world, so calling twice gives the same answer. Every result is a long Polars table, one
row per chooser and alternative, keyed by the chooser table's own key, so it joins back to
`cg.view(table)`.

A destination model computes utilities for every zone by default, in chunks that fit the step's chunk_mb, so
many choosers over thousands of zones never sit in memory at once: logsums() and shares()
stream over the choosers, and utilities() and probabilities() take the choosers (keys=) they
are asked for.
"""

from __future__ import annotations

import contextlib
import functools
import warnings
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

import numpy as np
import polars as pl

from ...blank_keys import blank_keys
from ...compact_columns import widen
from ...engine import SAMPLE_KEY, BoundModel, CompiledModel
from ...errors import DataError, SpecError
from ...shadow_prices import for_takers
from ...spec import ChoiceModel
from ..choices import choice_rounds, coefficient_changes, entity_choice, expected_shadow_prices
from ..choices.available_options import sets
from ..choices.choice import choosing, reasons_of
from ..choices.choice_rounds import Windowed
from ..choices.chunks import chunk_rows, chunked, cut, opened
from ..choices.entity_choice import EntityChoice
from ..choices.entity_shadow_prices import Solve
from ..choices.models import ExtensionModel
from ..choices.rival_options import Weighed, weigh
from ..choices.who_would_switch import Switches, switches
from ..packages.declarations import STREAM_CHUNK_MB, PackageDecl
from ..packages.extensions import Kind, find_kind
from ..tables import constants as constants_file
from .steps import ModelStep

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator, Sequence

    from ..project import Project

T = TypeVar("T")
CHOICE = "choice_id"  # numbers the choices of a model that chooses several times for one row (Kind.seen)
MAX_CELLS = 20_000_000  # chooser x zone cells utilities() or probabilities() will return in one table


class ModelCall:
    """One model step, bound to the chooser rows and tables as they stand.

    Built by `Project.model(name)`. The tables are read when the first result is asked
    for and kept, so later results (and a later run on the same project) do not change it."""

    def __init__(
        self,
        project: Project,
        pkg: PackageDecl,
        step: ModelStep,
        model: ChoiceModel,
        compiled: CompiledModel,
        entity: EntityChoice | None = None,
        shadow: Any = "run",
        survey: bool = False,
        values: dict[str, Any] | None = None,
    ):
        self.project, self.package, self.step = project, pkg, step
        self.spec, self.compiled, self.entity, self.shadow = model, compiled, entity, shadow
        self.crossed = False  # the rows are of another run than the settings (core.steps.other_run_settings)
        self.survey = survey  # the tables hold what every chooser chose, not a run's
        self.values = values or {}  # the columns that the kind sets for this one of its runs of the model (Kind.logged)
        self._found: tuple | None = None  # the tables as the step found them (_tables_as_found)
        self.drawn_again: str | None = None  # of what was bound (BoundModel.drawn_again)
        self._back: set[str] = set()  # the columns put back in them
        # the step's own model and it compiled, where `spec` is the model of one of the choosers in it (Kind.again)
        self.whole: tuple[Any, Any] | None = None
        self.only: pl.Series | None = None  # the keys of the choosers to read, of a finished run (None: all it logged)
        self.seen: pl.DataFrame | None = None  # of a survey: what the kind's `seen` says, with a CHOICE for each row
        self.rounds_seen: pl.DataFrame | None = None  # what the rounds of a survey keep on the rows, once each is over
        self.warnings: list[str] = []  # what a finished run's tables cannot say exactly

    @functools.cached_property
    def _streamed(self) -> bool:
        """A destination model that computes utilities for every zone: its choosers go through in chunks, never all at once."""
        return bool(self.spec.alternatives_from) and self.spec.sample is None and self.entity is None

    @functools.cached_property
    def _replayed(self) -> bool:
        """A model that chooses in rounds, each seeing what the rounds before chose: computed by
        running its round loop on scratch state (core.steps.call_with_rounds), not by one bind. On a survey, `design` binds a
        round at a time with what people chose in the rounds before."""
        return self.spec.sequence is not None and not self.survey

    @functools.cached_property
    def _kind(self) -> Kind | None:
        """The step's kind, where a call goes by what it says of its own: not on a survey."""
        kind = self.step.options.get("kind")
        return None if kind is None or self.survey else find_kind(kind)

    @functools.cached_property
    def _by_kind(self) -> bool:
        """A choice that is no plain bind of the spec: its kind binds it (Kind.again)."""
        return self._kind is not None and self._kind.again is not None

    @property
    def hangs_together(self) -> bool:
        """Whether one choice of the model goes by others of it: in rounds, or as part of a larger choice."""
        return self._replayed or self._by_kind

    @property
    def _of(self) -> tuple[Any, Any]:
        """The step's own model and it compiled, as its kind takes them."""
        return self.whole or (self.spec, self.compiled)

    @functools.cached_property
    def _key(self) -> str:
        return self.project.declarations.entities[self.spec.choosers].key

    # ---------------------------------------------------------------- binding
    @functools.cached_property
    def _logged(self) -> pl.DataFrame | None:
        """The model's choices of this run when the run is over, else None. A finished
        run holds the tables as the run ended; the log says which rows chose and which skims they read.
        A model that chooses in rounds has them once its step has run, also in a run stopped after it."""
        p = self.project
        if (p._upto is not None and not self._replayed) or self.spec.name not in p.log.models:
            return None
        keys = p.log.choices(self.spec.name, run=p.run_id, columns=["key"])["key"]
        if self.only is not None and not self._replayed:  # the rounds find those they need (replay)
            keys = keys.filter(keys.is_in(self.only.implode()))
        return None if not keys.len() else keys.to_frame()

    @contextlib.contextmanager
    def _tables_as_found(self):
        """The tables as the step found them, on a copy that is made once: what its kind puts back (Kind.before), and,
        for a finished run, without the hours that the models after it gave to tours."""
        p = self.project
        before = None if self._kind is None else self._kind.before
        later = [] if self.survey or self._replayed or self._logged is None else self._kept_later
        if before is None and not later:
            yield
            return
        now = p.world, p._held
        if self._found is None:
            from .step_context import StepContext

            with p._scratch():
                ctx = StepContext(p, self.package, self.step, "micro")
                self._back.update(choice_rounds.unkeep(ctx, later))
                if before is not None:
                    self._back.update(before(ctx, *self._of))
                self._found = p.world, p._held
        p.world, p._held = self._found
        try:
            yield
        finally:
            p.world, p._held = now

    @functools.cached_property
    def _kept_later(self) -> list[ChoiceModel]:
        """The models in rounds after this one that keep columns this one reads, or may read in a python function."""
        p, out, after = self.project, [], False
        if self.spec.prepare is None:
            return []
        for name, i in p.plan.steps:
            pkg = p.declarations.packages[name]
            step = pkg.steps[i]
            if after and isinstance(step, ModelStep):
                model, _ = p._compiled(step)
                if isinstance(model, ChoiceModel) and model.sequence is not None and model.sequence.keep:
                    out.append(model)
            after = after or (pkg is self.package and step is self.step)
        if self.spec.prepare.python:
            return out
        later = self._written_later()
        return [m for m in out if m.sequence and any(f"{m.choosers}.{c}" in later for c in m.sequence.keep)]

    @contextlib.contextmanager
    def _skims_as_read(self):
        """The skims as the model read them in the run, for a finished run, and the tables as its step found them."""
        with self._tables_as_found(), self._versions_as_read():
            yield

    @contextlib.contextmanager
    def _versions_as_read(self):
        p, rec = self.project, None
        if self._logged is not None:
            rec = p.log.skims_read(p.run_id, self.spec.name)
        if rec is None:
            yield
            return
        catalog, wanted = p.world.skim_catalog, rec.get("iteration")
        as_read = catalog.as_read_at(wanted)
        if wanted and (gone := as_read.gone(wanted)):
            self.note(
                f"{self.spec.name} read skim version {', '.join(map(str, gone))} in the run, which is not on disk "
                f"({rec.get('version')}); it has its utilities computed on the skims it has"
            )
        p.world.skim_catalog = as_read
        try:
            yield
        finally:
            p.world.skim_catalog = catalog

    @contextlib.contextmanager
    def _columns_as_read(self):
        """For a model that chooses in rounds: the tables on scratch state (Project._scratch), with the columns of its
        choosers that a later step wrote again as the model read them (ChoiceLog._read_by)."""
        p, model = self.project, self.spec
        with p._scratch():
            read = p.log._read_by(model.name, p.run_id) if self._logged is not None else None
            if read is not None:
                from .step_context import StepContext

                ctx = StepContext(p, self.package, self.step, "micro")
                now = widen(ctx.table(model.choosers, small=True).select(read.columns))
                was = widen(read.unique(self._key, keep="last"))  # the last iteration's
                was = now.select(self._key).join(was, on=self._key, how="inner", maintain_order="left")
                now = now.join(was.select(self._key), on=self._key, how="semi", maintain_order="left")
                was = was.with_columns(pl.col(c).cast(now.schema[c]) for c, t in was.schema.items() if t == pl.Null)
                changed = {c: was[c] for c in was.columns if not was[c].equals(now[c])}
                if changed:
                    ctx.keep_columns(model, was[self._key], changed)
            yield

    def note(self, text: str) -> None:
        """Warn the caller, and keep the text in `warnings`."""
        self.warnings.append(text)
        warnings.warn(text, stacklevel=4)

    @functools.cached_property
    def _place(self) -> int | None:
        """The place of the step among those of the project's graph."""
        from ..packages.step_dependencies import node_id

        me = node_id(self.package.name, self.package.steps.index(self.step))
        return next((i for i, t in enumerate(self.project.graph.touched) if t.step == me), None)

    def _written_by_itself(self) -> list[str]:
        """What the model reads that its own step writes once it has chosen: the link to the chosen row, or what then:
        changes. A kind puts back what it writes (Kind.before), and rounds what they keep."""
        from ..packages.step_dependencies import label, stored

        if self._place is None or self.step.options.get("kind") is not None or self.spec.sequence is not None:
            return []
        me = self.project.graph.touched[self._place]
        return sorted(label(*pair) for pair in stored(self.project.declarations, me.reads) & me.writes)

    def _written_later(self) -> dict[str, list[str]]:
        """What the model reads that steps after it write: label -> the steps, by package and name."""
        from ..packages.step_dependencies import later_writes, node_id

        p, at = self.project, self._place
        g = p.graph
        if at is None:
            return {}
        said = {
            node_id(pkg, i): f"{pkg}.{s.label}"
            for pkg, d in p.declarations.packages.items()
            for i, s in enumerate(d.steps)
        }
        found = later_writes(p.declarations, g.touched, at)
        return {name: list(dict.fromkeys(said.get(s, s) for s in steps)) for name, steps in found.items()}

    def counted_over_all(self) -> list[str]:
        """The columns that the model reads of zones and other tables of no household, and that are worked out from the rows of
        all households: the rows of a few households give another number."""
        from ..packages.step_dependencies import node_id, stored
        from ..world.links import partitioned_entities

        decl, mine = self.project.declarations, partitioned_entities(self.project.declarations)
        at = node_id(self.package.name, self.package.steps.index(self.step))
        reads = next((touched.reads for touched in self.project.graph.touched if touched.step == at), set())
        derived = ((t, c) for t, c in stored(decl, reads) if t in decl.entities and c in decl.entities[t].derived)
        return sorted(
            f"{t}.{c}" for t, c in derived if t not in mine and any(of in mine for of, _ in stored(decl, {(t, c)}))
        )

    def _warn_later_columns(self) -> None:
        """A finished run: columns that the model reads and that its own step wrote once it had chosen, or steps after it,
        hold what they ended as, not what the model saw."""
        if (
            self.project._upto is not None
        ):  # a run stopped just after a model that chooses in rounds: what is later has not run
            return
        found = self._written_later()
        found.pop(
            f"{self.spec.choosers} rows", None
        )  # more rows of the chooser table: only the logged ones have their utilities computed
        found = {k: v for k, v in found.items() if k not in self._back}
        if self._replayed:  # what is put back: the windows, from the log (core.steps.call_with_rounds), and the columns
            read = self.project.log._read_by(self.spec.name, self.project.run_id)
            back = set() if read is None else {f"{self.spec.choosers}.{c}" for c in read.columns}
            found = {k: v for k, v in found.items() if not k.endswith(" time windows") and k not in back}
        if own := self._written_by_itself():
            self.note(
                f"{self.spec.name} has its utilities computed on the tables as the run ended, and its own step wrote what it reads "
                f"after the choice: {', '.join(own)}"
            )
        if found:
            shown = "; ".join(f"{name} (written by {', '.join(steps)})" for name, steps in sorted(found.items()))
            self.note(
                f"{self.spec.name} has its utilities computed on the tables as the run ended, and steps after it wrote what it reads: {shown}"
            )
        elif self.spec.prepare is not None and self.spec.prepare.python:
            self.note(
                f"{self.spec.name}: the Python function {self.spec.prepare.python} prepares its rows, and nothing tells whether it "
                "reads a column that later steps wrote"
            )

    @functools.cached_property
    def _prepared(self) -> tuple:
        """(data context, the chooser rows it computes utilities for, the alternatives table of an entity choice):
        the prepare: columns made, a finished run's rows limited to those that chose, the filter
        applied once. The rows are bound in whole or in chunks."""
        from .step_context import StepContext

        p, model = self.project, self.spec
        ctx = StepContext(p, self.package, self.step, "micro")
        if self._logged is not None:
            with self._tables_as_found():  # says which columns it put back
                pass
            self._warn_later_columns()
        logged = None if self._logged is None else self._logged.rename({"key": self._key})
        with self._skims_as_read():
            if self.entity is not None:
                return entity_choice.inputs(ctx, self.entity, logged)
            if (
                self._replayed
            ):  # rounds prepare their rows a round (and a chunk) at a time (core.steps.call_with_rounds)
                with self._columns_as_read():
                    rows = ctx.table(model.choosers)
                    data = p.world.snapshot().context(
                        model.choosers, choosers=rows, table=ctx.table, also=model.alternatives_entity
                    )
            elif self._by_kind:  # and so does the kind
                rows = ctx.table(model.choosers)
                data = p.world.snapshot().context(model.choosers, choosers=rows, table=ctx.table)
            else:
                rows, data = ctx.prepare(model, table=ctx.table).ready()
                if self.values:
                    rows = rows.with_columns(pl.lit(v).alias(c) for c, v in self.values.items())
                    data = data.with_choosers(model.choosers, rows)
            if logged is not None:  # a finished run: the rows that chose, not the ones made since
                rows = rows.join(logged, on=self._key, how="semi", maintain_order="left")
                data = data.with_choosers(model.choosers, rows)
            if (
                self._replayed or self._by_kind
            ):  # the rounds bind each group themselves, with the windows they have then
                return data, rows, None
            # a round is checked as it is bound: until then it lacks what the rounds before leave (`design`)
            problems = [] if model.sequence else data.check(rows, model.requires(), set(self.compiled.submodels))
            if problems:
                raise DataError(f"{model.name}: data does not meet the spec:\n  " + "\n  ".join(problems))
            rows = rows.filter(pl.Series(self.compiled.keeps(data, rows)))
            if self.seen is not None:
                own = rows.drop([c for c in self.seen.columns if c != self._key], strict=False)
                rows = self.seen.drop("observed").join(own, on=self._key, how="inner", maintain_order="left")
                data = data.with_choosers(model.choosers, rows)
            return data, rows, None

    @functools.cached_property
    def _extra(self) -> dict:
        """What the step's kind binds besides the spec (its call_inputs hook): shadow prices."""
        kind = self.step.options.get("kind")
        hook = find_kind(kind).call_inputs if kind else None
        if not kind and "shadow_pricing" in self.step.options and self.entity is None:
            hook = expected_shadow_prices.call_inputs  # the core's own shadow prices on a zone model
        if hook is None:
            if not (self.shadow is None or (isinstance(self.shadow, str) and self.shadow == "run")):
                raise SpecError(f"{self.spec.name}: shadow= is for a step whose kind has shadow prices")
            return {}
        return hook(self, self.shadow)

    @functools.cached_property
    def _bind_kw(self) -> dict:
        p, model = self.project, self.spec
        draws = p.streams.step(f"{model.name}.sample") if model.sample else None
        method = "poisson" if p.decl.method == "eet" else None  # the sample a run takes under method: eet
        kw = {"apply_filter": False, "draws": draws, "sample_method": method, **self._extra}
        return {**kw, "skip_stranded": True} if self.crossed else kw  # what they chose from may be gone

    def _bind(self, rows: pl.DataFrame) -> BoundModel:
        """The model on these rows, its utilities worked out while the skims are the ones it read."""
        with self._skims_as_read(), opened():  # cg.model streams its own chunks
            bound = self.compiled.bind(self._prepared[0], rows, **self._bind_kw)
            bound.utilities()
        return bound

    @functools.cached_property
    def _bound(self) -> BoundModel:
        """Every chooser at once: a model that is not streamed (named alternatives, a sample of
        zones, a choice among entities)."""
        _, rows, alts = self._prepared
        bound = self._bind(rows)
        if self.entity is not None and self.entity.shadow_pricing is not None:
            how = Solve.of_step(self.step.options, self.spec.name)
            found = entity_choice.prices(self.entity, bound, alts, how)  # what a run settles on, from these tables
            bound._U0 = bound.utilities() + for_takers(bound.utilities(), found.constants)
        return bound

    def _pieces(self, rows: pl.DataFrame) -> list[pl.DataFrame]:
        """The rows in chunks that fit the step's chunk_mb (a chooser's own cells and a few more)."""
        mb = self.project._step_chunk_mb(self.step) or STREAM_CHUNK_MB
        n = rows.height
        if n > 1:
            with self._skims_as_read(), opened():
                n = chunk_rows(self.compiled, self._prepared[0], rows, mb, **self._bind_kw)
        return cut(rows, n, None) or [rows]

    def blank_keys(self, rows: pl.DataFrame) -> dict[str, np.ndarray]:
        """`table.column` -> which of these of its chooser rows have it empty, for the links, zones, periods and keys of
        coefficients without which `design` stops."""
        seq, unit = self.spec.sequence, self.spec.choosers
        given = frozenset() if seq is None else frozenset(seq.previous_columns)
        found = blank_keys(self.compiled, self._prepared[0], rows, unit, given)
        if seq is not None:
            for column in (c for c in {seq.rounds, seq.timetable, seq.previous_by} if c in rows.columns):
                if (empty := rows[column].is_null().to_numpy()).any():
                    found[f"{unit}.{column}"] = empty
        return found

    def design(self, observed: np.ndarray, todo: np.ndarray) -> Iterator[tuple[np.ndarray, BoundModel]]:
        """(their places in `choosers`, the model bound to them with every term), a chunk of the choosers `todo` at a
        time, for core.estimation: a chunk fits the step's chunk_mb with its design array (`BoundModel.X`) and the table
        made of it. A chooser with no available alternative or a blank utility does not stop it (`BoundModel.blank`,
        `stranded_error`).

        observed: the place in `alternatives` of what each chooser chose, -1 when it is not known. A call with a sample
        of zones has it in each chooser's sample (`destination_sampling._with_observed`). The sample is not the one a run draws:
        choices made in a run would be told by the same draws as the sample they are fitted to.

        A chooser without a key the model needs does stop it: ask `blank_keys` first."""
        kw = {**self._bind_kw, "skip_stranded": True, "past_blanks": True}
        sampled = self.spec.sample is not None
        if sampled:
            kw["draws"] = self.project.streams.step(f"{self.spec.name}.estimation_sample")
        mb = self.project._step_chunk_mb(self.step) or STREAM_CHUNK_MB
        for places, rows, data in self._rounds(observed, todo):
            n = rows.height
            if n > 1:
                with self._skims_as_read(), opened():
                    two = {"observed": observed[places[:2]]} if sampled else {}  # chunk_rows binds the first two
                    n = chunk_rows(self.compiled, data, rows, mb, copies=3 * len(self.compiled.coef_names), **kw, **two)
            done = 0
            for part in cut(rows, n, None):
                here = places[done : done + part.height]
                done += part.height
                if sampled:
                    kw["observed"] = observed[here]
                with self._skims_as_read(), opened():
                    bound = self.compiled.bind(data, part, **kw)
                    bound.utilities()
                yield here, bound

    def _rounds(self, observed: np.ndarray, todo: np.ndarray) -> Iterator[tuple[np.ndarray, pl.DataFrame, Any]]:
        """(places, their rows, the data context) of the choosers `todo`: all at once, or a round at a time for a model
        that chooses in rounds, each with the windows and the last choices that the rounds before left, or the table as
        they left it. Every chooser whose choice is known fills them, also one that is not of `todo`."""
        data, rows, _ = self._prepared
        seq = self.spec.sequence
        if seq is None:
            yield todo, rows[todo], data
            return
        if seq.timetable is None:
            yield from self._rounds_on_the_table(rows, todo)
            return
        from .step_context import StepContext

        w = Windowed(StepContext(self.project, self.package, self.step, "micro"), self.spec)
        w.carried(rows[:0])  # says which column the rounds lack
        whole = ~np.any([rows[c].is_null().to_numpy() for c in (*w.read, seq.rounds)], axis=0)
        for r in sorted(rows[seq.rounds].drop_nulls().unique().to_list()):
            mine = (rows[seq.rounds] == r).fill_null(False).to_numpy() & whole
            if len(places := np.intersect1d(np.flatnonzero(mine), todo)):
                part = w.carried(rows[places])
                yield places, part, replace(data, timetables={**data.timetables, "tt": w.seen(part)})
            known = np.flatnonzero(mine & (observed >= 0))
            if len(known):
                w.fill(rows[known], observed[known], survey=True)

    def _rounds_on_the_table(self, rows: pl.DataFrame, todo: np.ndarray) -> Iterator[tuple[np.ndarray, Any, Any]]:
        """`_rounds` without a timetable: each prepares its choosers from the table, which has what the survey says of
        the rounds before (`rounds_seen`) and nothing yet of this one and those after it."""
        from .step_context import StepContext

        assert self.spec.sequence is not None and self.rounds_seen is not None
        by, table = self.spec.sequence.rounds, self.spec.choosers
        ctx = StepContext(self.project, self.package, self.step, "micro")
        wanted = np.zeros(rows.height, bool)
        wanted[todo] = True
        for r in sorted(ctx.table(table)[by].drop_nulls().unique().to_list()):
            mine = ctx.table(table).filter(pl.col(by) == r)
            with self._skims_as_read():
                part, data = ctx.prepare(self.spec, mine, table=ctx.table).ready()
                part = part.filter(pl.Series(self.compiled.keeps(data, part)))
            places = np.flatnonzero((rows[by] == r).fill_null(False).to_numpy())
            if not part[self._key].equals(rows[self._key].gather(places)):
                raise SpecError(
                    f"{self.spec.name}: its filter: reads what the rounds before chose, so who chooses is known only as "
                    f"they do, which an estimation cannot follow"
                )
            if (here := wanted[places]).any():
                yield places[here], part.filter(pl.Series(here)), data
            over = self.rounds_seen.filter(pl.col(self._key).is_in(mine[self._key].implode()))
            self.project.world.update(table, over)

    def _parts(self, keys=None, chunks: bool = False):
        """The BoundModels that hold the choosers whose utilities are computed (those with these keys): one for a model
        that is not streamed, one per chunk for a streamed one, bound as they are asked for. chunks: also a chunk at a time for
        a model that has the same options for all."""
        whole = not chunks or self.entity is not None or self.spec.sample is not None
        if not self._streamed and whole:
            yield self._bound
            return
        rows = self._prepared[1]
        if keys is not None:
            rows = rows.filter(pl.col(self._key).is_in(keys))
        for part in self._pieces(rows):
            yield self._bind(part)

    def _each(self, make, keys=None, chunks: bool = False, terms: bool = True) -> list:
        """make(bound) for each bound part of the call, in order: the one bound model, the chunks of
        a streamed one, or each round of a model that chooses in rounds. chunks: as for `_parts`. terms: False where make
        asks for no term by itself (core.steps.call_with_rounds)."""
        if self._replayed:
            from .call_with_rounds import replay

            return replay(self, make, keys if keys is None else pl.Series(keys).explode(), terms)
        if self._by_kind:
            return self._bound_by_kind(make, keys if keys is None else pl.Series(keys).explode())
        return [make(b) for b in self._parts(keys, chunks)]

    def _bound_by_kind(self, make, keys: pl.Series | None) -> list:
        """make(bound) for each bound model that the kind gives (Kind.again) of the choosers asked for."""
        from .step_context import StepContext

        p = self.project
        if keys is None and self._logged is not None:
            keys = self._logged["key"]
        assert self._kind is not None and self._kind.again is not None
        with self._skims_as_read(), choosing(p.decl.method), chunked(p._step_chunk_mb(self.step)):
            ctx = StepContext(p, self.package, self.step, "micro")
            out = []
            for b in self._kind.again(ctx, *self._of, keys):
                self.drawn_again = b.drawn_again
                out.append(make(b))
            return out

    def _chooser_keys(self, keys) -> np.ndarray | None:
        """The keys asked for, checked against the choosers the model computes utilities for."""
        if keys is None:
            return None
        asked = np.unique(np.atleast_1d(np.asarray(keys)))
        in_parts = self._streamed or self._replayed or self._by_kind
        have = self._prepared[1][self._key].to_numpy() if in_parts else self._bound.ids
        missing = np.setdiff1d(asked, have)
        if missing.size:
            raise DataError(
                f"{self.spec.name}: no chooser with key {missing[0]} among the rows it computes utilities for"
            )
        return asked

    def _guard(self, keys) -> None:
        """utilities() and probabilities() of a streamed model for every chooser may not fit in memory."""
        if self._streamed and not self._replayed and keys is None:
            cells = self._prepared[1].height * len(self.alternatives)
            if cells > MAX_CELLS:
                raise DataError(
                    f"{self.spec.name}: {self._prepared[1].height:,} choosers over {len(self.alternatives):,} "
                    f"zones are {cells:,} rows, more than the {MAX_CELLS:,} one table holds here; "
                    f"ask for some choosers with keys=[...], or use logsums() or shares(), which stream"
                )

    @property
    def choosers(self) -> pl.DataFrame:
        """The chooser rows the model computes utilities for: the table with its prepare: columns, after its filter."""
        return self._prepared[1]

    @property
    def alternatives(self) -> list:
        """The alternatives' names (a destination model's zone ids)."""
        table, name = self.spec.alternatives_table, self.spec.alternatives_from
        if name is None:
            return list(self.spec.alternative_names)
        if self.entity is None:
            data, _, _ = self._prepared
            if table is not None:
                return list(table[name])
            return list(data.table(name)[data.id_column(name)])
        return list(self._bound.alt_names)

    # ---------------------------------------------------------------- results
    @staticmethod
    def _long(b: BoundModel) -> tuple[pl.DataFrame, np.ndarray, np.ndarray]:
        """(key and alternative of every cell, its row and column): one row per chooser and
        place. A model that draws a sample has one place per draw, with the zone each holds."""
        rows = np.repeat(np.arange(b.n), b.J)
        cols = np.tile(np.arange(b.J), b.n)
        if b.drawn is not None or b.spec.alternatives_from:
            alt = b._ids_at(rows, cols)
        elif b.numbered:  # as the log has them
            alt = np.broadcast_to(b.option_values(), (b.n, b.J)).ravel().astype(str)
        else:
            alt = np.asarray(b.alt_names)[cols]
        return pl.DataFrame({"key": b.ids.astype(np.int64)[rows], "alternative": alt}), rows, cols

    @staticmethod
    def _only(frame: pl.DataFrame, keys) -> pl.DataFrame:
        return frame if keys is None else frame.filter(pl.col("key").is_in(keys))

    def _frames(self, make, keys) -> pl.DataFrame:
        """make(bound) for each bound part, as one table, for the choosers asked for."""
        keys = self._chooser_keys(keys)
        out = [self._only(part, keys) for part in self._each(make, keys)]
        return out[0] if len(out) == 1 else pl.concat(out)

    def utilities(self, nests: bool = False, keys=None) -> pl.DataFrame:
        """key, alternative, utility, available. An alternative a chooser cannot take has no
        utility (null). nests=True adds a row per nest with its inclusive value.

        keys limits it to those choosers (a list of keys of the chooser table). A destination
        model that computes utilities for every zone has a row per chooser and zone, so asking for all of
        many choosers is an error that says so."""
        self._guard(keys := self._chooser_keys(keys))

        def make(b: BoundModel) -> pl.DataFrame:
            cells, _, _ = self._long(b)
            U = b.utilities()
            out = cells.with_columns(
                utility=pl.Series(np.where(np.isfinite(U), U, np.nan).ravel(), nan_to_null=True),
                available=pl.Series(np.isfinite(U).ravel()),
            )
            if nests and b.spec.nests:
                iv = b.inclusive_values(U)
                rows = [
                    pl.DataFrame(
                        {
                            "key": b.ids.astype(np.int64),
                            "alternative": [n.name] * b.n,
                            "utility": pl.Series(
                                np.where(np.isfinite(iv[n.name]), iv[n.name], np.nan), nan_to_null=True
                            ),
                            "available": np.isfinite(iv[n.name]),
                        }
                    )
                    for n in b.spec.nests
                ]
                out = pl.concat([out.with_columns(pl.col("alternative").cast(pl.String)), *rows])
            return out

        return self._frames(make, keys)

    def probabilities(self, keys=None) -> pl.DataFrame:
        """key, alternative, prob: the alternatives each chooser has some chance of. keys limits
        it to those choosers, as for utilities()."""
        self._guard(keys := self._chooser_keys(keys))

        def make(b: BoundModel) -> pl.DataFrame:
            cells, _, _ = self._long(b)
            out = cells.with_columns(prob=pl.Series(b.probabilities().ravel()))
            return (
                out.filter(pl.col("prob") > 0)
                .group_by("key", "alternative", maintain_order=True)
                .agg(pl.col("prob").sum())
            )

        return self._frames(make, keys)

    def logsums(self, shadow: bool = True, keys=None) -> pl.DataFrame:
        """key, logsum. shadow=False strips shadow prices, as appraisal needs. A destination
        model's logsum runs through its choosers in chunks. Under another run's settings (`under=`), the logsum of a chooser
        who has nothing left to choose from is -inf."""
        return self._frames(lambda b: pl.DataFrame({"key": b.ids.astype(np.int64), "logsum": b.logsums(shadow)}), keys)

    def _columns(self, names: list[str]) -> pl.DataFrame:
        """The key of the choosers and these of their columns: those the call has, and any other of their table."""
        rows = self.choosers
        if others := [c for c in names if c not in rows.columns]:
            table = self.project.view(self.spec.choosers, columns=frozenset(others))
            table = table.select(self._key, *(c for c in others if c in table.columns))
            rows = rows.join(table, on=self._key, how="left", maintain_order="left")
        return rows.select([c for c in dict.fromkeys([self._key, *names]) if c in rows.columns])

    def _tally(self, by, weight, result: set[str], variance: bool = False) -> tuple[list[str], pl.DataFrame]:
        """(the group columns, one row per group and alternative with `_sum`, the sum of weight x
        probability, and with variance=True `_var`, the variance of that sum when each chooser
        picks one alternative: the sum of weight squared x p x (1 - p)). result: the columns that the
        caller's result has beside the groups, whose names a group cannot have."""
        groups = [by] if isinstance(by, str) else list(dict.fromkeys(by or []))
        if weight == "weight" and weight not in self.choosers.columns:
            weight = None
        rows = self._columns([*groups, *([weight] if weight else [])])
        missing = [c for c in groups if c not in rows.columns]
        if missing:
            raise DataError(f"{self.spec.name}: by {missing} are not columns of {self.spec.choosers}")
        if taken := [c for c in groups if c in result]:
            raise DataError(
                f"{self.spec.name}: by {taken} are names of the result's own columns; "
                f"group by a derived column with the same values"
            )
        if weight and weight not in rows.columns:
            raise DataError(f"{self.spec.name}: weight {weight!r} is not a column of {self.spec.choosers}")
        rows = rows.with_columns(_w=pl.col(weight).cast(pl.Float64, strict=False) if weight else pl.lit(1.0))
        if not (rows["_w"].is_finite() & (rows["_w"] >= 0)).fill_null(False).all():
            raise DataError(f"{self.spec.name}: weight column {weight!r} must be finite and >= 0")
        sums = [pl.col("_sum").sum()] + ([pl.col("_var").sum()] if variance else [])

        def make(b: BoundModel) -> pl.DataFrame:
            mine = pl.DataFrame({self._key: b.ids}).join(rows, on=self._key, how="left", maintain_order="left")
            cells, at, _ = self._long(b)
            w, P = mine["_w"].to_numpy()[at], b.probabilities().ravel()
            cols = {
                **{c: mine[c][at] for c in groups},
                "alternative": cells["alternative"],
                "_sum": w * P,
            }
            if variance:
                cols["_var"] = w**2 * P * (1 - P)
            return pl.DataFrame(cols).filter(pl.col("_sum") > 0).group_by([*groups, "alternative"]).agg(sums)

        parts = self._each(make)
        out = parts[0] if len(parts) == 1 else pl.concat(parts).group_by([*groups, "alternative"]).agg(sums)
        return groups, out

    def shares(self, by: str | list[str] | None = None, weight: str | None = "weight") -> pl.DataFrame:
        """by..., alternative, weight, share: the sum of weight x probability of each
        alternative within each group of choosers, and its share of the group's total.

        by names chooser columns (the table's own or its prepare: columns); left out, one
        group of all choosers. weight is a chooser column; a table without a `weight`
        column counts every chooser once, as a run does. A destination model adds up chunk
        by chunk, so it holds one chunk's cells at a time."""
        groups, out = self._tally(by, weight, {"alternative", "weight", "share"})
        out = out.rename({"_sum": "weight"})
        total = pl.col("weight").sum().over(groups) if groups else pl.col("weight").sum()
        return out.with_columns(share=pl.col("weight") / total).sort([*groups, "alternative"])

    def check(self, by: str | list[str] | None = None, weight: str | None = "weight") -> pl.DataFrame:
        """by..., alternative, analytic, simulated, z: the shares the model's probabilities
        give (analytic) against the shares of the choices the run drew and logged (simulated),
        and how many standard deviations apart they are.

        A micro run draws one alternative per chooser, so the simulated count of an alternative
        in a group is a sum of independent draws whose variance is the sum of
        weight^2 x p x (1 - p); z is the difference in shares over that spread. Beyond about 3
        in size, with many rows of the table, is something wrong: probabilities and draws
        disagree, or the tables are not what the model saw. A fractional run logs the expected
        values, so its z is 0. z is empty for a share with no spread (a certain choice).

        Needs the run's choices in the log, so it works on a finished run (`choicegraph.load`,
        or a project that has run past the step). On a call made with other coefficients it
        says how far the logged choices are from what those coefficients give. A model with a
        sample of zones is compared in the sample the run drew; a model that computes utilities for every zone
        streams, as shares() does."""
        if self._logged is None:
            raise DataError(
                f"{self.spec.name}: check() compares with the choices the run logged, and "
                f"this project has none; run it past the step, or open a finished run with choicegraph.load(folder)"
            )
        p = self.project
        groups, tally = self._tally(by, weight, {"alternative", "analytic", "simulated", "z"}, variance=True)
        if self.drawn_again:
            self.note(f"{self.spec.name}: {self.drawn_again}")
        logged = p.log.choices(self.spec.name, run=p.run_id, columns=["model", "key", "option", "weight"])
        picked = p.log.labelled(logged).select(
            pl.col("key").alias(self._key), pl.col("label").alias("_alt"), pl.col("weight").alias("_w")
        )
        picked = picked.join(self._columns(groups), on=self._key, how="inner")
        picked = picked.group_by([*groups, "_alt"]).agg(pl.col("_w").sum().alias("_n"))
        tally = tally.with_columns(_alt=pl.col("alternative").cast(pl.String))
        both = tally.join(picked, on=[*groups, "_alt"], how="full", coalesce=True, nulls_equal=True)
        kind = tally["alternative"].dtype
        both = both.with_columns(
            pl.col("alternative").fill_null(pl.col("_alt").cast(kind)),  # chosen, but with no chance of it
            pl.col("_sum").fill_null(0.0),
            pl.col("_var").fill_null(0.0),
            pl.col("_n").fill_null(0.0),
        )
        total = lambda c: pl.col(c).sum().over(groups) if groups else pl.col(c).sum()
        both = both.with_columns(
            analytic=pl.col("_sum") / total("_sum"),
            simulated=pl.col("_n") / total("_n"),
            _sd=pl.col("_var").sqrt() / total("_sum"),
        )
        z = (
            pl.when(pl.col("_sd") > 1e-12)
            .then((pl.col("simulated") - pl.col("analytic")) / pl.col("_sd"))
            .otherwise(None)
        )
        return (
            both.with_columns(z=z)
            .select(*groups, "alternative", "analytic", "simulated", "z")
            .sort(*groups, "alternative")
        )

    def terms(self, keys) -> pl.DataFrame:
        """key, alternative, term, coefficient, beta, x, value, available, probability: each
        term of the utility of these choosers, with its coefficient, its data x and
        its contribution (value = beta x x); the "= utility" row of an alternative sums them."""
        out = []
        for k in np.atleast_1d(keys):
            self._chooser_keys(k)

            def explain(b: BoundModel, k=k):
                if not (b.ids == k).any():
                    return None
                one = b.explain(int(k))
                if b.spec.alternatives_from:  # explain names a zone as text; the results name it as its id is stored
                    one = one.with_columns(
                        pl.col("alternative").cast(pl.Series(np.asarray(b.alt_ids).ravel()[:1]).dtype)
                    )
                return one

            one = next(o for o in self._each(explain, [k]) if o is not None)
            out.append(one.with_columns(key=pl.lit(int(k), dtype=pl.Int64)).rename({"contribution": "value"}))
        return pl.concat(out).select("key", pl.all().exclude("key"))

    def reasons(self, choices: pl.DataFrame) -> pl.DataFrame:
        """key, option, term, value: why these choosers (key) chose these options of the log, term by term: the
        term at the option less its expected value over all options, as a run with `save: reasons:` keeps it."""
        if self.entity is not None:
            raise SpecError(f"{self.spec.name}: a choice among entities keeps its reasons only as it runs")
        asked = choices.select("key", "option").unique(maintain_order=True)
        return pl.concat(self._each(lambda b: reasons_of(b, asked), asked["key"].implode()))

    def weigh(
        self, choices: pl.DataFrame, inside: np.ndarray | None = None, rivals: int | None = 1, draws: bool = False
    ) -> Weighed:
        """These choices of the log (key, option, prob, margin, weight), each beside its likeliest rivals
        (core.choices.rival_options), or beside every other option (rivals=None). inside: the options asked about, else each
        chooser's own; draws: also the random draws a run with explicit error terms made."""
        if self.entity is not None:
            raise SpecError(f"{self.spec.name}: a choice among entities keeps its reasons only as it runs")
        eet = self.project.decl.method == "eet"
        stream = self.project.streams.step(self.spec.name) if draws and eet else None
        keys = choices["key"].implode()
        return Weighed.together(self._each(lambda b: weigh(b, choices, inside, rivals, stream), keys))

    def each(self, keys: pl.Series, make: Callable[[BoundModel], T], terms: bool = True) -> list[T]:
        """make(bound) for each part of the model bound on the choosers with these keys, which may hold a few others too: those whose
        choices theirs go by. terms: False where make asks for no term of the utility, only for what they add up to."""
        return self._each(make, keys.implode(), terms=terms)

    def options(self, of: pl.Series) -> tuple[list[int], pl.DataFrame | None]:
        """What the choice log stores for each option of the model, and the rows that say what they are, by the option in the
        first column, where the model has them in a table. of: the keys of its choosers, whose first is asked where it is
        bound a part at a time."""
        spec, name = self.spec, self.spec.alternatives_from
        if self.entity is not None or spec.sample is not None:
            raise SpecError(f"{spec.name}: it chooses among the rows of a table")
        options = self._each(lambda b: b.option_values(), of[:1].implode(), chunks=True)[0]
        if options.ndim > 1:  # each chooser has a few of them: the hours that are left of the day
            has = lambda b: np.unique(b.option_values()[np.isfinite(b.utilities())])
            options = np.unique(np.concatenate(self._each(has, of.implode(), chunks=True)))
        if name is None:
            return options.tolist(), None
        if spec.alternatives_table is not None:
            return options.tolist(), spec.alternatives_table
        data = self._prepared[0]
        table, key = data.table(name), data.id_column(name)
        return options.tolist(), table.select(key, pl.all().exclude(key))

    def sets(self, choices: pl.DataFrame, lines: Sequence[Collection[int]], leasts: Sequence[int]) -> pl.DataFrame:
        """Which lines of options the choosers of these choices of the log (key, option) had, and which had at least each of
        these chances, in percent (core.choices.available_options)."""
        some = lambda b: sets(b, choices, lines, leasts)
        return pl.concat(self._each(some, choices["key"].implode(), chunks=True))

    def switches(
        self,
        choices: pl.DataFrame,
        change: dict[str, float] | None = None,
        turns: bool = False,
    ) -> Switches:
        """These choices of the log (key, option, prob, margin) made again with the run's own random draws and parts of the
        utility that count for more or less (core.choices.who_would_switch)."""
        if self.entity is not None:
            raise SpecError(f"{self.spec.name}: a choice among entities cannot be made again")
        stream = self.project.streams.step(self.spec.name)
        keys = choices["key"].implode()
        return Switches.together(self._each(lambda b: switches(b, choices, stream, change, turns), keys))

    def with_coefficients(self, changes) -> ModelCall:
        """The same call with other coefficients, with utilities computed again without reading the tables or
        skims again: `m.with_coefficients({"asc[work/walk]": 0.3, "b_cost": -0.2})`.

        changes is a dict keyed the way the spec reads a coefficient, in the slash form of the
        CSV's index (the last key of p.x[..., alt] is the alternative), or a Polars table with
        columns name, index and value; see choicegraph.core.choices.coefficient_changes. A coefficient of a model this
        one reads the logsum of, or draws its sample with, is `logsum.<name>.<coefficient>` or
        `sample.<coefficient>`. A name or alternative the spec does not have is an error that
        names the closest one. The result is the same, to the last bit, as a call on a copy of
        the CSV with those values.

        What is worked out from data alone is kept (kept_mb says how much); a term that has a
        parameter inside it is worked out again, as is everything that depends on a changed
        value and anything not known to be free of one. When that would keep more than the
        step's chunk_mb, or the model computes utilities for every zone in chunks, or reads other models,
        nothing is kept and the new call binds afresh."""
        if self.whole is not None:
            raise SpecError(
                f"{self.spec.name}: a call on a model whose choosers choose together takes no other coefficients yet"
            )
        new, table = coefficient_changes.edit(self.compiled, changes)
        out = self._again(new, coefficient_changes.changed_names(self.compiled.coefficients, table))
        for text in coefficient_changes.new_keys(self.compiled.coefficients, table):
            out.note(f"{self.spec.name}: {text}")
        return out

    def with_constants(self, changes: dict) -> ModelCall:
        """The same call with other values for some of the project's constants, `m.with_constants({"costPerMile":
        25})`: a number, or a table (`{1: 5.5, 2: 9.5}`) for a constant that is one. A name the project does not
        have is an error that names the closest one, and so is a number for a table. No kernel is compiled
        again, and utilities are computed again as `with_coefficients` does: only what reads a changed constant."""
        if self.whole is not None:
            raise SpecError(
                f"{self.spec.name}: a call on a model whose choosers choose together takes no other constants yet"
            )
        new = self.compiled.with_constants(changes)
        was = self.compiled.spec.constants
        assert was is not None
        lists = {
            constants_file.parameter(name) for name in changes if was.members(name) is not None
        }  # they have no rows
        return self._again(new, coefficient_changes.changed_names(self.compiled.constants, new.constants) | lists)

    def _again(self, new: CompiledModel, changed: set[str]) -> ModelCall:
        """This call with `new` in place of its compiled model, and what it computed kept where it does not
        read a parameter in `changed`."""
        out = ModelCall(
            self.project, self.package, self.step, self.spec, new, self.entity, self.shadow, values=self.values
        )
        out.whole, out._found, out._back = self.whole, self._found, self._back
        for kept in ("_logged", "_prepared", "_extra"):  # the rows, tables and prices this call read, not read again
            if kept in self.__dict__:
                out.__dict__[kept] = self.__dict__[kept]
        if (
            self._streamed or self._replayed or self._by_kind
        ):  # bound in chunks or rounds: computed afresh, nothing kept
            return out
        old, now = self._bound, None
        shape = lambda c: ([(t.coef, t.source) for a in c.spec.alternatives for t in a.terms], sorted(c.spec.effective))
        budget = self.project._step_chunk_mb(self.step)
        if shape(new) == shape(self.compiled) and not (budget and old.kept_mb > budget):
            try:
                now = old.recomputed(new, changed)
            except SpecError:
                now = None  # a destination model, a choice among entities or one with sub-models: bind again
        if now is not None:
            out.__dict__["_bound"] = now
        return out

    @property
    def kept_mb(self) -> float:
        """Megabytes of values kept for recomputing after a coefficient change (none for a
        destination model computed in chunks)."""
        return 0.0 if self._streamed or self._replayed or self._by_kind else self._bound.kept_mb

    def save_coefficients(self, path: str | Path) -> Path:
        """Write the coefficients as a CSV in the layout specs read (name, index, value, one
        column per alternative), so a calibration result stays a CSV, in a new folder if need be. Notes are not kept."""
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        return coefficient_changes.write_csv(self.compiled.coefficients, self.spec.alternative_names, path)

    def coefficients(self, of: str | None = None) -> pl.DataFrame:
        """name, index, value, alt: the coefficients as the model reads them (alt is blank
        for a value that applies to every alternative), with the extension's overlay.
        of="logsum.<name>" or "sample" gives those of a model this one reads."""
        if of is None:
            return self.compiled.coefficients
        name = SAMPLE_KEY if of == "sample" else of.removeprefix("logsum.")
        if name not in self.compiled.submodels:
            have = ["sample" if n == SAMPLE_KEY else f"logsum.{n}" for n in self.compiled.submodels]
            raise SpecError(f"{self.spec.name}: no sub-model {of!r}; have {have}")
        return self.compiled.submodels[name].coefficients


# ---------------------------------------------------------------------------- opening
def alone(model: Any, kind: Kind | None) -> bool:
    """Whether the choices of a step's model can be worked out apart from the step (`Project.model`)."""
    if isinstance(model, EntityChoice):
        model = model.spec
    elif kind is not None and kind.again is not None and isinstance(model, ExtensionModel) and model.member is not None:
        model = model.member
    return isinstance(model, ChoiceModel) and (kind is None or kind.called)


def open_call(
    project: Project, name: str, sample: int | str | None, shadow: Any = "run", survey: bool = False
) -> ModelCall:
    """`Project.model`: find the step, check the model can have its utilities computed alone, and bind nothing yet.
    survey: the project's tables hold what people were seen to choose (core.estimation), so a model whose rounds read
    only that has its utilities computed too (Kind.on_survey, `ModelCall.design`)."""
    own = None if survey else _one_of_several(project, name)
    pkg, step, values = own or (*project._step(name), None)
    assert isinstance(step, ModelStep)  # the steps it looks among
    model, compiled = project._compiled(step)
    named = step.options.get("kind")
    kind = None if named is None else find_kind(named)
    can = kind is None or kind.called
    if survey and kind is not None:
        can = kind.plain or kind.on_survey is not None or kind.seen is not None
    elif values is not None:
        model = replace(model, name=name.removeprefix(f"{pkg.name}."))
    elif kind is not None and kind.logged is not None:
        several = ", ".join(kind.logged(model, step.own_options(project.declarations)))
        raise SpecError(
            f"{pkg.name}.{step.label}: runs its model several times for each chooser; name one of {several}"
        )
    entity, whole = None, None
    if isinstance(model, EntityChoice):
        entity, model = model, model.spec
    elif kind is not None and kind.again is not None and isinstance(model, ExtensionModel) and model.member is not None:
        whole = model, compiled
        model, compiled = replace(model.member, name=model.name), compiled.member
    if not isinstance(model, ChoiceModel) or not can:
        what = named or type(model).__name__
        raise SpecError(f"{pkg.name}.{step.label}: a step of {what} cannot be called on its own yet")
    destination = bool(model.alternatives_from) and entity is None
    if sample is None:
        sample = "all" if destination else "run"
    if sample != "run":
        if not destination:
            raise SpecError(f"{model.name}: sample= is for a destination model (alternatives_from)")
        if sample == "all":
            drawn = None
        elif isinstance(sample, int) and not isinstance(sample, bool) and sample > 0:
            if model.sample is None:
                raise SpecError(f"{model.name}: a sample of {sample} needs the spec's sample: model to draw from")
            drawn = replace(model.sample, size=int(sample))
        else:
            raise SpecError(f"{model.name}: sample= is 'all', 'run' or a number of draws, not {sample!r}")
        if drawn != model.sample:
            model = replace(model, sample=drawn)
            compiled = project._models.compile(model, step)
    call = ModelCall(project, pkg, step, model, compiled, entity, shadow, survey, values)
    call.whole = whole
    return call


def _one_of_several(project: Project, name: str) -> tuple[PackageDecl, ModelStep, dict[str, Any]] | None:
    """The step of a kind that runs its model several times for each chooser and logs one of them as `name`, with the
    columns it sets for it (Kind.logged)."""
    for package in project.packages:
        pkg = project.declarations.packages[package]
        for step in pkg.steps:
            kind = step.options.get("kind") if isinstance(step, ModelStep) else None
            if kind is None or (logged := find_kind(kind).logged) is None:
                continue
            assert isinstance(step, ModelStep)
            found = logged(project._compiled(step)[0], step.own_options(project.declarations))
            if (values := found.get(name.removeprefix(f"{package}."))) is not None:
                return pkg, step, values
    return None
