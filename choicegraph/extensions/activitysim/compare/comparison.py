"""Every model and column of a project held against an ActivitySim run (`choicegraph compare activitysim`).

found = compare(asim_output, project)
found.differs, found.unexplained                      # whether anything does, apart from rounding; and whether that
                                                      # leaves something to look into, or only ActivitySim's own faults
show("\\n".join(report.lines(found, folder)))
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

import polars as pl

from choicegraph._closest_name import near
from choicegraph._yaml import read_yaml
from choicegraph.core.packages.step_dependencies import ALL, label, stored
from choicegraph.core.project import Project, open as open_project
from choicegraph.core.steps.steps import ModelStep
from choicegraph.errors import ChoicegraphError, DataError, SpecError

from .activitysim_run import LOG, AsimRun
from .check_steps import WIRING, Checker, Matched, Steps, both, few
from .columns import Columns
from .comparison_results import Comparison
from .set_tables import Tables

SHOWN_IN_DETAIL = 3  # choosers whose utilities --model prints
PRICED = ("school_location", "workplace_location")  # the ActivitySim steps that use shadow prices
UNLIKE = {  # ActivitySim's steps whose tables hold nothing to compare -> why
    "compute_disaggregate_accessibility": "it works on made-up households, which are in no table of the project"
}
FILES = ("write_trip_matrices", "summarize")  # ActivitySim's steps that write files this command does not read


def compare(
    output: str | Path,
    project: str | Path,
    models: Collection[str] = (),
    *,
    base_seed: int = 0,
    options: dict[str, Any] | None = None,
    told: Callable[[str], None] = lambda line: None,
) -> Comparison:
    """Hold the project's steps against a finished ActivitySim run, each from ActivitySim's tables just before it.

    output: the run's output folder. project: a project with the same input files. models: look at these alone, by
    either side's name, and work out why their first differing choosers chose as they did. base_seed: the run's
    rng_base_seed. options: the project's, as choicegraph.open takes them. told: is given a line before each step."""
    run = AsimRun(output)
    drawn = run.table("households", len(run.steps) - 1)
    if drawn is None:
        raise DataError(f"{run.folder}: this ActivitySim run has no households table")
    p = open_project(project, sample=drawn[drawn.columns[0]].to_list(), options=options)
    p.decl = dataclasses.replace(p.decl, method="monte_carlo")  # one uniform number a choice, as ActivitySim draws it
    if "sample_rate" in drawn.columns:  # by which ActivitySim scales the spaces of the park and ride lots
        p.world.sample_rates["households"] = drawn.select(pl.col("sample_rate").mode().min()).item()
    priced = _without_shadow_prices(p)
    matched = Matched(p, run)
    mine = matched.steps
    wanted = _named(models, mine)
    tables = Tables(p, run, base_seed, matched.emptied())
    columns = Columns(tables)
    checker = Checker(tables, columns, base_seed, SHOWN_IN_DETAIL if models else 0)
    covered = {*read_yaml(WIRING)["covered"], *FILES, "write_tables"}
    covered |= {s for s in matched.files if not run.changed(run.steps.index(s))}
    found = Comparison(drawn.height, base_seed, asked=[s for s in run.steps if s not in covered])
    columns.check_inputs()
    tables.draw_inputs()
    last = max((k for k, name in enumerate(run.steps) if name in wanted), default=len(run.steps) - 1)
    for k, name in enumerate(run.steps[: last + 1]):
        shown = not models or name in wanted
        told(f"{k + 1} of {last + 1}: {name}")
        if mine[name] and name in UNLIKE:
            if shown:
                found.left_out.setdefault(UNLIKE[name], []).append(name)
        elif k and mine[name]:
            tables.set_to(k - 1)
            _hold(found, checker, columns, name, mine[name], shown=shown)
        elif shown and name in found.asked:
            if run.changed(k):
                found.lost.setdefault("the project has no step for it", []).append(name)
            else:
                found.left_out.setdefault(
                    "the project has no step for it, and it changed nothing in the run", []
                ).append(name)
        tables.set_to(k)
        columns.check(k)
    found.columns, found.columns_compared = columns.found, len(columns.compared)
    if columns.left_out:
        why = "the project numbers the rows in the order of their ids, and ActivitySim's ids are in another"
        found.left_out[why] = [f"{table}.{column}" for table, column in sorted(columns.left_out)]
    found.left_out |= tables.left()
    if priced and run.shadow_prices is False:
        found.left_out["the ActivitySim run used none"] = [f"the shadow prices of {name}" for name in priced]
    if unsaid := run.unsaid():
        found.left_out[f"only the run's {LOG} says it, and {run.folder} has none that does"] = unsaid
    if not models:
        found.order = matched.out_of_order()
        _name_alone(found, tables, matched)
        if files := [name for name in run.steps if name in FILES]:
            found.left_out["it writes files, which this command does not read"] = files
    return found


