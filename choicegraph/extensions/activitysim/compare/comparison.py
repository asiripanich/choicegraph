"""Every model and column of a project held against an ActivitySim run (`choicegraph compare activitysim`).

found = compare(asim_output, project)
found.differs, found.unexplained                      # whether anything does, apart from rounding; and from
                                                      # ActivitySim's known faults
print(*report.lines(found, folder), sep="\\n")
"""

from __future__ import annotations

import dataclasses
from collections.abc import Collection
from pathlib import Path
from typing import Any

import polars as pl

from choicegraph._near import near
from choicegraph._yaml import read_yaml
from choicegraph.core.project import Project, open as open_project
from choicegraph.core.steps.steps import ModelStep
from choicegraph.errors import ChoicegraphError, DataError, SpecError

from .check import WIRING, Checker, Matched, Steps
from .columns import Columns
from .found import Comparison
from .run import AsimRun
from .tables import Tables

SHOWN_IN_DETAIL = 3  # choosers whose utilities --model prints
PRICED = ("school_location", "workplace_location")  # the ActivitySim steps that use shadow prices
UNLIKE = {  # ActivitySim's steps whose tables hold nothing to compare -> why
    "compute_disaggregate_accessibility": "it works on made-up households, which are in no table of the project"
}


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
        raise DataError(f"{run.folder}: this ActivitySim run has no households table")
    p = open_project(project, sample=drawn[drawn.columns[0]].to_list(), options=options)
    p.decl = dataclasses.replace(p.decl, method="monte_carlo")  # one uniform number a choice, as ActivitySim draws it
    _without_shadow_prices(p)
    matched = Matched(p, run)
    mine = matched.steps
    wanted = _named(models, mine)
    tables = Tables(p, run, base_seed, matched.emptied())
    columns = Columns(tables)
    checker = Checker(tables, columns, base_seed, SHOWN_IN_DETAIL if models else 0)
    found = Comparison(drawn.height, base_seed)
    columns.check_inputs()
    tables.draw_inputs()
    last = max((k for k, name in enumerate(run.steps) if name in wanted), default=len(run.steps) - 1)
    for k, name in enumerate(run.steps[: last + 1]):
        if k and mine[name]:
            tables.set_to(k - 1)
            why = _hold(found, checker, columns, name, mine[name], shown=not models or name in wanted)
            if why:
                found.left_out.setdefault(why, []).append(name)
        tables.set_to(k)
        columns.check(k)
    found.columns, found.columns_compared = columns.found, len(columns.compared)
    if columns.left_out:
        why = "the project numbers its rows by their ids, which are ActivitySim's here"
        found.left_out[why] = [f"{table}.{column}" for table, column in sorted(columns.left_out)]
    found.left_out |= tables.left()
    if not models:
        covered = read_yaml(WIRING)["covered"]
        for k, step in enumerate(run.steps):
            if k and not mine[step] and step not in covered and run.written(k):
                found.left_out.setdefault(UNLIKE.get(step, "the project has no step for it"), []).append(step)
        if matched.alone:
            found.left_out["the ActivitySim run has no step of this name"] = [s.label for s in matched.alone]
    return found


def _hold(found: Comparison, checker: Checker, columns: Columns, name: str, steps: Steps, *, shown: bool) -> str:
    """One ActivitySim step, and why it could not be compared, if it could not. shown: whether it was asked for; the
    others run for what later ones read of theirs."""
    if name in PRICED and checker.tables.run.shadow_prices:
        return "the ActivitySim run used shadow prices; run it with use_shadow_pricing: False to compare them"
    before = len(columns.compared)
    try:
        model = checker.check(name, steps)
    except (ChoicegraphError, pl.exceptions.PolarsError) as exc:
        found.failed[name] = str(exc)
        return ""
    model.columns = len(columns.compared) - before
    if not shown:
        return ""
    if model.untold:
        return model.untold
    if not (model.choices or model.rows_alone or model.columns):
        return "nobody had this choice to make in the run"
    found.models.append(model)
    found.explained += [(name, who, terms) for who, terms in checker.explained]
    return ""


def _named(models: Collection[str], mine: dict[str, Steps]) -> set[str]:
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
        step = project.declarations.packages[package].steps[i]
        if isinstance(step, ModelStep):
            step.options.pop("shadow_pricing", None)
