"""Why choosers chose what they chose, for `choicegraph explain` and Project.explain.

A saved run has its tables, its coefficients and every choice, so the model can compute the utilities of the choosers
asked about again (core.steps.call). What each label of the utility (`labels:` of the spec) adds to the option taken, set
beside its likeliest rival, is why it was taken (core.choices.weigh); why_words puts it into words. Three questions:

    one choice, or a few    why it took this option and not its best rival
    many, of one option     how those that took it differ from those that could have and did not
    many, of every option   which options were taken, and how many the model expected

The answer says where it is not exact. The tables are as the run ended, so a column that a later step wrote is not what
the model saw: the probabilities then differ from those the run logged. Shadow prices of the simulation method close
zones as they fill up, and are kept as they ended, so such a model is explained without them. A kind of step that cannot be called on its own
(`activitysim.cdap`, stops, departures, participation) has only the reasons a run keeps when it is asked to
(`save: reasons:`, core.choices.reasons).
"""

from __future__ import annotations

import functools
import warnings
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...errors import DataError, SpecError
from ...no_alternative import NoAlternative
from ...spec import ChoiceModel
from ..choices.expected import by_simulation, saved_prices
from ..choices.weigh import Weighed
from ..reporting.words import percent
from ..world.log import EACH, Explanation, LogQuery, Names
from . import why_words

if TYPE_CHECKING:
    from ..project import Project

MOST = 200_000  # choices whose utilities are computed, in a few seconds: more are sampled evenly
CANNOT = (SpecError, DataError, KeyError, pl.exceptions.PolarsError)  # what a model that cannot be called again raises
SAME = 0.0005  # a probability further than this from the logged one is another


@dataclass(frozen=True)
class Asked:
    """The choices of one model that a question is about."""

    project: Project
    model: str
    names: Names
    choices: pl.DataFrame  # key, option, prob, weight, margin of the choosers asked about, whatever they took
    inside: np.ndarray | None  # the options asked about (None: each chooser's own)
    detail: bool  # a table of every term, rather than sentences

    def weigh(self, choices: pl.DataFrame, rivals: int = 1, draws: bool = False) -> tuple[Weighed, list[str]]:
        """The choices weighed, and what is not as the run had it."""
        priced = not by_simulation(saved_prices(self.project, self.model))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # the answer says what differs, and only when something does
            left = choices
            while True:
                call = self.project.model(self.model, sample="run", shadow="run" if priced else None)
                call.only = left["key"]
                try:
                    found = call.weigh(left, self.inside, rivals, draws)
                    break
                except NoAlternative as exc:  # what they chose from has gone blank since: the others may be fine
                    others = left.filter(~pl.col("key").is_in(pl.Series(exc.ids, dtype=pl.Int64).implode()))
                    if others.height in (0, left.height):
                        raise
                    left = others
        return found, self._differs(found, choices, priced, call.warnings if self.detail else [])

    def _differs(self, found: Weighed, choices: pl.DataFrame, priced: bool, why: list[str]) -> list[str]:
        """What to say when the saved tables do not give the choices and the probabilities the run logged. why: what a
        table of every term adds."""
        both = found.choosers.drop_nulls("taken").join(choices.select("key", "prob"), on="key")
        other, n = both.filter((pl.col("taken") - pl.col("prob")).abs() > SAME), choices.height
        gone = n - both.height
        out = []
        if other.height or (gone and not priced):
            because = "steps after the model changed what it reads; take the reasons as a guide"
            if not priced:
                because = "the run keeps only its last shadow prices, which close zones that were open earlier; the chances here are without them"
            logged = f"the run gave this choice {percent(choices['prob'][0])}, not the chance here"
            many = f"{other.height:,} of these {n:,} chances are not what the run had"
            out.append(f"{logged if n == 1 else many}, because {because}")
        if gone:
            which = "this choice" if n == 1 else f"{gone:,} of these {n:,} choices"
            out.append(f"{which} cannot be made again from what the run saved")
        return out + (why if out else [])


def explain(project: Project, model: str, top: int = 3, detail: bool = False, **where) -> Explanation:
    """Why the choosers of a model chose what they chose; where filters as ChoiceLog.where does."""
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
        return _parts_of_each(project, query, top)
    asked = Asked(project, model, _names(project, model), choices, _options(query, of_option), detail)
    if asked.inside is not None and choices.height == 1 and choices["option"][0] not in asked.inside:
        who, took = asked.names.chooser(choices["key"][0]), asked.names.option(choices["option"][0])
        raise DataError(f"{model}: {who} took {took}; leave out {_said(of_option)} to see why")
    try:
        if asked.inside is not None and choices.height > 1:
            return _group(asked, " and ".join(asked.names.filter(k, v) for k, v in of_option.items()), top)
        if choices.height > EACH:
            return _overall(asked)
        return _each(asked, top)
    except CANNOT as exc:
        return _kept(query, top, _first_line(exc))


