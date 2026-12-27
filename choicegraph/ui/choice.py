"""One choice of a household in plain words, as the Households screen shows it: everything it was chosen from, what speaks for
each option, and what would have changed it. The model is called again on the rows of this household (core.diary.space).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from .dashboard import plain_value
from .day import id_of, look_of, sentence, took_in_words
from .words import Words, plain_name

if TYPE_CHECKING:
    from ..core.diary.choices import Choice
    from ..core.diary.day import Day
    from ..core.diary.space import Space
    from ..core.project import Project
    from .households import OneRun

DIGITS = 4  # that a number on the page keeps


class ChoiceInWords:
    def __init__(self, r: OneRun, part: Project, day: Day, words: Words) -> None:
        self.r, self.part, self.day, self.words = r, part, day, words

    def choice(self, c: Choice) -> dict:
        """`options`: what the run chose from, the likeliest first; `every`: of a model that draws a sample of the zones, the same
        over all of them. Both are None where the model can't be worked out again, and `why` says why."""
        from ..core.diary import space

        out = {"id": id_of(c), "kind": c.kind, "chance": _short(c.chance), "options": None, "every": None, "why": ""}
        near, reach = self._neighbours(c), self._reach(c)
        try:
            self.r.run.lend_skims(self.part)
            its = space.read(self.part, c.model, c.key)
            every = space.read(self.part, c.model, c.key, every_zone=True) if self._draws(c) else None
        except space.CANNOT as exc:
            return {**out, "why": _line(exc), "notes": [], "turns": None, "neighbours": near, "reach": reach}
        return {
            **out,
            "options": self._options(c, its),
            "every": None if every is None else self._options(c, every),
            "notes": [sentence(note) for note in its.notes],
            "turns": self._turns(c, its),
            "neighbours": near,
            "reach": reach,
        }

    def _draws(self, c: Choice) -> bool:
        from ..core.diary import space

        return space.draws_zones(self.r.run, self.r.options, c.model)

    def _options(self, c: Choice, its: Space) -> dict:
        """A list for each thing we know of the options, all in one order. took: the place in it of the one taken."""
        found = [self.r.options.of(c.model, option) for option in its.options]
        step = self.r.options.step(c.model)
        said = [
            took_in_words(self.words, self.r.places, option, c.model if step is None else step.label)
            for option in found
        ]
        modes = c.kind == "how"
        return {
            "took": its.took,
            "says": said,
            "zone": [option.zone for option in found] if c.took.zone is not None else None,
            "hours": [option.hours for option in found] if c.took.hours is not None else None,
            "look": [look_of(says) for says in said] if modes else None,
            "chance": _shorts(its.chance),
            "utility": _shorts(its.utility),
            "draw": None if its.draw is None else _shorts(its.draw),
            "parts": [
                {"says": sentence(label), "adds": _shorts(adds)} for label, adds in its.parts.items() if any(adds)
            ],
        }

    def _turns(self, c: Choice, its: Space) -> dict | None:
        """What would have changed the choice: each part that does so by itself, how many times as much it counts then, and the place
        in `options` of what is taken instead. None where the run's random draws can't be made again."""
        from ..core.diary import space

        try:
            moved, still = space.turns(self.part, c.model, c.key)
        except space.CANNOT:
            return None
        at = {option: i for i, option in enumerate(its.options)}
        said = [
            {"part": sentence(turn.part), "times": _short(turn.times), "then": at[turn.option]}
            for turn in moved
            if turn.option in at
        ]
        return {"moved": said, "still": [sentence(label) for label in still]}

    def _neighbours(self, c: Choice) -> dict | None:
        """Where those who live in the same zone went, by the same model of the run."""
        if c.took.zone is None or self.day.zone is None:
            return None
        took, of = self.r.finder.neighbours(c.model, self.day.zone)
        return {"zone": self.day.zone, "of": of, "took": [[zone, n] for zone, n in took.items()]}

    def _reach(self, c: Choice) -> list[dict]:
        """What the model knows of the zone that the chooser lives or works in, with the same of every zone to compare."""
        from ..core.diary import space

        table = self.r.run.tables.zones
        out = []
        for known in space.zones_read(self.r.run, self.part, self.r.options, c.model, c.key):
            about = self.r.run.decl.entities[table or ""].attrs.get(known.column)
            there = known.values[known.at]
            others = [v for v in known.values if v is not None]
            lower = None if there is None or not others else sum(v < there for v in others) / len(others)
            out.append(
                {
                    "name": known.column,
                    "says": plain_name(known.column),
                    "unit": "" if about is None else about.unit,
                    "description": "" if about is None else about.description,
                    "zone": known.zone,
                    "value": None if there is None else plain_value(self.words, there, f"{there:,.4g}", known.column),
                    "higher": _short(lower),
                    "values": _shorts(known.values),
                }
            )
        return out


def _line(exc: BaseException) -> str:
    return (str(exc).splitlines() or [""])[0].strip()


def _short(value: float | None) -> float | None:
    return None if value is None else float(f"{value:.{DIGITS}g}")


def _shorts(values: Sequence[float | None]) -> list[float | None]:
    return [_short(value) for value in values]
