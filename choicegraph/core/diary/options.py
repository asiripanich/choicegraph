"""What an option of a model is, so that a screen can show it: a zone, hours of the day, or a thing with a name.

of("workplace_location", 612)                Option(zone=612)
of("mandatory_tour_scheduling_work", 54)     Option(hours=(8.0, 17.0))
of("trip_scheduling", 9)                     Option(hours=(9.0,))
of("cdap", 0)                                Option(value="M", text="mandatory", column="cdap_activity")
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property

import polars as pl

from ...errors import ChoicegraphError
from ..dashboard.about import HOURS
from ..panels.meaning import Meanings
from ..steps.steps import ModelStep
from .opened import OpenRun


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

    def of(self, model: str, option: int) -> Option:
        """What a choice of this model took. model: a name of the choice log."""
        if model not in self._readers:
            self._readers[model] = self._reader(model)
        return self._readers[model](option)

    @cached_property
    def _steps(self) -> dict[str, ModelStep]:
        packages = (self.run.decl.packages[name] for name in self.run.project.packages)
        return {s.label: s for p in packages for s in p.steps if isinstance(s, ModelStep)}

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

    # ------------------------------------------------------------------ how a model's options are read
    def _reader(self, model: str) -> Callable[[int], Option]:
        info, step = self.run.project.log.models[model], self.step(model)
        if info.alternatives is not None and info.alternatives == self.run.tables.zones:
            return lambda option: Option(zone=option)
        column = "" if step is None or step.as_column is None else step.as_column[0]
        labels = info.labels
        if labels is None and info.alternatives is None:  # the option is what the column holds: a period
            return lambda option: self._when(option) if column in HOURS else Option(value=str(option), column=column)
        spec = None
        if step is not None:
            try:
                spec = step.load()
            except ChoicegraphError:  # the run holds what was chosen, whatever became of the spec
                spec = None
        windows = {} if spec is None or labels is None else self._windows(spec)
        said = self.meanings.rows(info.alternatives)
        if not said and column and info.chooser in self.run.decl.entities:
            said = self.meanings.of(info.chooser, column)

        def read(option: int) -> Option:
            label = str(option) if labels is None else labels[option] if 0 <= option < len(labels) else str(option)
            if label in windows:
                return self._when(*windows[label])
            text = said.get(label) or (said.get(int(label)) if label.lstrip("-").isdigit() else None)
            return Option(value=label, text=text or "", column=column)

        return read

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
            names = () if entity is None else (entity.key, "start", "end")
            found = [self.run.columns.stored(name, c) for c in names]
            if not found or any(c is None for c in found):
                return {}
            table = pl.DataFrame([c.alias(n) for c, n in zip(found, names) if c is not None])
        if not {"start", "end"} <= set(table.columns):
            return {}
        keys = table[table.columns[0]].cast(pl.String)
        return {k: (int(a), int(b)) for k, a, b in zip(keys, table["start"], table["end"])}
