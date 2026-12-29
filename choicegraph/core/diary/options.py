"""What an option of a model is, so that a screen can show it: a zone, hours of the day, or a thing with a name.

of("workplace_location", 612)                Option(zone=612)
of("mandatory_tour_scheduling_work", 54)     Option(hours=(8.0, 17.0))
of("trip_scheduling", 9)                     Option(hours=(9.0,))
of("cdap", 0)                                Option(value="M", text="mandatory", column="cdap_activity")
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property

import polars as pl

from ...data import key_text, key_texts
from ...errors import ChoicegraphError, DataError, SpecError
from ..packages.depends import ALL, node_id
from ..panels.meaning import HOURS, Meanings
from ..steps.steps import ModelStep
from .opened import OpenRun

START, END = "start", "end"  # what a table of hours calls the first and the last, and the choosers of a schedule too


@dataclass(frozen=True)
class Option:
    """What it is: `zone`, `hours`, or a `value` with the project's own `text` for it, where it has one."""

    zone: int | None = None
    hours: tuple[float, ...] | None = (
        None  # when a trip leaves, or when a tour leaves and is back: 7.5 for half past seven
    )
    value: str = ""
    text: str = ""
    column: str = ""  # the column of the choosers that holds it, which words.yaml may know


class Options:
    def __init__(self, run: OpenRun) -> None:
        self.run = run
        self.meanings = Meanings(run.decl, run.project.packages)
        self._readers: dict[str, Callable[[int], Option]] = {}
        self._holders: dict[str, Callable[[int, Mapping[str, object]], int | None]] = {}
        self._changers: dict[str, list[tuple[str, bool]]] = {}

    def of(self, model: str, option: int) -> Option:
        """What a choice of this model took. model: a name of the choice log."""
        if model not in self._readers:
            self._readers[model] = self._reader(model)
        return self._readers[model](option)

    def now(self, model: str, option: int, row: Mapping[str, object]) -> Option | None:
        """What the run ended with in the place of this option, where a later step changed it. None where it did not, and where
        that is not certain. row: of the chooser, with the columns that the run's steps made."""
        if model not in self._holders:
            self._holders[model] = self._holder(model)
        has = self._holders[model](option, row)
        return None if has is None or has == option else self.of(model, has)

    def changers(self, model: str) -> list[tuple[str, bool]]:
        """The steps of the run after this model's that write what it chose, by their labels, and of each whether it is a model of
        the same choosers, which changes only the rows that it chose for itself."""
        if model not in self._changers:
            self._changers[model] = self._after(model)
        return self._changers[model]

    def _after(self, model: str) -> list[tuple[str, bool]]:
        step, table, decl = self.step(model), self.run.project.log.models[model].chooser, self.run.decl
        plan = [(p, i, decl.packages[p].steps[i]) for p, i in self.run.project.plan.steps]
        at = next((k for k, (*_, one) in enumerate(plan) if one is step), None)
        if step is None or at is None:
            return []
        try:
            writes = {t.step: t.writes for t in self.run.project.graph.touched}
        except (SpecError, DataError, OSError, KeyError, ValueError):
            # the project can't be read any more, so nothing says who writes what
            return []
        of = {
            s.label: info.chooser for m, info in self.run.project.log.models.items() if (s := self.step(m)) is not None
        }
        held = (step.as_column or (step.options.get("link"),))[0]
        columns = {START, END} if held is None else {held}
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
    def _every(self) -> list[ModelStep]:
        packages = (self.run.decl.packages[name] for name in self.run.project.packages)
        return [s for p in packages for s in p.steps if isinstance(s, ModelStep)]

    @cached_property
    def _steps(self) -> dict[str, ModelStep]:
        return {s.label: s for s in self._every}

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

    @cached_property
    def nests(self) -> dict[str, list[str]]:
        """An alternative of a nested logit -> the nests it is in, the nearest first."""
        out: dict[str, list[str]] = {}
        for step in self._every:
            try:
                nests = getattr(step.load(), "nests", ())
            except ChoicegraphError:
                continue
            above = {member: nest.name for nest in nests for member in nest.members}
            for name in above:
                if name not in out:
                    at, out[name] = name, []
                    while (at := above.get(at, "")) and at not in out[name]:
                        out[name].append(at)
        return out

    # ------------------------------------------------------------------ how a model's options are read
    def _reader(self, model: str) -> Callable[[int], Option]:
        info, step = self.run.project.log.models[model], self.step(model)
        if info.alternatives is not None and info.alternatives == self.run.tables.zones:
            return lambda option: Option(zone=option)
        column = "" if step is None or step.as_column is None else step.as_column[0]
        labels = info.labels
        if labels is None and info.alternatives is None:  # the option is what the column holds: a period
            return lambda option: self._when(option) if column in HOURS else Option(value=str(option), column=column)
        windows = {} if step is None or labels is None else self._windows(_spec(step))
        said = self.meanings.rows(info.alternatives)
        if not said and column and info.chooser in self.run.decl.entities:
            said = self.meanings.of(info.chooser, column)
        texts = {key_text(value): text for value, text in said.items()}

        def read(option: int) -> Option:
            label = key_text(option if labels is None or not 0 <= option < len(labels) else labels[option])
            if label in windows:
                return self._when(*windows[label])
            return Option(value=label, text=texts.get(label) or "", column=column)

        return read

    def _holder(self, model: str) -> Callable[[int, Mapping[str, object]], int | None]:
        """How a row says which option of the model it holds; None for no telling. A value that is none of the model's options is
        no telling either, as a step may have written the same thing in other words."""
        info, label = self.run.project.log.models[model], self._named.get(model, model)
        alike = [step for step in self._every if step.label == label]
        if (
            len(alike) != 1
        ):  # a round of a step has a name of its own, and two packages may share one: which filled what?
            return lambda option, row: None
        step, labels = alike[0], info.labels
        spec = _spec(step)
        if step.as_column is None and labels is not None:
            keep = getattr(getattr(spec, "sequence", None), "keep", ())
            its = self._windows(spec) if {START, END} <= set(keep) else {}
            windows = [its.get(key_text(label)) for label in labels]
            return lambda option, row: _window(windows, option, row)
        column, one = step.as_column or (step.options.get("link", ""), None)
        if labels is None:  # the column holds the option itself
            known = (
                self._keys(spec, info.alternatives) if info.alternatives else self.run.hours if column in HOURS else ()
            )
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
        table, entity = getattr(spec, "alternatives_table", None), self.run.decl.entities.get(name)
        if table is not None:
            return frozenset(table[table.columns[0]].to_list())
        keys = None if entity is None else self.run.columns.stored(name, entity.key)
        return frozenset(() if keys is None else keys.to_list())

    def _when(self, *periods: int) -> Option:
        hours = [self.run.hours.get(period) for period in periods]
        if None in hours:
            return Option(value=" to ".join(map(str, periods)))
        return Option(hours=tuple(hour for hour in hours if hour is not None))

    def _windows(self, spec: object) -> dict[str, tuple[int, int]]:
        """The label of each option of a schedule -> the hours it leaves and is back; {} for a model of something else."""
        name, table = getattr(spec, "alternatives_from", None), getattr(spec, "alternatives_table", None)
        if name is None:
            return {}
        if table is None:
            entity = self.run.decl.entities.get(name)
            names = () if entity is None else (entity.key, START, END)
            found = [self.run.columns.stored(name, c) for c in names]
            if not found or any(c is None for c in found):
                return {}
            table = pl.DataFrame([c.alias(n) for c, n in zip(found, names) if c is not None])
        if not {START, END} <= set(table.columns):
            return {}
        keys = key_texts(table[table.columns[0]])
        return {k: (int(a), int(b)) for k, a, b in zip(keys, table[START], table[END])}


def _spec(step: ModelStep) -> object:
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