def _name_alone(found: Comparison, tables: Tables, matched: Matched) -> None:
    """The project's steps that the ActivitySim run has none for. They are not run here, so one that changes a column that
    ActivitySim has, or one that such a column is worked out from or that a compared step reads, is to look into."""
    if not matched.alone:
        return
    entities = tables.decl.entities
    theirs = {table: tables.columns_of(table, len(tables.run.steps) - 1) for table in entities}
    derived = {(t, c): stored(tables.decl, {(t, c)}) for t, e in entities.items() for c in e.derived if c in theirs[t]}
    for alone in matched.alone:
        changes = [
            label(table, column)
            for table, column in sorted(alone.writes)
            if table == "skims" or (theirs[table] and column in {ALL, *theirs[table]})
        ]
        changes += [label(*at) for at, reads in derived.items() if both(alone.writes, reads)]
        why, readers = "the ActivitySim run has no step of this name", matched.readers(alone.writes)
        if changes:
            why += f", and it changes what ActivitySim's models left: {few(changes)}"
        elif readers:
            why += f", and it changes what other steps read here: {few(readers)}"
        (found.lost if changes or readers else found.left_out).setdefault(why, []).append(alone.step.label)


def _hold(found: Comparison, checker: Checker, columns: Columns, name: str, steps: Steps, *, shown: bool) -> None:
    """One ActivitySim step. shown: whether it was asked for; the others run for what later ones read of theirs."""
    if name in PRICED and checker.tables.run.shadow_prices:
        if shown:
            why = "the ActivitySim run used shadow prices; run it with use_shadow_pricing: False to compare them"
            found.left_out.setdefault(why, []).append(name)
        return
    at, before = checker.tables.at + 1, len(columns.compared)
    try:
        model = checker.check(name, steps)
    except (ChoicegraphError, pl.exceptions.PolarsError) as exc:
        found.failed[name] = str(exc)
        return
    model.columns = len(columns.compared) - before
    if not shown:
        return
    found.explained += [(name, who, terms) for who, terms in checker.explained]
    if model.untold:
        found.lost.setdefault(model.untold, []).append(name)
    elif model.limit:
        found.left_out.setdefault(model.limit, []).append(name)
    elif not (model.choices or model.rows_alone or model.columns or model.uneven):
        if checker.tables.run.changed(at):
            found.lost.setdefault("the project has none of the columns that it wrote", []).append(name)
        else:
            found.left_out.setdefault("nobody had this choice to make in the run", []).append(name)
        return
    if model.differs or model.compared:
        found.models.append(model)


def _named(models: Collection[str], mine: dict[str, Steps]) -> set[str]:
    """The ActivitySim steps meant by these names, either side's."""
    names = {step.label: name for name, steps in mine.items() for _, step in steps}
    names.update({name: name for name, steps in mine.items() if steps})
    for model in models:
        if model not in names:
            raise SpecError(f"--model {model}: not a model that both sides have{near(model, names)}")
    return {names[m] for m in models}


def _without_shadow_prices(project: Project) -> list[str]:
    """The location models as a run without shadow prices has them: those that ActivitySim used are not compared.
    Returns the steps that find some in the project."""
    priced = []
    for package, i in project.plan.steps:
        step = project.declarations.packages[package].steps[i]
        if isinstance(step, ModelStep) and step.options.pop("shadow_pricing", None):
            priced.append(step.label)
    return priced
