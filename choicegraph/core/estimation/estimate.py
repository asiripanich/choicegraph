"""`choicegraph estimate NAME`: the coefficients that make what a survey's people chose most likely.

Which numbers are fitted is `parameters:` (core.settings.parameters) of the estimation's file, or, for a model that has no entry
there, `<spec>.parameters.yaml` beside its spec, as `choicegraph import activitysim` writes it:

    parameters:
      - rows: {tour_mode_choice: "asc[*/bus]"}    # the cells of the coefficients file that are fitted
        group: index                              # one number for each value of the index
        name: asc_bus
      - rows: {tour_mode_choice: b_cost}
        keep_sign: true
    fixed: {tour_mode_choice: ["asc[*/walk]"]}    # cells that stay as they are, whatever parameters: says

The cells of a group get one value (a tie). A cell belongs to a coefficients file and not to a model, so models that read
one file, or that one entry names together, are fitted together, their likelihoods added up (`Plan.together`).

The weights of a zone's size are fitted by their logs. Only their ratios say much, so one of each size term is held as
the unit the others are told in (`_units`); a weight of 0 stays 0. A nest's scale is fitted between 0 and the scale of
the nest around its own.

A number the survey cannot tell is held at its value and the report names it and why. Which are held is settled at the
values the fit starts from, and those that told nothing there are judged again where it ends: the values of time of a cost
that starts at 0 change no one's choice. If some can be told by then, the fit goes on with them. The bundles are fitted
by core.estimation.fit.

Models are fitted in the order of `models:`. One that reads the logsum of another (a destination reads tour mode's) must
come after it, and its bundle is written once the other is fitted, with the new values in its logsum (`Plan.wrong`,
estimation_file.run). When a fit does not settle, the models that read it are not fitted.

`finish` writes

    runs/<name>/estimation/report.md, estimates.csv, cells.csv, covariance.csv, fit.json
    scenarios/<name>_estimated.yaml and a CSV of the changed rows for each model

so the project is run with the new values as any scenario is, and `accept` makes them the project's own, with
covariance.csv, which a study draws them from (core.settings.covariance), beside the estimation's file.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from collections.abc import Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ..._yaml import read_spec_yaml, read_yaml
from ...engine import ALT_COLUMN, SAMPLE_KEY, CompiledModel
from ...errors import ChoicegraphError, SpecError
from ...machine.files import write_whole
from ...spec_expressions import is_constant_name
from ...via_zone_logsums import VIA_KEY
from ..choices.entity_choice import EntityChoice
from ..choices.models import own_file
from ..editing import change_log
from ..packages.extensions import package_roots
from ..project import Project
from ..reporting.colour import mark
from ..reporting.text_format import note
from ..settings import covariance, parameters, scenarios
from ..settings.fitted_values import ESTIMATE_MARK, NOT_THERE, Accepting, Edits, Held, check, table_of
from ..settings.project_settings import ProjectDecl
from ..steps.package_files import step_names
from ..steps.steps import ModelStep, StepDecl
from . import specifications
from .estimation_data import Bundle
from .fit import LEAST_SCALE, Choosers, Data, Fitted, ScaleOrder, Support, dependent, evaluate, fit
from .fit_destinations import open_data

if TYPE_CHECKING:
    from ..packages.declarations import PackageDecl
    from .estimation_file import Listed, Survey

SIDECAR = ".parameters.yaml"  # beside a spec: the parameters: and fixed: of its coefficients file
NO_LIMIT = (-math.inf, math.inf)  # move: of an entry that gives none: a limit nobody wrote stops no estimate
MIN_CHOOSERS = 10
FIT = "fit.json"
LIKELIHOOD = "likelihood.parquet"  # beside the bundle of a model: how likely the fit makes each chooser's choice
# why a number is held
UNREAD = "no chooser of the survey reads it"
INSIDE = "inside a term, not multiplying one"
UNIT = "the unit of its size: the other weights are relative to it"
ZERO = "0 in its size, which leaves its column out"
MIXED = "the weight of a size and something else too"
NOTHING = "changes no one's choice"
TOO_FEW = "too few choices tell"
TOGETHER = "only moves together with others"
NOT_FITTED = "its model was not fitted"
# what to know of one that is fitted
BEYOND = "the choices want it on the other side of 0, which keep_sign: or bounds: does not let it reach"
# what a number is, besides one that multiplies a term
SIZE, NEST = "size", "nest"
LEAST_WEIGHT = 1e-3  # of what it starts from: a weight of a size that falls to this goes to 0
TOO_LARGE = (
    "a thousand times where it started, the furthest it goes: start it higher, or hold another weight of its size in "
    "fixed: if the one that is the unit now adds next to nothing"
)


# ---------------------------------------------------------------- what is fitted
@dataclass
class Plan:
    """The numbers an estimation fits, and in which models."""

    groups: list[parameters.Group]
    home: dict[str, str]  # a listed model -> the first listed one that reads the same coefficients file
    source: dict[str, str]  # the first of a file's models -> the file its parameters come from
    missing: list[str] = field(default_factory=list)  # models with no parameters
    notes: list[str] = field(default_factory=list)
    only_here: dict[str, list[str]] = field(default_factory=dict)  # model -> what only the specification has, as fitted
    idle: list[str] = field(default_factory=list)  # why nothing is fitted of a model that has parameters (in notes too)
    # a listed model -> what is inside the logsums it reads, as (the first listed model of a file, a coefficient's name)
    logsums: dict[str, set[tuple[str, str]]] = field(default_factory=dict)

    def needs(self, model: str) -> list[str]:
        """The listed models whose fitted values are inside a logsum that this one reads."""
        fitted = {(c.model, c.name) for g in self.groups for c in g.cells}
        read = {home for home, _ in self.logsums.get(model, set()) & fitted}
        return [m for m, h in self.home.items() if h in read and m == h]

    def wrong(self) -> str | None:
        """Why the models cannot be fitted in the order they are listed, None when they can."""
        lots = [models for models, _ in self.together()]
        of = {m: i for i, models in enumerate(lots) for m in models}
        waits = [{of[n]: (m, n) for m in models for n in self.needs(m)} for models in lots]
        for i, for_ in enumerate(waits):
            if i in for_:
                m, n = for_[i]
                return (
                    f"{m} reads a logsum made with coefficients of {n} that are fitted in the same step as its own, because "
                    f"they share a coefficients file or an entry of parameters: names both; keep one of them at its "
                    f"values with fixed:, or estimate them one after the other in two estimations"
                )
        order: list[int] = []
        while left := [i for i in range(len(lots)) if i not in order]:
            ready = [i for i in left if set(waits[i]) <= set(order)]
            if not ready:
                those = [m for i in left for m in lots[i]]
                return f"{', '.join(those)} read each other's logsums, so none can be fitted first: estimate them apart"
            order.append(ready[0])
        too_soon = [pair for i, for_ in enumerate(waits) for n, pair in for_.items() if n > i]
        if not too_soon:
            return None
        m, n = too_soon[0]
        return (
            f"{m} reads the logsum of {n}, so {n} must be fitted first, and models are fitted in the order they are "
            f"listed; list them as {', '.join(x for i in order for x in lots[i])}"
        )

    def together(self) -> list[tuple[list[str], list[parameters.Group]]]:
        """(models, their groups), each lot fitted by itself: models of one file, or that share a group. In the order
        of the first model of each."""
        lot = {h: h for h in dict.fromkeys(self.home.values())}
        for g in self.groups:
            names = [lot[c.model] for c in g.cells]
            for h in lot:
                if lot[h] in names:
                    lot[h] = names[0]
        out = []
        for first in dict.fromkeys(lot.values()):
            groups = [g for g in self.groups if lot[g.cells[0].model] == first]
            if groups:
                out.append(([m for m, h in self.home.items() if lot[h] == first], groups))
        return out


def plan(found: Survey, project: Project) -> Plan:
    """Pick what the estimation fits from the coefficients of its models, without data."""
    est = found.estimation
    homes: dict[Any, str] = {}
    home: dict[str, str] = {}
    tables: dict[str, pl.DataFrame] = {}
    for one in found.models:
        file = _file_of(project.declarations.packages[one.package], one.step)
        if file is None:
            continue  # the model has no coefficients file
        home[one.model] = homes.setdefault((one.package, file), one.model)
        if home[one.model] == one.model:
            table = table_of(project, project._compiled(one.step)[1])
            assert table is not None  # it has a file
            tables[one.model] = table[0]
    logsums = {}
    for one in found.models:
        package = project.declarations.packages[one.package]
        read = _inside_logsums(project._compiled(one.step)[1], package, project)
        logsums[one.model] = {(homes[one.package, file], name) for file, name in read if (one.package, file) in homes}
    lots = [[_at_home(e, home) for e in est.parameters]]  # a list for each file: two files may use one name
    named = {m for e in lots[0] for m in e.rows}
    out = Plan([], home, {m: est.label for m in tables if m in named}, logsums=logsums)
    fixed: list[tuple[str, parameters.Pattern, str]] = []  # (the first model of a file, a pattern, where it stands)
    for m, patterns in est.fixed.items():
        where = f"{est.label}: fixed.{m}"
        if m not in home:
            raise SpecError(f"{where}: the model has no coefficients file")
        fixed += [(home[m], p, where) for p in patterns]
    for m in tables:
        if m in named:
            continue
        beside = _beside(project, [one for one in found.models if home.get(one.model) == m])
        if beside is None:
            out.missing += [k for k, h in home.items() if h == m]
            continue
        path, entries, kept = beside
        out.source[m] = str(path)
        lots.append(entries)
        fixed += [(m, p, f"{path.name}: fixed.{m}") for p in kept]
    every = {m: parameters.Cells(m, table) for m, table in tables.items()}
    lots, fixed = specifications.there(lots, fixed, every, lambda: _other_ways(found, home))
    if found.plain is not None:
        before = _cells_of(found.plain, found, home)
        told = {m: cells for m, cells in every.items() if m not in out.missing}
        out.only_here = specifications.only_here(lots, fixed, told, before)
        lots.append(specifications.each_by_itself(out.only_here))
        out.notes += _different(told, before, out.only_here)
    stay = {cell for m, pattern, where in fixed for cell in every[m].pick(pattern, where)}
    for lot in lots:
        groups, notes = parameters.groups(tuple(lot), tables, stay)
        out.groups += groups
        out.notes += [*notes, *_ties(groups)]
    entries = [e for lot in lots for e in lot]
    picks = [(m, p) for e in entries if "index" not in e.group for m, ps in e.rows.items() for p in ps]
    out.notes += _stars([*picks, *((m, p) for m, p, _ in fixed)], every)
    fitted = {c.model for g in out.groups for c in g.cells}
    for m in tables:
        if m in fitted or m in out.missing:
            continue
        models, from_ = " and ".join(k for k, h in home.items() if h == m), Path(out.source[m]).name
        out.idle.append(
            f"{models}: nothing to fit: fixed: holds every cell that parameters: in {from_} names"
            if any(m in e.rows for e in entries)
            else f"{models}: nothing to fit: {from_} has no parameters:; name what to fit under parameters: in "
            f"estimation.yaml, which is then read instead of it"
        )
    out.notes += out.idle
    out.notes += [
        f"{m.model} has no coefficients to fit; only its bundle is written" for m in found.models if m.model not in home
    ]
    others = _other_readers(found)
    out.notes += [
        f"{', '.join(others[f])} (not in this estimation) shares the coefficients file of {m}: new values change it too"
        for f, m in homes.items()
        if f in others and m in fitted
    ]
    out.notes += [
        f"{p}.{m.model} goes by the name of {m.package}.{m.model}: new values are given by that name, so they change it too"
        for m in found.models
        if home.get(m.model) in fitted
        for p in _namesakes(found.project, m)
    ]
    return out


def _different(
    now: dict[str, parameters.Cells], before: dict[str, parameters.Cells], new: dict[str, list[str]]
) -> list[str]:
    """What to know of the coefficients of a specification beside those of the project's model."""
    out = []
    for m, cells in now.items():
        if m in before and (gone := [n for n in dict.fromkeys(c.name for c in before[m].all) if n not in cells.names]):
            out.append(f"{m} has no {_few(gone)} in this specification")
        if m in new:
            out.append(f"{m}: {_few(new[m])}: only in this specification, so fitted, each by itself")
    return out


