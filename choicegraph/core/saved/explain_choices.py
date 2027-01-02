"""Why choosers chose what they chose, for `choicegraph explain` and Project.explain.

A saved run has its tables, its coefficients and every choice, so the model can compute the utilities of the choosers
asked about again (core.steps.call_model). What each label of the utility (`labels:` of the spec) adds to the option taken, set
beside its likeliest rival, is why it was taken (core.choices.rival_options); why_words puts it into words. Three questions:

    one choice, or a few    why it took this option and not its best rival
    many, of one option     how those that took it differ from those that could have and did not
    many, of every option   which options were taken, and how many the model expected

A later step may have put something else in the place of what was chosen, such as a parent's car (core.saved.later_changes). The answer
is about the choice of the model, and says what it became.

The answer says where it is not exact. The tables are as the run ended, so a column that a later step wrote is not what
the model saw: the probabilities then differ from those the run logged. Shadow prices of the simulation method close
zones as they fill up, and are kept as they ended, so such a model is explained without them. A choice that is part of a larger
one (a person's day, from the household's) has a part of its own for what the rest adds (Kind.again). A step that cannot
be called on its own (a choice among entities) has only the reasons a run keeps when it is asked to (`save: reasons:`,
core.choices.reasons).
"""

from __future__ import annotations

import functools
import warnings
from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import DataError, SpecError
from ...spec import ChoiceModel
from ..reporting.colour import mark
from ..world.choice_log import EACH, Explanation, LogQuery, Names
from . import explain_words, what_if as changes
from .explain_question import MOST, SAME, Asked, even, explanation, labels, sampled, weight

if TYPE_CHECKING:
    from ..project import Project
    from .later_changes import Ended

CANNOT = (SpecError, DataError, KeyError, pl.exceptions.PolarsError)  # what a model that cannot be called again raises


def explain(
    project: Project,
    model: str,
    top: int = 3,
    detail: bool = False,
    what_if: bool | dict[str, float] = False,
    **where,
) -> Explanation:
    """Why the choosers of a model chose what they chose, or what would have changed it (what_if.py); where filters as
    ChoiceLog.where does."""
    log = project.log
    query = log.where(model=model, **where)
    of_option = {k: v for k, v in where.items() if k == "option" or k.startswith("chosen_")}
    around = (
        query if not of_option else log.where(model=model, **{k: v for k, v in where.items() if k not in of_option})
    )
    choices = _of_run(around, project.run_id)
    if not choices.height:
        raise DataError(f"{model}: the run has no choice of {_said(where)}" if where else f"{model} made no choice")
    if log.models[model].kind == "fractional":
        if what_if:
            raise SpecError(f"{model}: a fractional run draws no choices, so --what-if has none to make again")
        return _parts_of_each(project, query, top)
    asked = Asked(project, model, names_of(project, model), choices, _options(query, of_option), detail)
    if asked.inside is not None and choices.height == 1 and choices["option"][0] not in asked.inside:
        who, took = asked.names.chooser(choices["key"][0]), asked.names.option(choices["option"][0])
        raise DataError(f"{model}: {who} took {took}; leave out {_said(of_option)} to see why")
    option = " and ".join(asked.names.filter(k, v) for k, v in of_option.items())
    if what_if:
        answer = changes.what_if(asked, what_if if isinstance(what_if, dict) else None, option)
        return answer if choices.height == 1 else _with_what_changed(asked, answer)
    try:
        if choices.height == 1:
            return _each(asked, top)
        if asked.inside is not None:
            return _with_what_changed(asked, _group(asked, option, top))
        return _with_what_changed(asked, _overall(asked) if choices.height > EACH else _each(asked, top))
    except CANNOT as exc:
        return _with_what_changed(asked, _kept(query, top, _first_line(exc)))


