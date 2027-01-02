"""The survey's tables as a run has them when the turn of a model comes.

A survey holds the whole day at once: the hours of every tour are there. A run makes them step by step, and some models
read what is there by then: how much of a person's day is still free, and what the round before chose. So for one model

    the hours that it and the later scheduling models of our run choose are empty (`Turns.at`), and
    the time windows and the chains hold those that people gave the tours of the models before it.

    our run            mandatory -> joint -> non-mandatory -> at-work
    fitting joint      windows      empty    empty            empty

A household's vehicles are chosen in rounds too, with no windows: the second sees the first. There the columns that say
what each vehicle is are empty, and are put back a round at a time (`ModelCall._rounds_on_the_table`).

What a kind works out from what everybody took (whether a car was left for a tour, `Kind.fills`) is there for its own model
and for those after it.

The order is that of our project's run: a survey project need not list its models. A scheduling model here is any with
a `sequence:`. What it chose for a tour is the row of its alternatives with the tour's own start and end (its `keep:`
columns).
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, TypeGuard

import numpy as np
import polars as pl

from ...compact_columns import widen
from ...errors import DataError, SpecError
from ...spec import ChoiceModel, Sequence
from ...spec_expressions import _refs
from ..choices import choice_rounds
from ..packages.extensions import find_kind
from ..packages.step_dependencies import stored
from ..project import Project
from ..steps.step_context import StepContext
from ..steps.steps import ModelStep
from ..world.run_tables import World
from ..world.spec_tables import model_files, read_model_files

if TYPE_CHECKING:
    from ..packages.declarations import Declarations, LinkDecl, PackageDecl


@dataclass
class _Scheduler:
    """A model of our run that chooses in rounds."""

    package: PackageDecl
    step: ModelStep
    model: ChoiceModel
    compiled: Any

    @property
    def rounds(self) -> Sequence:
        assert self.model.sequence is not None
        return self.model.sequence


@dataclass
class _Filler:
    """A model of our run whose kind works out columns that the survey may lack."""

    package: PackageDecl
    step: ModelStep
    model: Any
    columns: set[str]  # tours.car_available


@dataclass
class Turns:
    """The turns of our run's models, on the survey's tables."""

    ours: Project
    survey: Project
    # (package, step) of a model that is estimated -> the columns with what its choosers took
    observed: dict[tuple[str, str], tuple[str, ...]] = field(default_factory=dict)
    order: list[tuple[str, str]] = field(init=False)  # (package, step) of every step of our run
    schedulers: dict[int, _Scheduler] = field(init=False)  # by their place in it
    fillers: dict[int, _Filler] = field(init=False)

    def __post_init__(self) -> None:
        self.order, self.schedulers, self.fillers = [], {}, {}
        for place, (name, i) in enumerate(self.ours.plan.steps):
            package = self.ours.declarations.packages[name]
            step = package.steps[i]
            self.order.append((name, step.label))
            if isinstance(step, ModelStep):
                model, compiled = self.ours._compiled(step)
                if isinstance(model, ChoiceModel) and model.sequence is not None:
                    self.schedulers[place] = _Scheduler(package, step, model, compiled)
                if columns := worked_out(self.ours, step):
                    self.fillers[place] = _Filler(package, step, model, columns)

    def before(self, package: str, model: str) -> list[_Scheduler]:
        """The scheduling models whose choices the windows and chains hold when the turn of this one comes. Raises when
        our run does not have the model."""
        if (package, model) not in self.order:
            raise SpecError(f"{model} is not in the run of your project, so what is scheduled before it is not known")
        turn = self.order.index((package, model))
        return [s for place, s in self.schedulers.items() if place < turn]

    @contextlib.contextmanager
    def at(self, package: str, step: ModelStep, model: Any) -> Iterator[None]:
        """Inside, the survey project has the tables, windows and chains of this model's turn."""
        name = (package, step.label)
        turn = self.order.index(name) if name in self.order else len(self.order)
        later = [s for place, s in self.schedulers.items() if place >= turn]
        with self.survey._scratch():
            for s in later:
                self._empty(s)
            if isinstance(model, ChoiceModel) and model.sequence is not None and model.sequence.timetable:
                ctx = StepContext(self.survey, self.survey.declarations.packages[package], step, "micro")
                before = {s.model.name: s for s in self.before(package, step.label)}
                for m in [*(s.model for s in before.values()), model]:
                    self._whose(m)
                choice_rounds.rewind(
                    ctx, model, [s.model for s in before.values()], lambda m: self._scheduled(before[m.name])
                )
            reads = self._reads(package, step) if self.fillers else set()
            for f in (f for place, f in self.fillers.items() if place < turn and f.columns & reads):
                self._work_out(f.package, f.step, f.model)
            self._work_out(self.survey.declarations.packages[package], step, model)
            yield

    def _work_out(self, package: PackageDecl, step: ModelStep, model: Any) -> None:
        """Write what a run would have of a model's rows, where its kind says how."""
        hook = find_kind(step.options["kind"]).on_survey if "kind" in step.options else None
        if hook is not None:
            observed = self.observed.get((package.name, step.label), ())
            hook(StepContext(self.survey, package, step, "micro"), model, observed)

    def _reads(self, package: str, step: ModelStep) -> set[str]:
        """The stored columns that a model of the survey project reads, as `tours.start`."""
        graph, decl = self.survey.graph, self.survey.declarations
        mine = (t for t in graph.touched if (t.package, graph.nodes[t.step].label) == (package, step.label))
        return {f"{table}.{column}" for t in mine for table, column in stored(decl, t.reads)}

    def _whose(self, model: ChoiceModel) -> None:
        """Raises when nothing says whose hours a model's rows take: every hour would look free."""
        assert model.sequence is not None
        link = self.survey.declarations.link(model.choosers, str(model.sequence.timetable))
        if link is not None and link.many and not self.survey.world.snapshot().links(link.id).height:
            raise DataError(
                f"{model.name} reads the free hours of {link.id}, and the survey has none: give it the table whose rows "
                f"hold them (joint_tour_participants, say)"
            )

    def _empty(self, s: _Scheduler) -> None:
        """Empty what a model keeps on the rows that it chooses for."""
        table = s.model.choosers
        entities = self.survey.declarations.entities
        columns = [c for c in s.rounds.keep if table in entities and c in entities[table].attrs]
        if not columns:
            return
        key = entities[table].key
        now = self.survey.view(table, columns=frozenset(columns)).select(key, *columns)
        blank = now.select(key, *(pl.lit(None, dtype=now.schema[c]).alias(c) for c in columns))
        if in_turn(s.model):  # its filter: is asked before anything is chosen, and the others keep what they have
            self.survey.world.update(table, blank)
            self.survey.world.update(table, now.filter(~pl.col(key).is_in(self._rows(s).implode())))
        else:
            self.survey.world.update(table, blank.filter(pl.col(key).is_in(self._rows(s).implode())))

    def _rows(self, s: _Scheduler) -> pl.Series:
        """The keys of the rows a scheduling model chooses for: those its filter: keeps."""
        table, project = s.model.choosers, self.survey
        key = project.declarations.entities[table].key
        if s.model.filter is None:
            return project.view(table, columns=frozenset())[key]
        reads = set(_refs(s.model.filter.tree))
        made = set() if s.model.prepare is None else set(s.model.prepare.columns)
        if any(r.ns != "chooser" or r.name in made for r in reads):  # it reads what the step prepares
            rows, data = StepContext(project, s.package, s.step, "micro").prepare(s.model).ready()
        else:
            rows = project.view(table, columns=frozenset(r.name for r in reads))
            view = lambda name: project.view(name, columns=frozenset())
            data = project.world.snapshot().context(table, choosers=rows, table=view, also=s.model.alternatives_entity)
        return rows.filter(pl.Series(s.compiled.keeps(data, rows)))[key]

    def _scheduled(self, s: _Scheduler) -> pl.DataFrame:
        """key, option: the place among its alternatives of what people chose where a scheduling model chooses, in the
        order it chooses in."""
        table, number = s.model.choosers, s.rounds.rounds
        key = self.survey.declarations.entities[table].key
        alternatives, _ = choice_rounds.alternatives(StepContext(self.survey, s.package, s.step, "micro"), s.model)
        columns = kept(self.survey, s.model)
        if not columns:
            raise SpecError(
                f"{s.step.label} schedules before it, and keeps no hours that would say what people chose: "
                f"give its sequence: a keep:, such as [start, end]"
            )
        rows = self.survey.view(table, columns=frozenset([*columns, number]))
        rows = rows.filter(pl.col(key).is_in(self._rows(s).implode()))
        out = rows.select(pl.col(key).alias("key"), number, option=matched(rows, columns, alternatives, s.step.label))
        return out.drop_nulls().sort(number, maintain_order=True).select("key", "option")