def _few(names: list[str], most: int = 4) -> str:
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def _other_ways(found: Survey, home: dict[str, str]) -> list[Mapping[str, parameters.Cells]]:
    """The coefficients of the listed models in every other way that the estimation has of writing them: the project's own
    and those of its specifications that load."""
    est, plain = found.estimation, found.plain or found.decl
    out: list[Mapping[str, parameters.Cells]] = [] if found.plain is None else [_cells_of(plain, found, home)]
    for name in specifications.names(est):
        if found.specification is None or name != found.specification.name:
            with suppress(ChoicegraphError, OSError):
                out.append(_cells_of(specifications.read(est, name).over(plain), found, home))
    return out


def _cells_of(decl: ProjectDecl, found: Survey, home: dict[str, str]) -> dict[str, parameters.Cells]:
    """The coefficients of each file that the listed models read in a survey project, by the first of its models."""
    project, out = Project(decl, build=False), {}
    for one in found.models:
        if home.get(one.model) != one.model:
            continue
        table = table_of(project, project._compiled(project._step(f"{one.package}.{one.model}")[1])[1])  # type: ignore[arg-type]
        if table is not None:
            out[one.model] = parameters.Cells(one.model, table[0])
    return out


def _ties(groups: list[parameters.Group]) -> list[str]:
    """A note for each entry that gives one value to cells whose values differ. Raises when keep_sign: cannot hold."""
    differ: dict[str, list[tuple[parameters.Group, float, float]]] = {}
    for g in groups:
        low, high = min(c.value for c in g.cells), max(c.value for c in g.cells)
        if low == high or g.entry is None:
            continue
        if g.entry.keep_sign and low < 0 < high:
            raise SpecError(
                f"{g.entry.where}: keep_sign: {g.name} is one value for cells of both signs ({low:g} to {high:g}); "
                f"group: each gives every cell its own, or write an entry for each sign"
            )
        differ.setdefault(g.entry.where, []).append((g, low, high))
    return [
        f"{where}: {g.name} gives one value to {len(g.cells)} cells that differ now ({low:g} to {high:g})"
        + (f", and so do {len(more)} more of its groups" if more else "")
        + "; group: each fits each by itself"
        for where, ((g, low, high), *more) in differ.items()
    ]


def _stars(picks: Iterable[tuple[str, parameters.Pattern]], every: dict[str, parameters.Cells]) -> list[str]:
    """A note for each pattern that is a cell's own name, with the CSV's `*` key in it, and picks other cells too."""
    written = {m: {c.written for c in cells.all} for m, cells in every.items()}
    out = []
    for m, pattern in dict.fromkeys(picks):
        if pattern.regex or "*" not in pattern.text or pattern.text not in written[m]:
            continue
        more = [c.written for c in every[m].pick(pattern, m) if c.written != pattern.text]
        if more:
            out.append(
                f"{pattern.text!r} also picks {', '.join(more[:3])}"
                + (f" and {len(more) - 3} more" if len(more) > 3 else "")
                + f"; write {pattern.text.replace('*', '[*]')} for the * row alone"
            )
    return out


