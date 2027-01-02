"""What the tables of a run hold of its models' choices: which option of a model a row has now, and which later steps may have
changed it, such as one that puts a child in a parent's car. The log keeps what was chosen, and a table what the run ended with.

The Explain tab of the app asks it of one household after another (core.explain.option_names), and `choicegraph explain` of all
the choosers of an answer (core.saved.later_changes)."""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping, Sequence
from functools import cached_property
from typing import TYPE_CHECKING

import polars as pl

from ...data import key_text, key_texts
from ...errors import ChoicegraphError, DataError, SpecError
from ..packages.step_dependencies import ALL, node_id
from ..steps.steps import ModelStep

if TYPE_CHECKING:
    from ..project import Project

START, END = "start", "end"  # what a table of hours calls the first and the last, and the choosers of a schedule too


class Held:
    def __init__(
        self,
        project: Project,
        stored: Callable[[str, str], pl.Series | None],
        periods: Callable[[str, str], Collection[int]],
    ) -> None:
        """project: the run's, with or without its tables. stored: a column of a table. periods: a model and the column it fills,
        where that holds the option itself and no table has the options -> those that there are."""
        self.project, self._stored, self._periods = project, stored, periods
        self._holders: dict[str, Callable[[int, Mapping[str, object]], int | None]] = {}
        self._changers: dict[str, list[tuple[str, bool]]] = {}

    def holds(self, model: str, option: int, row: Mapping[str, object]) -> int | None:
        """The option of the model that the row holds: this one where no later step changed it. None where that is not certain. row: of
        the chooser, with the columns that the run's steps made."""
        if model not in self._holders:
            self._holders[model] = self._holder(model)
        return self._holders[model](option, row)

    def columns(self, model: str) -> tuple[str, ...]:
        """The columns of the choosers that hold what the model chose; () for a model that no step of the project is."""
        step = self.step(model)
        if step is None:
            return ()
        held = (step.as_column or (step.options.get("link"),))[0]
        return (START, END) if held is None else (held,)

    def changed_by(self, model: str) -> list[tuple[str, pl.Series | None]]:
        """The labels of `changers`, each with the keys of the choosers that it chose for; None where it may have changed any."""
        log = self.project.log

        def chose(label: str) -> pl.Series:
            its = [m for m in log.models if (step := self.step(m)) is not None and step.label == label]
            return pl.concat([log.choices(m, columns=["key"])["key"] for m in its])

        return [(label, chose(label) if own else None) for label, own in self.changers(model)]

    def changers(self, model: str) -> list[tuple[str, bool]]:
        """The steps of the run after this model's that write what it chose, by their labels, and of each whether it is a model of
        the same choosers, which changes only the rows that it chose for itself."""
        if model not in self._changers:
            self._changers[model] = self._after(model)
        return self._changers[model]

    def _after(self, model: str) -> list[tuple[str, bool]]:
        step, table, decl = self.step(model), self.project.log.models[model].chooser, self.project.declarations
        plan = [(p, i, decl.packages[p].steps[i]) for p, i in self.project.plan.steps]
        at = next((k for k, (*_, one) in enumerate(plan) if one is step), None)
        if step is None or at is None:
            return []
        try:
            writes = {t.step: t.writes for t in self.project.graph.touched}
        except (SpecError, DataError, OSError, KeyError, ValueError):
            # the project can't be read any more, so nothing says who writes what
            return []
        of = {s.label: info.chooser for m, info in self.project.log.models.items() if (s := self.step(m)) is not None}
        columns = {*self.columns(model)}
        out = list[tuple[str, bool]]()
        for package, i, one in plan[at + 1 :]:
            wrote = {column for where, column in writes.get(node_id(package, i), ()) if where == table}
            if isinstance(one, ModelStep) and table not in (one.options.get("writes") or ()):
                if columns & wrote:  # one that writes the whole table without a hook that says so only adds rows to it
                    out.append((one.label, of.get(one.label) == table))
            elif wrote & {ALL, *columns}:
                out.append((one.label, False))
        return out

    @cached_property
    def every(self) -> list[ModelStep]:
        packages = (self.project.declarations.packages[name] for name in self.project.packages)
        return [s for p in packages for s in p.steps if isinstance(s, ModelStep)]

    @cached_property
    def _steps(self) -> dict[str, ModelStep]:
        return {s.label: s for s in self.every}

    def step(self, model: str) -> ModelStep | None:
        """The step that logs its choices under this name: its own, one that a step makes of its name for each of several
        rounds (vehicle_allocation_1), or the `model:` of its spec."""
        if model in self._steps:
            return self._steps[model]
        begins = [label for label in self._steps if model.startswith((f"{label}_", f"{label}."))]
        return self._steps.get(self._named.get(model) or max(begins, key=len, default=""))

    @cached_property
    def _named(self) -> dict[str, str]:
        """The name that a step's spec gives its model -> the step, of those that go by another name than their file."""
        out = {}
        for label, step in self._steps.items():
            try:
                name = getattr(step.load(), "name", label)
            except ChoicegraphError:  # one that cannot be read has no name to go by
                continue
            if name != label:
                out[name] = label
        return out

    def _holder(self, model: str) -> Callable[[int, Mapping[str, object]], int | None]:
        """How a row says which option of the model it holds; None for no telling. A value that is none of the model's options is
        no telling either, as a step may have written the same thing in other words."""
        info, label = self.project.log.models[model], self._named.get(model, model)
        alike = [step for step in self.every if step.label == label]
        if (
            len(alike) != 1
        ):  # a round of a step has a name of its own, and two packages may share one: which filled what?
            return lambda option, row: None
        step, labels = alike[0], info.labels
        spec = spec_of(step)
        if step.as_column is None and labels is not None:
            keep = getattr(getattr(spec, "sequence", None), "keep", ())
            its = self.windows(spec) if {START, END} <= set(keep) else {}
            windows = [its.get(key_text(label)) for label in labels]
            return lambda option, row: _window(windows, option, row)
        column, one = step.as_column or (step.options.get("link", ""), None)
        if labels is None:  # the column holds the option itself
            known = self._keys(spec, info.alternatives) if info.alternatives else self._periods(model, column)
            return lambda option, row: has if (has := _whole(row.get(column))) in known else None
        at = {key_text(label): i for i, label in enumerate(labels)}
        if one is None:
            return lambda option, row: None if (value := row.get(column)) is None else at.get(key_text(value))
        # as: {works_at_home: home} holds a yes or a no, and a no says enough only where there is one other option
        others = [i for i, label in enumerate(labels) if key_text(label) != key_text(one)]
        flags = {1: at.get(key_text(one)), 0: others[0] if len(others) == 1 else None, None: None}
        return lambda option, row: flags.get(_whole(row.get(column), flag=True))

    def _keys(self, spec: object, name: str) -> Collection[int]:
        """The keys of the alternatives that a model has in a table, its own or the run's."""
        table, entity = getattr(spec, "alternatives_table", None), self.project.declarations.entities.get(name)
        if table is not None:
            return frozenset(table[table.columns[0]].to_list())
        keys = None if entity is None else self._stored(name, entity.key)
        return frozenset(() if keys is None else keys.to_list())

    def windows(self, spec: object) -> dict[str, tuple[int, int]]:
        """The label of each option of a schedule -> the hours it leaves and is back; {} for a model of something else."""
        name, table = getattr(spec, "alternatives_from", None), getattr(spec, "alternatives_table", None)
        if name is None:
            return {}
        if table is None:
            entity = self.project.declarations.entities.get(name)
            names = () if entity is None else (entity.key, START, END)
            found = [self._stored(name, c) for c in names]
            if not found or any(c is None for c in found):
                return {}
            table = pl.DataFrame([c.alias(n) for c, n in zip(found, names) if c is not None])
        if not {START, END} <= set(table.columns):
            return {}
        keys = key_texts(table[table.columns[0]])
        return {k: (int(a), int(b)) for k, a, b in zip(keys, table[START], table[END])}


def spec_of(step: ModelStep) -> object:
    """The step's spec; None for one that can't be read, as the run holds what was chosen whatever became of the spec."""
    try:
        return step.load()
    except ChoicegraphError:
        return None


def _window(windows: Sequence[tuple[int, int] | None], option: int, row: Mapping[str, object]) -> int | None:
    """The option with the hours that the row holds: this one where it has them, as several may have the same."""
    hours = _whole(row.get(START)), _whole(row.get(END))
    if 0 <= option < len(windows) and windows[option] == hours:
        return option
    return next((i for i, window in enumerate(windows) if window == hours), None)


def _whole(value: object, flag: bool = False) -> int | None:
    """The whole number that a column holds; None for anything else. flag: a yes or a no counts as 1 or 0."""
    if not isinstance(value, int | float) or (isinstance(value, bool) and not flag) or not math.isfinite(value):
        return None
    return int(value) if value == int(value) else None
