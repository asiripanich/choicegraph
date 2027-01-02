"""How a number varies from run to run in a study (core.settings.studies), and what each run draws for it.

    {from: -20%, to: +50%}               any value between the two, each as likely
    {from: 15, to: 25, likely: 18}       the likely one most often, the ends hardly ever (a triangle)
    {sd: 10%}                            a bell curve around the project's own value
    {mean: 20, sd: 2}                    a bell curve around another value
    {values: [low, high]}                one of these, each as likely

A percent is a change from the project's own value and has its sign: -20% is 0.8 times the value, +50% is 1.5 times. A
plain number is the value itself; a plain sd: without mean: is in the value's own unit. One range is all of one kind.

**The draws.** `uniforms` gives each input a number between 0 and 1 for every run, a randomised Halton sequence: with
100 runs each hundredth of an input's range has very nearly one run, and so have the squares, cubes ... of a few
inputs together, so fewer runs say as much as independent draws do. For the ends of a range 100 of them are about as good
as 300 independent draws with up to four inputs, and as 200 with ten. The first 100 runs of 200 are the 100 runs there
were, and an input added at the end leaves the others' draws as they are. The sequence and its randomisation are those
of Owen (2017), "A randomized Halton algorithm in R".
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import count, islice
from statistics import NormalDist

import numpy as np

from ..._closest_name import near
from ...errors import SpecError

KEYS = ("from", "to", "likely", "mean", "sd", "values")
_PERCENT = re.compile(r"([+-]?)\s*(\d+(?:\.\d*)?|\.\d+)\s*%")
FORMS = "{from: -20%, to: +50%}, {sd: 10%} or {values: [a, b]}"

Value = float | int | str | bool


@dataclass(frozen=True)
class Range:
    """How one input varies."""

    shape: str  # between, likely, bell or values
    at: tuple  # its numbers: (from, to), (from, likely, to), (mean, sd), or the values
    percent: bool = False  # they are changes of the project's own value, as shares of it: 0.1 for +10%
    around: bool = False  # a bell curve of plain numbers around the project's own value: a draw is added to it

    @property
    def names(self) -> bool:
        """Whether it is a choice among values that are not all numbers."""
        return self.shape == "values" and not all(_is_number(v) for v in self.at)

    def drawn(self, u: np.ndarray) -> list[Value]:
        """What the runs draw, for their numbers between 0 and 1: changes for a percent, what is added for `around`,
        else the values themselves."""
        if self.shape == "values":
            return [self.at[int(x * len(self.at))] for x in u]
        if self.shape == "bell":
            mean, sd = self.at
            bell = NormalDist()
            return [short(mean + sd * bell.inv_cdf(float(x))) for x in u]
        low, high = self.at[0], self.at[-1]
        if self.shape == "between":
            return [short(x) for x in low + (high - low) * u]
        likely = self.at[1]
        rise = (likely - low) / (high - low)
        up = low + np.sqrt(u * (high - low) * (likely - low))
        down = high - np.sqrt((1 - u) * (high - low) * (high - likely))
        return [short(x) for x in np.where(u < rise, up, down)]

    def value(self, own: Value, drawn: Value) -> Value:
        """The value in a run that drew `drawn`, where the project has `own`."""
        if not self.percent and not self.around:
            return drawn
        assert _is_number(own) and _is_number(drawn)
        return short(float(own) * (1 + float(drawn)) if self.percent else float(own) + float(drawn))

    @property
    def said(self) -> str:
        """The range in words: `from -20% to +50%`."""
        if self.shape == "values":
            return " or ".join(self._said(v) for v in self.at)
        if self.shape == "bell":
            mean, sd = self.at
            spread = f"sd {self._said(sd).lstrip('+')}"
            return spread if self.around or (self.percent and mean == 0) else f"mean {self._said(mean)}, {spread}"
        most = f", most often {self._said(self.at[1])}" if self.shape == "likely" else ""
        return f"from {self._said(self.at[0])} to {self._said(self.at[-1])}{most}"

    def _said(self, value: Value) -> str:
        if self.percent:
            return f"{100 * float(value):+g}%" if value else "0%"
        return f"{value:g}" if isinstance(value, float) else str(value)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _is_finite(value: object) -> bool:
    return isinstance(value, int | float) and math.isfinite(value)


def short(x: float) -> float:
    """A drawn number without the digits nobody needs, so that a run's scenario file can be read."""
    return float(f"{x:.8g}")