def _file_of(package: PackageDecl, step: ModelStep) -> Path | None:
    """A step's coefficients file, by its path in the package."""
    model = step.load()
    spec = model.spec if isinstance(model, EntityChoice) else model
    return package.relative(own_file(spec)) if getattr(spec, "coefficients", None) else None


def _inside_logsums(compiled: CompiledModel, package: PackageDecl, project: Project) -> set[tuple[Path, str]]:
    """(coefficients file, name) of every value in the logsums a model reads, and in the logsums those read."""
    out: set[tuple[Path, str]] = set()
    if not isinstance(compiled, CompiledModel):  # a joint model, of several
        return out.union(*(_inside_logsums(part, package, project) for part in compiled.models()))
    for name, sub in compiled.submodels.items():
        if name == SAMPLE_KEY:
            continue
        if sub.spec.coefficients:
            file = package.relative(project._own_file(sub.spec.coefficients))
            out |= {(file, n) for n in sub.spec.parameter_names()}
        out |= _inside_logsums(sub, package, project)
    return out


def read_early(plan: Plan, found: Survey, project: Project, steps: Iterable[StepDecl]) -> list[str]:
    """What to know of the steps that run before the bundles and use coefficients that are fitted: they use the
    project's values."""
    fitted = {c.model for g in plan.groups for c in g.cells}
    files: dict[Path, str] = {}
    for m in found.models:
        package = project.declarations.packages[m.package]
        if m.model in fitted and (file := _file_of(package, m.step)) is not None:
            if (path := package.changed.get(file) or package.find(file)) is not None:
                files[path.resolve()] = m.model
    out = []
    for step in steps:
        models = [step]
        for name in _steps_named(step.options.get("with")):  # disaggregate accessibility: logsums of other steps
            models += [s for p in project.declarations.packages.values() for s in p.models if s.label == name]
        read = [files[f] for s in models if isinstance(s, ModelStep) for f in s.files(project._models) if f in files]
        if read:
            out.append(
                f"{step.label} runs before the fits, so what it makes has the project's values of "
                f"{', '.join(dict.fromkeys(read))} and not the fitted ones"
            )
    return out


def _steps_named(settings: Any) -> list[str]:
    """Every `step: <name>` in a step's settings."""
    if isinstance(settings, dict):
        mine = [settings["step"]] if isinstance(settings.get("step"), str) else []
        return mine + [n for v in settings.values() for n in _steps_named(v)]
    return [n for v in settings for n in _steps_named(v)] if isinstance(settings, list) else []


def _other_readers(found: Survey) -> dict[Any, list[str]]:
    """(package, coefficients file) -> the steps of our project that read it and are not in the estimation."""
    mine = {(m.package, m.model) for m in found.models}
    out: dict[Any, list[str]] = {}
    for name in {m.package for m in found.models}:
        package = found.project.load_package(name)
        for step in package.models:
            if (name, step.label) not in mine and (file := _file_of(package, step)) is not None:
                out.setdefault((name, file), []).append(step.label)
    return out


def _namesakes(project: ProjectDecl, m: Listed) -> list[str]:
    """The other packages of our project with a model of this name."""
    return [
        p
        for p in project.packages
        if p != m.package
        and m.model in step_names(p, package_roots(project.folders, p)).listed
        and any(s.label == m.model for s in project.load_package(p).models)
    ]


def _at_home(entry: parameters.Parameter, home: dict[str, str]) -> parameters.Parameter:
    """The entry with its cells under the first listed model of their file."""
    rows: dict[str, tuple[parameters.Pattern, ...]] = {}
    for model, patterns in entry.rows.items():
        if model not in home:
            raise SpecError(f"{entry.where}: rows.{model}: the model has no coefficients file")
        rows[home[model]] = (*rows.get(home[model], ()), *patterns)
    return parameters.Parameter(
        rows, entry.group, entry.lo, entry.hi, entry.bounds, entry.keep_sign, entry.name, entry.where, entry.extra
    )


def _beside(project: Project, readers: list[Listed]):
    """(file, entries, fixed patterns) of the parameters file beside the spec of a model of `readers`, which read one
    coefficients file; the cells go under the first of them. None without one."""
    there: dict[Path, tuple[Listed, Path]] = {}
    for m in readers:
        package = project.declarations.packages[m.package]
        spec = package.relative(m.step.target)
        if (path := package.find(spec.with_name(spec.stem + SIDECAR))) is not None:
            there.setdefault(path, (m, spec))
    if not there:
        return None
    if len(there) > 1:
        raise SpecError(
            f"{' and '.join(map(str, there))} are both of the coefficients file that "
            f"{' and '.join(m.model for m in readers)} read; keep one of them, or say what to fit under parameters: in "
            f"estimation.yaml"
        )
    path, (m, spec) = there.popitem()
    raw = read_yaml(path)
    where = path.name
    if not isinstance(raw, dict) or not set(raw) <= {"parameters", "fixed"}:
        raise SpecError(f"{path}: holds parameters: and fixed:, as an estimation does")
    entries = (
        parameters.parse(raw["parameters"], f"{where}: parameters", move=NO_LIMIT) if raw.get("parameters") else ()
    )
    fixed = fixed_patterns(raw.get("fixed"), where)
    for name in {n for e in entries for n in e.rows} | set(fixed):
        if name not in (spec.stem, m.model):
            raise SpecError(f"{path}: it is {spec.stem}'s, and names {name}; say that in estimation.yaml")
    home = dict.fromkeys((spec.stem, m.model), readers[0].model)
    return path, [_at_home(e, home) for e in entries], tuple(p for ps in fixed.values() for p in ps)