def worked_out(ours: Project, step: ModelStep) -> set[str]:
    """The columns that the kind of a step works out from what a survey's people took (Kind.fills)."""
    if "kind" not in step.options:
        return set()
    model, options = ours._compiled(step)[0], step.own_options(ours.declarations)
    return set(find_kind(step.options["kind"]).touches("fills", model, options))


def kept(project: Project, model: ChoiceModel) -> list[str]:
    """The columns of the choosers that say which alternative a model in rounds chose: those it keeps, and the table
    declares."""
    assert model.sequence is not None
    e = project.declarations.entities[model.choosers]
    return [c for c in model.sequence.keep if c in e.attrs]


def telling(project: Project, model: ChoiceModel) -> list[str]:
    """The columns of the choosers that a survey must hold to say what a model in rounds chose: of those it keeps, the
    first that tell its alternatives apart (a vehicle's body, age and fuel; its range and cost follow from these). All
    of them where the table of alternatives is not at hand."""
    columns = kept(project, model)
    if model.alternatives_entity is None:
        table = model.alternatives_table
    else:
        table = _own_alternatives(project, model, columns)
    if table is not None:
        for n in range(1, len(columns)):
            if not table.select(columns[:n]).is_duplicated().any():
                return columns[:n]
    return columns


def _own_alternatives(project: Project, model: ChoiceModel, columns: list[str]) -> pl.DataFrame | None:
    """The table of a model's alternatives, read from the file the spec names when nothing has filled it yet; None when
    only the project's data would."""
    name, world = str(model.alternatives_entity), project.world
    if name not in world._rows:
        if name not in (model.files or {}):
            return None
        world = World(project.declarations)  # of its own, for check: with no skims to open
        read_model_files(world, model_files([(model.name, model)]), whole=False)
    derived = set(project.declarations.entities[name].derived)
    return world.snapshot().columns(name, derived.intersection(columns))