def parse(raw: object, where: str) -> Range:
    """A range as a study writes it. `where` starts each message: the file, the line and the entry."""
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{where}: says how it varies, as {FORMS}{f', not {raw!r}' if raw else ''}")
    for key in raw:
        if key not in KEYS:
            raise SpecError(f"{where}: no key {key!r}" + near(str(key), KEYS, f"; a range is {FORMS}"))
    if "values" in raw:
        return _values(raw, where)
    if "sd" in raw or "mean" in raw:
        return _bell(raw, where)
    if "from" not in raw or "to" not in raw:
        raise SpecError(f"{where}: a range has both from: and to:")
    keys = [k for k in ("from", "likely", "to") if k in raw]
    numbers, percent = _numbers(raw, keys, where)
    if not all(a <= b for a, b in zip(numbers, numbers[1:])) or numbers[0] == numbers[-1]:
        order = "from: is below to:" + (", and likely: between them" if "likely" in raw else "")
        raise SpecError(f"{where}: {order}; got {', '.join(f'{k}: {raw[k]}' for k in keys)}")
    return Range("likely" if "likely" in raw else "between", tuple(numbers), percent)


def _values(raw: dict, where: str) -> Range:
    if len(raw) > 1:
        raise SpecError(f"{where}: values: stands alone, without {', '.join(f'{k}:' for k in raw if k != 'values')}")
    values = raw["values"]
    fine = isinstance(values, list) and all(isinstance(v, str | int) or _is_finite(v) for v in values)
    if not fine or len(values) < 2:
        raise SpecError(f"{where}: values: is a list of two or more, as [low, high]; got {values!r}")
    share = [_percent(v, f"{where}: values:") if isinstance(v, str) and "%" in v else None for v in values]
    percent = [s is not None for s in share]
    if any(percent) and not all(percent):
        raise SpecError(f"{where}: values: are all percents or all plain, not {values!r}")
    at = tuple(share) if all(percent) else tuple(values)
    if len(set(at)) < len(at):
        raise SpecError(f"{where}: values: names one twice: {values!r}")
    return Range("values", at, all(percent))


def _bell(raw: dict, where: str) -> Range:
    if "sd" not in raw or not set(raw) <= {"mean", "sd"}:
        raise SpecError(f"{where}: a bell curve is sd:, with or without mean:; got {', '.join(f'{k}:' for k in raw)}")
    sd, *mean = [k for k in ("sd", "mean") if k in raw]
    numbers, percent = _numbers(raw, [sd, *mean], where)
    if numbers[0] <= 0:
        raise SpecError(f"{where}: sd: is above 0; got {raw['sd']}")
    return Range("bell", (numbers[1] if mean else 0.0, numbers[0]), percent, around=not percent and not mean)


def _numbers(raw: dict, keys: list[str], where: str) -> tuple[list[float], bool]:
    """These numbers of a range, and whether they are percents (as shares, 0.1 for +10%)."""
    out, percent = [], []
    for key in keys:
        value = raw[key]
        is_percent = isinstance(value, str) and "%" in value
        if is_percent:
            value = _percent(value, f"{where}: {key}:", signed=key != "sd")
        if not _is_number(value) or not _is_finite(value):
            raise SpecError(f"{where}: {key}: is a number or a percent, as 20 or +10%; got {raw[key]!r}")
        out.append(float(value))
        percent.append(is_percent)
    if any(percent) and not all(percent):
        raise SpecError(
            f"{where}: {', '.join(f'{k}: {raw[k]}' for k in keys)}: all of them are percents (changes from the project's "
            "own value) or all plain numbers"
        )
    return out, all(percent)


def _percent(text: str, where: str, signed: bool = True) -> float:
    """-20% as -0.2. A change has its sign, as 80% could be read as 0.8 times or 1.8 times."""
    found = _PERCENT.fullmatch(text.strip())
    if found is None:
        raise SpecError(f"{where} is a percent such as {'-20% or +50%' if signed else '10%'}; got {text!r}")
    share = float(f"{float(found[2]) / 100:.12g}")
    if signed and not found[1] and share:
        less = f" or -{100 - 100 * share:g}% ({share:g} times)" if share < 1 else ""
        raise SpecError(
            f"{where} {text}: a percent is a change from the project's own value, so give its sign: "
            f"+{100 * share:g}% ({1 + share:g} times){less}"
        )
    return -share if found[1] == "-" else share


# --------------------------------------------------------------------------- the draws
def uniforms(runs: int, inputs: int, seed: int) -> np.ndarray:
    """runs x inputs numbers between 0 and 1: the randomised Halton sequence (see the module)."""
    out = np.empty((runs, inputs))
    for j, base in enumerate(islice(_primes(), inputs)):
        x, left, step = np.zeros(runs), np.arange(runs), 1.0
        for level in count():
            step /= base
            if step < 2.0**-53:
                break
            x += step * _shuffled(base, (seed, j, level))[left % base]
            left //= base
        out[:, j] = x
    return out.clip(2.0**-53, 1 - 2.0**-53)


def _shuffled(n: int, key: tuple[int, ...]) -> np.ndarray:
    """0 to n - 1 in an order that the key alone gives, on any version of NumPy (a Generator's own may change)."""
    seed = np.random.SeedSequence([k % 2**32 for k in key])
    return np.argsort(np.random.PCG64(seed).random_raw(n), kind="stable")


def _primes() -> Iterator[int]:
    found: list[int] = []
    for n in count(2):
        if all(n % p for p in found):
            found.append(n)
            yield n