def fixed_patterns(raw: Any, where: str) -> dict[str, tuple[parameters.Pattern, ...]]:
    """`fixed:` of a file: a model -> the row patterns of the cells that stay."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(
            f'{where}: fixed: gives a model its row patterns, such as {{tour_mode_choice: ["asc[*/walk]"]}}'
        )
    return parameters.row_patterns(raw, f"{where}: fixed")


def need_parameters(found: Survey) -> None:
    """Raises when a model of the estimation has nothing to fit, or cannot be fitted in its place."""
    at, label = found.plan, found.estimation.label
    if at is None:
        return
    if at.missing:
        name = at.missing[0]
        raise SpecError(
            f"{label}: nothing says which coefficients of {', '.join(at.missing)} to fit; add parameters:, with "
            f'- {{rows: {{{name}: "*"}}, group: each}} to fit every one that the survey can tell and hold the rest, or '
            f"with some of them, such as - {{rows: {{{name}: b_cost}}}}; a <spec>{SIDECAR} beside the spec is read too. "
            f"--bundle-only writes the bundles without it"
        )
    if not at.groups:
        why = "; ".join(at.idle) or f"{', '.join(m.model for m in found.models)}: no coefficients to fit"
        raise SpecError(f"{label}: {why}. --bundle-only writes the bundles and fits nothing")
    if order := at.wrong():
        raise SpecError(f"{found.estimation.at('models')}: {order}")


# ---------------------------------------------------------------- the fit of models together
@dataclass
class Row:
    """One number, after the fit."""

    group: parameters.Group
    before: float  # the value the fit starts from: the mean of the cells'
    estimate: float | None  # None: held
    se: float | None = None
    support: tuple[int, int] = (0, 0)  # choosers that ask for a higher value, and for a lower one
    why: str | None = None  # why it is held, or what to know of the estimate
    kind: str = ""  # SIZE, NEST or neither
    t: float | None = None  # of a nest's scale: how far it is below that of the nest around its own

    @property
    def name(self) -> str:
        entry = self.group.entry
        if len(self.group.cells) == 1 and (entry is None or entry.name is None or entry.group):
            return self.group.cells[0].written
        return self.group.name

    @property
    def cells(self) -> tuple[float, float]:
        """The lowest and the highest value its cells have now."""
        values = [c.value for c in self.group.cells]
        return min(values), max(values)

    @property
    def was(self) -> str:
        """The value now, or the range of a tie whose cells differ."""
        low, high = self.cells
        return _number(self.before) if low == high else f"{_number(low)} to {_number(high)}"


@dataclass
class Lot:
    """Models fitted together, and what came of it."""

    models: list[str]
    choosers: int
    rows: list[Row]
    weighted: bool
    equal: float  # the log-likelihood of equal shares
    now: float  # with the project's values
    fitted: Fitted | None
    warnings: list[str]
    seconds: float = 0.0
    skipped: str | None = None  # why it was not fitted at all
    after: list[str] = field(default_factory=list)  # the models fitted before, whose new values its logsums have
    worth: float = 0.0  # the choosers of equal weight that would say as much
    shares: dict[str, pl.DataFrame] = field(default_factory=dict)  # by model, of its alternatives (`_shares`)
    errors: list[covariance.Estimate] = field(default_factory=list)  # of those with an error, `fitted.cov` of them
    logs: dict[str, pl.DataFrame] = field(default_factory=dict)  # by model, of its choosers (`_logs`)

    @property
    def converged(self) -> bool:
        return self.skipped is None and (self.fitted is None or self.fitted.converged)

    @property
    def told(self) -> list[Row]:
        return [r for r in self.rows if r.estimate is not None]

    @property
    def final(self) -> float:
        return self.now if self.fitted is None else self.fitted.value

    def lines(self) -> list[str]:
        """For the console, with marks (core.reporting.colour)."""
        models = mark("strong", " and ".join(self.models))
        if self.skipped is not None:
            return [f"{models}: {mark('care', 'not fitted:')} {self.skipped}"]
        n = f"{len(self.told)} of {len(self.rows)} coefficient{'s' if len(self.rows) > 1 else ''} fitted"
        out = [
            f"{models}: {mark('good', n) if self.converged else n} to {self.choosers:,} choosers"
            + ("" if self.converged else f"; {mark('bad', 'IT DID NOT SETTLE')}, so nothing is kept")
        ]
        if self.fitted is not None:
            out.append(
                f"  log-likelihood {self.now:,.1f} now, {self.final:,.1f} fitted; {self.fitted.steps} steps, "
                f"{self.seconds:.1f} s"
            )
        why: dict[str, int] = {}
        for r in self.rows:
            if r.estimate is None:
                reason = str(r.why).partition(":")[0]
                why[reason] = why.get(reason, 0) + 1
        out += [mark("quiet", f"  held {k}: {reason}") for reason, k in why.items()]
        return out + [f"  {note(w)}" for w in self.warnings]


def fit_lot(
    bundles: dict[str, Bundle],
    home: dict[str, str],
    groups: list[parameters.Group],
    least: int,
    say: Callable[[str], None] = lambda text: None,
    budget_gb: float | None = None,
    hold_unit: bool = True,
) -> Lot:
    """Fit the groups to the bundles (by model). least: the choosers a number needs either way. budget_gb: the memory
    the fit may use. hold_unit: whether one weight of each size term is held."""
    t0 = time.perf_counter()
    models, N = list(bundles), len(groups)
    if empty := [m for m, b in bundles.items() if b.choosers.is_empty()]:
        return skipped(models, groups, f"no chooser of {', '.join(empty)} could be used; left_out.parquet says why")
    of = {(c.model, c.name, c.index, c.alt): g for g, group in enumerate(groups) for c in group.cells}
    takes = {m: _takes(b, home[m], of) for m, b in bundles.items()}
    x, lo, hi = _limits(groups)
    kinds, why = _kinds(bundles, takes, x)
    sizes = np.array([k == SIZE for k in kinds], bool)
    lo = np.where(sizes, np.maximum(lo, LEAST_WEIGHT * x), lo)
    hi = np.where(sizes, np.minimum(hi, x / LEAST_WEIGHT), hi)
    each = [(m, one) for m, b in bundles.items() for one in b.split()]  # a joint model has one for each size of group
    data = [open_data(b, np.full(b.coefficients.height, -1), N, budget_gb) for _, b in each]
    equal = sum(d.equal_shares() for d in data)
    start = evaluate(data, x)
    now = start.value

    def free() -> np.ndarray:
        """Which are fitted; the others are taken out of the data, so that their cells keep their own values."""
        held = np.array([w is not None for w in why], bool)
        for (m, _), d in zip(each, data):
            t = takes[m]
            d.take(np.where((t >= 0) & ~held[t], t, -1))
        return ~held

    free()
    support = data[0].support(x)
    for d in data[1:]:
        support += d.support(x)
    if hold_unit:
        _units(data, support.chosen * x, why)
        free()
    for g in range(N):
        why[g] = why[g] or _too_few(support, g, least)
    left, at_start = free(), None
    if left.any():
        at_start = evaluate(data, x)
        at_start.scores = []  # a number for each chooser and coefficient: not kept while the fit runs
        if flat := dependent(at_start.information, left):
            for g, those in flat.items():
                why[g] = f"{TOGETHER}: {_names(groups, those)}" if those else f"{NOTHING}, where the fit starts"
            left, at_start = free(), None

    def judge_again(at: np.ndarray, left: np.ndarray) -> np.ndarray:
        """Which are fitted, with those that told nothing where the fit started and can be told at `at`, where it ended."""
        again = [g for g, w in enumerate(why) if w is not None and w.startswith((NOTHING, TOGETHER))]
        if not again:
            return left
        for g in again:
            why[g] = None
        free()
        there = sum((d.support(at) for d in data[1:]), data[0].support(at))
        for g in again:
            why[g] = _too_few(there, g, least)
            support.up[g], support.down[g] = there.up[g], there.down[g]
        may = free()
        if (may == left).all():
            return left
        # the fitted ones first: those that move together with them are the ones to hold
        order = np.argsort(~left, kind="stable")
        told = dependent(evaluate(data, at).information[np.ix_(order, order)], may[order])
        for i, those in told.items():
            if (g := int(order[i])) in again:
                why[g] = f"{TOGETHER}: {_names(groups, order[those])}" if those else NOTHING
        return free()

    weighted = any(b.about["weight"] for b in bundles.values())
    lot = Lot(models, sum(d.n for d in data), [], weighted, equal, now, None, [])
    weight = np.concatenate([d.weight for d in data])
    lot.worth = float(weight.sum() ** 2 / (weight**2).sum())
    if left.any():
        try:
            done = fit(data, x, lo, hi, left, sizes, say=say, at=at_start)
            while done.converged and ((more := judge_again(done.x, left)) & ~left).any():
                left, steps = more, done.steps
                done = fit(data, done.x, lo, hi, left, sizes, say=say)
                done.steps += steps
            lot.fitted = done
            while (
                done.converged and done.flat
            ):  # what runs away together, or tells nothing there, goes back to its start
                for g, those in done.flat.items():
                    why[g] = f"{TOGETHER}: {_names(groups, those)}" if those else NOTHING
                left, steps, lot.fitted = free(), done.steps, None
                if not left.any():
                    break
                lot.fitted = done = fit(data, x, lo, hi, left, sizes, say=say)
                done.steps += steps
        except ScaleOrder as exc:
            why_not = (
                f"{_names(groups, [exc.parameter])} starts at {x[exc.parameter]:g}, and a nest's scale lies between 0 "
                f"and that of the nest around its own: give the scales one entry each, or hold them with fixed:"
            )
            return skipped(models, groups, why_not)
    rows = lot.rows = [
        Row(g, float(b), None, None, (int(u), int(d)), w, k)
        for g, b, u, d, w, k in zip(groups, x, support.up, support.down, why, kinds)
    ]
    if lot.fitted is not None:
        done = lot.fitted
        for g in np.flatnonzero(left).tolist():
            row = rows[g]
            row.estimate = float(done.x[g])
            row.se = float(done.se[g]) if np.isfinite(done.se[g]) and done.se[g] > 0 else None
            if done.at_limit[g]:
                row.why = "at its limit"
                if kinds[g] == SIZE and row.estimate <= 1.001 * LEAST_WEIGHT * x[g]:
                    row.why = "it goes to zero: its column adds nothing to the size"
                elif kinds[g] == SIZE and row.estimate >= 0.999 * x[g] / LEAST_WEIGHT:
                    row.why = TOO_LARGE
                elif row.estimate == 0:
                    row.why = BEYOND
            if not kinds[g] and row.se:
                row.t = row.estimate / row.se
        _against_parents(data, done, rows)
        lot.errors = _errors(data, done, rows, lo, hi)
        lot.warnings = _worse(rows, done, now) + _warnings(rows, done)
    lot.shares = _shares(each, data, start.shares, start.shares if lot.fitted is None else lot.fitted.shares)
    lot.logs = _logs(each, data, start.logs if lot.fitted is None else lot.fitted.logs)
    lot.seconds = time.perf_counter() - t0
    return lot


def skipped(models: list[str], groups: list[parameters.Group], why: str) -> Lot:
    """The lot of models that were not fitted."""
    x = _limits(groups)[0]
    return Lot(
        models, 0, [Row(g, float(b), None, why=NOT_FITTED) for g, b in zip(groups, x)], False, 0, 0, None, [], 0, why
    )


def _takes(b: Bundle, home: str, of: dict[tuple, int]) -> np.ndarray:
    """The group of each row of a bundle's coefficients.csv, -1 for a row of none."""
    table = b.coefficients
    return np.array(
        [
            -1 if constant else of.get((home, name, index or "", alt or ""), -1)
            for name, index, alt, constant in table.select("name", "index", ALT_COLUMN, "constant").iter_rows()
        ],
        np.int64,
    )


