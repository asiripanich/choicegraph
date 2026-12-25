"""Why choosers chose what they chose, for a run that kept no reasons (`choicegraph explain`, Project.explain).

A run keeps the reasons of its choices only when asked (`save: reasons:`, core.choices.reasons). A saved run still has
its tables, its coefficients and every choice, so the model can compute the utilities of the choosers asked about again
(core.steps.call) and give the same reasons. Two things to know, which the answer says: the tables are as the run ended,
so a column that a later step wrote is not what the model saw; and a kind of step that cannot be called on its own
(`activitysim.cdap`, stops, departures, participation) still needs a run that keeps its reasons.
"""

from __future__ import annotations

import warnings
from dataclasses import replace
from typing import TYPE_CHECKING

import polars as pl

from ...errors import DataError, SpecError
from ..world.log import Explanation, LogQuery

if TYPE_CHECKING:
    from ..project import Project

MOST = 2_000  # choices whose reasons are worked out: more are sampled evenly, for a mean that is as good


def explain(project: Project, query: LogQuery, top: int = 2) -> Explanation:
    """The query's explanation; with no reasons kept for its choices, from reasons worked out now."""
    told = query.explain(top=top)
    models = query.frame["model"].unique().to_list()
    if told.terms.height or len(models) != 1:
        return told
    choices = query.frame.filter(pl.col("run") == project.run_id).select("run", "model", "key", "option")
    if choices.height > MOST:
        choices = choices.gather_every(-(-choices.height // MOST))
    try:
        found, notes = _reasons(project, models[0], choices)
    except (SpecError, DataError, KeyError, pl.exceptions.PolarsError) as exc:
        why = str(exc.args[0] if exc.args else exc).splitlines()[0]
        return replace(told, text=f"{told.text}\nnote: they cannot be worked out from the saved run: {why}")
    if not found.height:
        return told
    told = query.explain(top=top, reasons=found)
    lines = ["reasons worked out now, from the run's saved tables", *notes]
    return replace(told, text="\n".join([told.text, *(f"note: {line}" for line in lines)]))


def _reasons(project: Project, name: str, choices: pl.DataFrame) -> tuple[pl.DataFrame, list[str]]:
    """run, model, key, option, term, value of these choices, and what the saved tables cannot say exactly."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # they come back as the call's own list
        call = project.model(name, sample="run")
        call.only = choices["key"]
        found = call.reasons(choices)
    run, model = choices["run"][0], choices["model"][0]
    return found.select(pl.lit(run).alias("run"), pl.lit(model).alias("model"), pl.all()), call.warnings