def shares(project: Project, query: LogQuery) -> str:
    """Every option that the choosers of a query took, with its share (--shares)."""
    from .later_changes import Ended  # it reads the declarations of a project, which has explain

    model = query.filters["model"]
    names = names_of(project, model)
    said = explain_words.shares(names, query.shares())
    if project.log.models[model].kind == "fractional":
        return said
    return said + _noted(Ended.read(project, model, _of_run(query, project.run_id)), names)


def _with_what_changed(asked: Asked, answer: Explanation) -> Explanation:
    return replace(answer, marked=f"{answer.marked}{_noted(asked.ended, asked.names)}")


def _noted(ended: Ended, names: Names) -> str:
    """The note below an answer where a later step changed some of its choices: it is about those that the model made."""
    return "".join(f"\n\n{mark('strong', 'Note:')} {note}." for note in ended.notes(names))


def _parts_of_each(project: Project, query: LogQuery, top: int) -> Explanation:
    """A fractional run, where each chooser takes a part of every option: the terms' mean pull toward the options
    asked about, from the reasons the run kept or else worked out now."""
    told = query.told(top)
    if told.terms.height:
        return told
    rows = even(query.frame.filter(pl.col("run") == project.run_id), MOST)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            call = project.model(query.filters["model"], sample="run")
            call.only = rows["key"].unique()
            found = call.reasons(rows)
    except CANNOT as exc:
        return _kept(query, top, _first_line(exc))
    return query.told(
        top,
        found.select(
            run=pl.lit(project.run_id),
            model=pl.lit(query.filters["model"]),
            key="key",
            option="option",
            term="term",
            value="value",
        ),
    )


def _first_line(exc: Exception) -> str:
    return str(exc.args[0] if exc.args else exc).splitlines()[0].split("; have ")[0]


def _of_run(query: LogQuery, run: str) -> pl.DataFrame:
    """The run's choices in query, the last one of a chooser that chose in several iterations."""
    frame = query.frame.filter(pl.col("run") == run).select("key", "option", "prob", "weight", "margin")
    if query.log.models[query.filters["model"]].kind == "fractional":
        return frame
    return frame.unique("key", keep="last", maintain_order=True)


def _options(query: LogQuery, of_option: dict) -> np.ndarray | None:
    """The options that the filters on what was chosen leave, as the log stores them."""
    if not of_option:
        return None
    model = query.filters["model"]
    found = [query.log._options_of(model, k, v) for k, v in of_option.items()]
    for (k, v), options in zip(of_option.items(), found):
        if not options:
            raise DataError(f"{model}: no option has {k} {v}")
    return functools.reduce(np.intersect1d, found, np.asarray(found[0]))


def names_of(project: Project, model: str) -> Names:
    """What to call the model's choosers and options: a time window of a schedule also by its start and end."""
    names = project.log._names(model)
    try:
        spec = project.model(model).spec
    except SpecError:  # a choice made inside a step that goes by another name
        return names
    if names.labels is None or not isinstance(spec, ChoiceModel) or not spec.sequence or not spec.alternatives_from:
        return names
    table = spec.alternatives_table
    if table is None:
        table = project.world.snapshot().table(spec.alternatives_from)
    says = [
        ", ".join(f"{k} {v}" for k, v in row.items()) for row in table.select(spec.sequence.carry).iter_rows(named=True)
    ]
    about = dict(zip(table[table.columns[0]].cast(pl.String), says))
    return replace(names, about={label: about.get(label, "") for label in names.labels})


def _said(where: dict) -> str:
    return " and ".join(f"{k} {v}" for k, v in where.items())


