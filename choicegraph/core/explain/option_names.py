"""What an option of a model is, so that a screen can show it: a zone, hours of the day, or a thing with a name.

of("workplace_location", 612)                Option(zone=612)
of("mandatory_tour_scheduling_work", 54)     Option(hours=(8.0, 17.0))
of("trip_scheduling", 9)                     Option(hours=(9.0,))
of("cdap", 0)                                Option(value="M", text="mandatory", column="cdap_activity")
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cached_property

from ...data import key_text
from ...errors import ChoicegraphError
from ..result_tables.value_names import HOURS, Meanings
from ..saved.current_choices import Held, spec_of
from .run_to_read import OpenRun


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
        self.held = Held(run.project, run.columns.stored, lambda model, column: run.hours if column in HOURS else ())
        self.step, self.changers = self.held.step, self.held.changers

    def of(self, model: str, option: int) -> Option:
        """What a choice of this model took. model: a name of the choice log."""
        if model not in self._readers:
            self._readers[model] = self._reader(model)
        return self._readers[model](option)

    def now(self, model: str, option: int, row: Mapping[str, object]) -> Option | None:
        """What the run ended with in the place of this option, where a later step changed it. None where it did not, and where
        that is not certain. row: of the chooser, with the columns that the run's steps made."""
        has = self.held.holds(model, option, row)
        return None if has is None or has == option else self.of(model, has)

    @cached_property
    def nests(self) -> dict[str, list[str]]:
        """An alternative of a nested logit -> the nests it is in, the nearest first."""
        out: dict[str, list[str]] = {}
        for step in self.held.every:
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
        windows = {} if step is None or labels is None else self.held.windows(spec_of(step))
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

    def _when(self, *periods: int) -> Option:
        hours = [self.run.hours.get(period) for period in periods]
        if None in hours:
            return Option(value=" to ".join(map(str, periods)))
        return Option(hours=tuple(hour for hour in hours if hour is not None))
