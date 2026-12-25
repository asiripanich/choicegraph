"""Every model and column of a project held against an ActivitySim run (`choicegraph compare activitysim`).

found = compare(asim_output, project)
found.differs                     # whether anything does, apart from rounding
print(*report.lines(found), sep="\\n")
"""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from choicegraph._near import near
from choicegraph._yaml import read_yaml
from choicegraph.core.packages.decl import PackageDecl, StepDecl
from choicegraph.core.project import Project, open as open_project
from choicegraph.core.steps.steps import ModelStep
from choicegraph.errors import ChoicegraphError, SpecError

from .check import WIRING, Checker, ModelFound, steps_of
from .columns import ColumnFound, Columns
from .run import AsimRun
from .tables import Tables

SHOWN_IN_DETAIL = 3  # choosers whose utilities --model prints
PRICED = ("school_location", "workplace_location")  # the ActivitySim steps that use shadow prices


@dataclass
class Comparison:
    """What `compare` found."""

    run: AsimRun
    project: Project
    households: int
    base_seed: int
    models: list[ModelFound] = field(default_factory=list)  # those compared, in ActivitySim's order
    failed: dict[str, str] = field(default_factory=dict)  # ActivitySim's step -> why the project's could not run
    left_out: dict[str, list[str]] = field(default_factory=dict)  # why -> the models not compared
    columns: list[ColumnFound] = field(default_factory=list)  # those that differ
    columns_compared: int = 0
    explained: list[tuple[str, int, pl.DataFrame]] = field(default_factory=list)  # step, chooser, our utilities

    @property
    def differs(self) -> bool:
        return bool(self.failed or self.columns or any(m.differs for m in self.models))

    @property
    def other_numbers(self) -> bool:
        """Whether ActivitySim's choices look drawn with random numbers of another base seed: nearly every one differs."""
        return sum(m.gain for m in self.models) < 0


def compare(
    output: str | Path,
    project: str | Path,
    models: Collection[str] = (),
    *,
    base_seed: int = 0,
    options: dict[str, Any] | None = None,
) -> Comparison:
    """Hold the project's steps against a finished ActivitySim run, each from ActivitySim's tables just before it.

    output: the run's output folder. project: a project with the same input files. models: look at these alone, by
    either side's name, and work out why their first differing choosers chose as they did. base_seed: the run's
    rng_base_seed. options: the project's, as choicegraph.open takes them."""
    run = AsimRun(output)
    drawn = run.table("households", len(run.steps) - 1)
    if drawn is None:
        raise SpecError(f"{run.folder}: this ActivitySim run has no households table")
    p = open_project(project, sample=drawn[drawn.columns[0]].to_list(), options=options)
    p.decl = dataclasses.replace(p.decl, method="monte_carlo")  # one uniform number a choice, as ActivitySim draws it
    _without_shadow_prices(p)
    mine, others = steps_of(p, run)
    wanted = _named(models, mine)
    tables = Tables(p, run, base_seed)
    columns = Columns(tables)
    found = Comparison(run, p, drawn.height, base_seed)
    checker = Checker(tables, columns, base_seed, SHOWN_IN_DETAIL if models else 0)
    columns.check_inputs()
    tables.draw_inputs()
    last = max((k for k, name in enumerate(run.steps) if name in wanted), default=len(run.steps) - 1)
    for k, name in enumerate(run.steps[: last + 1]):
        if k and mine[name]:
            tables.set_to(k - 1)
            _hold(found, checker, name, mine[name], not models or name in wanted)
        tables.set_to(k)
        columns.check(k)
    found.columns, found.columns_compared = columns.found, len(columns.compared)
    if not models:
        _leave_out(found, run, mine, others)
    return found


def _hold(
    found: Comparison, checker: Checker, name: str, steps: list[tuple[PackageDecl, StepDecl]], shown: bool
) -> None:
    """One ActivitySim step. shown: a model asked for; the others run for what later ones read of theirs."""
    if name in PRICED and found.run.shadow_prices:
        why = "the ActivitySim run used shadow prices; run it with use_shadow_pricing: False to compare them"
        found.left_out.setdefault(why, []).append(name)
        return
    start, before = time.perf_counter(), len(checker.columns.compared)
    try:
        model = checker.check(name, steps)
    except (ChoicegraphError, pl.exceptions.PolarsError) as exc:
        found.failed[name] = str(exc)
        return
    model.seconds = time.perf_counter() - start
    model.columns = len(checker.columns.compared) - before
    if not shown:
        return
    if model.untold:
        found.left_out.setdefault("the run's tables do not say what was chosen", []).append(name)
    elif model.choices or model.rows_alone or model.columns:
        found.models.append(model)
        found.explained += [(name, who, why) for who, why in checker.explained]
    else:
        found.left_out.setdefault("nobody had this choice to make in the run", []).append(name)


def _named(models: Collection[str], mine: dict[str, list[tuple[PackageDecl, StepDecl]]]) -> set[str]:
    """The ActivitySim steps meant by these names, either side's."""
    names = {step.label: name for name, steps in mine.items() for _, step in steps}
    names.update({name: name for name, steps in mine.items() if steps})
    for model in models:
        if model not in names:
            raise SpecError(f"--model {model}: not a model that both sides have{near(model, names)}")
    return {names[m] for m in models}


def _without_shadow_prices(project: Project) -> None:
    """The location models as a run without shadow prices has them: those that ActivitySim used are not compared."""
    for package, i in project.plan.steps:
        project.declarations.packages[package].steps[i].options.pop("shadow_pricing", None)


def _leave_out(
    found: Comparison, run: AsimRun, mine: dict[str, list[tuple[PackageDecl, StepDecl]]], others: list[ModelStep]
) -> None:
    """The models that one side alone has."""
    covered = read_yaml(WIRING)["covered"]
    theirs = [s for k, s in enumerate(run.steps) if k and not mine[s] and s not in covered and run.written(k)]
    if theirs:
        found.left_out["the project has no step for it"] = theirs
    if others:
        found.left_out["the ActivitySim run has no step of this name"] = [s.label for s in others]