def _limits(groups: list[parameters.Group]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(where each number starts, the lowest and the highest it may be)."""
    x, lo, hi = np.empty(len(groups)), np.empty(len(groups)), np.empty(len(groups))
    for g, group in enumerate(groups):
        values, e = [c.value for c in group.cells], group.entry
        x[g] = values[0] if min(values) == max(values) else float(np.mean(values))
        assert e is not None
        low, high = e.bounds or (None, None)
        lo[g] = max(x[g] + e.lo, -math.inf if low is None else low)
        hi[g] = min(x[g] + e.hi, math.inf if high is None else high)
        if e.keep_sign and x[g] > 0:
            lo[g] = max(lo[g], 0.0)
        if e.keep_sign and x[g] < 0:
            hi[g] = min(hi[g], 0.0)
    return x, lo, hi


def _kinds(
    bundles: dict[str, Bundle], takes: dict[str, np.ndarray], x: np.ndarray
) -> tuple[list[str], list[str | None]]:
    """What each group is (SIZE, NEST or ""), and why it cannot be fitted whatever the survey's people chose: None for
    one that can. x: where they start."""
    out: list[str | None] = [UNREAD] * len(x)
    kinds: list[set[str]] = [set() for _ in x]
    for m, b in bundles.items():
        for text in b.parameters.columns:
            for row in b.parameters[text].unique().to_list() if text != b.key else ():
                if (g := takes[m][row]) >= 0 and out[g] == UNREAD:
                    out[g] = None
    for m, b in bundles.items():
        inside = {_name_of(t) for t in b.about["held"]}
        formulas = b.about["coefficients"]
        of: dict[str, str] = dict.fromkeys((n["scale"] for n in b.about["nests"]), NEST)
        of |= {k: SIZE for s in b.sizes for k in s["weights"]}
        kind = {_name_of(t): of.get(k, "") for k, text in formulas.items() for t in _parameters_in(text)}
        for name, g in zip(b.coefficients["name"], takes[m]):
            if g >= 0 and name in inside:
                out[g] = INSIDE
            elif g >= 0 and name in kind:
                kinds[g].add(kind[name])
    for g, those in enumerate(kinds):
        if SIZE in those and out[g] is None:
            out[g] = MIXED if len(those) > 1 else ZERO if x[g] <= 0 else None
    return [min(those) if len(those) == 1 else "" for those in kinds], out


def _units(data: list[Choosers], part: np.ndarray, why: list[str | None]) -> None:
    """Hold one weight of each size term as the unit of the others, if none of it keeps its value: the one that makes up
    most of the size of the zones that were chosen (part). The sizes of several segments that share a weight have one
    unit in all: it ties their scales together."""
    joined: list[set[tuple[int, float]]] = []  # the weights that one unit serves
    for weights in (set(w) for d in data for w in d.size_weights()):
        fitted = {g for g, _ in weights if g >= 0}
        for other in [o for o in joined if fitted & {g for g, _ in o}]:
            joined.remove(other)
            weights |= other
        joined.append(weights)
    for weights in joined:
        moving = sorted({g for g, _ in weights if g >= 0})
        if moving and not any(g < 0 and value > 0 for g, value in weights) and not any(why[g] for g in moving):
            why[max(moving, key=lambda g: part[g])] = UNIT


def _shares(
    bundles: list[tuple[str, Bundle]], data: list[Choosers], now: list[np.ndarray], fitted: list[np.ndarray]
) -> dict[str, pl.DataFrame]:
    """Of each model whose alternatives are listed, not zones: how many chose each, and its share of the weight as
    observed, with the project's values and with the fitted ones. Of a joint model the alternatives are its members'."""
    found: dict[str, list[pl.DataFrame]] = {}
    for (model, bundle), d, a, b in zip(bundles, data, now, fitted):
        if not isinstance(d, Data) or not isinstance(bundle.about["alternatives"], list):
            continue
        chosen = np.bincount(d.chosen, minlength=d.J)
        names = [str(alternative) for alternative in d.alternatives]
        if bundle.patterns is not None:
            names = bundle.patterns.columns[2:]
            take = bundle.patterns.select(names).to_numpy()  # (combinations, alternatives of a member)
            chosen, seen, a, b = (x @ take for x in (chosen, d.observed, a, b))
        else:
            seen = d.observed
        found.setdefault(model, []).append(
            pl.DataFrame({"alternative": names, "chosen": chosen, "observed": seen, "now": a, "fitted": b})
        )
    shares = ("observed", "now", "fitted")
    return {
        model: pl.concat(parts)
        .group_by("alternative", maintain_order=True)
        .sum()
        .with_columns(pl.col(shares) / pl.col("observed").sum())
        for model, parts in found.items()
    }


def _logs(bundles: list[tuple[str, Bundle]], data: list[Choosers], logs: list[np.ndarray]) -> dict[str, pl.DataFrame]:
    """key and log_likelihood of every chooser of each model: how well the fit foresees that one choice, without its
    weight. Two specifications are set beside each other by them (core.estimation.compare_specifications)."""
    found: dict[str, list[pl.DataFrame]] = {}
    for (model, bundle), d, log in zip(bundles, data, logs):
        key = bundle.choosers[bundle.key][d.order]
        found.setdefault(model, []).append(pl.DataFrame({"key": key, "log_likelihood": log}))
    return {model: pl.concat(parts).sort("key") for model, parts in found.items()}


def _against_parents(data: list[Choosers], done: Fitted, rows: list[Row]) -> None:
    """The t of each nest's scale: how far below the scale of the nest around its own, in standard errors."""
    for c, _, p, value in (s for d in data for s in d.scales()):
        if c < 0:
            continue
        row, cov = rows[c], done.cov
        below = (value if p < 0 else done.x[p]) - done.x[c]
        if below < 1e-9:
            row.why, row.se = "at its limit, the scale of the nest around its own: the nest changes nothing", None
        elif row.se:
            variance = cov[c, c] if p < 0 else cov[c, c] + cov[p, p] - 2 * cov[c, p]
            row.t = float(below / np.sqrt(variance)) if variance > 0 else None


def _errors(
    data: list[Choosers], done: Fitted, rows: list[Row], lo: np.ndarray, hi: np.ndarray
) -> list[covariance.Estimate]:
    """The numbers of a fit with an error, for a study to draw. A nest's scale that ended at that of the nest around its
    own is among them, as it moves with that one."""
    lowest, highest, within = lo.copy(), hi.copy(), {}
    for c, _, p, value in (s for d in data for s in d.scales()):
        if c >= 0:
            lowest[c] = max(lowest[c], LEAST_SCALE)
            if p >= 0 and done.cov[p, p] > 0:
                within[c] = rows[p].group.cells[0].shown
            else:
                highest[c] = min(highest[c], value if p < 0 else done.x[p])
    return [
        covariance.Estimate(
            0, rows[g].name, float(done.x[g]), float(np.sqrt(done.cov[g, g])), rows[g].kind == SIZE,
            float(lowest[g]), float(highest[g]), within.get(g, ""), tuple(c.shown for c in rows[g].group.cells),
        )
        for g in _with_errors(done)
    ]  # fmt: skip


def _with_errors(done: Fitted) -> list[int]:
    return np.flatnonzero(np.diag(done.cov) > 0).tolist()


def _parameters_in(formula: str) -> list[str]:
    """`p.mu['auto']` and `p.k` of p.mu['auto'] * p.k."""
    return re.findall(r"\bp\.\w+(?:\[[^\]]*\])?", formula)


def _name_of(text: str) -> str:
    """`asc` of p.asc[income_group, 'bus']."""
    return text.removeprefix("p.").partition("[")[0]


def _too_few(s: Support, g: int, least: int) -> str | None:
    up, down = int(s.up[g]), int(s.down[g])
    if min(up, down) >= least:
        return None
    if not up and not down:
        return NOTHING
    return TOO_FEW


def _names(groups: list[parameters.Group], which: Iterable[int], show: int = 4) -> str:
    names = [Row(groups[g], 0.0, None).name for g in which]
    return ", ".join(names[:show]) + (f" and {len(names) - show} more" if len(names) > show else "")


def _warnings(rows: list[Row], done: Fitted) -> list[str]:
    out = []
    groups = [r.group for r in rows]
    for g in done.beyond:
        rows[g].why = BEYOND
    for why in (BEYOND, TOO_LARGE):
        if those := [g for g, r in enumerate(rows) if r.why == why]:
            out.append(f"{_names(groups, those)}: {why}")
    for g, those in done.flat.items():  # of a fit that did not settle
        rows[g].why = f"{TOGETHER if those else NOTHING} where the fit ended" + (
            f": {_names(groups, those)}" if those else ""
        )
        out.append(f"{rows[g].name} has no standard error: {rows[g].why}")
    if done.weak:
        out.append(f"{_names(groups, done.weak)} nearly only move together: their errors are large")
    for g in done.loose:
        rows[g].why = "it went on growing: the choices say it is far off, not how far"
        out.append(f"{rows[g].name}: {rows[g].why}")
    return out


def _worse(rows: list[Row], done: Fitted, now: float) -> list[str]:
    """What to know when the project's own values, whose log-likelihood is `now`, fit better than the fitted ones."""
    if not done.converged or done.value >= now - 1e-6 * abs(now):
        return []
    ties = [r.name for r in rows if r.estimate is not None and r.cells[0] < r.cells[1]]
    return [
        f"the fitted log-likelihood, {done.value:,.1f}, is below the {now:,.1f} of the project's own values"
        + (f": one value for the cells of {', '.join(ties)} fits worse than their own" if ties else "")
    ]


# ---------------------------------------------------------------- the whole estimation
def finish(
    found: Survey, root: str | Path, folder: Path, lots: list[Lot], began: dict[str, dict[str, str]]
) -> Path | None:
    """Write what came of the fits to `folder`, and the new values as a scenario of the project: its file, None when a fit
    did not settle or nothing was fitted, and for a specification, whose files core.estimation.save_to_project makes. began: `fingerprints` of when the estimation started."""
    at, est = found.plan, found.estimation
    assert at is not None
    told = [r for lot in lots for r in lot.told] if all(lot.converged for lot in lots) else []
    head = (
        f"{ESTIMATE_MARK} {est.name}; it is replaced by the next fit, and `choicegraph estimate {est.name} --accept` moves its rows "
        "into the project"
    )
    description = f"coefficients estimated by {est.name}" + (f": {est.description}" if est.description else "")
    rows = parameters.rows([r.group for r in told], [r.estimate for r in told], add=False) if told else {}
    made = None if found.specification else scenario(root, est.name).write([head], description, rows)
    _write_tables(
        folder, est.name, lots, made, began, {m.model: m.package for m in found.models}, at.home, at.only_here
    )
    keep_kept_aside(folder / FIT, found.decl.keep_aside)
    first = _report(found, lots, at, made, folder)
    report = folder / "report.md"
    report.write_text(first + "\n" + report.read_text(encoding="utf-8"), encoding="utf-8")
    return made


def keep_kept_aside(file: Path, part: float | None) -> None:
    """Say in fit.json which homes the fit did not see, so that validate knows whether they are still unseen."""
    says = json.loads(file.read_text(encoding="utf-8"))
    write_whole(file, json.dumps({**says, "kept_aside": part}, indent=2) + "\n")


def new_rows(lot: Lot, folder: Path) -> dict[str, Path]:
    """The fitted values of a lot as CSVs of changed rows in `folder`, by model, as a scenario or `coefficients:` has them."""
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for model, table in parameters.rows([r.group for r in lot.told], [r.estimate for r in lot.told], add=False).items():
        out[model] = folder / f"{model}.csv"
        table.with_columns(pl.col("index").replace("", None)).write_csv(out[model])
    return out


def _value(r: Row) -> float | None:
    """The value its cells have after the fit, None for a tie that is held and whose cells differ."""
    low, high = r.cells
    return r.estimate if r.estimate is not None else r.before if low == high else None


def _write_tables(
    folder: Path,
    name: str,
    lots: list[Lot],
    scenario: Path | None,
    began: dict[str, dict[str, str]],
    packages: dict[str, str],
    home: dict[str, str],
    only_here: dict[str, list[str]],
) -> None:
    from . import compare_specifications  # it reads what this writes

    rows = [(lot, r) for lot in lots for r in lot.rows]
    pl.DataFrame(
        [
            (
                r.name, r.group.cells[0].model, len(r.group.cells), "held" if r.estimate is None else "fitted",
                r.before, *r.cells, _value(r), r.se, r.t, *r.support, r.why,
            )
            for _, r in rows
        ],
        schema={
            "coefficient": pl.String, "model": pl.String, "cells": pl.Int64, "status": pl.String,
            "before": pl.Float64, "before_lowest": pl.Float64, "before_highest": pl.Float64, "value": pl.Float64, "standard_error": pl.Float64, "t": pl.Float64,
            "choices_for_higher": pl.Int64, "choices_for_lower": pl.Int64, "why": pl.String,
        },
        orient="row",
    ).write_csv(folder / "estimates.csv")  # fmt: skip
    pl.DataFrame(
        [(r.name, c.model, c.name, c.index, c.alt, c.value, r.estimate) for _, r in rows if r.estimate is not None for c in r.group.cells],
        schema={
            "coefficient": pl.String, "model": pl.String, "name": pl.String, "index": pl.String, "alt": pl.String,
            "before": pl.Float64, "after": pl.Float64,
        },
        orient="row",
    ).write_csv(folder / "cells.csv")  # fmt: skip
    shares = [t.select(pl.lit(m).alias("model"), pl.all()) for lot in lots for m, t in lot.shares.items()]
    if shares:  # of models whose alternatives are zones there are none
        pl.concat(shares, how="vertical_relaxed").write_csv(folder / "shares.csv")
    for m, logs in ((m, logs) for lot in lots for m, logs in lot.logs.items()):
        logs.write_parquet(folder / m / LIKELIHOOD)
    (folder / covariance.FILE).unlink(missing_ok=True)
    if settled := [lot for lot in lots if lot.converged and lot.errors]:
        covariance.write(
            folder / covariance.FILE,
            [replace(e, fit=i) for i, lot in enumerate(settled, 1) for e in lot.errors],
            [lot.fitted.cov[np.ix_(*2 * [_with_errors(lot.fitted)])] for lot in settled if lot.fitted is not None],
        )
    says = {
        "estimation": name,
        "settled": all(lot.converged for lot in lots),
        "scenario": None if scenario is None else scenario.stem,
        "fits": [
            {
                "models": lot.models,
                "not_fitted": lot.skipped,
                "logsums_with_fitted": lot.after,
                "choosers": lot.choosers,
                "households": 0 if lot.fitted is None else lot.fitted.households,
                "weighted": lot.weighted,
                "fitted": len(lot.told),
                "held": len(lot.rows) - len(lot.told),
                "log_likelihood": {"equal_shares": lot.equal, "now": lot.now, "fitted": lot.final},
                "steps": 0 if lot.fitted is None else lot.fitted.steps,
                "settled": lot.converged,
                "seconds": round(lot.seconds, 1),
                "warnings": lot.warnings,
            }
            for lot in lots
        ],
        "packages": packages,
        "home": home,  # a model -> the one that cells.csv has the coefficients of its file under
        "only_here": only_here,  # what only the specification has, which its fit fits: by model, as cells are written
        "choices": {
            m: compare_specifications.choices(folder / m) for lot in lots if lot.skipped is None for m in lot.models
        },
        "began_with": began,
    }
    write_whole(folder / FIT, json.dumps(says, indent=2) + "\n")  # the app may read it meanwhile


def _near(file: str, found: Survey) -> str:
    """A file as our project's folder sees it."""
    path, root = Path(file).resolve(), found.project.root.resolve()
    return f"`{path.relative_to(root).as_posix() if path.is_relative_to(root) else file}`"


def _number(v: float | None) -> str:
    return "" if v is None else f"{v:.4g}"


def _cell(text: str | None) -> str:
    return (text or "").replace("|", "\\|")


def _report(found: Survey, lots: list[Lot], at: Plan, scenario: Path | None, folder: Path) -> str:
    est = found.estimation
    one = found.specification
    lines = [f"# {est.name}: fitted coefficients" + (f" of the specification {one.name}" if one else ""), ""]
    if said := one.description if one else est.description:
        lines += [said, ""]
    if scenario is not None:
        lines += [
            f"The new values are the scenario `{scenario.stem}`: run it with `choicegraph run . --scenario "
            f"{scenario.stem}`. `choicegraph estimate {est.name} --accept` makes them the project's own.",
            "",
        ]
    elif one is not None and all(lot.converged for lot in lots):
        lines += [
            f"The project's own model is as it was. `choicegraph estimate {est.name} --compare` sets the two beside each "
            f"other, and with `--specification {one.name}`, `--accept` puts this one in its place and `--keep-as NAME` "
            f"makes it a scenario.",
            "",
        ]
    elif not all(lot.converged for lot in lots):
        lines += ["**A fit did not settle, so no value is kept.** The numbers below are where it stopped.", ""]
    lines += ["| Models | Choosers | Fitted | Held | Log-likelihood now | fitted | equal shares | Rho-squared |"]
    lines += ["| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for lot in lots:
        if lot.skipped is not None:
            lines.append(f"| {', '.join(lot.models)} | | 0 | {len(lot.rows)} | | not fitted | | |")
            continue
        rho = 1 - lot.final / lot.equal if lot.equal else 0.0
        lines.append(
            f"| {', '.join(lot.models)} | {lot.choosers:,} | {len(lot.told)} | {len(lot.rows) - len(lot.told)} | "
            f"{lot.now:,.1f} | {lot.final:,.1f} | {lot.equal:,.1f} | {rho:.3f} |"
        )
    lines += [
        "",
        "Rho-squared is against equal shares: everyone taking each alternative they have with the same chance.",
        "",
    ]
    lines += ["To know:", ""]
    says = {f.parent.name: json.loads(f.read_text(encoding="utf-8")) for f in sorted(folder.glob("*/bundle.json"))}
    nested = any(b.get("nests") for b in says.values())
    scales = any(r.kind == NEST for lot in lots for r in lot.told)
    if nested and not scales:
        lines += ["- Nest scales are held at their values; the standard errors take them as known."]
    lines += [
        "- Values inside a term (a power) are held at theirs.",
        *[f"- {n}." for n in [*at.notes, *found.notes]],
        "",
    ]
    for lot in lots:
        lines += [f"## {', '.join(lot.models)}", ""]
        if lot.skipped is not None:
            lines += [f"Not fitted: {lot.skipped}.", ""]
            continue
        lines += [
            f"Which coefficients are fitted is in {_near(at.source[m], found)}." for m in lot.models if m in at.source
        ]
        errors = "robust, with the choices of a household taken together"
        if lot.fitted is not None:
            errors += f" ({lot.fitted.households:,} households)"
        if lot.weighted:
            lines += [
                f"Choosers are weighted: they say as much as {lot.worth:,.0f} of equal weight. The log-likelihoods are "
                f"weighted sums, so their differences are no test of one model against another."
            ]
        lines += ["", f"Standard errors are {errors}."]
        if lot.after:
            lines += [
                f"The logsum it reads has the new values of {', '.join(lot.after)}, fitted before it, also in the "
                f"log-likelihood now. The standard errors take that logsum as known: its own error is not in them."
            ]
        for m, drawn in ((m, says[m].get("sample")) for m in lot.models):
            if drawn:
                lines += [
                    f"{m} is fitted to a sample of its zones: {drawn['draws']:,} draws a chooser from {drawn['model']}, and "
                    f"the zone they chose. The utilities are corrected for the draws, and the standard errors "
                    f"count what the sample leaves out. The log-likelihoods are of the choice among the sampled zones: "
                    f"compare them only with those of the same sample."
                ]
        spec = {n for m in lot.models for n in says[m]["logsums_of"]}
        if spec and not lot.after:
            lines += [f"The logsum of {', '.join(sorted(spec))} has the project's values."]
        lines.append("")
        lines += [f"- {w}" for w in lot.warnings] + ([""] if lot.warnings else [])
        if units := [r.name for r in lot.rows if r.why == UNIT]:
            lines += [
                f"Held as the unit of a zone's size, in which the other weights are told: "
                f"{', '.join(f'`{u}`' for u in units)}. `fixed:` picks another. A weight is above 0, so it has no t.",
                "",
            ]
        if any(r.kind == NEST for r in lot.told):
            lines += [
                "The t of a nest's scale is how far it is below the scale of the nest around its own (1 for the "
                "outermost), where the nest would change nothing.",
                "",
            ]
        if lot.told:
            lines += [
                "| Coefficient | Before | Fitted | Standard error | t | |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
            lines += [
                f"| `{_cell(r.name)}` | {r.was} | {_number(r.estimate)} | {_number(r.se)} | "
                f"{'' if r.t is None else f'{r.t:.1f}'} | {_cell(r.why)} |"
                for r in lot.told
            ]
            lines.append("")
        held = [r for r in lot.rows if r.estimate is None]
        if held:
            lines += [
                f"### Held at their values: {len(held)}",
                "",
                f"Higher and lower count the choices that ask for a higher value and for a lower one: for a mode's "
                f"constant, who took the mode and who could have and did not. Each must be {est.min_choosers} or more "
                f"(`min_choosers:`). Where coefficients only move together one is held, as a rule the last; `fixed:` "
                f"picks another.",
                "",
                "| Coefficient | Value | Higher | Lower | Why |",
                "| --- | --- | --- | --- | --- |",
            ]
            lines += [
                f"| `{_cell(r.name)}` | {r.was} | {r.support[0]:,} | {r.support[1]:,} | {_cell(r.why)} |" for r in held
            ]
            lines.append("")
        for model, table in lot.shares.items():
            lines += [
                f"### Shares of {model}",
                "",
                "| Alternative | Observed | Observed % | Now % | Fitted % |",
                "| --- | --- | --- | --- | --- |",
            ]
            lines += [
                f"| {_cell(name)} | {n:,} | {100 * seen:.1f} | {100 * now:.1f} | {100 * fitted:.1f} |"
                for name, n, seen, now, fitted in table.iter_rows()
            ]
            lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- the scenario, and accepting it
def scenario(root: str | Path, name: str) -> Held:
    """Its own name and not the estimation's: a run of it is saved in runs/ beside the estimation's folder."""
    path = Path(root) / scenarios.FOLDER / f"{name}_estimated.yaml"
    return Held(
        path, ESTIMATE_MARK, f"{path} was not written by an estimation, which would replace it: rename one of them"
    )


def accept(decl: ProjectDecl, name: str, folder: Path) -> list[str]:
    """Make the values of the last fit the project's own (`accepting`), and take its scenario away. Returns what was done, a
    line each."""
    with change_log.written(decl.root, change_log.ESTIMATED, name):
        return accepting(decl, name, folder).write()


def accepting(decl: ProjectDecl, name: str, folder: Path) -> Accepting:
    """What makes the values of the last fit, as its scenario holds them, the project's own, with nothing written yet: each
    where the value it replaces stands (`Edits.cells`). Refused when the fit did not settle or when what it started from has
    changed: a coefficient, the spec or a logsum of a fitted model."""
    said = f"estimate {name} --accept"
    if not (folder / FIT).is_file():
        raise SpecError(f"{said}: {folder} holds no fit; run `choicegraph estimate {name}` first")
    about = json.loads((folder / FIT).read_text(encoding="utf-8"))
    if not about["settled"]:
        raise SpecError(f"{said}: the last fit did not settle, so there are no values to accept")
    held = scenario(decl.root, name)
    held.free()
    if not held.there:
        raise SpecError(f"{said}: there is no {held.path}: the values were accepted already, or nothing was fitted")
    cells, lines = held.now(read_cells(folder), said, "estimation")
    project = Project(decl, build=False)
    packages = about["packages"]
    check(
        project,
        packages,
        cells,
        "before",
        f"{said}: {{cell}} is {{now}} now, not the {{value}} the fit started from; fit again",
    )
    check_the_rest(project, about, said)
    edits = Edits(decl, lines=lines)
    edits.cells(project, cells, {model: project._step(f"{at}.{model}") for model, at in packages.items()})  # type: ignore[misc]
    edits.let_go(held)
    to, errors = Path(decl.root) / covariance.FOLDER / name / covariance.FILE, folder / covariance.FILE
    data = errors.read_bytes() if errors.is_file() else None  # an estimation of numbers without an error has none
    if data is not None:
        edits.lines.append(f"{to.relative_to(decl.root).as_posix()}: how they move together, for a study to draw them")

    def right() -> None:
        now = Project(ProjectDecl.load(decl.root), build=False)
        check(now, packages, cells, "after", f"{said}: {NOT_THERE}")

    return Accepting(edits, held, right, "the project itself has the values now", {to: data})


def read_cells(folder: Path) -> pl.DataFrame:
    text = {"index": pl.String, "alt": pl.String, "name": pl.String, "model": pl.String}
    return pl.read_csv(folder / "cells.csv", schema_overrides=text).with_columns(pl.col("index", "alt").fill_null(""))


def standing(decl: ProjectDecl, name: str, folder: Path) -> str:
    """Where the values of the last fit are now. "none": it did not settle, or gave none. "kept": in the project's scenario, which
    --accept takes. "accepted": the project's coefficients have them. "dropped": neither has them."""
    about, cells = json.loads((folder / FIT).read_text(encoding="utf-8")), read_cells(folder)
    if not about["settled"] or cells.is_empty():
        return "none"
    if scenario(decl.root, name).there:
        return "kept"
    try:
        check(Project(decl, build=False), about["packages"], cells, "after", "{cell} is {now}, not {value}")
    except SpecError:
        return "dropped"
    return "accepted"


def fingerprints(project: Project, models: dict[str, str]) -> dict[str, dict[str, str]]:
    """What the fitted values of each model (-> its package) hang on in a project: (its spec, a coefficient, a constant, a
    logsum it reads) -> a hash."""
    steps = [s for m, p in models.items() for s in project.declarations.packages[p].models if s.label == m]
    return {s.label: {"its spec": _spec_hash(s.target), **_hashes(project._compiled(s)[1])} for s in steps}


def spec_hashes(project: Project, models: dict[str, str]) -> dict[str, str]:
    """The hash of the spec of each model (-> its package) that a project has."""
    return {m: _spec_hash(project._step(f"{p}.{m}")[1].target) for m, p in models.items()}


def _hashes(compiled: CompiledModel) -> dict[str, str]:
    if not isinstance(compiled, CompiledModel):  # a joint model, of several
        parts = {part.spec.name: _hashes(part) for part in compiled.models()}
        rest = sorted(compiled.coefficients.items())
        return {f"{what} of {m}": h for m, found in parts.items() for what, h in found.items()} | {
            "a coefficient of its combinations": _hash(rest)
        }
    rows: dict[str, list] = {}
    for name, *row in compiled.values.select("name", "index", ALT_COLUMN, "value").sort(pl.all()).iter_rows():
        rows.setdefault(name if is_constant_name(name) else f"its coefficient {name}", []).append(row)
    out = {what: _hash(those) for what, those in rows.items()}
    for name, sub in compiled.submodels.items():
        if name == VIA_KEY:
            out["the via zone of its logsum"] = _hash([_spec_hash(str(compiled.spec.logsum_via)), _hashes(sub)])
        elif name != SAMPLE_KEY:
            out[f"the logsum of {name}"] = _hash([_spec_hash(compiled.spec.logsums[name]), _hashes(sub)])
    return out


def _spec_hash(path: str | Path) -> str:
    """Of what a spec says of its utilities: `labels:` are read by explain alone."""
    return _hash({key: value for key, value in read_spec_yaml(path).items() if key != "labels"})


def _hash(what: Any) -> str:
    return hashlib.sha256(json.dumps(what, sort_keys=True, default=str).encode()).hexdigest()[:12]


def check_the_rest(project: Project, about: dict, said: str) -> None:
    """The coefficients that were not fitted, the specs and the logsums are those the fit started from."""
    fitted = {m: about["packages"][m] for lot in about["fits"] if lot["fitted"] for m in lot["models"]}
    for model, now in fingerprints(project, fitted).items():
        began = about["began_with"].get(model, {})
        if moved := [what for what in {**began, **now} if began.get(what) != now.get(what)]:
            raise SpecError(
                f"{said}: {model} has changed since the fit: {', '.join(moved[:4])}"
                f"{f' and {len(moved) - 4} more' if len(moved) > 4 else ''}; fit again"
            )
