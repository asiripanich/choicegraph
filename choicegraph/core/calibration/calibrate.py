"""`choicegraph calibrate NAME`: find the shifts of a calibration file (core.settings.calibration) and keep them as a scenario.

How a calibration runs:

    run the project up to the first step that reads a file the shifts change, and keep a checkpoint
    pass 1   run on from there. At each model whose choice a matched summary reads, keep the model's call
             (its choosers, tables and probabilities) as the run passes it.
             From those calls every matched summary is worked out from probabilities, nothing drawn, for any
             values of the shifts: a second or two each. Solve for the values that close all the gaps at once
             (core.calibration.solve).
    pass 2+  run again from the checkpoint with the shifts in, same seed. What the shifts did upstream of a model
             (other workplaces, other car ownership) now shows; the difference from what pass 1 expected is learned
             as a correction, and the solve is done again from this pass's calls.
    stop     when a pass finds every matched value inside its tolerance, when the solve can move no further, or
             after `passes:` runs.
    the end  a pass stops after `run: through:` (left out: after the last model a calibrated target is worked out
             from), so the steps after it are not run again and again. The pass that is kept then runs on to the
             end of the run (an earlier pass that is kept: once more from the checkpoint, with its shifts). That
             full run is saved as runs/<name>, and the shifts stay as the project's scenario of the calibration's
             name.

A summary is worked out from a model's probabilities by putting each alternative in turn in the column the model
writes (`as:` or `link:`) for its choosers, and reading the rows the summary then counts: an alternative's rows
weigh in by its probability. So a derived column that follows the choice (the distance to the chosen zone)
follows it here too.

A later step may change what the summary reads (school escorting gives the driver's tour a shared ride after tour
mode choice). The probabilities do not know of it, so a pass runs on past such a step, and what the step did to the
summary in the pass is added to the expected values; the rows it changed answer no shift (View.level).

A target that no probabilities give (a Python summary, a min or a max, a table no model chooses on, traffic counts) is counted from each
pass's own tables, when a link: names the shift that moves it. The solve then goes by what the shift is thought to do to
it, which each pass corrects (Replies).

What each pass gave is kept (core.calibration.progress), so a calibration that was stopped, or that used up its passes,
carries on from its last pass: `choicegraph calibrate NAME --resume`.
"""

from __future__ import annotations

import ast
import difflib
import functools
import gc
import json
import shutil
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from ...engine import SCALE, CompiledModel, index_patterns
from ...errors import DataError, SpecError
from ...machine.files import insist
from ...spec import ChoiceModel
from ..check.graph import SystemGraph, columns_missing
from ..choices import coefficient_changes
from ..editing import change_log
from ..packages import step_dependencies
from ..packages.extensions import find_kind
from ..project import Project, with_rows
from ..reporting.colour import mark, show
from ..reporting.progress import within
from ..reporting.text_format import and_, note as noted, said
from ..saved import runs
from ..saved.checkpoints import Under
from ..saved.results import ZERO_WHEN_MISSING, key_columns
from ..settings import calibration, coefficient_rows, fitted_values, parameters
from ..settings.calibration import OF_FILE, Calibration, Goal, link_of
from ..settings.options import PASSES_OPTION, STATE_OPTION
from ..settings.parameters import Cell, Group
from ..settings.project_settings import ProjectDecl
from ..steps.call_model import ModelCall
from ..steps.step_context import StepContext
from ..steps.steps import ModelStep, ShippedStep, models_run
from ..tables import road_counts, summaries, table_formulas as cexpr
from ..tables.summaries import Summary
from ..tables.targets import COUNT, Target, against, as_in, few, lacking, one_target, scaled, used
from ..world.choice_log import choice_column
from . import progress
from .progress import Progress
from .report import page
from .solve import SMALL, Solved, SpsaState, leeway, log_ratio, loss, measure, reason_text, solve, spsa
from .survey_targets import as_last, made_in

FOLDER = runs.CALIBRATION  # runs/<name>/calibration/: what the calibration did
ABOUT = "about.json"  # in it: how it ended and what its targets count, for a program that shows it
GAIN = 0.01  # a rerun is worth it when the solve expects this share less of the squared gaps
CHANCE = 4  # standard errors a drawn value may be off its expected one by before something else must have changed it
OPEN = 0.25  # the targets barely hold a shift that could be off by this share of the way between its limits, or more
HELD = 0.75  # a shift rests on few observations when rows with a large error are this share of what holds it
TRUST = 0.25  # what a rerun leaves of the effect a shift was thought to have on a linked target, at the least
LEAST_SCALE = 0.01  # a shift takes no nest's scale below this: only the best of the nest counts there
KEPT = 6  # sets of probabilities a call keeps for the shift values tried last


# ---------------------------------------------------------------------------- which models a summary follows
@dataclass(frozen=True)
class Driver:
    """A model step whose choice a summary reads on the model's own chooser table."""

    name: str  # the step's label
    package: str
    index: int  # the step's place in its package
    position: int  # and in the run
    table: str  # its chooser table
    column: str  # the column or link its choice is written to
    link: bool
    label: str | None  # as: {column: label}: the column is whether this alternative was chosen
    destination: bool
    prices: bool = True  # compute with the shadow prices the run settled on (not for prices found by simulation)
    # a model that chooses in rounds: the columns of its alternatives it writes onto the choosers (start, end), from
    # the alternatives table; column is then the first of them the chooser table stores
    keep: tuple[str, ...] = ()
    makes: str | None = None  # a kind that makes rows of this table from its choice (tours): the summary reads them
    again: str = ""  # which of its choosers the run has choose again once all have (the tours that find no car at home)


def _model_steps(project: Any) -> list[tuple[int, Any, Any]]:
    """(position in the run, package, step) of every model step the run has, in run order."""
    out = []
    for position, (name, i) in enumerate(project.plan.steps):
        pkg = project.declarations.packages[name]
        if isinstance(pkg.steps[i], ModelStep):
            out.append((position, pkg, pkg.steps[i]))
    return out


def _movable(project: Any) -> dict[str, tuple[Any, Any]]:
    """{model: (package, step)} of every model whose coefficients a calibration may move: the run's model steps, and the
    models that only the code of its other steps runs (step.other_step())."""
    out = {step.label: (pkg, step) for _, pkg, step in _model_steps(project)}
    packages = project.declarations.packages
    for name, i in project.plan.steps:
        for step in models_run(project._models, packages[name].steps[i]):
            out.setdefault(step.label, (packages[step.package], step))
    return out


def _reads(decl, s: Summary) -> set[tuple[str, str]]:
    """Every stored column and link a summary's rows depend on, through derived columns and link paths."""
    table = str(s.table)
    names = {(table, c) for c in (s.share_of, *s.by) if c}
    for source in (s.where, s.value):
        if source is not None:
            names |= step_dependencies.read_by(decl, table, cexpr.parse(source))
    return step_dependencies.stored(decl, names)


def _through_others(decl, s: Summary) -> set[tuple[str, str]]:
    """The stored columns a summary's row reads of other rows than itself: through a link path or an aggregate, in its
    own expressions or in the derived columns of its row they read (a member's day pattern read through the household
    all of whose members stay at home)."""
    table = str(s.table)
    entity = decl.entities[table]
    sources = [x for x in (s.where, s.value) if x is not None]
    sources += [entity.derived[c] for c in (s.share_of, *s.by) if c and c in entity.derived]
    seen: set[str] = set()
    out: set[tuple[str, str]] = set()
    while sources:
        tree = cexpr.parse(sources.pop())
        own = cexpr.names(tree)
        bases = {p.split(".")[0] for p in cexpr.paths(tree)}  # destination of destination.county_id: its own row's
        out |= step_dependencies.read_by(decl, table, tree) - {(table, n) for n in own | bases}
        for n in own:
            if n in entity.derived and n not in seen:
                seen.add(n)
                sources.append(entity.derived[n])
    return step_dependencies.stored(decl, out)


def _left_blank(project: Any, reads: set[tuple[str, str]], made: tuple, position: int) -> set[str]:
    """The columns a summary reads that are empty in every row a kind makes from its choice: the kind does not give
    them, and no step after it fills them (whether a tour is only to take a child to school, which an earlier step
    says of the tours it made)."""
    table, _, given, _ = made
    entity = project.declarations.entities[table]
    read = {c for t, c in reads if t == table} - given - {entity.key, *entity.derived}
    after = _changes(project, {(table, c) for c in read}, position + 1) if read else []
    filled = {what for later in after if not later.adds for what in later.changes.split(", ")}
    return set() if table in filled else {c for c in read if f"{table}.{c}" not in filled}


def _with_read(decl, table: str, rows: pl.DataFrame, blank: set[str], tree: ast.AST) -> pl.DataFrame:
    """These rows of a table with the columns a filter reads, as far as they follow from those there: one left blank,
    and a derived one worked out from them."""
    entity = decl.entities[table]
    for name in cexpr.names(tree) - set(rows.columns):
        if name in blank:
            rows = rows.with_columns(pl.lit(None).alias(name))
        elif name in entity.derived:
            source = cexpr.parse(entity.derived[name])
            rows = _with_read(decl, table, rows, blank, source)
            others = cexpr.aggregates(source) or cexpr.paths(source) or cexpr.skims_used(source)
            if not others and cexpr.names(source) <= set(rows.columns):
                worked_out = cexpr.to_polars(source, schema=rows.schema, constants=decl.constants)
                rows = rows.with_columns(worked_out.alias(name))
    return rows


def _reads_made(
    decl, s: Summary, reads: set[tuple[str, str]], choosers: str, made: tuple, blank: Collection[str]
) -> bool:
    """Whether a summary is worked out from the rows a kind makes from its choice: it is of the choosers or of the
    rows, reads of the rows only what the kind gives them or what stays blank in them, and some row the kind can make
    passes its filter (a count of tours of another category reads none of them)."""
    table, link, given, possible = made
    derived = decl.entities[table].derived  # `reads` has the columns that those are worked out from, too
    read = {c for t, c in reads if t == table} - set(derived)
    to = decl.link(table, link)
    if to is None or to.target != choosers:  # each row must tell its chooser
        return False
    if s.table not in (choosers, table) or not read or not read <= given | {*blank, decl.entities[table].key}:
        return False
    if possible is None:
        return True
    conditions: list = []
    if s.table == table:
        conditions = [cexpr.parse(s.where)] if s.where else [None]
    else:  # the counts of the rows in its expressions, and in the derived columns they read
        entity = decl.entities[s.table]
        todo, seen, sources = [x for x in (s.where, s.value) if x], set(), []
        while todo:
            source = todo.pop()
            sources.append(source)
            for n in cexpr.names(cexpr.parse(source)):
                if n in entity.derived and n not in seen:
                    seen.add(n)
                    todo.append(entity.derived[n])
        for source in sources:
            for agg in cexpr.aggregates(cexpr.parse(source)):
                rows, func = agg.args[0], agg.func
                if not isinstance(rows, ast.Name) or not isinstance(func, ast.Name):
                    continue
                try:
                    related = decl.rows_of(s.table, rows.id)[1]
                except SpecError:
                    continue
                if related == table:
                    conditions.append(agg.args[1] if func.id == "count" and len(agg.args) > 1 else None)
    if not conditions:  # it reads them otherwise than by a count of them: it cannot be told
        return True
    for tree in conditions:
        if tree is None:
            return True  # every row
        of_kind = _with_read(decl, table, possible, set(blank), tree)
        if not cexpr.names(tree) <= set(of_kind.columns):
            return True  # a filter the rows' type cannot settle
        if of_kind.select(cexpr.to_polars(tree, schema=of_kind.schema).alias("ok"))["ok"].any():
            return True
    return False


def drivers(project: Any, wanted: dict[str, Summary]) -> tuple[dict[str, list[Driver]], list[str]]:
    """({summary: the models it is worked out from, in run order}, notes on models it follows that a call cannot
    stand in for, whose choices stay as the run drew them)."""

    decl = project.declarations
    reads = {name: _reads(decl, s) for name, s in wanted.items()}
    others = {name: _through_others(decl, s) for name, s in wanted.items()}

    def across(name: str) -> str:
        return f"is worked out row by row, and {name} reads the column of other rows too (through a link or a count)"

    out: dict[str, list[Driver]] = {name: [] for name in wanted}
    shut: dict[tuple[str, str, str], list[str]] = {}  # (summary, column read, why) -> the models it follows
    for position, pkg, step in _model_steps(project):
        options = step.options
        if "as" in options:
            spec = options["as"]
            column, label = (spec, None) if isinstance(spec, str) else next(iter(spec.items()))
            label = None if label is None else str(label)
        elif "link" in options:
            column, label = options["link"], None
        else:
            column, label = "", None  # a model that chooses in rounds may write only its keep: columns (start, end)
        model = project._compiled(step)[0]
        kind = options.get("kind")
        hook = find_kind(kind) if kind is not None else None
        makes = hook is not None and hook.made is not None and hook.remake is not None  # rows from its choice
        if hook is not None and hook.marginals is not None and column:  # choosers who choose together (_Together)
            for name, s in wanted.items():
                if s.table == model.choosers and (model.choosers, column) in reads[name]:
                    if (model.choosers, column) in others[name]:
                        shut.setdefault((name, f"{model.choosers}.{column}", across(name)), []).append(step.label)
                        continue
                    out[name].append(
                        Driver(
                            step.label,
                            pkg.name,
                            pkg.steps.index(step),
                            position,
                            model.choosers,
                            column,
                            False,
                            label,
                            False,
                        )
                    )
            continue
        if not isinstance(model, ChoiceModel) or not (column or model.sequence is not None or makes):
            continue
        why = None
        keep: tuple[str, ...] = ()
        if model.sequence is not None:  # a call runs its rounds again on scratch state (core.steps.call_with_rounds)
            attrs = project.declarations.entities[model.choosers].attrs
            keep = tuple(c for c in model.sequence.keep if c in attrs)
            if not column and keep:
                column = keep[0]
        if model.sequence is not None and not keep:
            why = "chooses in rounds, and keeps none of its alternatives' columns on the chooser table"
        elif model.alternatives_from == project.world.zones and model.sample is None:
            why = "computes utilities for every zone, with no sample"
        elif kind is not None and not find_kind(kind).plain:
            why = f"is run by {kind}"
        elif project.plan.loop_of(position) is not None:
            why = "is inside a loop"
        # a model that chooses in rounds also writes its alternatives' keep: columns onto the choosers (start, end)
        written = {column, *(model.sequence.keep if model.sequence is not None else ())} - {""}
        again = "" if hook is None or not hook.plain else hook.who_again(model, step.own_options(decl))
        made = None  # a kind that makes rows from its choice: (their table, link, the columns it gives them, the rows)
        if why is None and makes:
            assert hook is not None and hook.made is not None
            made = hook.made(model, options.get("with") or {})
        for name, s in wanted.items():
            hit = sorted(c for c in written if (model.choosers, c) in reads[name])
            rows_of = made is not None and _reads_made(
                decl, s, reads[name], model.choosers, made, _left_blank(project, reads[name], made, position)
            )
            if not rows_of and (s.table != model.choosers or not hit):
                continue
            through = [c for c in hit if (model.choosers, c) in others[name]]
            if why is None and through and not rows_of:
                shut.setdefault((name, f"{model.choosers}.{through[0]}", across(name)), []).append(step.label)
                continue
            if why is not None:
                shut.setdefault((name, f"{model.choosers}.{hit[0]}", why), []).append(step.label)
                continue
            out[name].append(
                Driver(
                    step.label,
                    pkg.name,
                    pkg.steps.index(step),
                    position,
                    model.choosers,
                    column,
                    "link" in options and "as" not in options,
                    label,
                    model.alternatives_from == project.world.zones,  # a destination (else a table of alternatives)
                    # prices found by simulation shut the zones that filled up, after most choosers had chosen
                    # with them open: the first choice, with no prices, is the nearer stand-in for the run
                    (options.get("shadow_pricing") or {}).get("method") != "simulation",
                    keep,
                    made[0] if rows_of and made is not None else None,
                    again,
                )
            )
    notes = [
        f"{name} reads {column}, which {labels[0]} writes; {labels[0]} {why}, so its choices count as the run drew them"
        if len(labels) == 1
        else f"{name} reads {column}, which {and_(labels)} write; each {why}, so their choices count as the run drew "
        f"them"
        for (name, column, why), labels in shut.items()
    ]
    return out, notes


def _graph(project: Any) -> "SystemGraph | None":
    """What `describe` reads of the project; None when it cannot be read, which check says."""
    try:
        return project.graph
    except (SpecError, DataError, OSError, KeyError, ValueError):
        return None


@dataclass(frozen=True)
class Later:
    """A step that changes what a summary reads after a model the summary is worked out from has chosen."""

    label: str
    position: int
    changes: str  # tours.tour_mode, or the table for a step that writes it whole
    choice: bool  # it changes only the choice itself, so that the rows it changed can be told apart
    adds: bool = (
        False  # a model that makes more rows of a table the summary reads (at-work subtours): they count as drawn
    )


def later_changes(project: Any, wanted: dict[str, Summary], found: dict[str, list[Driver]]) -> dict[str, list[Later]]:
    """{summary: the steps that change a column or link it reads once the first of its models has chosen}, its own
    models left out, in run order; from what each step is declared to write (SystemGraph.touched). A Python step or a
    then: hook that writes a whole table changes it; a model of a kind that makes rows (Kind.made) of a table the
    summary reads adds to it (at-work subtours to the tours a person has): a pass runs past it, and its rows count as
    the run drew them."""

    decl = project.declarations
    out: dict[str, list[Later]] = {}
    for name, by in found.items():
        if not by:
            continue
        own = {d.position for d in by}
        choices = {f"{d.table}.{d.column}" for d in by}
        after = _changes(project, _reads(decl, wanted[name]), min(own), own, choices)
        if after:
            out[name] = after
    return out