def _each(asked: Asked, top: int) -> Explanation:
    """One choice, or each of a few."""
    choices = asked.choices.sort("key")
    one = choices.height == 1
    found, notes = asked.weigh(choices, rivals=2, draws=asked.detail, only_run=True)
    text = explain_words.one if one or asked.detail else explain_words.line
    cases = [
        explain_words.Case.of(asked.names, found, row, asked.became(row["key"])).as_run(row["prob"])
        for row in choices.iter_rows(named=True)
    ]
    said = [text(case, top, asked.detail) for case in cases]
    terms = found.parts.join(found.places.select("key", "place", "option"), on=["key", "place"])
    # no terms of a choice whose chance is not the run's: they would not be the run's either (Case.as_run)
    both = found.choosers.join(choices.select("key", "prob"), on="key")
    as_run = both.filter((pl.col("taken") - pl.col("prob")).abs() <= SAME)["key"]
    terms = terms.filter(pl.col("key").is_in(as_run.implode())).select(
        "key",
        "place",
        pl.col("option").replace_strict(labels(asked.names, terms["option"]), return_dtype=pl.String),
        "label",
        "value",
    )
    head = [] if one or asked.detail else [asked.names.many(weight(choices))]
    return explanation([*head, *said], "\n\n" if asked.detail else "\n", notes, terms, choices)


def _overall(asked: Asked) -> Explanation:
    """Which options many choosers took, and how many the model expected."""
    some = even(asked.choices, MOST)
    found, notes = asked.weigh(some)
    scale = weight(asked.choices) / weight(some.join(found.choosers, on="key", how="semi"))
    took = asked.choices.group_by("option").agg(taken=pl.col("weight").sum())
    table = (
        took.join(found.shares.with_columns(pl.col("expected") * scale), on="option", how="full", coalesce=True)
        .with_columns(pl.col("taken", "expected").fill_null(0.0))
        .filter((pl.col("taken") > 0) | (pl.col("expected") >= 0.5))
        .sort("taken", "expected", "option", descending=[True, True, False])
    )
    best_other = found.places.filter(pl.col("place") == 1).select("key", "prob")
    known = found.choosers.filter(pl.col("taken").is_not_null()).join(best_other, on="key", how="left")
    lucky = known.filter(pl.col("taken") >= pl.col("prob").fill_null(0.0)).height / max(known.height, 1)
    text = explain_words.overall(asked.names, weight(asked.choices), table, lucky)
    if some.height < asked.choices.height:
        notes = [sampled(some, asked.choices), *notes]
    terms = table.with_columns(
        pl.col("option").replace_strict(labels(asked.names, table["option"]), return_dtype=pl.String)
    )
    return explanation([text], "\n", notes, terms, asked.choices)


def _group(asked: Asked, option: str, top: int) -> Explanation:
    """How the choosers that took an option differ from those that could have and did not. option: what the options asked about are called."""
    assert asked.inside is not None
    is_in = pl.col("option").is_in(asked.inside)
    sides = [asked.choices.filter(is_in), asked.choices.filter(~is_in)]
    some = [even(side, MOST) for side in sides]
    found, notes = asked.weigh(pl.concat(some))
    weights = pl.concat(
        part.select("key", "weight", side=pl.lit(i), scale=pl.lit(weight(side) / (weight(part) or 1.0)))
        for i, (side, part) in enumerate(zip(sides, some))
    ).with_columns(pl.col("weight") * pl.col("scale"))
    if any(part.height < side.height for side, part in zip(sides, some)):
        notes = [sampled(pl.concat(some), asked.choices), *notes]
    group = explain_words.Group.of(asked.names, option, found, weights)
    text = explain_words.group_table(group) if asked.detail else explain_words.group(group, top)
    return explanation([text], "\n", notes, group.terms, sides[0])


def _kept(query: LogQuery, top: int, why: str) -> Explanation:
    """What the log alone says, for a model whose utilities cannot be computed again."""
    told, model = query.told(top), query.filters["model"]
    if told.terms.height:
        return told
    keeps = query.log.models[model].reasons
    how = f"so run it with {query.how_to_keep()}" if keeps else "and this kind of model keeps no reasons"
    note = f"why is not known. The saved run cannot work out {model} again ({why}), {how}"
    return Explanation(f"{told.marked}\n\n{mark('strong', 'Note:')} {note}.", told.terms, told.count)
