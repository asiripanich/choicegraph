"""One choice of a household in plain words, as the Explain screen shows it: everything it was chosen from, what speaks for
each option, and what would have changed it. The model is called again on the rows of this household (core.diary.space).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from ..no_alternative import NoAlternative
from .dashboard import plain_value
from .day import id_of, look, number, sentence, took_in_words
from .words import Words, plain_name
from .workspace import shorter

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
            why = because(c.model, exc, self.r.root)
            return {**out, "why": why, "notes": [], "turns": None, "neighbours": near, "reach": reach}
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
            "look": [
                look(self.words, self.r.options, option.value, says) for option, says in zip(found, said, strict=True)
            ]
            if modes
            else None,
            "chance": _shorts(its.chance),
            "utility": _shorts(its.utility),
            "draw": None if its.draw is None else _shorts(its.draw),
            "parts": [
                {"says": self._part(c, label), "adds": _shorts(adds)} for label, adds in its.parts.items() if any(adds)
            ],
        }

    def _turns(self, c: Choice, its: Space) -> dict | None:
        """What would have changed the choice: each part that does so by itself, how many times as much it counts then, and the place
        in `options` of what is taken instead. None where the run's random draws can't be made again."""
        from ..core.diary import space

        try:
            moved, still = space.turns(self.part, c.model, c.key, its, lambda label: self._part(c, label))
        except space.CANNOT:
            return None
        at = {option: i for i, option in enumerate(its.options)}
        said = [
            {"part": turn.part, "times": _short(turn.times), "then": at[turn.option]}
            for turn in moved
            if turn.option in at
        ]
        return {"moved": said, "still": still}

    def _part(self, c: Choice, label: str) -> str:
        step = self.r.options.step(c.model)
        return part_in_words(self.words, c.model if step is None else step.label, label)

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
            values = [_finite(value) for value in known.values]
            there, others = values[known.at], [v for v in values if v is not None]
            lower = None if there is None else sum(v < there for v in others) / len(others)
            out.append(
                {
                    "name": known.column,
                    "says": self._of_zone(known.column),
                    "unit": "" if about is None else about.unit,
                    "description": "" if about is None else about.description,
                    "zone": known.zone,
                    "value": None if there is None else plain_value(self.words, there, number(there), known.column),
                    "higher": _short(lower),
                    "values": _shorts(values),
                }
            )
        return out

    def _of_zone(self, column: str) -> str:
        """A column of the zones in words, as those for `orig.` or `dest.` in an expression say it."""
        said = (self.words.data.get(f"{end}.{column}") for end in ("orig", "dest"))
        return sentence(next(filter(None, said), "")) or self.words.name(column)


def part_in_words(words: Words, step: str, label: str) -> str:
    """A part of the utility in words. One without a label in the spec goes by the name of its coefficient."""
    said = words.terms.get(f"{step}.{label}") or words.terms.get(label)
    return sentence(said or (label if " " in label else plain_name(label)))


def because(model: str, exc: BaseException, root: Path) -> str:
    """Why a model cannot be worked out again, in one line."""
    if isinstance(exc, NoAlternative):  # as the run did not stop at it
        return "Steps after this model changed what it read"
    lines = [line.strip(" -") for line in str(exc).splitlines()] or [""]
    said = " ".join(lines[: 1 + lines[0].endswith(":")])  # some errors have the reason on a line of its own
    return sentence(shorter(said.removeprefix(f"{model}: "), root))


def _finite(value: float | None) -> float | None:
    """The value; None for infinity and for no number, which JSON has no word for."""
    return None if value is None or not math.isfinite(value) else value


def _short(value: float | None) -> float | None:
    value = _finite(value)
    return None if value is None else float(f"{value:.{DIGITS}g}")


def _shorts(values: Sequence[float | None]) -> list[float | None]:
    return [_short(value) for value in values]
