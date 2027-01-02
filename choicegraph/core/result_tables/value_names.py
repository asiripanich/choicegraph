"""What a value stands for, where a column holds a number or a short name: its text in entities.yaml (`codes:`) or, for a column that
holds which row of a file a model chose (`alternatives_from:` with `files:`), what that row says.

    ptype = 1                           "full-time worker"                its codes: text
    school_escorting_outbound = 1       "no one is escorted"              the row's own text
    vehicle_type_id = 7                 "SUV, hybrid, 2015"               its texts, and the number that tells it from others
    non_mandatory_tour_frequency = 16   "escort 1, shopping 2"            the row's numbers, without those that are zero
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from functools import cached_property
from pathlib import Path
from types import MappingProxyType

import polars as pl

from ...errors import ChoicegraphError
from ..packages.declarations import Declarations
from ..steps.steps import ModelStep
from ..tables import table_formulas as cexpr
from ..world.inputs import read_input

MANY = 2000  # rows of a file of alternatives that are given a text each

HOURS = ("start", "end", "depart", "first_depart")  # the columns that a schedule fills, each with a period of the day

Name = tuple[str, str]  # a table and a column of it


class Meanings:
    def __init__(self, decl: Declarations, packages: list[str]) -> None:
        self.decl, self.packages = decl, packages
        self._read: dict[str, dict[object, str]] = {}

    @cached_property
    def _alternatives(self) -> tuple[dict[str, Path | pl.DataFrame], dict[Name, str]]:
        """(a table of alternatives -> its file, or the rows a spec lists; a column -> the table of alternatives that it holds
        a row's key of). Reads every model's spec, so only a column that entities.yaml has no text for asks for it."""
        files: dict[str, Path | pl.DataFrame] = {}
        chosen: dict[Name, str] = {}
        decl = self.decl
        for step in (s for name in self.packages for s in decl.packages[name].steps if isinstance(s, ModelStep)):
            try:
                model = step.load()
            except ChoicegraphError:  # check and the run say what is wrong with it: the others have their texts
                continue
            table = getattr(model, "alternatives_from", None)
            for named, path in (getattr(model, "files", None) or {}).items():
                files.setdefault(named, Path(path))
            if table is None:
                continue
            if model.alternatives_table is not None:
                files.setdefault(table, model.alternatives_table)
            # a model that splits the time of a trip among its stops has a table of lengths, and fills `depart` with a period
            if step.as_column is not None and step.as_column[1] is None and step.as_column[0] not in HOURS:
                chosen.setdefault((model.choosers, step.as_column[0]), table)
        for link in decl.links.values():
            if not link.many:
                chosen.setdefault((link.source, link.name), link.target)
        return files, chosen

    def lists(self, table: str) -> bool:
        """Whether the table is a list of alternatives that a model's spec has in a file."""
        return table in self._alternatives[0]

    def of(self, table: str, name: str) -> dict[object, str]:
        """A value of the column (or of the one that a link path leads to) -> what it stands for; empty where nothing says it."""
        if self.decl.resolve_path(table, name) is None:
            at = (table, name)  # a column that a step makes and entities.yaml does not have
        else:
            at = way(self.decl, table, name)[-1]
        about = self.decl.entities[at[0]].attrs.get(at[1])
        said = {} if about is None else {value: str(text) for value, text in about.codes.items() if text}
        return said or self.rows(self._alternatives[1].get(at))

    def rows(self, table: str | None) -> dict[object, str]:
        """The key of each row of a table of alternatives -> what the row says."""
        if table is None or not self.lists(table):
            return {}
        if table not in self._read:
            its, entity = self._alternatives[0][table], self.decl.entities.get(table)
            key = table if entity is None else entity.key
            try:
                rows = its if isinstance(its, pl.DataFrame) else read_input(its, comment="#")
            except (ChoicegraphError, OSError, pl.exceptions.PolarsError):  # the run says what is wrong with the file
                return {}
            codes = {} if entity is None else {name: about.codes for name, about in entity.attrs.items()}
            self._read[table] = _says(rows if key in rows.columns else rows.with_row_index(key), key, codes)
        return self._read[table]


def _says(rows: pl.DataFrame, key: str, codes: Mapping[str, Mapping] = MappingProxyType({})) -> dict[object, str]:
    """codes: what entities.yaml has for the values of a column."""
    others = [c for c in rows.columns if c != key]
    words = [c for c in others if rows[c].dtype == pl.String]
    if rows.height > MANY:
        return {}
    if words:
        texts = {c: codes.get(c, {}) for c in words}
        said = [
            ", ".join(str(texts[c].get(w) or w) for c, w in zip(words, its) if w)
            for its in rows.select(words).iter_rows()
        ]
        if rows.select(words).is_duplicated().any():
            whole = (c for c in others if rows[c].dtype.is_integer())
            tells = next((c for c in whole if rows.select(*words, c).is_unique().all()), None)
            said = said if tells is None else [f"{text}, {n}" for text, n in zip(said, rows[tells])]
    elif others and all(rows[c].dtype.is_integer() for c in others):
        numbers = [c for c in others if not _is_total(rows, c, others)]
        each = rows.select(numbers).iter_rows()
        said = [", ".join(f"{c} {n}" for c, n in zip(numbers, its) if n) or "none" for its in each]
    else:  # measurements: they tell the rows apart, and do not say what a row is
        return {}
    return {value: text for value, text in zip(rows[key], said) if text}


def _is_total(rows: pl.DataFrame, name: str, among: list[str]) -> bool:
    """Whether the column adds up all the others."""
    others = [c for c in among if c != name]
    return len(others) > 1 and bool((rows.select(pl.sum_horizontal(others)).to_series() == rows[name]).all())


def way(decl: Declarations, table: str, name: str) -> list[Name]:
    """The links that lead to the values of a column, and the column that holds them, last. A column whose formula is another
    column or a link path leads on to that one."""
    *links, name = name.split(".")
    out = []
    for each in links:
        link = decl.link(table, each)
        assert link is not None  # the column was found, or is one of entities.yaml
        out.append((table, each))
        table = link.target
    formula = decl.entities[table].derived.get(name)
    if formula is not None and isinstance(tree := cexpr.parse(formula), ast.Name | ast.Attribute):
        return [*out, *way(decl, table, ast.unparse(tree))]
    return [*out, (table, name)]