def matched(rows: pl.DataFrame, columns: list[str], alternatives: pl.DataFrame, model: str) -> pl.Series:
    """The place among the alternatives of the one with each row's values in these columns, empty for a row that has
    those of none, or lacks one."""
    if missing := [c for c in columns if c not in rows.columns]:
        raise DataError(f"{model}: the survey has no {', '.join(missing)}")
    table = widen(alternatives.select(columns)).with_columns(_at=pl.int_range(pl.len(), dtype=pl.Int64))
    if table.select(columns).is_duplicated().any():
        raise SpecError(
            f"{model}: several of its alternatives have one {' and '.join(columns)}, so those do not say which was "
            f"chosen: name the column that holds the alternative with observed:"
        )
    ask = rows.select(
        pl.col(c).cast(table.schema[c], strict=False) if table.schema[c].is_numeric() else pl.col(c) for c in columns
    )
    return ask.join(table, on=columns, how="left", maintain_order="left")["_at"]


def ends_of(decl: Declarations, link: LinkDecl, tables: Iterable[str]) -> tuple[str, str, str] | None:
    """(table, its link to the source, its link to the target): the first of these tables whose rows can hold a link to
    many rows (a joint tour's participants), None when none does."""
    for table in (t for t in tables if t in decl.entities):
        ends = {k.target: k.name for k in decl.one_links(table)}
        if link.source in ends and link.target in ends:
            return table, ends[link.source], ends[link.target]
    return None


def fill_kept(ours: Project, survey: Project) -> None:
    """Fill the columns that a model in rounds keeps of an alternative and the survey lacks (a vehicle's range), from
    the alternative that the survey says each row is."""
    for name, i in ours.plan.steps:
        package = ours.declarations.packages[name]
        step = package.steps[i]
        model = ours._compiled(step)[0] if isinstance(step, ModelStep) else None
        if not in_turn(model) or model.choosers not in survey.world._rows:
            continue
        told, columns = telling(survey, model), kept(survey, model)
        rows = survey.view(model.choosers, columns=frozenset(columns))
        empty = [c for c in columns if c not in told and (c not in rows.columns or rows[c].is_null().all())]
        if not empty or not rows.height or rows.select(pl.all_horizontal(pl.col(told).is_null()).all()).item():
            continue
        table, _ = choice_rounds.alternatives(StepContext(survey, package, step, "micro"), model)
        at = matched(rows, told, table, step.label)
        key = survey.declarations.entities[model.choosers].key
        survey.world.update(model.choosers, rows.select(key, *(table[c].gather(at).alias(c) for c in empty)))


def in_turn(model: Any) -> TypeGuard[ChoiceModel]:
    """Whether a model chooses in rounds that see each other in the table, with no time windows."""
    return isinstance(model, ChoiceModel) and model.sequence is not None and model.sequence.timetable is None


def fill_links(ours: Project, survey: Project) -> None:
    """Fill the links to many rows that a step of our run fills and a survey's files cannot hold (a joint tour's
    participants), from the table the same step makes the rows of, whose own links are the two ends."""
    decl = survey.declarations
    for name, i in ours.plan.steps:
        step = ours.declarations.packages[name].steps[i]
        if not isinstance(step, ModelStep) or "kind" not in step.options:
            continue
        writes = find_kind(step.options["kind"]).touches(
            "writes", ours._compiled(step)[0], step.own_options(ours.declarations)
        )
        for link in (decl.links[w] for w in writes if w in decl.links and decl.links[w].many):
            found = ends_of(decl, link, (w for w in writes if w in survey.world._rows))
            if found is None or survey.world.snapshot().links(link.id).height:
                continue
            table, source, target = found
            pairs = survey.view(table, columns=frozenset()).select(source, target)
            pairs = pairs.drop_nulls().unique(maintain_order=True)
            survey.world.link(link.id, *(pairs[c].to_numpy().astype(np.int64) for c in pairs.columns))