def _changes(
    project: Any,
    reads: set[tuple[str, str]],
    since: int,
    own: Collection[int] = (),
    choices: Collection[str] = (),
) -> list[Later]:
    """The steps of the run, from the place `since` on, that change one of these columns and links or the rows of their
    tables, but for what the models at `own` choose. choices: the columns those models write."""
    decl, graph = project.declarations, _graph(project)
    writes = {} if graph is None else {t.step: t.writes for t in graph.touched}
    makers: dict[int, str] = {}  # the place in the run of each model step that makes rows -> their table
    for position, _, step in _model_steps(project):
        kind = step.options.get("kind")
        hook = find_kind(kind) if kind is not None else None
        if hook is not None and hook.made is not None:
            makers[position] = hook.made(project._compiled(step)[0], step.options.get("with") or {})[0]
    reads = {(where, column) for where, column in reads if where in decl.entities}
    tables = {where for where, _ in reads}
    out: list[Later] = []
    for position, (package, i) in enumerate(project.plan.steps):
        if position < since:
            continue
        step = decl.packages[package].steps[i]
        code = set(step.options.get("writes") or ())  # a Python step's, or a then: hook's
        changed = {f"{where}.{column}" for where, column in reads} & code | tables & code
        if position not in own:
            changed |= {f"{where}.{c}" for where, c in reads & writes.get(f"s:{package}:{i}", set())}
        if changed:
            out.append(Later(step.label, position, ", ".join(sorted(changed)), changed <= set(choices)))
        elif position not in own and makers.get(position) in tables:
            out.append(Later(step.label, position, makers[position], False, adds=True))
    return out


def _all_reads(decl, pkg: Any, name: str) -> set[tuple[str, str]]:
    """Every stored column and link a summary depends on, a Python one too: the columns it names under reads: (every
    column of a table it names alone), and those of the summaries it takes."""
    s = pkg.summaries[name]
    if s.kind != "python":
        return _reads(decl, s)
    named: set[tuple[str, str]] = set()
    for table in s.tables():
        entity = decl.entities.get(table)
        if entity is None:
            continue
        columns = s.wanted(table)
        if columns is None:
            columns = {*entity.attrs, *(link.name for link in decl.one_links(table))}
        for column in columns:
            named |= step_dependencies.read_by(decl, table, cexpr.parse(column))
    out = step_dependencies.stored(decl, named)
    for other in s.summaries:
        if other in pkg.summaries:
            out |= _all_reads(decl, pkg, other)
    return out


# ---------------------------------------------------------------------------- a summary from probabilities
@dataclass
class _Factor:
    """An earlier model whose choice the entries of a part follow as the run drew it: each entry is weighted by the
    model's probability of what it drew, at the shifts tried, over that probability in the pass. That keeps the tie
    between its choice and the later model's (a tour's mode follows its destination), at the cost of the drawing
    noise of its choice."""

    name: str
    cell: np.ndarray  # into the model's probabilities, one per entry; -1: the entry does not follow it
    p0: np.ndarray  # its probability there in the pass (1 where cell is -1)


@dataclass
class _Part:
    """One model's share of a summary: for each (chooser, alternative) that some row follows, the row's group and
    what it adds, so that probabilities give the group sums by one weighted count. name None: rows as the run drew
    them, which answer the shifts only through their factors."""

    name: str | None  # the model
    cell: np.ndarray  # chooser row x J + alternative's column, into the model's probabilities
    group: np.ndarray  # the group each adds to
    weight: np.ndarray
    amount: np.ndarray | None  # weight x value, for a sum or a mean
    groups: pl.DataFrame  # the groups' columns, one row each
    top: np.ndarray | None  # a histogram's largest value by group
    held: np.ndarray | None  # the entries of rows whose choice a later step changed
    factors: list[_Factor] = field(default_factory=list)

    def chance(self, probabilities: dict[str, np.ndarray]) -> np.ndarray:
        """Each entry's probability at these probabilities of the models."""
        p = probabilities[self.name].ravel()[self.cell] if self.name is not None else np.ones(self.cell.size)
        for f in self.factors:
            q = probabilities[f.name].ravel()[np.maximum(f.cell, 0)] / f.p0
            p = p * np.where(f.cell >= 0, q, 1.0)
        return p


class _Maker:
    """The rows a kind makes from a model's choice (tours from a tour frequency), made again for each alternative:
    the rows it made for these choosers go, and each alternative's rows come and go in turn (Kind.remake)."""

    def __init__(self, project: "Project", driver: Driver, call: "ModelCall"):

        assert driver.makes is not None
        self.project, self.table, self.call = project, driver.makes, call
        kind = find_kind(call.step.options["kind"])
        assert kind.made is not None and kind.remake is not None
        self.remake = kind.remake
        self.link = kind.made(call.spec, call.step.options.get("with") or {})[1]
        self.key = project.declarations.entities[self.table].key
        self.ctx = StepContext(project, call.package, call.step, "micro")
        made = call.__dict__.get("_made")  # key, __parent: the rows the step made in this pass (_walk)
        if made is None:
            raise DataError(f"{driver.name}: the rows it made are not known; it must run in the pass")
        now = self.parents(made[self.key].to_numpy())
        # a later step took some away or gave them new keys (school escort trips in place of a half tour's, the
        # stops that found no zone): their choosers' rows count as they are now and answer no shift
        gone = made.filter(~pl.col(self.key).is_in(now[self.key].implode()))
        self.held = np.unique(gone["__parent"].to_numpy().astype(np.int64))
        self.rows = now.filter(~pl.col("__parent").is_in(self.held))  # key, __parent: the rows made again
        self.gone = np.empty(0, np.int64)
        self.entity = call.spec.alternatives_from in project.declarations.entities

    def of(self, choosers: np.ndarray) -> "_Maker":
        """Make again the rows of these choosers: theirs are the rows that go."""
        self.gone = self.rows.filter(pl.col("__parent").is_in(choosers))[self.key].to_numpy()
        return self

    def parents(self, keys: np.ndarray) -> pl.DataFrame:
        """key, __parent: the chooser of each of these rows."""
        rows = self.project.view(self.table, derived=set(), columns=frozenset({self.key, self.link}))
        rows = rows.filter(pl.col(self.key).is_in(keys))
        return rows.select(pl.col(self.key), pl.col(self.link).cast(pl.Int64).alias("__parent"))

    def clear(self) -> None:
        self.project.world.remove(self.table, self.gone)

    def make(self, bound: Any, at: np.ndarray, j: int) -> pl.DataFrame:
        """The rows of alternative j for the choosers at these rows of the call, added: key, __parent."""
        options = np.asarray(bound._ids_at(at, np.full(at.size, j))) if self.entity else np.full(at.size, j)
        choosers = bound.choosers[at]
        labels = [str(a) for a in bound.alt_names]
        new = self.remake(self.ctx, self.call.spec, choosers, options, labels)
        return self.parents(np.asarray(new, dtype=np.int64))

    def drop(self, new: pl.DataFrame) -> None:
        self.project.world.remove(self.table, new[self.key].to_numpy())


def _drawn_at(project: "Project", call: "ModelCall", bound: Any) -> np.ndarray:
    """The column of the alternative each chooser of the call drew in this run, as the model left it (the log,
    before any later step changed it): one per row of bound.ids, -1 where it is not known."""
    ids = bound.ids.astype(np.int64)
    name = call.spec.name
    info = project.log.models.get(name)
    out = np.full(ids.size, -1, np.int64)
    if info is None or not ids.size:
        return out
    logged = project.log.choices(name).filter(pl.col("run") == project.run_id).select("key", "option")
    at = pl.DataFrame({"key": ids}).join(logged.unique("key", keep="last"), on="key", how="left", maintain_order="left")
    option = at["option"].fill_null(-1).to_numpy().astype(np.int64)
    known = np.flatnonzero(option >= 0)
    if info.labels is not None:  # the option is the alternative's place
        ok = known[option[known] < bound.J]
        out[ok] = option[ok]
        return out
    if not known.size:
        return out
    alts = np.asarray(bound._ids_at(np.repeat(known, bound.J), np.tile(np.arange(bound.J), known.size)))
    hit = alts.reshape(known.size, bound.J) == option[known, None]
    found = hit.any(axis=1)  # a zone the chooser drew outside the sample it now has stays unknown
    out[known[found]] = hit[found].argmax(axis=1)
    return out


@dataclass
class _Decides:
    """What one model decides of a summary's rows: the rows (their keys), each row's place among the model's
    choosers, and which of the rows its choice is the one that counts."""

    driver: Driver
    call: Any
    bound: Any
    ids: np.ndarray  # the choosers
    keys: np.ndarray  # the summary's rows its choice decides
    at: np.ndarray  # each row's chooser, as a place in ids
    writes: tuple  # what its choice is written to: a later model that writes the same takes its place
    maker: _Maker | None
    own: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))  # its rows no later model decides
    held_by: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))  # its rows a later model also decides
    fresh: np.ndarray = field(default_factory=lambda: np.empty(0, bool))  # the choosers it is worked out for


