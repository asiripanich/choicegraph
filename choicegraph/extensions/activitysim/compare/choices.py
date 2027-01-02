"""What ActivitySim chose, in the options of the project's own models, and what an option is called.

The two sides hold a choice differently: a name, the key of a zone, a tour's start and end hours, a flag, a link to a
row. `Theirs.of` reads ActivitySim's tables after a step as the choice log of the project's model would have it, and
`Theirs.labels` turns an option back into words.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import numpy as np
import polars as pl

from choicegraph.core.choices.choice import ChoiceResult
from choicegraph.core.steps.steps import ModelStep
from choicegraph.data import RowIndex, positions

from .check_choices import Choices
from .columns import differing
from .set_tables import Tables, column_of, ids_in, whole


class Theirs:
    """ActivitySim's choices, read from its tables."""

    def __init__(self, tables: Tables):
        self.tables, self.project = tables, tables.project

    def of(self, step: ModelStep, model: Any, after: int) -> pl.DataFrame | None:
        """(key, option): what ActivitySim chose for each chooser, as the choice log holds a choice; None where its
        tables do not say."""
        name = model.choosers
        theirs = self.tables.theirs(name, after)
        if theirs is None:
            return None
        key = pl.col(theirs.columns[0]).cast(pl.Int64).alias("key")
        sequence = getattr(model, "sequence", None)
        if sequence is not None and set(sequence.keep) & set(theirs.columns):
            alts, alt_id = self._alternatives(model)
            shared = [c for c in sequence.keep if c in theirs.columns and not alts[c].dtype.is_float()]
            option = pl.int_range(pl.len(), dtype=pl.Int64) if sequence.timetable else pl.col(alt_id).cast(pl.Int64)
            text = [c for c in shared if alts[c].dtype == pl.String]
            same = [pl.col(c).cast(pl.String if c in text else pl.Float64) for c in shared]
            return theirs.select(key, *same).join(alts.select(*same, option.alias("option")), on=shared).drop(shared)
        if "link" in step.options:
            link = self.project.declarations.link(name, step.options["link"])
            column = None if link is None else column_of(link, theirs.columns)
            if column is None:
                return None
            return theirs.select(key, ids_in(column).alias("option")).drop_nulls()
        if step.as_column is None or step.as_column[0] not in theirs.columns:
            return None
        column, label = step.as_column
        if getattr(model, "alternatives_from", None) is not None:
            return theirs.select(key, pl.col(column).cast(pl.Int64).alias("option")).drop_nulls()
        names = names_of(model)
        if label is None:
            text_of = whole(theirs[column]).cast(pl.String)
        else:  # a flag: which of the two alternatives it stands for
            other = [n for n in names if n != label]
            if len(other) != 1:
                return None
            text_of = theirs[column].cast(pl.Int64).replace_strict([0, 1], [other[0], label], default=None)
        chosen = text_of.replace_strict(names, list(range(len(names))), default=None, return_dtype=pl.Int64)
        return pl.DataFrame({"key": theirs.select(key)["key"], "option": chosen}).drop_nulls()

    def of_result(self, step: ModelStep, model: Any, result: ChoiceResult, stay: str, after: int) -> Choices | None:
        """The choices of a step that went on with its own, from what it logged; None where ActivitySim's tables do not
        say what it chose. stay: the setting that names the alternative of those whom ActivitySim's table keeps."""
        theirs = self.tables.theirs(model.choosers, after)
        if stay:
            kept_as = names_of(model).index(str(step.own_options(self.project.declarations)[stay]))
            kept = [] if theirs is None else theirs[theirs.columns[0]].to_list()
            their = np.where(np.isin(result.keys, kept), kept_as, 1 - kept_as)
        elif step.as_column is not None and result.labels is None and theirs is not None:  # the option is the value
            row = positions(theirs[theirs.columns[0]].to_numpy(), result.keys)
            their = whole(theirs[step.as_column[0]])[row].fill_null(-1).cast(pl.Int64).to_numpy()
        elif result.labels is not None and (chosen := self.of(step, model, after)) is not None:
            their = np.append(chosen["option"].to_numpy(), -1)[RowIndex(chosen["key"].to_numpy()).find(result.keys)]
        else:
            return None
        unknown = np.full(len(result.keys), np.nan)
        return Choices(result.keys, result.options, their, result.prob, unknown, unknown, unknown, unknown > 0)

    def said(
        self, step: ModelStep, model: Any, fills: Mapping[str, Any], after: int, made: bool = False
    ) -> pl.DataFrame | None:
        """(key, said): the choice of each chooser that had one to make in ActivitySim, in words; None where its tables do
        not say. The others hold an empty value there, or the one that `fills` has for the column. made: only the
        choices that ActivitySim's step made: it wrote another value than was there, or a logsum beside the same one (a
        trip may choose the zone that its half tour goes to, which it held before)."""
        name = model.choosers
        theirs, before = self.tables.theirs(name, after), self.tables.theirs(name, after - 1)
        sequence, link = getattr(model, "sequence", None), step.options.get("link")
        if theirs is None:
            return None
        if sequence is not None and set(sequence.keep) & set(theirs.columns):
            columns = [c for c in sequence.keep if c in theirs.columns]
        elif link is not None:
            decl = self.project.declarations.link(name, link)
            columns = [c for c in [None if decl is None else column_of(decl, theirs.columns)] if c is not None]
        else:
            columns = [step.as_column[0]] if step.as_column and step.as_column[0] in theirs.columns else []
        if not columns:
            return None
        key = theirs.columns[0]
        has = pl.Series([False] * theirs.height)
        for c in columns:
            has |= ~empty(theirs[c], fills.get(c, fills.get(str(link))))
        if made and before is not None:
            has &= self._wrote(theirs, before, [*columns, *(c for c in theirs.columns if "logsum" in c)])
        raw = theirs.select(
            pl.col(key).cast(pl.Int64).alias("key"),
            pl.concat_str([whole(theirs[c]).cast(pl.String) for c in columns], separator="_", ignore_nulls=True),
        )
        raw.columns = ["key", "raw"]
        out, chosen = raw.filter(has), self.of(step, model, after)
        if chosen is None:
            return out.rename({"raw": "said"})
        words = pl.Series(self.labels(model)(chosen["option"].to_numpy()), dtype=pl.String)
        named = chosen.select("key", words.alias("said")).unique("key")
        return out.join(named, on="key", how="left", maintain_order="left").select("key", pl.coalesce("said", "raw"))

    @staticmethod
    def _wrote(theirs: pl.DataFrame, before: pl.DataFrame, columns: list[str]) -> pl.Series:
        """The rows in which one of these columns got a value that it did not hold before."""
        was = theirs.select(pl.first()).join(before, on=theirs.columns[0], how="left", maintain_order="left")
        wrote = pl.Series([False] * theirs.height)
        for c in columns:
            new = pl.Series(differing(theirs[c], was[c])) if c in was.columns else pl.Series([True] * theirs.height)
            wrote |= new & ~empty(theirs[c])
        return wrote

    def labels(self, model: Any, by_value: bool = False) -> Callable[[np.ndarray], list[str | None]]:
        """Options in the words of the tables: a name, a zone's number, a tour's hours. by_value: an option is the value
        itself, though the model's alternatives have names (the hour of a trip)."""
        sequence = getattr(model, "sequence", None)
        table: dict[int, str]
        if by_value:
            table = {}
        elif getattr(model, "alternatives_from", None) is None:
            table = dict(enumerate(names_of(model)))
        elif sequence is None or not sequence.keep:
            table = {}
        else:
            alts, alt_id = self._alternatives(model)
            keep = [c for c in sequence.keep if c in alts.columns and c != "duration" and not alts[c].dtype.is_float()]
            between = " to " if sequence.timetable else "_"
            names = alts.select(pl.concat_str(pl.col(keep or [alt_id]).cast(pl.String), separator=between)).to_series()
            table = dict(zip(range(alts.height) if sequence.timetable else alts[alt_id].to_list(), names.to_list()))
        return lambda options: [table.get(o, None if o < 0 else str(o)) for o in options.tolist()]

    def _alternatives(self, model: Any) -> tuple[pl.DataFrame, str]:
        """The alternatives of a model that chooses in rounds, and their key."""
        if model.alternatives_entity is None:
            return model.alternatives_table, model.alternatives_from
        entity = model.alternatives_entity
        return self.project.view(entity), self.project.declarations.entities[entity].key


def empty(values: pl.Series, fill: Any = None) -> pl.Series:
    """Where a column of ActivitySim's holds what it writes for none: nothing, -1, False, an empty text, or `fill`."""
    if values.dtype.is_float():
        values = values.fill_nan(None)
    none = values.is_null()
    if values.dtype == pl.Boolean:
        return none | ~values.fill_null(False)
    if values.dtype.is_numeric():
        none |= values.fill_null(-1) == -1
        return none if fill is None else none | (values.fill_null(-1) == fill)
    text = values.cast(pl.String).fill_null("")
    return none | text.is_in(["", "-1", "nan", "None"] if fill is None else ["", "-1", "nan", "None", str(fill)])


def names_of(model: Any) -> list[str]:
    names = getattr(model, "alternative_names", None)
    return [str(a) for a in (names if names is not None else model.spec.member_alternatives)]


def columns_of(step: ModelStep, model: Any) -> set[str]:
    """The columns of its choosers that a model step's choice goes to."""
    sequence = getattr(model, "sequence", None)
    named = [step.as_column[0] if step.as_column else None, step.options.get("link")]
    return {c for c in (*named, *(sequence.keep if sequence is not None else ())) if c}
