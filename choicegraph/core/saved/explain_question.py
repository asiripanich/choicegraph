"""A question about the choices of one model of a saved run, and what computes the utilities behind them again: shared by the
two answers of `choicegraph explain`, why they were taken (why) and what would change them (what_if)."""

from __future__ import annotations

import warnings
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, TypeVar

import numpy as np
import polars as pl

from ...no_alternative import NoAlternative
from ..choices.expected_shadow_prices import by_simulation, saved_prices
from ..choices.rival_options import Weighed
from ..choices.who_would_switch import Switches
from ..reporting.colour import mark
from ..reporting.text_format import percent
from ..world.choice_log import EACH, Explanation, Names

if TYPE_CHECKING:
    from ..project import Project
    from ..steps.call_model import ModelCall
    from .later_changes import Ended

T = TypeVar("T")
MOST = 200_000  # choices whose utilities are computed, in a few seconds: more are sampled evenly
HANGS = (
    "choices of this model hang on each other, and each is made again here with the others as they were; a run in which the "
    "part counts for more or less for everyone gives other numbers"
)
SAME = 0.0005  # a probability further than this from the logged one is another


@dataclass(frozen=True)
class Asked:
    """The choices of one model that a question is about."""

    project: Project
    model: str
    names: Names
    choices: pl.DataFrame  # key, option, prob, weight, margin of the choosers asked about, whatever they took
    inside: np.ndarray | None  # the options asked about (None: each chooser's own)
    detail: bool = False  # a table of every term, rather than sentences
    sample: str = "run"  # of zones: those that the run drew, or "all"

    @cached_property
    def ended(self) -> Ended:
        """Of the choices that the answer is about, those that a later step of the run changed."""
        from .later_changes import Ended  # it reads the declarations of a project, which has explain

        inside = self.choices if self.inside is None else self.choices.filter(pl.col("option").is_in(self.inside))
        return Ended.read(self.project, self.model, inside)

    def became(self, key: int) -> tuple[str, str] | None:
        """What the run ended with where a later step changed a choice, in words, and the steps that may have done it."""
        found = self.ended.of_one(key)
        return None if found is None else (self.names.option(found[0]), found[1])

    def weigh(
        self, choices: pl.DataFrame, rivals: int | None = 1, draws: bool = False, only_run: bool = False
    ) -> tuple[Weighed, list[str]]:
        """The choices weighed, and what is not as the run had it. only_run: a choice that the saved tables give another
        chance is told with the run's chance alone, which the note then says."""
        found, call, priced = self.compute(choices, lambda call, some: call.weigh(some, self.inside, rivals, draws))
        notes = self._differs(found, choices, priced, call.warnings if self.detail else [], only_run)
        # of one choice, only where all its options are there and do not add up to 1: the rest is the chance to draw again
        short = rivals is None and found.places["prob"].sum() < (1 - SAME) * choices.height
        if call.drawn_again and (choices.height > EACH or short):
            notes.append(call.drawn_again)
        return found, notes

    def switches(
        self, choices: pl.DataFrame, change: dict[str, float] | None, turns: bool
    ) -> tuple[Switches, list[str]]:
        """The choices made again, with parts of the utility that count for more or less, and what a run would do otherwise."""
        found, call, _ = self.compute(choices, lambda call, some: call.switches(some, change, turns))
        # or those who want the same place, whose prices would be others
        together = call.hangs_together or saved_prices(self.project, self.model) is not None
        return found, [HANGS] if together and choices.height > 1 else []

    def compute(self, choices: pl.DataFrame, how: Callable[[ModelCall, pl.DataFrame], T]) -> tuple[T, ModelCall, bool]:
        """What `how` makes of the model called on the choosers of these choices, the call, and whether it has the shadow
        prices of the run."""
        priced = not by_simulation(saved_prices(self.project, self.model))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # the answer says what differs, and only when something does
            left = choices
            while True:
                call = self.project.model(self.model, sample=self.sample, shadow="run" if priced else None)
                call.only = left["key"]
                try:
                    return how(call, left), call, priced
                except NoAlternative as exc:  # what they chose from has gone blank since: the others may be fine
                    others = left.filter(~pl.col("key").is_in(pl.Series(exc.ids, dtype=pl.Int64).implode()))
                    if others.height in (0, left.height):
                        raise
                    left = others

    def _differs(
        self, found: Weighed, choices: pl.DataFrame, priced: bool, why: list[str], only_run: bool
    ) -> list[str]:
        """What to say when the saved tables do not give the choices and the probabilities the run logged. why: what a
        table of every term adds."""
        both = found.choosers.drop_nulls("taken").join(choices.select("key", "prob"), on="key")
        other, n = both.filter((pl.col("taken") - pl.col("prob")).abs() > SAME), choices.height
        gone = n - both.height
        out = []
        if other.height or (gone and not priced):
            because = "steps after the model changed what it reads"
            guide = "; take the reasons as a guide"
            if not priced:
                because = "the run keeps only its last shadow prices, which close zones that were available earlier"
                guide = "; the chances here are without them"
            logged = f"the run gave this choice {percent(choices['prob'][0])}, not the chance here"
            many = f"{other.height:,} of these {n:,} chances are not what the run had"
            if only_run:
                some = "this choice" if n == 1 else f"{other.height:,} of these {n:,} choices"
                logged = many = f"only the run's chance is given for {some}, without the other options and the reasons"
                guide = ""
            out.append(f"{logged if n == 1 else many}, because {because}{guide}")
        if gone:
            which = "this choice" if n == 1 else f"{gone:,} of these {n:,} choices"
            out.append(f"{which} cannot be made again from what the run saved")
        return out + (why if out else [])


def weight(choices: pl.DataFrame) -> float:
    return float(choices["weight"].sum())


def even(frame: pl.DataFrame, most: int) -> pl.DataFrame:
    """At most this many rows, evenly spaced."""
    return frame if frame.height <= most else frame[np.linspace(0, frame.height - 1, most).round().astype(int)]


def sampled(some: pl.DataFrame, every: pl.DataFrame) -> str:
    return f"worked out from an even sample of {some.height:,} of the {every.height:,} choices"


def labels(names: Names, options: pl.Series) -> dict[int, str]:
    return {o: names.option(o) for o in options.unique()}


def explanation(said: list[str], between: str, notes: list[str], terms: pl.DataFrame, of: pl.DataFrame) -> Explanation:
    text = between.join(said) + "".join(f"\n\n{mark('strong', 'Note:')} {note}." for note in notes)
    return Explanation(text, terms, weight(of))