class View:
    """One summary as the probabilities of its models give it, on the tables as a pass left them. chosen: {model: the
    column it wrote, as it left it}, for a summary whose choice a later step changes. The rows it changed (held) count
    as they are now and answer no shift; `level` says what the step did to the values.

    Where several models decide one row (a tour's start and then its mode), the last of them is worked out for each of
    its alternatives, and each earlier one weights the row by its chance of what it drew (_Factor). A model whose
    column a later model writes again decides nothing of that row. Rows that two models make each (the tours of two
    tour frequencies) are each model's own."""

    def __init__(
        self,
        project: "Project",
        package: str,
        s: Summary,
        calls: list[tuple[Driver, "ModelCall"]],
        chosen: dict[str, pl.DataFrame] | None = None,
    ):
        self.summary, self.where = s, f"{package}.summaries.{s.name}"
        entity = project.declarations.entities[str(s.table)]
        key, wanted = entity.key, set(s.columns())
        self.key = key
        skims, constants = project.world.current_skims(), project.declarations.constants

        def table() -> pl.DataFrame:
            return project.view(entity.name, derived=wanted & set(entity.derived), columns=frozenset(wanted | {key}))

        keys = [*s.by, str(s.share_of)] if s.kind == "share_of" else [*s.by, "__bin"] if s.kind == "bins" else [*s.by]
        empty = np.empty(0, np.int64)
        found: list[_Decides] = []
        for driver, call in calls:
            bound = _bound(call)
            ids = bound.ids.astype(np.int64)
            maker = _Maker(project, driver, call) if driver.makes is not None else None
            if maker is not None and s.table == driver.makes:  # the rows it made, each by its chooser
                made = maker.rows.filter(pl.col("__parent").is_in(ids))
                place = pl.DataFrame({"__parent": ids, "__at": np.arange(ids.size)})
                made = made.join(place, on="__parent", how="left")
                decided = made[maker.key].to_numpy().astype(np.int64)
                at = made["__at"].to_numpy().astype(np.int64)
                writes: tuple = ("rows", driver.name)
            else:
                decided, at = ids, np.arange(ids.size)
                writes = ("rows", driver.name) if maker is not None else (driver.table, driver.column, driver.keep)
            found.append(_Decides(driver, call, bound, ids, decided, at, writes, maker))
        seen: dict[tuple, np.ndarray] = {}  # what later models write -> the rows they decide
        for d in reversed(found):
            live = d.keys[~np.isin(d.keys, seen.get(d.writes, empty))]
            # a later model that writes something else on some of these rows may choose only for the rows this
            # model's choice gives it (mandatory tours for a mandatory day; a mode for the tours made): what a row
            # that it did not choose for would have had cannot be known, so this model weights every row
            weighs = any(w != d.writes and np.isin(d.keys, k).any() for w, k in seen.items())
            seen[d.writes] = np.concatenate([seen.get(d.writes, empty), d.keys])
            if weighs:
                d.own, d.held_by, d.fresh = empty, live, np.zeros(d.ids.size, bool)
                continue
            d.own, d.held_by = live, empty
            if d.maker is not None and s.table == d.driver.makes:
                # a chooser is worked out only when the model decides every row it made: else its rows are as drawn
                parents = d.ids[d.at]
                d.fresh = ~np.isin(d.ids, parents[~np.isin(d.keys, d.own)])
                kept = np.isin(d.keys, d.own) & ~d.fresh[d.at]
                d.held_by = np.concatenate([d.held_by, d.keys[kept]])
                d.own = d.keys[np.isin(d.keys, d.own) & d.fresh[d.at]]
            else:
                d.fresh = np.isin(d.ids, d.own)
            if d.maker is not None and d.maker.held.size:  # their rows count as they are now
                d.fresh &= ~np.isin(d.ids, d.maker.held)
        factors: list[tuple[str, pl.DataFrame]] = []  # (model, key, cell, p0): the rows it weights
        for d in found:
            if not d.held_by.size:
                continue
            drawn = _drawn_at(project, d.call, d.bound)
            mine = pl.DataFrame({key: d.keys, "__at": d.at}).filter(pl.col(key).is_in(d.held_by))
            at = mine["__at"].to_numpy()
            j = drawn[at]
            cell = at * d.bound.J + np.maximum(j, 0)
            p0 = d.bound.probabilities().ravel()[cell] if at.size else np.empty(0)
            ok = (j >= 0) & (p0 > 0)
            weights = pl.DataFrame({key: mine[key], "__f": np.where(ok, cell, -1), "__p0": np.where(ok, p0, 1.0)})
            factors.append((d.driver.name, weights))

        def weighted(cells: pl.DataFrame) -> list[_Factor]:
            out = []
            for name, weights in factors:
                got = cells.select(key).join(weights, on=key, how="left", maintain_order="left")
                cell = got["__f"].fill_null(-1).to_numpy().astype(np.int64)
                if (cell >= 0).any():
                    out.append(_Factor(name, cell, got["__p0"].fill_null(1.0).to_numpy().astype(float)))
            return out

        held = empty
        own: list[tuple[Driver, np.ndarray]] = []  # the rows of each model that a later step changed
        stood = empty  # the rows of the summary that some model here is worked out for
        self.parts: list[_Part] = []
        for d in reversed(found):
            driver, call, bound, ids, fresh = d.driver, d.call, d.bound, d.ids, d.fresh
            if chosen is not None and driver.name in chosen:
                own.append((driver, np.intersect1d(ids[fresh], _changed(project, driver, chosen[driver.name]))))
                held = np.concatenate([held, own[-1][1]])
            base = bound.probabilities()
            frames = []
            maker = d.maker.of(ids[fresh]) if d.maker is not None else None
            stood = np.concatenate([stood, maker.gone if maker is not None and s.table == driver.makes else ids[fresh]])
            with project._scratch():
                if maker is not None:
                    maker.clear()
                for j in range(bound.J):
                    live = fresh & (base[:, j] > 0)  # an alternative a chooser cannot take adds nothing
                    if not live.any():
                        continue
                    at = np.flatnonzero(live)
                    _write(project, driver, call, at, j, bound)
                    cells = pl.DataFrame({key: ids[at], "__cell": at * bound.J + j})
                    if maker is not None:
                        new = maker.make(bound, at, j)
                        if s.table == driver.makes:  # each new row stands for its chooser at alternative j
                            cells = new.join(cells.rename({key: "__parent"}), on="__parent").drop("__parent")
                    rows = summaries.counted_rows(s, table(), skims, self.where, constants)[0]
                    rows = rows.join(cells, on=key, how="inner")
                    if maker is not None:
                        maker.drop(new)
                    frames.append(self._entries(rows, keys))
            part = self._part(driver.name, frames, keys, weighted)
            if part is not None:
                part.held = np.isin(ids, held)[part.cell // bound.J] if held.size else None
                self.parts.append(part)

        def as_is(rows: pl.DataFrame) -> pl.DataFrame:
            return summaries.partial(s, rows, skims, self.where, constants)

        # rows that earlier models decide and no model here is worked out for: as these, weighted by those models
        weighed = np.setdiff1d(np.concatenate([w[key].to_numpy() for _, w in factors] or [empty]), stood)
        if weighed.size:
            these = table().filter(pl.col(key).is_in(weighed))
            rows, _ = summaries.counted_rows(s, these, skims, self.where, constants)
            rows = rows.with_columns(pl.lit(0, dtype=pl.Int64).alias("__cell"))
            part = self._part(None, [self._entries(rows, keys)], keys, weighted)
            if part is not None:
                self.parts.append(part)
        stood = np.concatenate([stood, weighed])
        self.rest = as_is(table().filter(~pl.col(key).is_in(stood)))  # the rows no model here decides
        covered = np.concatenate([d.ids[d.fresh] for d in found] or [empty])
        self.held = bool(held.size)
        if self.held:
            self.rest_held = as_is(table().filter(~pl.col(key).is_in(covered) | pl.col(key).is_in(held)))
            self.now = summaries.merged(s, [as_is(table())])
            assert chosen is not None
            with project._scratch():
                for driver, ids in own:
                    _put(project, driver, chosen[driver.name].filter(pl.col("key").is_in(ids)))
                self.chosen = summaries.merged(s, [as_is(table())])
        names = [p.name for p in self.parts if p.name is not None]
        self.models = list(dict.fromkeys([*names, *(f.name for p in self.parts for f in p.factors)]))

    def _entries(self, rows: pl.DataFrame, keys: list[str]) -> pl.DataFrame:
        """The summary's rows as entries of a part: their group, weight, value and cell."""
        s = self.summary
        if s.kind == "bins":
            index = summaries.bin_index(s, rows["__v"].to_numpy(), self.where)
            rows = rows.with_columns(pl.Series("__bin", index, dtype=pl.Int64))
        row = [] if self.key in keys else [self.key]
        return rows.select(*keys, "__w", *(["__v"] if s.value is not None else []), "__cell", *row)

    def _part(
        self, name: str | None, frames: list[pl.DataFrame], keys: list[str], weighted: Callable[..., list[_Factor]]
    ) -> _Part | None:
        """One part from its entries (_entries), with the factors of the earlier models its rows follow."""
        s = self.summary
        if not frames:
            return None
        cells = pl.concat(frames, how="vertical_relaxed")
        if not cells.height:
            return None
        if keys:
            groups = cells.select(keys).unique(maintain_order=True).with_row_index("__group")
            cells = cells.join(groups, on=keys, how="left", nulls_equal=True, maintain_order="left")
            group, groups = cells["__group"].to_numpy().astype(np.int64), groups.drop("__group")
        else:
            group, groups = np.zeros(cells.height, np.int64), pl.DataFrame({"__one": [0]})
        weight = cells["__w"].to_numpy().astype(float)
        value = cells["__v"].to_numpy().astype(float) if s.value is not None else None
        top = None
        if s.kind == "bins":
            assert value is not None
            top = np.full(groups.height, -np.inf)
            np.maximum.at(top, group, value)
        amount = weight * value if value is not None and s.stat in ("sum", "mean") else None
        cell = cells["__cell"].to_numpy()
        return _Part(name, cell, group, weight, amount, groups, top, None, weighted(cells))

    def level(self, probabilities: dict[str, np.ndarray], values: Callable[[pl.DataFrame], np.ndarray]) -> np.ndarray:
        """What to add to values(table(p)) so that it stands, at these probabilities, for what the run ends with: the
        expected values of every row's choice, and what the later step did to the choices drawn. That adds the drawing
        noise of the rows the step changed, and of no others."""
        if not self.held:
            return np.zeros(values(self.table(probabilities)).size)
        every = values(self.table(probabilities, every=True))
        return every + values(self.now) - values(self.chosen) - values(self.table(probabilities))

    def table(self, probabilities: dict[str, np.ndarray], every: bool = False) -> pl.DataFrame:
        """The summary's table at these probabilities of its models ({model: choosers x alternatives}). every: with
        the choice its model made for the rows a later step changed too, which else count as they are now."""
        frames = [self.rest if every or not self.held else self.rest_held]
        for part in self.parts:
            p = part.chance(probabilities)
            if part.held is not None and not every:
                p = np.where(part.held, 0.0, p)
            n = part.groups.height
            columns = {"count": np.bincount(part.group, part.weight * p, minlength=n)}
            if part.amount is not None:
                columns["sum"] = np.bincount(part.group, part.amount * p, minlength=n)
            if part.top is not None:
                columns["__max"] = part.top
            frame = part.groups.with_columns(**{k: pl.Series(k, v) for k, v in columns.items()})
            frames.append(frame.filter(pl.col("count") > 0).select(self.rest.columns))
        return summaries.merged(self.summary, frames)


def reachable(view: View, m: "Matched") -> np.ndarray:
    """Whether a choice of the view's models can give each target row of m: whether some chooser has the row's
    values with a probability above 0. A row with none keeps its value whatever the shifts do (a misspelt name, a
    group the data has none of, an alternative no chooser can take)."""
    s, rows = m.summary, m.rows
    keys = [*s.by, str(s.share_of)] if s.kind == "share_of" else [*s.by, "__bin"] if s.kind == "bins" else [*s.by]
    out = np.zeros(rows.height, bool)
    if not view.parts:
        return out
    if not keys:
        return np.ones(rows.height, bool)
    if s.kind == "bins":
        lo, hi = rows["lo"].cast(pl.Float64).to_numpy(), rows["hi"].cast(pl.Float64).to_numpy()
        middle = np.where(np.isfinite(hi), (lo + hi) / 2, lo + 1.0)
        top = max(
            float(np.max([p.top.max() for p in view.parts if p.top is not None], initial=0.0)), float(middle.max())
        )
        index = summaries.bin_index(s, np.append(middle, top), view.where)[:-1]
        rows = rows.with_columns(pl.Series("__bin", index, dtype=pl.Int64))
    for part in view.parts:
        groups = part.groups
        try:
            mine = rows.select(as_in(rows, groups.schema, keys))
        except pl.exceptions.PolarsError:
            continue  # a value of another type than the column's: no chooser has it
        found = mine.with_row_index("__row").join(groups, on=keys, how="semi", nulls_equal=True)["__row"].to_numpy()
        out[found] = True
    return out


def _column(project: "Project", driver: Driver) -> pl.DataFrame:
    """The column or link a model writes, as the tables hold it now: key, value."""
    key = project.declarations.entities[driver.table].key
    df = project.view(driver.table, derived=set(), columns=frozenset({driver.column}))
    return df.select(pl.col(key).cast(pl.Int64).alias("key"), pl.col(driver.column).alias("value"))


def _changed(project: "Project", driver: Driver, chosen: pl.DataFrame) -> np.ndarray:
    """The rows whose value is no longer the one the model left (a row that is gone among them)."""
    both = chosen.join(_column(project, driver).rename({"value": "now"}), on="key", how="left")
    return both.filter(~pl.col("value").eq_missing(pl.col("now")))["key"].to_numpy()


def _write(project: "Project", driver: Driver, call: "ModelCall", at: np.ndarray, j: int, bound: Any) -> None:
    """Put alternative j in the column the model writes, for the choosers at these rows of the call (bound: its
    `_bound`). A model that chooses in rounds writes its alternative's keep: columns."""
    ids = bound.ids.astype(np.int64)[at]
    if driver.keep:
        table = _alternatives(project, call, driver.keep)
        chosen = pl.DataFrame({"key": ids, "__alt": np.asarray(bound._ids_at(at, np.full(at.size, j)))})
        chosen = chosen.join(table, on="__alt", how="left", maintain_order="left")
        for c in driver.keep:
            _put(project, driver, chosen.select("key", pl.col(c).alias("value")), c)
        return
    if not driver.column:  # a kind that keeps its choice only in the rows it makes (_Maker)
        return
    if bound.drawn is None and not getattr(call.spec, "alternatives_from", None) and not driver.link:
        values = choice_column(ids, np.full(at.size, j), [str(a) for a in bound.alt_names], "value")
    else:
        values = pl.DataFrame({"key": ids, "value": np.asarray(bound._ids_at(at, np.full(at.size, j)))})
    if driver.label is not None and not driver.link:
        is_whole = values["value"].dtype.is_integer()
        values = values.with_columns(pl.col("value") == (int(driver.label) if is_whole else driver.label))
    _put(project, driver, values)


def _alternatives(project: "Project", call: "ModelCall", columns: tuple[str, ...]) -> pl.DataFrame:
    """__alt, columns: the rows of the call's alternatives table (its own grid, or a table of the run), by key."""
    name, own = call.spec.alternatives_from, call.spec.alternatives_table
    assert name is not None
    if own is not None:
        key = name if name in own.columns else own.columns[0]
        return own.select(pl.col(key).alias("__alt"), *columns)
    entity = project.declarations.entities[name]
    have = project.view(name, derived=set(columns) & set(entity.derived), columns=frozenset({*columns, entity.key}))
    return have.select(pl.col(entity.key).alias("__alt"), *columns)


def _together(project: "Project", d: Driver) -> bool:
    """Whether the driver's choosers choose together, through a kind that gives each its own probabilities."""

    kind = project._step(d.name)[1].options.get("kind")
    return kind is not None and find_kind(kind).marginals is not None


class _Together:
    """The call of a model whose choosers choose together (CDAP's household members), as a calibration reads it: each
    chooser's own probabilities of the alternatives (Kind.marginals), worked out on the tables as they stand."""

    _replayed = False

    def __init__(self, project: "Project", d: Driver, compiled: Any = None):

        self.project = project
        self.package, step = project._step(d.name)
        assert isinstance(step, ModelStep)
        self.step = step
        model, own = project._compiled(step)
        self.spec, self.compiled = model, own if compiled is None else compiled
        marginals = find_kind(self.step.options["kind"]).marginals
        assert marginals is not None
        self._marginals = marginals
        self._ctx = StepContext(project, self.package, self.step, "micro")

    @property
    def _prepared(self) -> None:  # the tables are read when the probabilities are asked for
        return None

    @functools.cached_property
    def _bound(self) -> "_Marginals":
        keys, p, labels = self._marginals(self._ctx, self.spec, self.compiled)
        return _Marginals(keys, p, labels)

    def _again(self, new: Any, changed: Any) -> "_Together":
        out = _Together.__new__(_Together)
        out.__dict__.update({k: v for k, v in self.__dict__.items() if k != "_bound"})
        out.compiled = new
        return out


class _Marginals:
    """Each chooser's own probabilities, read as a bound model (ids, J, probabilities, alt_names)."""

    drawn = None

    def __init__(self, ids: np.ndarray, p: np.ndarray, labels: list[str]):
        self.ids, self._p, self.alt_names, self.J = ids, p, labels, len(labels)

    def probabilities(self) -> np.ndarray:
        return self._p


def _bound(call: "ModelCall") -> Any:
    """The call's bound model: one, or for a model that chooses in rounds its rounds (core.steps.call_with_rounds) as one, each round
    computed on the choices the run logged for the rounds before it."""
    if not call._replayed:
        return call._bound
    if "_rounds" not in call.__dict__:
        read = lambda b: (b.ids.astype(np.int64), b.probabilities(), b.alt_ids, b.drawn, list(b.alt_names))
        parts = call._each(read, terms=False)
        call.__dict__["_rounds"] = _Rounds(call.spec.name, parts)
    return call.__dict__["_rounds"]


class _Rounds:
    """The rounds of a model that chooses in rounds, read as one bound model (ids, J, probabilities, _ids_at)."""

    def __init__(self, model: str, parts: list):
        if not parts:
            raise DataError(f"{model}: its rounds chose for nobody")
        widths = {p[1].shape[1] for p in parts}
        if len(widths) != 1 or any(p[3] is not None for p in parts):
            raise SpecError(f"{model}: its rounds choose among different alternatives, which a calibration cannot read")
        self.ids = np.concatenate([p[0] for p in parts])
        self._p = np.vstack([p[1] for p in parts])
        self.J, self.alt_ids, self.alt_names, self.drawn = widths.pop(), parts[0][2], parts[0][4], None

    def probabilities(self) -> np.ndarray:
        return self._p

    def _ids_at(self, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
        return self.alt_ids[cols]


def _put(project: "Project", driver: Driver, values: pl.DataFrame, column: str | None = None) -> None:
    """Set the column or link a model writes (or this column of its chooser table), for the rows of key, value; the
    other rows keep theirs."""
    column = column or driver.column
    if driver.link and column == driver.column:
        link = project.declarations.link(driver.table, driver.column)
        assert link is not None
        project.world.link(link.id, values["key"].to_numpy(), values["value"].to_numpy())
        return
    entity = project.declarations.entities[driver.table]
    stored = column in entity.attrs
    if not stored:  # a column made in the run is replaced whole
        others = _column(project, driver).join(values, on="key", how="anti")
        values = pl.concat([values, others], how="vertical_relaxed")
    values = values.rename({"key": entity.key, "value": column})
    if stored:
        project.world.update(driver.table, values)
    else:
        project.attach(driver.table, values)


# ---------------------------------------------------------------------------- what is matched
@dataclass
class Matched:
    """One calibrated target: its summary, its target rows, and where they sit in the vector the solve works on."""

    name: str
    package: str
    summary: Summary
    target: Target
    rows: pl.DataFrame  # target.rows(summary)
    weight: float
    first: int  # its first place in the vector
    labels: list[str]  # each target row, as text
    loss: str = "squared"
    # counted from each rerun, as no model's probabilities give it: its rows answer the shifts linked to it (Replies)
    rerun: bool = False

    @property
    def places(self) -> slice:
        return slice(self.first, self.first + self.rows.height)

    def values(self, table: pl.DataFrame, later: bool = False) -> np.ndarray:
        """The summary table's value on each target row. later: of a run after the first pass, which had every row."""
        return _values(self, table, np.full(self.rows.height, later))


@dataclass
class Reported:
    """A target that is only reported (objective: false): its summary as a full run draws it."""

    name: str
    package: str
    summary: Summary
    target: Target
    rows: pl.DataFrame
    labels: list[str]

    def values(self, table: pl.DataFrame | None, before: np.ndarray | None = None) -> np.ndarray:
        """The summary table's value on each target row. before: the values of the first pass, for a run after it."""
        if table is None:
            return np.full(self.rows.height, np.nan)
        return _values(self, table, np.zeros(self.rows.height, bool) if before is None else ~np.isnan(before))


def _values(m: Matched | Reported, table: pl.DataFrame, had: np.ndarray) -> np.ndarray:
    """The summary table's value on each target row. had: the rows that the first pass had. One of them that a Python
    summary has no row for now has nobody in it, so its count, sum or share is 0. A row that is there without a value has
    none, such as a share of nobody."""
    values = against(m.summary, m.target, table, m.rows)["model"].to_numpy().astype(float)
    if had.any() and m.target.column(m.summary) in ZERO_WHEN_MISSING:
        values[had & lacking(m.summary, m.target, table, m.rows)] = 0.0
    return values


def declare(project: Any, cal: Calibration, homes: dict[str, str] | None = None) -> dict[str, str]:
    """Give the project the summaries and targets the calibration file writes itself, so that its runs work them
    out and report them as they do those of models/summaries.yaml. Returns {target: the package it is in}.
    homes: where an earlier call put them (a pass resumed from the checkpoint is the project read afresh)."""
    project._parents_summaries_checked()  # a parent's summary the run cannot work out is left out (core.check.graph)
    decl = project.declarations
    found = {name: pkg for pkg in decl.packages.values() if pkg.name in project.packages for name in pkg.summaries}
    dropped = {name: why for names in project.decl.dropped.values() for name, why in names.items()}
    out: dict[str, str] = {}
    for goal in cal.targets:
        if goal.surveyed and goal.file is None:
            raise SpecError(
                f"{goal.where}: is worked out from the survey first (core.calibration.survey_targets.worked_out)"
            )
        if goal.counts is not None:
            out[goal.name] = _declare_counts(project, cal, goal, found)
            continue
        if goal.file is None and goal.name in dropped:
            raise SpecError(
                f"{goal.where}: the summary of that name, from the project this one extends, is left out of the run, "
                f"which cannot work it out: it {dropped[goal.name]}"
            )
        if goal.file is None:  # a summary of summaries.yaml, with the target it has there
            if goal.name not in found:
                raise SpecError(
                    f"{goal.where}: the run's packages have no summary of that name (models/summaries.yaml); write "
                    f"it here, with summary:, file: and tolerance:"
                )
            pkg = found[goal.name]
            if goal.name not in pkg.targets:
                raise SpecError(
                    f"{goal.where}: the summary has no target in {pkg.name}/models/summaries.yaml; give it one here, "
                    f"such as {{file: {goal.name}.csv, tolerance: 0.01}} with the CSV beside {calibration.FILE}"
                )
            out[goal.name] = pkg.name
            continue
        file = cal.file.parent / goal.file
        if not file.is_file():
            raise SpecError(
                f"{goal.where}: no file {goal.file} beside {calibration.FILE} "
                f"({calibration.FOLDER}/{cal.home}/): file: is the target's CSV"
            )
        body = {k: getattr(goal, k) for k in calibration.OF_FILE}
        target = one_target(goal.name, body, file, goal.where)
        if goal.summary is None:  # a summary of summaries.yaml, with its target here
            if goal.name not in found:
                raise SpecError(
                    f"{goal.where}: the run's packages have no summary of that name; write the summary here too, "
                    f"under summary:, such as summary: {{from: tours, share_of: tour_mode}}"
                )
            pkg = found[goal.name]
            if pkg.targets.get(goal.name, target) != target:
                raise SpecError(
                    f"{goal.where}: {goal.name} has a target in {pkg.name}/models/summaries.yaml already; leave "
                    f"{'tolerance' if goal.surveyed else 'file'}: out to calibrate to that one"
                )
        else:
            s = summaries._parse(goal.name, goal.summary, f"{goal.where}.summary")
            if s.kind == "python":
                raise SpecError(
                    f"{goal.where}.summary: a Python summary goes in models/summaries.yaml, beside its code; "
                    f"name it here"
                )
            if s.table not in decl.entities:
                raise SpecError(f"{goal.where}.summary: from: {s.table!r} is not a table of the project")
            graph = _graph(project) if homes is None else None  # checked once, as check checks summaries.yaml's
            if graph is not None:
                missing = columns_missing(decl, s, graph.made, f"{goal.where}.summary")
                if missing:
                    raise SpecError("; ".join(missing))
            if goal.name in found:
                pkg = found[goal.name]
                if pkg.summaries[goal.name] != s or pkg.targets.get(goal.name) != target:
                    raise SpecError(
                        f"{goal.where}: {pkg.name}/models/summaries.yaml has a summary {goal.name} already; leave "
                        f"summary: out to use it, or give this target another name"
                    )
                out[goal.name] = pkg.name
                continue
            home = (homes or {}).get(goal.name)
            if home is None:  # where the model it follows is, else the run's last package
                by = drivers(project, {goal.name: s})[0][goal.name]
                home = by[0].package if by else project.plan.steps[-1][0]
            pkg = decl.packages[home]
            pkg.summaries[goal.name] = s
            found[goal.name] = pkg
        pkg.targets[goal.name] = target
        out[goal.name] = pkg.name
    return out


def _declare_counts(project: Any, cal: Calibration, goal: Goal, found: dict[str, Any]) -> str:
    """Give the project a target of traffic counts, whose summary is the vehicles that its road assignment puts at the places of
    the file. The package that assigns has it. found: the summaries there are, with their packages."""
    assert goal.counts is not None
    if goal.name in found:
        raise SpecError(
            f"{goal.where}: {found[goal.name].name}/models/summaries.yaml has a summary {goal.name}; give the counts "
            f"another name"
        )
    file = cal.file.parent / goal.counts
    if not file.is_file():
        raise SpecError(
            f"{goal.where}: no file {goal.counts} beside {calibration.FILE} ({calibration.FOLDER}/{cal.home}/): counts: "
            f"is a CSV with {road_counts.LINK}, {road_counts.PERIOD} and {road_counts.COUNTED}"
        )
    roads = project._road_volumes()
    if roads is None:
        raise SpecError(
            f"{goal.where}: no step of the run puts traffic on roads, so nothing stands beside the counts: give the "
            f"calibration run: {{flow: NAME}}, a flow of project.yaml's run: with a road assignment"
        )
    package, i = project.plan.steps[roads[0]]
    pkg = project.declarations.packages[package]
    periods = (pkg.steps[i].options.get("with") or {}).get("periods")
    road_counts.check(road_counts.read(file, goal.where), None, periods, file, goal.where)
    by = road_counts.groups(file, goal.by, goal.where)
    pkg.summaries[goal.name] = Summary(goal.name, road_counts.KIND, by=by, counts=file.resolve())
    target = one_target(goal.name, {k: getattr(goal, k) for k in OF_FILE}, file, goal.where)
    pkg.targets[goal.name] = replace(target, warn=(1.0, 1.0))  # the error of a count is not one of few people asked
    return package


def _links_there(project: "Project", at: "Plan") -> None:
    """Stop before the first pass when a count is on a link that the roads do not have."""
    every: list[Matched | Reported] = [*at.matched, *at.reported]
    counted = [m for m in every if m.summary.counts is not None]
    roads = project._road_volumes()
    if not counted or roads is None:
        return
    package, i = project.plan.steps[roads[0]]
    step = project.declarations.packages[package].steps[i]
    assert isinstance(step, ShippedStep)
    links = pl.Series(_keys(project, step.shipped.follows[0]))
    for m in counted:
        assert m.summary.counts is not None
        here = road_counts.read(m.summary.counts, m.target.where)
        road_counts.check(here, links, None, m.summary.counts, m.target.where)


def _linked_to(cal: Calibration) -> set[str]:
    """The targets that a link: of parameters: names."""
    links = (entry.extra.get("link") for entry in cal.parameters)
    return {link.target for link in links if link is not None}


def _by_rerun(name: str) -> str:
    """What to do about a target no probabilities give."""
    return (
        f"To calibrate to it, say which shift moves it, with link: {name} under that entry of parameters: each pass "
        f"then runs the models again and counts it. Or objective: false only reports it against its target"
    )


def matched(
    project: Any, cal: Calibration, homes: dict[str, str] | None = None
) -> tuple[list[Matched], list[Reported], dict[str, str]]:
    """(the targets it is calibrated to in the order written, the ones only reported, {target: its package}),
    each with its summary and target. The targets the file writes itself are given to the project (declare)."""
    homes = declare(project, cal, homes)
    out: list[Matched] = []
    reported: list[Reported] = []
    linked = _linked_to(cal)
    first = 0
    for goal in cal.targets:
        where = goal.where
        pkg = project.declarations.packages[homes[goal.name]]
        s, target = pkg.summaries[goal.name], pkg.targets[goal.name]
        rows = target.rows(s)
        groups = target.groups(s, rows.columns)
        named = [c for c in groups if c not in ("lo", "hi")] if s.kind == "bins" else groups
        labels = [
            ", ".join([*(str(r[c]) for c in named), *([f"{r['lo']:g} to {r['hi']:g}"] if s.kind == "bins" else [])])
            or goal.name
            for r in rows.iter_rows(named=True)
        ]
        if not goal.objective:
            target.column(s)
            reported.append(Reported(goal.name, pkg.name, s, target, rows, labels))
            continue
        column = target.column(s)
        rerun = (
            s.kind in ("python", road_counts.KIND)
            or s.stat in ("min", "max")
            or column not in ("share", "count", "sum", "mean")
        )
        if rerun and goal.name not in linked:
            what = (
                "traffic on the roads"
                if s.counts is not None
                else "a Python summary"
                if s.kind == "python"
                else f"a summary's {s.stat if s.stat in ('min', 'max') else column}"
            )
            raise SpecError(f"{where}: {what} cannot be worked out from probabilities. {_by_rerun(goal.name)}")
        out.append(Matched(goal.name, pkg.name, s, target, rows, goal.weight, first, labels, goal.loss, rerun))
        first += rows.height
    return out, reported, homes


# ---------------------------------------------------------------------------- the plan of a calibration
@dataclass
class Plan:
    """What a calibration will do, worked out from the project with no data: check checks this, the run follows it."""

    cal: Calibration
    shifts: list[Group]
    files: dict[str, Path]  # each model the calibration names -> its coefficients file
    matched: list[Matched]
    drivers: dict[str, list[Driver]]  # summary -> the models it is worked out from
    later: dict[str, list[Later]]  # summary -> the steps that change what it reads after those models
    start: int  # the place in the run of the first step that reads a file the shifts change
    readers: list[str]  # the steps that read one, as package.label
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)  # of targets with few observations
    reported: list[Reported] = field(default_factory=list)  # the targets with objective: false
    homes: dict[str, str] = field(default_factory=dict)  # target -> the package its summary is in
    stop: int = 0  # the place in the run a pass stops before (the run's length: a pass runs to the end)
    whole: bool = True  # a pass runs to the run's end, so the best pass is itself the run saved
    # shift -> the calibrated targets that can answer it: those worked out from a model at or after the first step
    # that reads a file the shift changes (sensitivity.csv of a run says by how much)
    linked: dict[str, list[str]] = field(default_factory=dict)
    # link: of the parameters: entries, which method: log_ratio moves a shift by: for each shift the calibrated target
    # rows it follows (shifts x rows; None: no entry has a link), the shifts whose link says direction: down, and
    # each shift's rows as text
    links: np.ndarray | None = None
    down: np.ndarray | None = None
    link_shown: dict[str, str] = field(default_factory=dict)
    damping: np.ndarray | None = None  # each shift's own damping: under its link: (nan: the method's)
    watched: dict[str, Summary] = field(default_factory=dict)  # the summaries of watch:

    @property
    def listed(self) -> list[Driver]:
        """Every model a matched summary is worked out from, once, in run order."""
        seen = {d.name: d for found in self.drivers.values() for d in found}
        return sorted(seen.values(), key=lambda d: d.position)

    @property
    def follows(self) -> set[str]:
        """The matched summaries that follow the run, whose values are not the ones the probabilities give: a model
        they are worked out from has some choosers choose again once all have (those of full zones, with shadow prices
        found by simulation; the tours that find no car at home), or a later step changes something else they read than
        the choice. Their drawn values are matched, and the probabilities say only how they answer a shift."""
        again = {name for name, found in self.drivers.items() if any(d.again or not d.prices for d in found)}
        return again | {name for name, by in self.later.items() if any(not s.choice and not s.adds for s in by)}

    def rows_by_file(self, values, every: bool = False) -> dict[Path, tuple[str, pl.DataFrame]]:
        """The rows the shifts change at these values, by coefficients file (project.with_rows). every: also the
        cells of a shift at 0, to put back a value an earlier pass moved."""
        out: dict[Path, tuple[list[str], list[pl.DataFrame]]] = {}
        for model, table in parameters.rows(self.shifts, values, every=every).items():
            names, tables = out.setdefault(self.files[model], ([], []))
            names.append(model)
            tables.append(table)
        return {path: (", ".join(names), pl.concat(tables)) for path, (names, tables) in out.items()}


def _weighs(s: Summary, found: list[Driver]) -> list[str]:
    """The models of a summary that a later one follows on the same rows and writes something else on (View): they
    count as drawn, weighted by their chance of what they drew."""

    def rows(d: Driver) -> str:
        return d.makes if d.makes is not None and s.table == d.makes else d.table

    def writes(d: Driver) -> tuple:
        return ("rows", d.name) if d.makes is not None else (d.table, d.column, d.keep)

    made = {d.name for d in found if d.makes is not None and s.table == d.makes}  # rows of its own
    return [
        e.name
        for i, e in enumerate(found)
        if any(
            writes(later) != writes(e) and rows(later) == rows(e) and not {e.name, later.name} <= made
            for later in found[i + 1 :]
        )
    ]


def plan(project: Any, cal: Calibration) -> Plan:
    """Check a calibration against the project and say what it will do. Raises SpecError on what cannot run."""
    steps = _movable(project)
    tables: dict[str, pl.DataFrame] = {}
    files: dict[str, Path] = {}
    for model in cal.models:
        if model not in steps:
            continue  # parameters.groups names the closest
        compiled = project._compiled(steps[model][1])[1]
        own = fitted_values.table_of(project, compiled)
        if own is not None:
            tables[model], files[model] = own
        elif "kind" in steps[model][1].options:
            raise SpecError(
                f"{cal.label}: parameters: {model} is run by {steps[model][1].options['kind']}, which a calibration "
                f"cannot shift yet: it moves only the coefficients of a plain choice model"
            )
    found, notes = parameters.groups(cal.parameters, tables)
    by_file: dict[Path, str] = {}
    for model, path in files.items():
        by_file.setdefault(path, model)
    for shift in found:  # a cell is one cell of a file, whichever model named it
        for cell in shift.cells:
            if by_file[files[cell.model]] != cell.model:
                raise SpecError(
                    f"{cal.label}: {cell.model} and {by_file[files[cell.model]]} read one coefficients file "
                    f"({files[cell.model].name}); name its rows under one of them"
                )
    changed = set(files.values())
    readers = []
    models: dict[int, tuple[Path, CompiledModel]] = {}  # every model that reads one
    first_read: dict[Path, int] = {}  # each changed file -> the place in the run of the first step that reads it
    for position, (name, i) in enumerate(project.plan.steps):
        step = project.declarations.packages[name].steps[i]
        here: dict[int, tuple[Path, CompiledModel]] = {}  # of the models this step runs
        for one in [*([step] if isinstance(step, ModelStep) else []), *models_run(project._models, step)]:
            files_of = project._file_models(project._compiled(one)[1])
            here |= {id(m): (path, m) for path, m in files_of if path in changed}
        models |= here
        read = {path for path, _ in here.values()}
        if read:
            readers.append((position, f"{name}.{step.label}"))
        for path in read:
            first_read.setdefault(path, position)
    found = _within_nests(found, files, list(models.values()), notes)
    if not readers:
        raise SpecError(f"{cal.label}: no step of the run reads a coefficients file the shifts change")
    start = readers[0][0]
    loop = project.plan.loop_of(start)
    if loop is not None:  # a checkpoint cannot be taken inside a loop: the passes start before it
        start = loop.first
    wanted, reported, homes = matched(project, cal)
    if not any(used(m.rows).any() for m in wanted):
        raise SpecError(f"{cal.label}: every row of its targets says use: no, so there is nothing to calibrate to")
    found_drivers, more = drivers(project, {m.name: m.summary for m in wanted if not m.rerun})
    linked_to = _linked_to(cal)
    last_change: dict[str, Later] = {}  # a target counted from each rerun -> the last step that changes what it reads
    for m in wanted:
        its = found_drivers.setdefault(m.name, [])
        if not m.rerun and (its or m.name not in linked_to or any("is inside a loop" in n for n in _of(more, m.name))):
            continue
        m.rerun = True
        more = [n for n in more if n not in _of(more, m.name)]
        if m.summary.counts is not None:
            position = project._road_volumes()[0]
            changes = [Later(project._label_at(position), position, "the traffic", False)] if position >= start else []
        else:
            reads = _all_reads(project.declarations, project.declarations.packages[m.package], m.name)
            changes = _changes(project, reads, start)
        if not changes:
            raise SpecError(
                f"{cal.label}: targets.{m.name}: no step from {readers[0][1]} on, the first that reads a changed file, "
                + (
                    "assigns traffic to the roads"
                    if m.summary.counts is not None
                    else "changes a column the summary reads"
                )
                + ", so no shift reaches it"
            )
        last_change[m.name] = changes[-1]
    notes += more
    for m in wanted:
        if m.rerun:
            continue
        if not found_drivers[m.name]:
            why = _of(more, m.name)
            if why:  # a model writes what the summary reads, but a call cannot stand in for it
                looped = any("is inside a loop" in n for n in why)
                raise SpecError(
                    f"{cal.label}: targets: {'; '.join(why)}. A calibrated target needs a model whose probabilities it "
                    f"can be worked out from"
                    + (
                        ": give the calibration run: {flow: NAME}, a flow of project.yaml's run: without the loop"
                        if looped
                        else f". {_by_rerun(m.name)}"
                    )
                )
            raise SpecError(
                f"{cal.label}: targets.{m.name}: no model that a call can stand in for writes a column of "
                f"{m.summary.table} that the summary reads, so it cannot be worked out from probabilities. Fit a "
                f"summary of the table a model chooses on (the model's choosers), by the column the model writes. "
                f"{_by_rerun(m.name)}"
            )
        early = [d.name for d in found_drivers[m.name] if d.position < start]
        if early and len(early) == len(found_drivers[m.name]):
            raise SpecError(
                f"{cal.label}: targets.{m.name}: follows {', '.join(early)}, which no shift reaches: the first step "
                f"that reads a changed file is {readers[0][1]}, later in the run"
            )
        # a model before the first step a shift reaches chooses in every pass as the run drew: it answers no shift
        found_drivers[m.name] = [d for d in found_drivers[m.name] if d.position >= start]
    known = {name: s for pkg in project.declarations.packages.values() for name, s in pkg.summaries.items()}
    for name in cal.watch:
        if name not in known:
            raise SpecError(f"{cal.label}: watch: {name}: the run's packages have no summary of that name")
    for d in {d.name: d for found_d in found_drivers.values() for d in found_d}.values():
        between = [
            lp for lp in project.plan.loops if start <= lp.first and lp.last < d.position
        ]  # a loop between is run whole each pass; say so, as it is slow
        if between:
            notes.append(f"each pass runs the loop {between[0].settings.name} whole before {d.name}")
    for m in wanted:
        weighs = _weighs(m.summary, found_drivers[m.name])
        if weighs:
            notes.append(
                f"{m.name}: {and_(weighs)} {'chooses' if len(weighs) == 1 else 'choose'} before a later model on the "
                f"same rows, so each row counts {'its' if len(weighs) == 1 else 'their'} choice as the run drew it, "
                f"weighted by its chance at the shifts tried: {'its' if len(weighs) == 1 else 'their'} shifts answer "
                f"with the drawing noise of those choices"
            )
    later = later_changes(project, {m.name: m.summary for m in wanted}, found_drivers)
    for name, step in last_change.items():
        whole = [lp.settings.name for lp in project.plan.loops if start <= lp.first <= step.position]
        notes.append(
            f"{name} is counted from each rerun, up to {step.label}, the last step that changes what it reads"
            + (f"; each pass runs the loop {and_(whole)} whole" if whole else "")
            + ". It has drawing noise, and what a shift does to it is learned from pass to pass. Expect more passes"
        )
    for m in wanted:  # rows a model makes are made again for each alternative: a later step must leave them be
        for d in found_drivers[m.name]:
            whole = [
                s.label
                for s in later.get(m.name, [])
                if not s.adds and s.position > d.position and d.makes in s.changes.split(", ")
            ]
            if d.makes is not None and whole:
                notes.append(
                    f"{m.name}: {d.name} makes the {d.makes} rows the target reads, and {and_(whole)} "
                    f"{'writes' if len(whole) == 1 else 'write'} {d.makes} whole after it: where "
                    f"{'it takes' if len(whole) == 1 else 'they take'} some of those rows away or "
                    f"{'gives' if len(whole) == 1 else 'give'} them new keys, the {d.makes} of that "
                    f"{d.table[:-1] if d.table.endswith('s') else d.table} count as they are now and answer no shift"
                )
    _check_rows(project, wanted, found_drivers, later, steps, notes)
    stop = _stop(project, cal, found_drivers, {**later, **{n: [s] for n, s in last_change.items()}}, start, notes)
    linked = {}
    for shift in found:
        reached = min(first_read[files[c.model]] for c in shift.cells)
        linked[shift.name] = [m.name for m in wanted if any(d.position >= reached for d in found_drivers[m.name])]
    links, down, link_shown, damping = _links(cal, found, wanted, reported, notes)
    for i, shift in enumerate(found):
        linked[shift.name] += [m.name for m in wanted if m.rerun and links is not None and links[i, m.places].any()]
    at = Plan(
        cal,
        found,
        files,
        wanted,
        found_drivers,
        later,
        start,
        [r for _, r in readers],
        notes,
        _few(wanted, cal),
        reported,
        homes,
        stop,
        stop >= len(project.plan),
        linked,
        links,
        down,
        link_shown,
        damping,
        {name: known[name] for name in cal.watch},
    )
    for name in sorted(at.follows):
        why = []
        by = ", ".join(d.name for d in found_drivers[name] if not d.prices)
        if by:
            why.append(f"{by} finds its shadow prices by simulation, which sends choosers to choose again")
        why += [f"{d.name} has {d.again} choose again" for d in found_drivers[name] if d.again]
        why += [f"{s.label} changes {s.changes} after {_first(at, name)}" for s in later.get(name, []) if not s.adds]
        notes.append(
            f"{name} follows the run: {'; '.join(why)}. So the values the run ends with are calibrated, drawing noise "
            f"included, and the probabilities say only how they answer a shift. Expect more passes"
        )
    for name in sorted(set(later) - at.follows):
        why = [f"{s.label} changes {s.changes} after {_first(at, name)}" for s in later[name] if not s.adds]
        if why:
            notes.append(
                f"{name}: {'; '.join(why)}. A pass runs past it, what it changed is counted in, and the rows it "
                f"changed answer no shift"
            )
    for name, after in later.items():
        adds = [s for s in after if s.adds]
        if adds:
            labels = and_([s.label for s in adds])
            notes.append(
                f"{name}: {labels} {'makes' if len(adds) == 1 else 'make'} more {and_(sorted({s.changes for s in adds}))}"
                f" rows after {_first(at, name)}; a pass runs past {'it' if len(adds) == 1 else 'them'}, and those rows "
                f"count as the run drew them"
            )
    return at


def _within_nests(
    found: list[Group], files: dict[str, Path], models: list[tuple[Path, CompiledModel]], notes: list[str]
) -> list[Group]:
    """The shifts with their limits cut so that every nest's scale they move stays one the engine takes, wherever the
    others go: above 0, and no larger than the scale of the nest around it (1 for one inside none), which
    engine.check_nest_scales refuses. Two scales that two shifts move, one nest inside the other, meet halfway between
    their values, or where the entries' own limits already keep them apart. models: every model the run reads one of the
    files with, as two that share a file may nest its scales in their own ways."""
    lo, hi = [s.lo for s in found], [s.hi for s in found]
    # each nest's scale and the one around it: the shift that moves it (None: none does) and its value
    pairs: dict[tuple[int | None, float, int | None, float], None] = {}
    for path, model in models:
        nests = getattr(model.spec, "nests", ())
        scale = {n.name: float(model.parameter(SCALE, (n.name,))) for n in nests}
        around = {m: n.name for n in nests for m in n.members if m in scale}
        by: dict[str, int] = {}  # nest -> the shift that moves its scale
        for k, shift in enumerate(found):
            for cell in shift.cells:
                if files[cell.model] == path and cell.name == SCALE:
                    rows = index_patterns(cell.index, model.spec.name)
                    by |= {n: k for n in scale if model.match(SCALE, (n,)) in rows}
        for nest, value in scale.items():
            outer = around.get(nest)
            pair = (by.get(nest), value) + ((None, 1.0) if outer is None else (by.get(outer), scale[outer]))
            if pair[0] is not None or pair[2] is not None:
                pairs[pair] = None
    for i, value, j, top in pairs:
        if i is not None:
            lo[i] = max(lo[i], min(LEAST_SCALE, value) - value)
        if i == j:
            continue  # one shift moves both alike
        if i is None:
            assert j is not None
            lo[j] = max(lo[j], value - top)
        elif j is None:
            hi[i] = min(hi[i], top - value)
        elif value + hi[i] > top + lo[j]:
            meet = min(max((value + top) / 2, top + lo[j]), value + hi[i])
            hi[i], lo[j] = min(hi[i], meet - value), max(lo[j], meet - top)
    # a shift is written with DECIMALS places, and the engine takes no scale past its range by the rounding of it
    step = 10.0**-parameters.DECIMALS
    for k in {k for i, _, j, _ in pairs for k in (i, j) if k is not None}:
        lo[k] = min(round(float(np.ceil(lo[k] / step - 1e-3)) * step, parameters.DECIMALS), 0.0)
        hi[k] = max(round(float(np.floor(hi[k] / step + 1e-3)) * step, parameters.DECIMALS), 0.0)
    for i, value, j, top in pairs:
        while i != j and _shifted(value, 0 if i is None else hi[i]) > _shifted(top, 0 if j is None else lo[j]):
            if i is not None and hi[i] > 0:
                hi[i] = max(round(hi[i] - step, parameters.DECIMALS), 0.0)
            elif j is not None and lo[j] < 0:
                lo[j] = min(round(lo[j] + step, parameters.DECIMALS), 0.0)
            else:
                break
    out = []
    for shift, low, high in zip(found, lo, hi):
        if low > shift.lo + 2 * step or high < shift.hi - 2 * step:
            notes.append(
                f"{shift.name}: "
                + ("cannot move" if high - low < step else f"may move from {low:+.4g} to {high:+.4g}")
                + ", so that each nest's scale stays above 0 and no larger than that of the nest around it, 1 at the top"
            )
        out.append(replace(shift, lo=low, hi=high) if (low, high) != (shift.lo, shift.hi) else shift)
    return out


def _shifted(value: float, by: float) -> float:
    """A cell's value moved by a shift, as it is written."""
    return parameters.moved(Cell("", SCALE, "", "", value), by)


def _few(wanted: list[Matched], cal: Calibration) -> list[str]:
    """A line for each target with rows whose sampling error is large, the ones to warn of strongly apart. The rows
    are still calibrated to: which to leave out is the modeler's choice."""
    out = []
    for m in wanted:
        warned, strong = few(m.target, m.rows)
        low, high = (f"{100 * w:g}%" for w in m.target.warn)
        for rows, why in (
            (strong, f"far too few observations: an error over {high} of the target"),
            (warned & ~strong, f"few observations: an error of {low} to {high} of the target"),
        ):
            at = np.flatnonzero(rows)
            if at.size:
                count, error = own_count(m).to_list(), m.rows["error"].to_list()
                shown = "; ".join(
                    f"{m.labels[i]} ({count[i]:,.0f} observation{'' if round(count[i]) == 1 else 's'}, "
                    f"error {100 * error[i]:.0f}%)"
                    for i in at[:5]
                )
                out.append(
                    f"{m.name}: {at.size} of {m.rows.height} rows have {why}: {shown}"
                    + (f"; and {at.size - 5} more" if at.size > 5 else "")
                    + f". Still used: to leave a row out, {_leave_out(m, cal)}"
                )
    return out


def _leave_out(m: Matched, cal: Calibration) -> str:
    """How the modeler takes a row out of the target's CSV: of one a survey gives, out of a copy of it."""
    if not any(g.surveyed and g.name == m.name for g in cal.targets):
        return f"write no under a use column of {m.target.file.name}"
    made = (made_in(Path(), cal) / m.target.file.name).as_posix()
    return f"copy {made} beside {calibration.FILE}, write no under a use column of the copy and name it with file:"


def _held_by_few(at: Plan, table: np.ndarray | None, left_out: np.ndarray) -> list[str]:
    """The shifts held by little but target rows with a large sampling error, so that they follow what few people
    happened to do: those rows are HELD of the sum of (effect of the shift / tolerance) squared, over the rows used.
    table: the solve's sensitivity table; with none, the rows each shift is linked to stand for it."""
    if table is None and at.links is None:
        return []
    effect = np.asarray(table) if table is not None else np.asarray(at.links, float).T
    tolerance = np.concatenate([m.rows["tolerance"].to_numpy() for m in at.matched])
    weight = np.concatenate([np.full(m.rows.height, m.weight) for m in at.matched])
    pull = np.where(left_out, 0.0, weight / tolerance**2)[:, None] * effect**2
    warned = np.concatenate([few(m.target, m.rows)[0] for m in at.matched])
    labels = [f"{m.name} {label}" for m in at.matched for label in m.labels]
    out = []
    for shift, by in zip(at.shifts, pull.T):
        if by.sum() > 0 and by[warned].sum() >= HELD * by.sum():
            most = [labels[i] for i in np.argsort(-by) if warned[i] and by[i] > 0.1 * by.sum()]
            out.append(
                f"the shift {shift.name} rests on few observations: {'; '.join(most[:3])}. It may follow what "
                f"few people happened to do: give its cells one shift with others, or leave them out of the calibration"
            )
    return out


def _answers(
    current: "Pass", replies: "Replies | None", x: np.ndarray, given: np.ndarray, lo: np.ndarray, hi: np.ndarray
) -> np.ndarray:
    """How each calibrated value answers each shift at x, where the pass kept gave `given`, by the calls of the last pass. The table a solve
    ends with is corrected by the moves it tried and by what the reruns drew, and their noise makes a shift look better
    held than it is."""
    table = measure(current.values, x, current.values(x), lo, hi)
    if replies is not None:
        table[replies.rows] = replies.table(given)[replies.rows]
    return table


def _barely_held(at: Plan, x: np.ndarray, open_: np.ndarray) -> list[str]:
    """A line for the shifts whose value the targets say little about (solve.leeway): they could be off by OPEN of
    the way between their limits, or more. What the calibration gave them comes from the way it took there."""
    loose = [
        (open_[i], f"{s.name} ({x[i]:+.4g}, could be {open_[i]:.2g} off)")
        for i, s in enumerate(at.shifts)
        if s.hi - s.lo >= 10.0**-parameters.DECIMALS and open_[i] >= OPEN * (s.hi - s.lo)
    ]
    if not loose:
        return []
    shown = [text for _, text in sorted(loose, key=lambda one: -one[0])]
    return [
        f"the targets barely hold {len(loose)} of the {len(at.shifts)} shifts: {'; '.join(shown[:5])}"
        + (f"; and {len(shown) - 5} more" if len(shown) > 5 else "")
        + ". Such a shift could be that far from its value, the others making up for it, before the target rows came out "
        "one tolerance further off. Add a target that tells it from the others, give its cells one shift with others, or "
        "leave it out"
    ]


def _check_rows(
    project: Any,
    wanted: list[Matched],
    found: dict[str, list[Driver]],
    later: dict[str, list[Any]],
    steps: dict[str, tuple[Any, Any]],
    notes: list[str],
) -> None:
    """A target row no choice can give is a mistake, most often a misspelt name: the row stays at 0 whatever the shifts
    do, and its gap swamps the others'. Check what can be checked with no data: each value of a share's share_of:
    column against the alternatives of the models that write it, and each row of a histogram against its bins. A
    later step that changes the column may write other values, so then a note says it and the run decides
    (left_out)."""
    for m in wanted:
        s, rows = m.summary, m.rows
        if s.kind == "bins" and not s.width:
            edges = list(s.bins)
            pairs = set(zip(edges, edges[1:]))
            bad = [
                f"{lo:g} to {hi:g}"
                for lo, hi in zip(rows["lo"].cast(pl.Float64).to_list(), rows["hi"].cast(pl.Float64).to_list())
                if (lo, hi) not in pairs
            ]
            if bad:
                raise SpecError(
                    f"{m.target.where}: {m.target.file.name}: {', '.join(bad[:3])} "
                    f"{'is not a bin' if len(bad) == 1 else 'are not bins'} of the summary; its bins are "
                    f"{', '.join(f'{a:g} to {b:g}' for a, b in zip(edges, edges[1:]))}"
                )
        if s.kind != "share_of":
            continue
        column = str(s.share_of)
        writers = [d for d in found[m.name] if d.column == column and d.label is None and not d.link]
        if not writers or any(d.destination for d in writers):
            continue  # zones, or a column the models do not write as a choice: the run says (left_out)
        names: set[str] = set()
        for d in writers:
            model = project._compiled(steps[d.name][1])[0]
            if not isinstance(model, ChoiceModel) or model.alternatives_from:
                names = set()
                break
            names |= {str(a.name) for a in model.alternatives}
        if not names:
            continue
        unknown = [v for v in dict.fromkeys(str(v) for v in rows[column].to_list()) if v not in names]
        if not unknown:
            continue
        said = "; ".join(
            f"{v!r}"
            + (
                f" (did you mean {' or '.join(repr(c) for c in close)}?)"
                if (close := difflib.get_close_matches(v, names, 2))
                else ""
            )
            for v in unknown[:5]
        )
        by = ", ".join(d.name for d in writers)
        if m.name in later:
            notes.append(
                f"{m.name}: {m.target.file.name} has {column} values that {by} cannot choose: {said}. A later step "
                f"changes {column}; a row no choice can give is left out"
            )
            continue
        raise SpecError(
            f"{m.target.where}: {m.target.file.name}: {column} is never {said}: {by} "
            f"{'chooses' if len(writers) == 1 else 'choose'} among {', '.join(sorted(names))}. A row no choice can "
            f"give stays where it is, and its gap holds the others back"
        )


def _of(notes: list[str], name: str) -> list[str]:
    """Of the notes of `drivers`, those on this summary."""
    return [n for n in notes if n.startswith(f"{name} reads ")]


def _first(at: Plan, name: str) -> str:
    """The first model a target is worked out from."""
    return min(at.drivers[name], key=lambda d: d.position).name


def _links(
    cal: Calibration, found: list[Group], wanted: list[Matched], reported: list[Reported], notes: list[str]
) -> tuple[np.ndarray | None, np.ndarray | None, dict[str, str], np.ndarray | None]:
    """(for each shift the calibrated target rows its entry's link: names, the shifts linked with direction: down, each
    shift's rows as text, each shift's own damping or nan). A shift is linked to the rows of the link's target that pass its where: and hold, in one
    of their group columns, an alternative of the shift's cells and each index key or name it is grouped by
    (Group.key). method: log_ratio needs a link for every shift."""
    needed = cal.method.use == "log_ratio"
    if not needed and all(link_of(s) is None for s in found):
        return None, None, {}, None
    by_name = {m.name: m for m in wanted}
    links = np.zeros((len(found), sum(m.rows.height for m in wanted)), bool)
    down = np.zeros(len(found), bool)
    damping = np.full(len(found), np.nan)
    shown: dict[str, str] = {}
    for i, shift in enumerate(found):
        entry = shift.entry
        assert entry is not None
        link = link_of(shift)
        if link is None:
            if needed:
                raise SpecError(
                    f"{entry.where}: method: log_ratio moves a shift by the target rows it is linked to, and this "
                    f"entry has no link:; add one, such as link: {wanted[0].name}"
                )
            continue
        where = f"{entry.where}: link"
        if link.target not in by_name:
            if any(r.name == link.target for r in reported):
                raise SpecError(
                    f"{where}: {link.target} says objective: false; a link is to a target that is calibrated"
                )
            near = difflib.get_close_matches(link.target, list(by_name), n=1)
            raise SpecError(
                f"{where}: the calibration has no target {link.target}"
                + (f"; did you mean {near[0]!r}?" if near else f"; its targets are {', '.join(by_name)}")
            )
        m = by_name[link.target]
        columns = m.target.groups(m.summary, m.rows.columns)
        for column, _ in link.where:
            if column not in columns:
                raise SpecError(
                    f"{where}: where: {column} is no column of {m.name}'s target rows; they have "
                    f"{', '.join(columns) or 'no columns, one row'}"
                )
        picked: list[int] = []
        held: list[int] = []
        for r, row in enumerate(m.rows.iter_rows(named=True)):
            said = {c: _said_value(row[c]) for c in columns}
            if all(said[c] in values for c, values in link.where):
                picked.append(r)
                if all(any(v in part for v in said.values()) for part in shift.key):
                    held.append(r)
        if not held and m.rerun and (link.where or m.rows.height == 1 or m.summary.counts is not None):
            held = picked  # what a count of its own is of need not name the shift's alternatives, and no road does
        links[i, [m.first + r for r in held]] = True
        if not held:
            parts = ", ".join("|".join(sorted(part)) for part in shift.key)
            raise SpecError(
                f"{where}: the shift {shift.name!r} is linked to no row of {m.name}"
                + (f": no row holds {parts}" if parts else "")
                + (f" where {', '.join(f'{c} is {chr(124).join(v)}' for c, v in link.where)}" if link.where else "")
                + f". Its rows have {', '.join(columns) or 'no columns'}; say which rows with where: {{column: value}}"
            )
        if not shift.key and not link.where and len(held) > 1 and m.target.column(m.summary) == "share":
            raise SpecError(
                f"{where}: the shift {shift.name!r} would follow all {len(held)} rows of {m.name} together, shares "
                f"that sum to one whatever it does; say which rows with where: {{column: value}}"
            )
        down[i] = link.down
        damping[i] = np.nan if link.damping is None else link.damping
        shown[shift.name] = (
            f"{m.name}: {'; '.join(m.labels[r] for r in held[:3])}"
            + (f" and {len(held) - 3} more" if len(held) > 3 else "")
            + (", down" if link.down else "")
            + ("" if link.damping is None else f", damping {link.damping:g}")
        )
    if needed:
        for m in wanted:
            free = int((~links[:, m.places].any(axis=0)).sum())
            if free:
                notes.append(
                    f"{free} of {m.rows.height} rows of {m.name} are linked to no shift: log_ratio reports them and "
                    f"does not calibrate them"
                )
    return links, down, shown, damping


def _said_value(value: Any) -> str:
    """A target row's group value as a link's where: writes it: 2.0 as 2."""
    if isinstance(value, float) and np.isfinite(value) and value == int(value):
        return str(int(value))
    return str(value)


def _stop(
    project: Any,
    cal: Calibration,
    found: dict[str, list[Driver]],
    later: dict[str, list[Later]],
    start: int,
    notes: list[str],
) -> int:
    """The place in the run a pass stops before: after run: through:, or after the last step a calibrated target needs:
    a model it is worked out from, or a later step that changes what it reads. A loop is run whole, so a stop
    inside one is after it."""
    run_plan = project.plan
    needed = [(d.position, name) for name, by in found.items() for d in by]
    needed += [(s.position, name) for name, by in later.items() for s in by]
    last, needs = max(needed)
    after = last
    if cal.through is not None:
        where = f"{cal.label}: run: through: {cal.through}"
        try:
            pkg, step = project._step(cal.through, models_only=False)
        except (KeyError, SpecError):
            labels = [project._label_at(k) for k in range(len(run_plan))]
            near = difflib.get_close_matches(cal.through, labels, n=3)
            raise SpecError(
                f"{where}: the run has no step of that name" + (f"; closest: {', '.join(near)}" if near else "")
            ) from None
        at = run_plan.position(pkg.name, pkg.steps.index(step))
        if at is None:
            raise SpecError(f"{where}: the step is not in the run")
        if at < last:
            late = project._label_at(last)
            what = "is worked out from" if any(d.position == last for d in found[needs]) else "is changed by"
            raise SpecError(
                f"{where}: a pass would stop before {late}, which the target {needs} {what}; "
                f"name {late} or a later step, or leave through: out"
            )
        after = at
    loop = run_plan.loop_of(after)
    if loop is not None:
        after = loop.last
        notes.append(f"a pass stops after the loop {loop.settings.name}, which holds {project._label_at(after)}")
    return max(after + 1, start + 1)


def describe(project: Any, at: Plan) -> list[str]:
    """What the calibration will do, a line each: for check, and for the start of a run."""
    files = ", ".join(sorted({p.name for p in at.files.values()}))
    shown = ", ".join(at.readers[:4]) + (f" and {len(at.readers) - 4} more" if len(at.readers) > 4 else "")
    lines = [
        f"{len(at.shifts)} shifts on {sum(len(s.cells) for s in at.shifts)} cells of {files}",
        f"a pass reruns from {project._label_at(at.start)}"
        + (
            " to the end of the run"
            if at.whole
            else f" and stops after {project._label_at(at.stop - 1)}; the pass kept runs on to the end and is saved"
        )
        + f"; {len(at.readers)} steps read a changed file: {shown}",
    ]
    for m in at.matched:
        models = ", ".join(d.name for d in at.drivers[m.name])
        loss = "" if m.loss == "squared" else f", {m.loss} loss"
        how = "counted from each rerun" if m.rerun else f"worked out from the probabilities of {models}"
        lines.append(
            f"target {m.name}: {m.rows.height} row{'' if m.rows.height == 1 else 's'}{_sampled(m.rows)}{loss}, {how}"
        )
    for r in at.reported:
        lines.append(f"target {r.name}: {r.rows.height} rows, reported and not calibrated (objective: false)")
    if at.cal.method.use != "newton":
        lines.append(f"method: {at.cal.method.shown}")
    return lines + [f"warning: {w}" for w in at.warnings] + [f"note: {n}" for n in at.notes]


def _sampled(rows: pl.DataFrame) -> str:
    """What the console says of a target's observations: how many are behind its rows, the rows held to
    twice their error in place of a tighter tolerance, and the rows not used."""
    out = []
    n = _sample(rows).drop_nulls()
    if n.len():
        low, high = float(n.min()), float(n.max())  # type: ignore[arg-type]  # numbers, by the cast
        out.append(f"n {low:,.0f}" + (f" to {high:,.0f}" if high > low else ""))
    if "asked" in rows.columns:
        wide = int((rows["tolerance"] > rows["asked"]).sum())
        if wide:
            out.append(
                f"{wide} held to twice {'its' if wide == 1 else 'their'} {'sampling ' if n.len() else ''}error, wider than "
                f"the tolerance"
            )
    unused = int((~used(rows)).sum())
    if unused:
        out.append(f"{unused} not used")
    return f" ({'; '.join(out)})" if out else ""


def problems(project: Any, cal: Calibration) -> tuple[Plan | None, list[str]]:
    """plan, with its errors as text: for check."""
    try:
        return plan(project, cal), []
    except (SpecError, DataError, KeyError, ValueError) as exc:
        return None, [str(exc.args[0] if exc.args else exc)]


# ---------------------------------------------------------------------------- a pass
class Pass:
    """One run from the checkpoint at some shift values: the project as it ended, the calls kept on the way, and
    the matched summaries as functions of those calls' probabilities."""

    def __init__(self, project: "Project", at: Plan, values: np.ndarray, number: int = 1):
        self.project, self.plan, self.x = project, at, np.asarray(values, float).copy()
        self.place = f"calibration pass {number}"  # what an error and the run's progress.jsonl call it
        self.later = number > 1  # the first pass had every target row, or the calibration stopped there
        t = time.perf_counter()
        # what a later step did to the choice is told row by row
        apart = {name for name, by in at.later.items() if any(not s.adds for s in by)} - at.follows
        with within(self.place):
            self.calls, chosen = _walk(project, at.listed, at.stop, {d.name for n in apart for d in at.drivers[n]})
        self.views = {
            m.name: View(
                project,
                m.package,
                m.summary,
                [(d, self.calls[d.name]) for d in at.drivers[m.name]],
                chosen if m.name in apart else None,
            )
            for m in at.matched
            if not m.rerun
        }
        self._drawn: dict[str, np.ndarray] = {}
        for m in at.matched:
            if m.rerun:
                self.drawn_values(m)  # as the pass left the tables, before it runs on
        self.seconds = time.perf_counter() - t
        # the shifts whose cells are in a file each call reads: only they change what the call gives
        self._reach = {
            name: np.array(
                [
                    bool({at.files[c.model] for c in shift.cells} & set(project._coefficient_files(call.compiled)))
                    for shift in at.shifts
                ]
            )
            for name, call in self.calls.items()
        }
        self._kept: dict[str, dict[tuple, np.ndarray]] = {name: {} for name in self.calls}
        self.evaluations = 0
        # the models some summary's rows follow: one whose rows a later model chose for answers nothing here
        self._used = {name for view in self.views.values() for name in view.models}
        p = {name: _bound(call).probabilities() for name, call in self.calls.items() if name in self._used}
        # what is added to the values the probabilities give: see View.level, and follow
        self.level = np.concatenate(
            [np.zeros(m.rows.height) if m.rerun else self.views[m.name].level(p, m.values) for m in at.matched]
        )
        self.offset = self.level.copy()
        # whether a choice can give each row; a counted one answers its link
        self.reachable = np.concatenate(
            [np.ones(m.rows.height, bool) if m.rerun else reachable(self.views[m.name], m) for m in at.matched]
        )
        # the mean of a group that the run has nobody in is no number. Its row is left out (_left_out)
        self.empty = ~self.reachable & np.isnan(self._worked_out(self.x))

    @property
    def whole(self) -> bool:
        """Whether the pass's project has run to the end of the run."""
        return self.project._upto is None

    def finish(self) -> float:
        """Run the pass's project on to the end of the run; the seconds it took. What the pass kept is as it was."""
        if self.whole:
            return 0.0
        for m in self.plan.matched:
            self.drawn_values(m)  # as the pass left them, before the steps after it run
        t = time.perf_counter()
        with within(self.place):
            self.project.finish()
        return time.perf_counter() - t

    def follow(self, names: set[str]) -> None:
        """Have these summaries follow the run: their values are the ones the run drew, moved by what the
        probabilities say a change of the shifts does. For a summary whose model the run does more to than draw
        from its probabilities once (shadow prices that send choosers to choose again)."""
        self.offset = self.level.copy()
        if not names:
            return
        values = self.values(self.x)
        for m in self.plan.matched:
            if m.name in names:
                self.offset[m.places] += self.drawn_values(m) - values[m.places]

    def drawn_values(self, m: Matched) -> np.ndarray:
        """A target's values as the pass drew them, where it stopped."""
        if m.name not in self._drawn:
            project = self.project
            decl = project.declarations
            table = summaries.compute_all(
                decl.packages[m.package],
                project._summary_table,
                project.world.current_skims(),
                constants=decl.constants,
                only=(m.name,),
            )[m.name]
            self._drawn[m.name] = m.values(table, self.later)
        return self._drawn[m.name]

    def probabilities(self, x: np.ndarray) -> dict[str, np.ndarray]:
        out = {}
        for name, call in self.calls.items():
            if name not in self._used:
                continue
            reach = self._reach[name]
            if np.allclose(x[reach], self.x[reach], atol=1e-12, rtol=0):
                out[name] = _bound(call).probabilities()
                continue
            key = tuple(np.round(x[reach], 12))
            kept = self._kept[name]
            if key not in kept:
                moved = np.where(reach, x, self.x)
                rows = self.plan.rows_by_file(moved, every=True)
                new = _with_rows(self.project, call.compiled, rows)
                together = isinstance(call, _Together)  # its compiled model is computed afresh whole
                changed = (
                    set()
                    if together
                    else coefficient_changes.changed_names(call.compiled.coefficients, new.coefficients)
                )
                kept[key] = _bound(call._again(new, changed)).probabilities()
                self.evaluations += 1
                while len(kept) > KEPT:
                    kept.pop(next(iter(kept)))
            out[name] = kept[key]
        return out

    def tables(self, x: np.ndarray) -> dict[str, pl.DataFrame]:
        """Each matched summary's table at shift values x, from probabilities."""
        p = self.probabilities(np.asarray(x, float))
        return {name: view.table(p) for name, view in self.views.items()}

    def _worked_out(self, x: np.ndarray) -> np.ndarray:
        tables = self.tables(x)
        every = self.plan.matched
        out = np.concatenate([self.drawn_values(m) if m.rerun else m.values(tables[m.name]) for m in every])
        return out + self.offset

    def values(self, x: np.ndarray) -> np.ndarray:
        """The matched values at shift values x: every target row of every matched summary, in order. A target counted
        from each rerun stays as the pass drew it: Replies says how it answers. A row that is `empty` counts 0."""
        out = np.where(self.empty, 0.0, self._worked_out(x))
        if np.isnan(out).any():
            m = next(m for m in self.plan.matched if np.isnan(out[m.places]).any())
            row = m.labels[int(np.flatnonzero(np.isnan(out[m.places]))[0])]
            raise DataError(f"{self.plan.cal.label}: targets.{m.name}: {self._without(m, row)}")
        return out

    def _without(self, m: Matched, row: str) -> str:
        """What to say of a target row that has no value."""
        if not (m.rerun and self.later):
            return f"the run has no rows for the target row {row}"
        column = m.target.column(m.summary)
        if column in ZERO_WHEN_MISSING:
            return f"{self.place} has an empty {column} for the target row {row}, as a share of nobody is"
        return (
            f"{self.place} has no {column} for the target row {row}, which the first pass had. A row that a pass lacks is 0 "
            f"when value: is a column named count, sum or share"
        )

    def drawn(self) -> dict[str, pl.DataFrame]:
        """Every summary of the run as the run drew it: name -> table. For a pass that ran to the run's end."""
        return _drawn(self.project)


def _keys(project: "Project", table: str) -> np.ndarray:
    """The keys of a table's rows as they are now."""
    key = project.declarations.entities[table].key
    if table not in project.world._rows:
        return np.empty(0, np.int64)
    return project.view(table, derived=set(), columns=frozenset({key}))[key].to_numpy().astype(np.int64)


def _drawn(project: "Project") -> dict[str, pl.DataFrame]:
    return {name: t for tables in project._summaries_by_package().values() for name, t in tables.items()}


def _with_rows(project, compiled, rows):

    return with_rows(project, compiled, rows)


def _walk(
    project: "Project", listed: list[Driver], stop: int, keep: Collection[str] = ()
) -> tuple[dict[str, "ModelCall"], dict[str, pl.DataFrame]]:
    """Run the project on to the place `stop` of the run (its end: to the end), keeping the call of each listed
    model: its choosers and tables as the step found them, bound once the step has run (its shadow prices are then
    the ones the run settled on). With them, for the models named in keep, the column each wrote as it left it."""
    calls: dict[str, ModelCall] = {}
    chosen: dict[str, pl.DataFrame] = {}
    run_plan = project.plan
    finished = False
    for d in listed:
        pkg = project.declarations.packages[d.package]
        project._run_until_at(pkg, d.index)
        call: Any = (
            _Together(project, d)
            if _together(project, d)
            else project.model(d.name, sample="run" if d.destination else None, shadow="run" if d.prices else None)
        )
        if (
            not call._replayed
        ):  # rounds are run again once the step has logged its choices (core.steps.call_with_rounds)
            call._prepared  # noqa: B018  the rows and tables, read now
        before = _keys(project, d.makes) if d.makes is not None else None
        if d.position + 1 < len(run_plan):
            project._run_on_to(d.position + 1)  # the model's own step, and no loop that starts after it
        else:
            project.finish()
            finished = True
        _without_stranded(project, call)
        _bound(call)
        if before is not None:
            assert d.makes is not None
            call.__dict__["_made"] = _made_rows(project, d.makes, call, before)
        calls[d.name] = call
        if d.name in keep:
            chosen[d.name] = _column(project, d)
    if not finished:
        if stop >= len(run_plan):
            project.finish()
        else:
            project._run_on_to(stop)
    return calls, chosen


def _without_stranded(project: "Project", call: Any) -> None:
    """Leave out of the call the choosers that its step went on without: those with no available alternative
    (allow_zero_probs), and every chooser of the households it skipped (skip_failed_households)."""
    went_on = bool(project._skip.skipped) or getattr(call.spec, "allow_zero_probs", False)
    if not went_on or call._replayed or call._prepared is None or call.spec.name not in project.log.models:
        return
    data, rows, alternatives = call._prepared
    chose = project.log.choices(call.spec.name, run=project.run_id, columns=["key"])["key"]
    there = _keys(project, call.spec.choosers)
    kept = rows.filter(pl.col(call._key).is_in(chose.implode()) & pl.col(call._key).is_in(there))
    if kept.height < rows.height:
        call.__dict__["_prepared"] = data.with_choosers(call.spec.choosers, kept), kept, alternatives


def _made_rows(project: "Project", table: str, call: Any, before: np.ndarray) -> pl.DataFrame:
    """key, __parent: the rows of the table that the call's step has just made, each with its chooser."""

    made = find_kind(call.step.options["kind"]).made
    assert made is not None
    link = made(call.spec, call.step.options.get("with") or {})[1]
    key = project.declarations.entities[table].key
    rows = project.view(table, derived=set(), columns=frozenset({key, link}))
    rows = rows.filter(~pl.col(key).is_in(pl.Series(before, dtype=pl.Int64).implode()))
    return rows.select(pl.col(key).cast(pl.Int64), pl.col(link).cast(pl.Int64).alias("__parent"))


# ---------------------------------------------------------------------------- targets counted from each rerun
@dataclass
class Replies:
    """How the target rows that no probabilities give answer the shifts. No call can say it, so it starts as a guess for
    the shifts linked to a row, and each rerun corrects it, for the other shifts too. A share is taken to answer on the
    scale of ln(p / (1 - p)), where a constant of one alternative moves it by the constant itself, and a value above 0 on
    the scale of its logarithm: a guess that is right in kind makes the first step a good one and keeps shares between 0
    and 1."""

    rows: np.ndarray  # of all the calibrated rows, the ones counted from each rerun
    links: np.ndarray  # rows x shifts: whether the shift is linked to the row
    slope: np.ndarray  # rows x shifts: what one unit of a shift does on the row's scale
    share: np.ndarray  # the rows on the scale of shares
    ratio: np.ndarray  # the rows on the scale of logarithms
    floor: np.ndarray  # the least value a row's scale is taken at, as neither has a 0
    target: np.ndarray
    runs: list[tuple[np.ndarray, np.ndarray]] = field(default_factory=list)  # each pass's shifts, and its values

    @classmethod
    def first(cls, at: Plan, target: np.ndarray, values: np.ndarray) -> "Replies | None":
        if not any(m.rerun for m in at.matched):
            return None
        assert at.links is not None and at.down is not None  # a target is counted from reruns when it is linked
        rows = np.concatenate([np.full(m.rows.height, m.rerun) for m in at.matched])
        share = np.concatenate([np.full(m.rows.height, m.target.column(m.summary) == "share") for m in at.matched])
        share &= rows & (target >= 0) & (target <= 1) & (values >= 0) & (values <= 1)
        ratio = rows & ~share & (target > 0) & (values >= 0)
        links = at.links.T & rows[:, None]
        size = np.where(share | ratio, 1.0, np.maximum(np.abs(target), np.abs(values)))
        guess = links * np.where(at.down, -1.0, 1.0)[None, :] * size[:, None]
        floor = np.where(share, 1e-4, 1e-3 * np.abs(target))
        start = [(np.zeros(len(at.shifts)), values)]
        return cls(rows, links, guess, share, ratio, floor, target, start)

    def _on(self, values: np.ndarray) -> np.ndarray:
        """The values on their rows' scales."""
        p = np.clip(values, self.floor, np.where(self.share, 1 - self.floor, np.inf))
        out = values.astype(float).copy()
        out[self.share] = np.log(p[self.share] / (1 - p[self.share]))
        out[self.ratio] = np.log(p[self.ratio])
        return out

    def at(self, values: np.ndarray, move: np.ndarray) -> np.ndarray:
        """The values with these rows as they are expected after a move of the shifts."""
        step = self.slope @ move
        if not np.any(step):
            return values
        there = self._on(values) + step
        out = np.where(self.rows, there, values)
        out[self.share] = 1 / (1 + np.exp(-there[self.share]))
        out[self.ratio] = np.exp(np.minimum(there[self.ratio], 700.0))
        return out

    def table(self, values: np.ndarray) -> np.ndarray:
        """What one unit of each shift does to the values themselves, near them."""
        p = np.clip(values, self.floor, np.where(self.share, 1 - self.floor, np.inf))
        by = np.where(self.share, p * (1 - p), np.where(self.ratio, p, 1.0))
        return self.slope * by[:, None]

    def learn(self, at: Plan, x: np.ndarray, values: np.ndarray, tolerance: np.ndarray) -> list[str]:
        """Correct the slopes by what the pass at x gave against the pass before, along the way all the shifts went (as
        solve corrects its table): a shift may move a row it is not linked to too, as more trains leave fewer on the bus.
        Where one shift moves a row and the others stood as they are, it is against the nearest pass on the other side
        of its target, so that the next step goes between the two. A row that hardly moved, or went the other way, may
        show no more than drawing noise: the slope of a shift linked to it falls to TRUST of what it was at the least, so
        that no step grows out of hand. Returns a line for each that went the other way by more than its tolerance."""
        out = []
        now, goal = self._on(values), self._on(self.target)
        passes = [(point, self._on(was), was) for point, was in self.runs]
        self.runs.append((x, values))
        labels = [f"{m.name}: {label}" if label != m.name else label for m in at.matched for label in m.labels]
        for i in np.flatnonzero(self.rows):
            point, was, drawn = passes[-1]
            links, slope = self.links[i], self.slope[i]
            if links.sum() == 1:
                k = int(np.argmax(links))
                alone = [run for run in passes if np.abs(run[0] - x)[~links].max(initial=0.0) < SMALL]
                over = [run for run in alone if (run[1][i] - goal[i]) * (now[i] - goal[i]) < 0 and run[0][k] != x[k]]
                if over:
                    point, was, drawn = min(over, key=lambda run: abs(run[0][k] - x[k]))
            move = x - point
            length, did = float(move @ move), float(now[i] - was[i])
            if length < 1e-12:
                continue
            thought, linked = float(slope @ move), float(slope[links] @ move[links])
            if did * thought < 0 and did * linked < 0 and abs(values[i] - drawn[i]) > tolerance[i]:
                names = and_([s.name for s, on in zip(at.shifts, links & (move != 0)) if on])
                out.append(
                    f"{labels[i]} went from {drawn[i]:.4g} to {values[i]:.4g}, the other way than its link says: "
                    f"check direction: of {names}, or whether something else moves it"
                )
            new = slope + (did - thought) / length * move
            way = np.sign(slope)
            self.slope[i] = np.where(links, way * np.maximum(way * new, TRUST * np.abs(slope)), new)
        return out


# ---------------------------------------------------------------------------- the calibration
@dataclass
class Row:
    """One pass, for passes.csv and the console."""

    number: int
    furthest: float  # the furthest gap, in tolerances
    inside: int
    rows: int
    seconds: float
    solve_calls: int = 0
    solve_seconds: float = 0.0
    note: str = ""


@dataclass
class Result:
    plan: Plan
    x: np.ndarray  # the shift values kept
    before: np.ndarray  # the calibrated values of pass 1, from probabilities
    after: np.ndarray  # and of the pass kept
    table: np.ndarray | None  # how each calibrated value answers each shift (None: nothing was solved)
    passes: list[Row]
    reason: str
    drawn_before: dict[str, pl.DataFrame]  # every summary as pass 1 drew it (empty: pass 1 stopped early)
    drawn_after: dict[str, pl.DataFrame]  # and as the run saved drew it
    project: "Project"  # the run saved: the kept pass's shifts, run to the end
    scenario: Path | None
    kept: int = 1  # the pass whose shifts are kept
    saved: np.ndarray | None = None  # the calibrated values as the run saved drew them
    apart: list[str] = field(default_factory=list)  # the target rows where that is further from `after` than chance
    left_out: np.ndarray | None = None  # the calibrated targets' rows left out: not used, or no choice could give them
    few: list[str] = field(default_factory=list)  # the shifts that rest on few observations
    open: np.ndarray | None = None  # how far off each shift could be, by its targets (solve.leeway; None: not measured)
    loose: list[str] = field(default_factory=list)  # the shifts the targets barely hold

    @property
    def target(self) -> np.ndarray:
        return np.concatenate([m.rows["target"].to_numpy() for m in self.plan.matched])

    @property
    def tolerance(self) -> np.ndarray:
        return np.concatenate([m.rows["tolerance"].to_numpy() for m in self.plan.matched])


def run(
    decl,
    cal: Calibration,
    work: Path,
    packages: list[str] | None = None,
    say=show,
    passes: int | None = None,
    run_id: str | None = None,
    into: Path | None = None,
    keep: Path | None = None,
    done: Progress | None = None,
    **options,
) -> Result:
    """Calibrate: see the module's note. decl: the project (ProjectDecl, no scenario); work: a folder for the
    checkpoint and each pass's files, cleared at the end; into: the folder the full run at the end writes to, the
    one it is then saved in (left out: a folder of work); keep: the folder that what each pass gave is kept in, for a
    calibration that carries on; done: what one that stopped has done, to carry on from; options: the run's options
    (sample=...)."""

    run_name = run_id or cal.name  # the scenario says which run it came from, for --accept
    root = decl.root
    work = Path(work)
    if work.exists():
        insist(lambda: shutil.rmtree(work), work)
    work.mkdir(parents=True)
    keep_state = Project(decl, packages, options, build=False)._save_state  # as the user set it, not as a pass runs
    # a calibration runs a loop many times over, and keeps the passes of none (core.saved.kept_passes)
    project = Project(
        decl, packages, {**options, STATE_OPTION: True, PASSES_OPTION: "none"}, run_id=run_name, run_dir=work / "pass1"
    )
    at = plan(project, cal)
    limit = passes or cal.passes
    if done is not None:
        done = done.check(at, options, limit)
    asked = progress.asked(at, options)
    calibration.scenario(root, cal.name).clear()  # the file is checked: this calibration takes the place of the last
    k = len(at.shifts)
    target = np.concatenate([m.rows["target"].to_numpy() for m in at.matched])
    tolerance = np.concatenate([m.rows["tolerance"].to_numpy() for m in at.matched])
    weight = np.concatenate([np.full(m.rows.height, m.weight) for m in at.matched])
    absolute = np.concatenate([np.full(m.rows.height, m.loss == "absolute") for m in at.matched])
    lo, hi = np.array([s.lo for s in at.shifts]), np.array([s.hi for s in at.shifts])
    far = lambda v: np.abs((v - target) / tolerance)
    cost = lambda v: loss(v - target, tolerance, weight, absolute)
    say(mark("strong", f"calibrating {cal.name}"))
    for line in describe(project, at):
        say(f"  {said(line)}")
    _links_there(project, at)
    project.log._stream_to(work / "pass1" / "choices")
    checkpoint = work / "checkpoint"
    with within("calibration pass 1"):
        project._run_on_to(at.start)  # a loop that starts there is not begun: each pass runs it whole
        project.save(checkpoint)

    def again(x: np.ndarray, folder: Path, note: str) -> "Project":
        """The project from the checkpoint, with the scenario of these shifts written and read."""
        file = calibration.write_scenario(root, cal, parameters.rows(at.shifts, x), note, run_name)
        made = Project._resume(checkpoint, folder, under=Under(cal.name) if file is not None else None)
        declare(made, cal, at.homes)
        return made

    # a count or a sum is of the whole population: a run of a sample is held to the sample's share of it
    every: list[Matched | Reported] = [*at.matched, *at.reported]
    for m in every:
        scale = project._target_scale(m.summary, m.target)
        if scale != 1:
            m.rows = scaled(m.rows, scale)
            held = "calibrated to" if isinstance(m, Matched) else "compared with"
            say(
                f"  target {m.name}: the run has {100 * scale:.3g}% of {m.summary.table}, so its {m.target.column(m.summary)}s "
                f"are {held} {100 * scale:.3g}% of the targets, and so are their tolerances"
            )
    target = np.concatenate([m.rows["target"].to_numpy() for m in at.matched])
    tolerance = np.concatenate([m.rows["tolerance"].to_numpy() for m in at.matched])
    x = np.zeros(k)
    follows = at.follows
    start = None if done is None else done.start  # shifts to try at once, after the pass at 0
    if done is not None:
        for line in _carried(done):
            say(f"  {line}")
        if done.changed:
            done = None
    if done is not None and done.x[-1].any():  # the last pass once more, from the checkpoint made anew
        x = done.x[-1]
        del project
        gc.collect()
        project = again(x, work / f"pass{done.passes}", f"pass {done.passes}")
    current = Pass(project, at, x, 1 if done is None else done.passes)
    current.follow(follows)
    values = current.values(x)
    if done is not None and not np.allclose(values, done.values[-1], rtol=1e-9, atol=1e-12, equal_nan=True):
        say(
            f"  pass {done.passes} gives other values than it did, so the project or its data has changed since: what the "
            f"passes showed is dropped, and the calibration starts over, from the shifts of pass {done.best}"
        )
        done, x = None, np.zeros(k)
        del project, current
        gc.collect()
        project = again(x, work / "pass1again", "pass 1")
        current = Pass(project, at, x)
        current.follow(follows)
        values = current.values(x)
    elif done is not None:
        start, values = None, done.values[-1]
    before, empty = values if done is None else done.values[0], current.empty
    replies = Replies.first(at, target, before)
    left_out = _left_out(at, current, replies, say) if done is None else done.left_out
    weight = np.where(left_out, 0.0, weight)
    fitted = ~left_out
    far_all = far
    far = lambda v: np.where(fitted, far_all(v), 0.0)
    drawn_before: dict[str, pl.DataFrame] = {}
    best_x, best_values, best_number = x, values, 1
    table: np.ndarray | None = None
    learned = np.zeros((target.size, k))  # what reruns showed of the shifts' effect upstream of the calls
    since_best = 0
    options = dict(cal.method.options)
    spsa_state = SpsaState.start(int(options.pop("seed"))) if cal.method.use == "spsa" else None
    past = [(x, values)]  # each pass's shifts, and what it gave

    def row_of(number: int, v: np.ndarray, seconds: float) -> Row:
        return Row(number, float(far(v).max()), int((far_all(v)[fitted] <= 1).sum()), int(fitted.sum()), seconds)

    def counted(v: np.ndarray) -> None:
        """Say what a pass gave for the rows counted from each rerun, the furthest first."""
        if replies is not None:
            most = [i for i in np.argsort(-far(v), kind="stable") if replies.rows[i] and fitted[i]]
            shown = [f"{labels[i]} is {v[i]:.4g} against {target[i]:.4g}" for i in most[:3]]
            say(f"  counted: {'; '.join(shown)}" + (f"; and {len(most) - 3} more" if len(most) > 3 else ""))

    labels = [f"{m.name}: {label}" if label != m.name else label for m in at.matched for label in m.labels]
    if done is not None:  # as the solve stood after that pass
        rows, past = done.lines(Row), list(zip(done.x, done.values))
        rows[-1].note = "; ".join(n for n in (rows[-1].note, f"carried on from: {current.seconds:.1f} s again") if n)
        best_number, since_best = done.best, done.since_best
        best_x, best_values = past[best_number - 1]
        table, learned, drawn_before = done.table, done.learned, done.drawn_before
        spsa_state = done.random()
        if replies is not None and done.slope is not None:
            replies.slope, replies.runs = done.slope, list(past)
    else:
        rows = [row_of(1, values, current.seconds)]
    if into is not None:
        _write_passes(rows, Path(into) / FOLDER)
    say(_said(rows[-1]))
    counted(values)
    if done is None and not at.whole and (cal.watch or at.reported):
        # what is watched, and a target that is only reported, are read from a full run: before, this one
        seconds = current.finish()
        rows[-1].note = f"run on to the end for the values before: {seconds:.1f} s"
        say(f"  pass 1 ran on to the end of the run, for what is watched or reported before ({seconds:.1f} s)")
    if done is None and current.whole:
        drawn_before = current.drawn()

    def remember(why: str | None = None) -> None:
        """Keep what the passes gave, for a calibration that carries on."""
        if keep is not None:
            Progress(
                asked,
                [asdict(r) for r in rows],
                [point for point, _ in past],
                [given for _, given in past],
                best_number,
                since_best,
                left_out,
                learned,
                table,
                None if replies is None else replies.slope,
                progress.spsa_kept(spsa_state),
                runs.now(),
                why,
                at.cal.name,
                drawn_before,
            ).write(keep, anew=done is None and len(rows) == 1)

    reason = "passes"
    by_table = False  # whether a solve of this run learned how the values answer the shifts
    while True:
        remember()
        if since_best >= 2:
            reason = "worse"
            break
        if far(values).max() <= 1:
            reason = "inside"
            break
        if len(rows) >= limit:
            break
        t = time.perf_counter()
        calls_before = current.evaluations
        here, pass_now = x, current

        def expected(point: np.ndarray, here=here, pass_now=pass_now, learned=learned) -> np.ndarray:
            # this pass's calls, and what earlier reruns showed the shifts do upstream of them
            out = pass_now.values(point) + learned @ (point - here)
            return out if replies is None else replies.at(out, point - here)

        solved: Solved
        if start is not None:  # the shifts of an earlier calibration's best pass, in place of a solve
            solved = Solved(start, expected(start), None, 1, "")
        elif cal.method.use == "log_ratio":
            assert at.links is not None and at.damping is not None
            given = {**options, "damping": np.where(np.isnan(at.damping), options["damping"], at.damping)}
            solved = log_ratio(
                expected,
                x,
                lo,
                hi,
                target,
                tolerance,
                at.links & fitted,
                at.down,
                weight,
                at=values,
                absolute=absolute,
                **given,
            )
        elif spsa_state is not None:
            solved = spsa(
                expected,
                x,
                lo,
                hi,
                target,
                tolerance,
                weight,
                at=values,
                state=spsa_state,
                absolute=absolute,
                **options,
            )
        else:
            by_table = True
            solved = solve(
                expected, x, lo, hi, target, tolerance, weight, table=table, at=values, absolute=absolute, **options
            )
        rows[-1].solve_calls = current.evaluations - calls_before
        rows[-1].solve_seconds = time.perf_counter() - t
        move = solved.x - x
        gain = cost(values) - cost(solved.values)  # what the solve expects a rerun at its shifts to win
        gap = f"the furthest gap at {float(far(solved.values).max()):.2f} tolerances"
        if start is not None:
            start = None
            if not np.any(move):
                continue
            say(f"  goes to the shifts there were: expects {gap}")
        # a rerun that is to end with every row inside is worth it whatever the squared gaps do
        elif np.abs(move).max(initial=0.0) < SMALL or (gain < GAIN * cost(values) and far(solved.values).max() > 1):
            reason = "settled" if solved.reason == "inside" else solved.reason
            break
        else:
            say(f"  solved in {rows[-1].solve_seconds:.1f} s ({rows[-1].solve_calls} model calls): expects {gap}")
        # one pass in memory at a time: this one's tables and calls go before the next is made, also when it is the
        # best so far (its shifts are kept, and the checkpoint gives its run again)
        del project, current, pass_now, expected
        gc.collect()  # a call and its project refer to each other
        number = len(rows) + 1
        project = again(solved.x, work / f"pass{number}", f"pass {number}")
        current = Pass(project, at, solved.x, number)
        current.follow(follows)
        measured = current.values(solved.x)
        # what the shifts did upstream of the calls, which pass before could not see: learn it for the next solve
        surprise = measured - solved.values
        seen = np.outer(surprise, move) / float(move @ move)
        table = None if solved.table is None else solved.table + seen
        if replies is not None:
            seen[replies.rows] = 0.0  # those learn in their own way
            for line in replies.learn(at, solved.x, measured, tolerance):
                say(f"  {line}")
            if table is not None:
                table[replies.rows] = replies.table(measured)[replies.rows]
        learned = learned + seen
        x, values = solved.x, measured
        past.append((x, values))
        rows.append(row_of(len(rows) + 1, values, current.seconds))
        if into is not None:
            _write_passes(rows, Path(into) / FOLDER)
        say(_said(rows[-1]))
        counted(values)
        told = fitted if replies is None else fitted & ~replies.rows  # by probabilities
        off = np.asarray(np.where(told, np.abs(surprise / tolerance), 0.0), dtype=float)
        if off.max() > 1:  # the rerun moved a value the calls of the pass before could not see moving
            worst = int(np.argmax(off))
            m = next(m for m in at.matched if m.places.start <= worst < m.places.stop)
            row = m.labels[worst - m.first]
            why = "the shifts moved choices upstream"
            if any(d.again for d in at.drivers[m.name]):
                why += ", or who chooses again"
            if m.name in at.later:
                why += f", or what {at.later[m.name][-1].label} changes"
            say(
                f"  the rerun differs from what the solve expected by up to {off.max():.2f} tolerances "
                f"({m.name}: {row}): {why}, which the next solve allows for"
            )
        # every row inside is what was asked for, also where one row outside in an earlier pass adds up to less
        if far(values).max() <= 1 or cost(values) < cost(best_values):
            best_x, best_values, best_number, since_best = x, values, len(rows), 0
        else:
            since_best += 1
    if reason == "limits" and not ((best_x <= lo + 1e-9) | (best_x >= hi - 1e-9)).any():
        reason = "little"  # the solve went to a limit and won too little there for a rerun (GAIN)
    kept = calibration.write_scenario(root, cal, parameters.rows(at.shifts, best_x), reason_text(reason), run_name)
    answers, open_ = None, None
    # while this pass's calls are there. A calibration that carries on after a change may be done with no solve of its own
    if table is not None or by_table or (cal.method.use == "newton" and np.any(best_x)):
        t = time.perf_counter()
        answers = _answers(current, replies, best_x, best_values, lo, hi)
        open_ = leeway(answers, tolerance, fitted, lo, hi)
        say(f"  measured how far the targets hold each shift in {time.perf_counter() - t:.1f} s")
    t = time.perf_counter()
    if best_number == len(rows):  # the last pass ran under these very shifts: it runs on from where it stopped
        ran_on = not current.whole
        current.finish()
    else:  # an earlier pass was nearer: its shifts are the ones kept, and run again from the checkpoint
        rows[-1].note = f"pass {best_number} is kept"
        del project, current
        gc.collect()
        project, ran_on = again(best_x, work / "full" if into is None else Path(into), reason_text(reason)), True
        with within(f"calibration pass {best_number} again"):
            project.finish()
    if ran_on:
        seconds = time.perf_counter() - t
        note = f"run on to the end, the run saved: {seconds:.1f} s"
        rows[best_number - 1].note = "; ".join(n for n in (rows[best_number - 1].note, note) if n)
        say(
            f"{mark('good', f'pass {best_number} is kept')} and run to the end, the run that is saved ({seconds:.1f} s)"
        )
    project._save_state = keep_state
    drawn_after = _drawn(project)
    saved, apart = _apart(at, drawn_after, best_values, left_out)
    if apart:
        say(
            noted(
                f"{len(apart)} of {target.size} target rows are further from the calibrated value in the run saved than "
                f"drawing noise explains, so a step after the models changed what they count: {'; '.join(apart[:3])}",
                "warning",
            )
        )
    thin = _held_by_few(at, answers, left_out)
    loose = [] if open_ is None else _barely_held(at, best_x, open_)
    for line in [*thin, *loose]:
        say(said(f"warning: {line}"))
    remember(reason)
    return Result(
        at,
        best_x,
        np.where(empty, np.nan, before),
        np.where(empty, np.nan, best_values),
        answers,
        rows,
        reason,
        drawn_before,
        drawn_after,
        project,
        kept,
        best_number,
        saved,
        apart,
        left_out,
        thin,
        open_,
        loose,
    )


def _carried(done: Progress) -> list[str]:
    """What a calibration that carries on goes on from."""
    if not done.changed:
        return [f"carries on after pass {done.passes}, which is run once more"]
    return [
        f"changed since: {'; '.join(done.changed)}",
        f"so it starts over, and tries the shifts of pass {done.best} of the calibration before in its second pass",
    ]


def _left_out(at: Plan, current: Pass, replies: Replies | None, say: Callable[[str], None]) -> np.ndarray:
    """The target rows that hold no other back: not used, linked to no shift, or ones no choice can give, which stay
    where they are (their gap would swamp the others'). Those are said."""
    out = ~current.reachable
    for m in at.matched:
        rows = np.flatnonzero(out[m.places])
        if rows.size:
            shown = "; ".join(m.labels[i] for i in rows[:5]) + (f" and {rows.size - 5} more" if rows.size > 5 else "")
            say(
                f"  target {m.name}: {rows.size} of {m.rows.height} rows {'is' if rows.size == 1 else 'are'} left out, "
                f"as no chooser of {', '.join(d.name for d in at.drivers[m.name])} could give "
                f"{'it' if rows.size == 1 else 'them'} (a misspelt name, or a group the data has none of): {shown}"
            )
    if out.all():
        raise DataError(
            f"{at.cal.label}: no target row can be given by a choice of the models the targets follow; check the names "
            f"in the target CSVs"
        )
    out |= ~np.concatenate([used(m.rows) for m in at.matched])
    if replies is not None:
        alone = replies.rows & ~replies.links.any(axis=1) & ~out
        for m in at.matched:
            free = int(alone[m.places].sum())
            if free:
                say(
                    f"  target {m.name}: {free} of {m.rows.height} rows are linked to no shift, so they are only reported"
                )
        out |= alone
    if out.all():
        raise DataError(f"{at.cal.label}: the target rows that are used are ones no choice can give")
    return out


def _apart(
    at: Plan, drawn: dict[str, pl.DataFrame], fitted: np.ndarray, left_out: np.ndarray | None = None
) -> tuple[np.ndarray, list[str]]:
    """(each calibrated value as the run saved drew it, the target rows, the furthest first, where that is off the
    calibrated value by more than the row's tolerance and more than CHANCE standard errors of drawing). A sum's or a
    mean's error is not known, so only shares and counts are judged."""
    values: list[np.ndarray] = []
    apart: list[tuple[float, str]] = []
    for m in at.matched:
        table = against(m.summary, m.target, drawn[m.name], m.rows, expected=fitted[m.places])
        values.append(m.values(drawn[m.name], later=True))
        off = np.abs(values[-1] - fitted[m.places])
        noise = table["noise"].cast(pl.Float64).fill_null(np.inf).to_numpy()
        far = off / m.rows["tolerance"].to_numpy()
        out = np.zeros(far.size, bool) if left_out is None else left_out[m.places]
        for i in np.flatnonzero((far > 1) & (off > CHANCE * noise) & ~out):
            said = f"{m.name} {m.labels[i]} is {values[-1][i]:.4g}, not {fitted[m.places][i]:.4g}"
            apart.append((float(far[i]), said))
    return np.concatenate(values), [said for _, said in sorted(apart, reverse=True)]


def _said(row: Row) -> str:
    inside = f"{row.inside} of {row.rows} target rows inside"
    return (
        f"{mark('strong', f'pass {row.number}:')} {mark('good', inside) if row.inside == row.rows else inside}, "
        f"the furthest gap at {row.furthest:.2f} tolerances {mark('quiet', f'({row.seconds:.1f} s)')}"
    )


# ---------------------------------------------------------------------------- what is written
def write(result: Result, folder: Path) -> Path:
    """runs/<name>/calibration/: shifts.csv, cells.csv, targets.csv, passes.csv, sensitivity.csv, watch/, about.json
    and report.html."""
    at = result.plan
    shown = file_of(result.project, at)
    out = Path(folder) / FOLDER
    out.mkdir(parents=True, exist_ok=True)
    shifts = pl.DataFrame(
        {
            "shift": [s.name for s in at.shifts],
            "value": np.round(result.x, parameters.DECIMALS),
            "lowest": [s.lo for s in at.shifts],
            "highest": [s.hi for s in at.shifts],
            "at_limit": [bool(v <= s.lo + 1e-9 or v >= s.hi - 1e-9) for s, v in zip(at.shifts, result.x)],
            "cells": [len(s.cells) for s in at.shifts],
            "could_be_off": pl.Series(
                [None] * len(at.shifts) if result.open is None else result.open, dtype=pl.Float64
            ),
        }
    )
    shifts.write_csv(out / "shifts.csv")
    cells = pl.DataFrame(
        [
            (
                s.name,
                c.model,
                shown(c),
                c.name,
                c.index,
                c.alt,
                c.value,
                parameters.moved(c, v),
            )
            for s, v in zip(at.shifts, result.x)
            for c in s.cells
        ],
        schema=["shift", "model", "file", "name", "index", "alt", "before", "after"],
        orient="row",
    )
    cells.write_csv(out / "cells.csv")
    calibration.table(at.shifts, shown, at.linked, at.link_shown).write_csv(out / "parameters.csv")
    # the calibrated rows from probabilities, then the rows only reported, as the full runs drew them
    reported = []
    for r in at.reported:
        first = r.values(result.drawn_before.get(r.name))
        reported.append((r, first, r.values(result.drawn_after.get(r.name), first)))
    target = np.concatenate([result.target, *(r.rows["target"].to_numpy() for r, _, _ in reported)])
    tolerance = np.concatenate([result.tolerance, *(r.rows["tolerance"].to_numpy() for r, _, _ in reported)])
    before = np.concatenate([result.before, *(b for _, b, _ in reported)])
    after = np.concatenate([result.after, *(a for _, _, a in reported)])
    every: list[Matched | Reported] = [*at.matched, *at.reported]
    targets = pl.DataFrame(
        {
            "summary": [m.name for m in every for _ in m.labels],
            "row": [label for m in every for label in m.labels],
            "objective": [  # a row left out is only reported
                *(~(np.zeros(result.target.size, bool) if result.left_out is None else result.left_out)).tolist(),
                *(False for r in at.reported for _ in r.labels),
            ],
            "loss": [m.loss if isinstance(m, Matched) else "" for m in every for _ in m.labels],
            "target": target,
            "tolerance": tolerance,
            "count": pl.concat([own_count(m) for m in every]) if every else pl.Series(dtype=pl.Float64),
            "n": pl.concat([_sample(m.rows) for m in every]) if every else pl.Series(dtype=pl.Float64),
            "before": before,
            "after": after,
            "gap_before": before - target,
            "gap_after": after - target,
            "inside": np.abs(after - target) <= tolerance,
            "saved_run": np.concatenate(
                [result.after if result.saved is None else result.saved, after[result.after.size :]]
            ),
        }
    )
    extra = [_row_extra(m.rows) for m in every]
    targets = targets.with_columns(pl.concat(extra)) if extra else targets
    targets.write_csv(out / "targets.csv")
    (out / ABOUT).write_text(json.dumps(_about(result, every), indent=1), encoding="utf-8")
    passes = _write_passes(result.passes, out)
    if result.table is not None:
        sensitivity = (
            targets.head(result.target.size)  # every calibrated target's row, a row left out too
            .select("summary", "row")
            .with_columns(pl.Series(s.name, result.table[:, j]) for j, s in enumerate(at.shifts))
        )
        sensitivity.write_csv(out / "sensitivity.csv")
    watched = {}
    for name, s in at.watched.items():
        was, now = result.drawn_before.get(name), result.drawn_after.get(name)
        if was is None or now is None:
            continue
        groups = key_columns(s, was, now)
        numbers = [c for c in now.columns if now[c].dtype.is_numeric() and c in was.columns and c not in groups]
        both = (
            was.select(*groups, *(pl.col(c).alias(f"{c}_before") for c in numbers)).join(
                now.select(*groups, *(pl.col(c).alias(f"{c}_after") for c in numbers)),
                on=groups,
                how="full",
                coalesce=True,
                nulls_equal=True,
            )
            if groups
            else pl.concat(
                [
                    was.select(pl.col(c).alias(f"{c}_before") for c in numbers),
                    now.select(pl.col(c).alias(f"{c}_after") for c in numbers),
                ],
                how="horizontal",
            )
        )
        (out / "watch").mkdir(exist_ok=True)
        both.write_csv(out / "watch" / f"{name}.csv")
        watched[name] = both
    (out / "report.html").write_text(page(result, shifts, cells, targets, passes, watched), encoding="utf-8")
    return out


def _write_passes(rows: Sequence[Row], out: Path) -> pl.DataFrame:
    """passes.csv in a calibration's folder. It is written again after each pass, for a program that follows the run."""
    table = pl.DataFrame(
        {
            "pass": [r.number for r in rows],
            "rows_inside": [r.inside for r in rows],
            "target_rows": [r.rows for r in rows],
            "furthest_gap_in_tolerances": [r.furthest for r in rows],
            "run_seconds": [round(r.seconds, 1) for r in rows],
            "solve_model_calls": [r.solve_calls for r in rows],
            "solve_seconds": [round(r.solve_seconds, 1) for r in rows],
            "note": [r.note for r in rows],
        }
    )
    out.mkdir(parents=True, exist_ok=True)
    (out / "passes.csv").write_bytes(table.write_csv().encode())  # whole, as another program may be reading it
    return table


def _sample(rows: pl.DataFrame) -> pl.Series:
    """The observations behind each target row, from its CSV's `n` column; none where it gives no number."""
    if "n" not in rows.columns:
        return pl.Series([None] * rows.height, dtype=pl.Float64)
    return rows["n"].cast(pl.Float64, strict=False)


def own_count(m: Matched | Reported) -> pl.Series:
    """The observations of each target row itself: of a share, those of its `n` that are in the row; else all of `n`."""
    if "n" in m.rows.columns and COUNT in m.rows.columns and COUNT not in m.target.groups(m.summary, m.rows.columns):
        return m.rows[COUNT].cast(pl.Float64, strict=False)
    return _sample(m.rows)


def _about(result: Result, targets: Sequence[Matched | Reported]) -> dict:
    """What no CSV of the folder says, for a program that shows the calibration (`choicegraph ui`): how it ended, and
    what each target counts (`counts`), its keys in the order of targets.csv."""
    cal = result.plan.cal
    return {
        "name": cal.name,
        "description": cal.description,
        "method": cal.method.shown,
        "reason": reason_text(result.reason),
        "kept": result.kept,
        "kept_aside": _kept_aside(cal.survey),
        "scenario": result.scenario is not None,
        "notes": result.plan.notes,
        "apart": result.apart,
        "few": result.few,
        "loose": result.loose,
        "targets": [counts(m) for m in targets],
    }


def _kept_aside(survey: "calibration.Survey | None") -> float | None:
    """The share of the survey's homes that no target of this calibration saw."""
    return None if survey is None else ProjectDecl.load(survey.project).keep_aside


def counts(m: "Matched | Reported") -> dict:
    """What a target counts: its summary's table and groups, and the key of each of its rows."""
    return {
        "name": m.name,
        "package": m.package,
        "from": m.summary.table,
        "by": (by := m.target.groups(m.summary, m.rows.columns)),
        "bins": m.summary.value if m.summary.kind == "bins" else None,
        "value": m.target.column(m.summary),
        "source": m.target.source,
        "warn": m.target.warn,
        "keys": [[_key(v) for v in r] for r in m.rows.select(by).iter_rows()] if by else [[]],
    }


def _key(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) and not value.is_integer() else str(value).removesuffix(".0")


def _row_extra(rows: pl.DataFrame) -> pl.DataFrame:
    """Of each target row: the tolerance as asked, its sampling error, and whether it is used."""
    none = pl.lit(None, dtype=pl.Float64)
    return rows.select(
        asked=pl.col("asked" if "asked" in rows.columns else "tolerance"),
        error=pl.col("error") if "error" in rows.columns else none,
        use=pl.Series(["yes" if u else "no" for u in used(rows)], dtype=pl.String),
    )


def file_of(project: "Project", at: Plan) -> Callable[[Cell], str]:
    """The file that gives a cell its value, as cells.csv names it: project.yaml or the CSV of changed rows its
    `coefficients:` names, for a cell that gives, else the model's coefficients file."""
    given = fitted_values.given(project)

    def shown(cell: Cell) -> str:
        path = at.files[cell.model]
        by, _ = given.get(path, {}).get(
            coefficient_rows.row(cell.name, fitted_values.joined(cell.index, cell.alt)), (None, "")
        )
        return fitted_values.Edits(project.decl).shown(path if by is None else by.file.resolve())

    return shown


# ---------------------------------------------------------------------------- accept
def killed_trial(root: Path, name: str, run_folder: Path) -> str:
    """What to say when calibration `name` has not finished: it is still running, or it was killed (kill -9). Its last
    result waits in runs/NAME.before, and scenarios/NAME.yaml is a trial of one of its passes, or not there. "" when
    neither."""
    aside = runs.beside(Path(run_folder)) / runs.CALIBRATION / runs.SCENARIO_BEFORE
    if not aside.is_dir():
        return ""
    try:
        meta = runs.read(Path(run_folder))
    except (SpecError, OSError, ValueError):
        meta = {}
    if runs.going(meta):
        return f"calibration {name} is still running (process {meta['pid']}); wait for it to finish"
    return (
        f"calibration {name} was stopped before it finished, so scenarios/{name}.yaml is not its last result (it is "
        f"a trial of one of its passes, or not there); the last result waits in {aside.parent.parent}. Run "
        f"`choicegraph calibrate {name}` again (it puts the last result's scenario back first)"
    )


def _read_cells(path: Path) -> pl.DataFrame:
    """cells.csv of a calibration, with "" for no index and no alternative."""
    text = {"index": pl.String, "alt": pl.String, "name": pl.String, "model": pl.String}
    return pl.read_csv(path, schema_overrides=text).with_columns(pl.col("index", "alt").fill_null(""))


def accept(decl, cal: Calibration, run_folder: Path) -> list[str]:
    """Make the cells a calibration moved the project's own (`accepting`), and take its scenario away. Returns what was
    done, a line each."""
    with change_log.written(decl.root, change_log.CALIBRATED, cal.name):
        return accepting(decl, cal, run_folder).write()


def accepting(decl, cal: Calibration, run_folder: Path) -> fitted_values.Accepting:
    """What makes the cells a calibration moved the project's own, with nothing written yet. A cell of a CSV in the
    project's folder is written there. A cell of an installed extension's CSV, or of a project this one extends, goes
    to a CSV of changed rows that project.yaml's `coefficients:` names (core.settings.coefficient_rows), and so does a cell
    those rows give already. The cells are read from the run's calibration/cells.csv; a cell whose value is no longer
    the one the calibration started from is refused."""

    said = f"calibrate {cal.name} --accept"
    killed = killed_trial(decl.root, cal.name, run_folder)
    if killed:
        raise SpecError(f"{said}: {killed}")
    cells_file = Path(run_folder) / FOLDER / "cells.csv"
    before = runs.beside(Path(run_folder))
    if not cells_file.is_file() and (before / FOLDER / "cells.csv").is_file():
        cells_file = before / FOLDER / "cells.csv"  # a run of the scenario that stopped: the calibration waits there
    if not cells_file.is_file():
        raise SpecError(f"{said}: {run_folder} has no {FOLDER}/cells.csv; run `choicegraph calibrate {cal.name}` first")
    held = calibration.scenario(decl.root, cal.name)
    if not held.there:
        raise SpecError(
            f"{said}: the project has no scenarios/{cal.name}.yaml written by the "
            f"calibration: its shifts were accepted already, or it moved nothing"
        )
    made_by, run_name = calibration.run_of(held.path), Path(run_folder).name
    if made_by != run_name:
        again = "" if made_by == cal.name else f" --name {made_by}"
        raise SpecError(
            f"{said}: scenarios/{cal.name}.yaml holds the shifts of the run {made_by}, not of "
            f"{run_name}; accept that one (`choicegraph calibrate {cal.name} --accept{again}`), or calibrate again"
        )
    cells = _read_cells(cells_file)
    cells, lines = held.now(cells, said, "calibration")
    light = Project(decl, None, build=False)
    steps = _movable(light)
    for name in cells["model"].unique(maintain_order=True):
        if name not in steps:
            raise SpecError(f"{said}: the run has no model {name} any more")
    packages = {name: pkg.name for name, (pkg, _) in steps.items()}
    unlike = (
        f"{said}: {{cell}} is {{now}} now, not the {{value}} the calibration started from; run the calibration again"
    )
    fitted_values.check(light, packages, cells, "before", unlike)
    edits = fitted_values.Edits(decl, lines=lines)
    edits.cells(light, cells, steps)
    edits.let_go(held)

    def right() -> None:
        now = Project(ProjectDecl.load(decl.root, flow=decl.flow), build=False)
        fitted_values.check(now, packages, cells, "after", f"{said}: {fitted_values.NOT_THERE}")

    return fitted_values.Accepting(edits, held, right, "the project itself is calibrated now")


def standing(decl, name: str, run_folder: Path) -> tuple[str, str]:
    """Where the shifts of calibration `name`, saved in run_folder, stand now, and the run that says so. "kept": they are
    the project's scenario, which --accept takes. "replaced": the scenario holds those of another run. "accepted": the
    project's coefficients have the calibrated values. "dropped": neither the scenario nor the project has them."""
    held = calibration.scenario(decl.root, name)
    run = Path(run_folder).name
    if held.there:
        made_by = calibration.run_of(held.path) or ""
        return ("kept" if made_by == run else "replaced"), made_by
    cells = _read_cells(Path(run_folder) / FOLDER / "cells.csv")
    light = Project(decl, None, build=False)
    packages = {name: pkg.name for name, (pkg, _) in _movable(light).items()}
    if not set(cells["model"]) <= set(packages):
        return "dropped", run
    try:
        fitted_values.check(light, packages, cells, "after", "{cell} is {now}, not {value}")
    except SpecError:
        return "dropped", run
    return "accepted", run


class Previous:
    """The result of a calibration's last run, kept while it runs again, so that it is put back when the new run is
    stopped (Ctrl-C) or fails, and no pass's scenario is left in its place. Its saved run is set aside as every run's
    is (runs.prepare: runs/NAME.before, which also refuses a run of the name that is still going), and its scenario
    goes beside it, in calibration/scenario_before of that folder. Unlike a run's, the calibration puts both back
    whenever it does not finish, and deletes them when it does. A calibration killed outright (kill -9) leaves them
    there: the next calibration of the name puts the scenario back before it starts."""

    def __init__(self, root: Path, name: str, replaced: "runs.Replaced | None"):
        self.root, self.name, self.replaced = Path(root), name, replaced
        self.files: dict[str, bytes] = {}  # the scenario's files, when there is no run to keep them beside
        self.recovered = False  # whether a calibration that was killed left a result aside, which was put back first

    @property
    def kept(self) -> bool:
        """Whether there was a last result to keep."""
        return self.replaced is not None or bool(self.files)

    @property
    def _aside(self) -> Path | None:
        return None if self.replaced is None else self.replaced.kept / runs.CALIBRATION / runs.SCENARIO_BEFORE

    @classmethod
    def keep(cls, root: Path, name: str, saved) -> "Previous":
        """Take over the run that `saved` (a start_run.Saved that has begun) set aside, and keep the scenario."""
        out = cls(root, name, saved.replaced)
        saved.replaced = None  # the calibration settles it, not the run
        aside, held = out._aside, calibration.scenario(root, name)
        if aside is not None and aside.is_dir():  # left by a calibration that was killed: its scenario is the last
            out.recovered = True
            out._put_scenario_back({f.name: f.read_bytes() for f in aside.iterdir()})
            shutil.rmtree(aside)
        if not held.there:
            return out
        there = held.path.parent
        files = [held.path.name, *(str(f) for f in held.files().values() if (there / str(f)).is_file())]
        if aside is None:
            out.files = {f: (there / f).read_bytes() for f in files}
            return out
        aside.mkdir(parents=True)
        for file in files:
            shutil.copy2(there / file, aside / file)
        return out

    def _put_scenario_back(self, files: dict[str, bytes]) -> None:
        calibration.scenario(self.root, self.name).clear()
        there = calibration.scenario(self.root, self.name).path.parent
        for file, body in files.items():
            there.mkdir(parents=True, exist_ok=True)
            (there / file).write_bytes(body)

    def restore(self) -> None:
        """Put the last result back in place of what this run left."""
        aside = self._aside
        if aside is not None and aside.is_dir():
            self._put_scenario_back({f.name: f.read_bytes() for f in aside.iterdir()})
            shutil.rmtree(aside)
        else:
            self._put_scenario_back(self.files)
        if self.replaced is not None and self.replaced.kept.is_dir():
            progress.carry_over(self.replaced.folder, self.replaced.kept)
            self.replaced.put_back()
        self.replaced = None

    def drop(self) -> None:
        """This run finished: the last result is not needed."""
        if self.replaced is not None and self.replaced.kept.is_dir():
            self.replaced.delete()
        self.replaced = None


@dataclass
class Stopped:
    """What `calibrate NAME --resume` would carry on, for a program that offers it."""

    passes: int  # done
    limit: int  # allowed, those included
    when: str  # of its last pass
    reason: str | None  # why it ended (solve.reason_text); None: it was stopped
    best: Row
    refused: str | None = None  # why it cannot be carried on
    changed: list[str] = field(default_factory=list)  # since: it then starts over, from the best pass's shifts


def stopped(decl, name: str, run_folder: Path) -> Stopped | None:
    """How far the calibration of a run's folder came, when it was stopped or can go on, and whether --resume would
    take it; None: there is none, or it is done. No data is read: a survey's targets are the ones it gave last."""
    done = Progress.read(run_folder)
    if done is None or done.reason not in progress.GOES_ON:
        return None
    cal = calibration.read(decl.chain, name)
    out = Stopped(done.passes, cal.passes, done.when, done.reason, done.lines(Row)[done.best - 1])
    try:
        options = done.asked["options"]
        last = as_last(decl, cal)
        if last is None:
            raise SpecError(f"{cal.label}: its survey has still to give the targets as they are asked for now")
        at = plan(Project(decl, None, options, build=False), last)
        out.changed = done.check(at, options, max(cal.passes, done.passes + 1)).changed
    except (SpecError, DataError, KeyError, ValueError) as exc:
        out.refused = str(exc.args[0] if exc.args else exc)
    return out