def _parts_of_each(project: Project, query: LogQuery, top: int) -> Explanation:
    """A fractional run, where each chooser takes a part of every option: the terms' mean pull toward the options
    asked about, from the reasons the run kept or else worked out now."""
    told = query.told(top)
    if told.terms.height:
        return told
    rows = _even(query.frame.filter(pl.col("run") == project.run_id), MOST)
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


def _names(project: Project, model: str) -> Names:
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


def _weight(choices: pl.DataFrame) -> float:
    return float(choices["weight"].sum())


def _even(frame: pl.DataFrame, most: int) -> pl.DataFrame:
    """At most this many rows, evenly spaced."""
    return frame if frame.height <= most else frame[np.linspace(0, frame.height - 1, most).round().astype(int)]


def _each(asked: Asked, top: int) -> Explanation:
    """One choice, or each of a few."""
    choices = asked.choices.sort("key")
    one = choices.height == 1
    found, notes = asked.weigh(choices, rivals=2, draws=asked.detail)
    text = why_words.one if one or asked.detail else why_words.line
    cases = [why_words.Case.of(asked.names, found, row) for row in choices.iter_rows(named=True)]
    said = [text(case, top, asked.detail) for case in cases]
    terms = found.parts.join(found.places.select("key", "place", "option"), on=["key", "place"])
    terms = terms.select(
        "key",
        "place",
        pl.col("option").replace_strict(_labels(asked.names, terms["option"]), return_dtype=pl.String),
        "label",
        "value",
    )
    head = [] if one or asked.detail else [asked.names.many(_weight(choices))]
    return _explanation([*head, *said], "\n\n" if asked.detail else "\n", notes, terms, choices)


def _labels(names: Names, options: pl.Series) -> dict[int, str]:
    return {o: names.option(o) for o in options.unique()}


def _overall(asked: Asked) -> Explanation:
    """Which options many choosers took, and how many the model expected."""
    some = _even(asked.choices, MOST)
    found, notes = asked.weigh(some)
    scale = _weight(asked.choices) / _weight(some.join(found.choosers, on="key", how="semi"))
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
    text = why_words.overall(asked.names, _weight(asked.choices), table, lucky)
    if some.height < asked.choices.height:
        notes = [_sampled(some, asked.choices), *notes]
    terms = table.with_columns(
        pl.col("option").replace_strict(_labels(asked.names, table["option"]), return_dtype=pl.String)
    )
    return _explanation([text], "\n", notes, terms, asked.choices)


def _sampled(some: pl.DataFrame, every: pl.DataFrame) -> str:
    return f"worked out from an even sample of {some.height:,} of the {every.height:,} choices"


def _group(asked: Asked, option: str, top: int) -> Explanation:
    """How the choosers that took an option differ from those that could have and did not."""
    assert asked.inside is not None
    is_in = pl.col("option").is_in(asked.inside)
    sides = [asked.choices.filter(is_in), asked.choices.filter(~is_in)]
    some = [_even(side, MOST) for side in sides]
    found, notes = asked.weigh(pl.concat(some))
    weights = pl.concat(
        part.select("key", "weight", side=pl.lit(i), scale=pl.lit(_weight(side) / (_weight(part) or 1.0)))
        for i, (side, part) in enumerate(zip(sides, some))
    ).with_columns(pl.col("weight") * pl.col("scale"))
    group = why_words.Group.of(asked.names, option, found, weights)
    if any(part.height < side.height for side, part in zip(sides, some)):
        notes = [_sampled(pl.concat(some), asked.choices), *notes]
    text = why_words.group_table(group) if asked.detail else why_words.group(group, top)
    return _explanation([text], "\n", notes, group.terms, sides[0])


def _explanation(said: list[str], between: str, notes: list[str], terms: pl.DataFrame, of: pl.DataFrame) -> Explanation:
    text = between.join(said) + "".join(f"\n\nNote: {note}." for note in notes)
    return Explanation(text, terms, _weight(of))


def _kept(query: LogQuery, top: int, why: str) -> Explanation:
    """What the log alone says, for a model whose utilities cannot be computed again."""
    told, model = query.told(top), query.filters["model"]
    if told.terms.height:
        return told
    keeps = query.log.models[model].reasons
    how = f"so run it with {query.how_to_keep()}" if keeps else "and this kind of model keeps no reasons"
    note = f"why is not known. The saved run cannot work out {model} again ({why}), {how}"
    return Explanation(f"{told.text}\n\nNote: {note}.", told.terms, told.count)
