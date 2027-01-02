"""Studies: `studies/<name>.yaml` in a project, which numbers are uncertain and by how much.

    # studies/fares_and_fuel.yaml
    description: how far could transit demand be from our forecast?
    runs: 100                               # draws, besides the project as it is
    scenarios: [free_transit]               # run with the same draws too, as well as the project itself
    vary:                                   # the headings of a scenario file
      constants:
        costPerMile: {from: -20%, to: +50%}
      skims:
        "*_FAR": {from: -20%, to: +20%, name: fares}
      coefficients:
        tour_mode_choice: {coef_ivt: {sd: 10%}}
        trip_mode_choice: {coef_ivt: {as: tour_mode_choice.coef_ivt}}
      estimations: [modes, destinations]    # every number they fitted, drawn together by its error
      options:
        land_use: {values: [low, high]}
    keep: results                           # or runs: each run whole, as `choicegraph run` leaves it

`choicegraph study fares_and_fuel` makes the runs (core.study). An entry of `vary:` is one input of the study: what
varies, and its range (core.settings.uncertain_numbers). Its `name:` is what the results call it, else the entry's own name. `as:`
instead of a range moves an entry together with another: it changes by the same percent in every run, and the two are
one input. What an entry stands for in the project is core.settings.study_draws's to find.

    constants      a constant, costPerMile; every number of a table, fare_factor, or one of them, fare_factor[bus]
    skims          skims by name without the period: * any text, a|b either; always percents
    coefficients   model: a coefficient, coef_ivt for all its rows, or some, coef_ivt[work] and asc[*/walk]
    options        an option of the project, with values:
    estimations    the coefficients that an estimation fitted, by the covariance.csv its --accept left in the project
                   (core.settings.covariance). They are thousands of numbers, so the results have them as one input, ESTIMATED

A study is looked up through the `extends:` chain, nearest project first, as a scenario is.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..._closest_name import closest, near
from ..._yaml import read_yaml
from ...errors import SpecError
from ...yaml_lines import key_lines
from . import covariance, extends, scenarios, uncertain_numbers
from .covariance import Covariance
from .uncertain_numbers import Range

if TYPE_CHECKING:
    from .extends import Layer

FOLDER = "studies"
SUFFIX = ".yaml"
KEYS = ("description", "runs", "scenarios", "vary", "keep")
CONSTANTS, SKIMS, COEFFICIENTS, OPTIONS = HEADINGS = ("constants", "skims", "coefficients", "options")
ESTIMATIONS = "estimations"  # under vary: too, and no heading of a scenario file
ESTIMATED = (
    "estimated coefficients"  # what the results call the numbers of all of them; a draw of it is the draw's number
)
RESULTS, RUNS = KEEP = ("results", "runs")
_KEYS_SAID = ", ".join(KEYS)
BASE = "base"  # what a study calls the project without a scenario
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


@dataclass(frozen=True)
class Varied:
    """One entry of vary:."""

    heading: str  # one of HEADINGS
    model: str | None  # the model of a coefficient
    what: str  # what varies, as written: costPerMile, *_FAR, coef_ivt[work]
    range: Range  # its own, or that of the entry it moves with
    input: str  # the input it is, or moves with: what the results call it
    at: str  # the file and line, for messages

    @property
    def where(self) -> str:
        """How a message starts."""
        return ": ".join(x for x in (self.at, "vary", self.heading, self.model, self.what) if x)


@dataclass(frozen=True)
class Study:
    """One study file, read and checked as far as it can be without the project."""

    name: str  # its file's name, without .yaml
    file: Path
    description: str
    runs: int  # the draws
    scenarios: tuple[str, ...]
    varied: tuple[Varied, ...]
    keep: str = RESULTS
    estimations: tuple[tuple[Covariance, str], ...] = ()  # and the file and line that names each

    @property
    def label(self) -> str:
        return f"{FOLDER}/{self.name}{SUFFIX}"

    @property
    def inputs(self) -> dict[str, Range]:
        """The inputs by name, in the order of the file: one draw each."""
        out: dict[str, Range] = {}
        for v in self.varied:
            out.setdefault(v.input, v.range)
        return out

    @property
    def movers(self) -> tuple[str, ...]:
        """All that can move a result: the inputs, and the estimated coefficients when it draws them."""
        return (*self.inputs, *([ESTIMATED] if self.estimations else []))


def names(chain: list[Layer]) -> list[str]:
    """The studies a project has, its own and the projects' it extends."""
    return sorted({p.stem for layer in chain for p in (layer.folder / FOLDER).glob(f"*{SUFFIX}")})


def read(chain: list[Layer], name: str) -> Study:
    """studies/<name>.yaml, from the first project of the chain that has it. name: also as studies/<name>.yaml."""
    name = Path(name).stem if name.endswith(SUFFIX) and Path(name).parent.name in ("", FOLDER) else name
    have = names(chain)
    path = extends.find(chain, f"{FOLDER}/{name}{SUFFIX}") if _NAME.fullmatch(name) else None
    if path is None:
        others = f"; it has {', '.join(have)}" if have else "; write the file: which numbers vary, and how"
        raise SpecError(f"the project has no {FOLDER}/{name}{SUFFIX}{closest(name, have, others)}")
    where = f"{FOLDER}/{name}{SUFFIX}"
    raw = read_yaml(path, kind="study")  # which checks that runs: and vary: are there, and what type each value has
    lines = key_lines(path.read_text(encoding="utf-8"))
    for key in raw:
        if key not in KEYS:
            hint = "; it goes under vary:" if key in HEADINGS else near(str(key), KEYS, f"; a study holds {_KEYS_SAID}")
            raise SpecError(f"{where}:{lines.get((str(key),), 1)}: no key {key!r}{hint}")
    keep = raw.get("keep", RESULTS)
    if keep not in KEEP:
        raise SpecError(f"{where}:{lines[('keep',)]}: keep: is {' or '.join(KEEP)}, not {keep!r}")
    several = _scenarios([str(name) for name in raw.get("scenarios") or []], chain, where, lines)  # 2050 is a name
    varied = _varied(raw["vary"], where, lines)
    fitted = _estimations(raw["vary"].get(ESTIMATIONS), chain, where, lines)
    draws = whole(raw["runs"], f"{where}:{lines[('runs',)]}: runs:")
    return Study(name, path, raw.get("description", "").strip(), draws, several, varied, keep, fitted)


def whole(value: int, where: str) -> int:
    """The number of draws."""
    if value < 1:
        raise SpecError(f"{where} is a whole number of 1 or more, not {value}")
    return value


def _scenarios(raw: list[str], chain: list[Layer], where: str, lines: dict[tuple, int]) -> tuple[str, ...]:
    have = scenarios.names(chain)
    for i, name in enumerate(raw):
        at = f"{where}:{lines[('scenarios', i)]}: scenarios:"
        if name in raw[:i]:
            raise SpecError(f"{at} names {name} twice")
        if name == BASE:
            raise SpecError(f"{at} {BASE} is the project itself, which every study runs; leave it out")
        if name not in have:
            others = f"; it has {', '.join(have)}" if have else "; write the scenario first"
            raise SpecError(f"{at} the project has no {scenarios.shown(name)}{closest(name, have, others)}")
    return tuple(raw)


def _estimations(
    raw: list[str] | None, chain: list[Layer], where: str, lines: dict[tuple, int]
) -> tuple[tuple[Covariance, str], ...]:
    """The estimations that vary: names, and how the numbers of each go together."""
    if raw is None:
        return ()
    here = f"{where}:{lines[('vary', ESTIMATIONS)]}: vary: {ESTIMATIONS}:"
    if not raw:
        raise SpecError(f"{here} is a list of the project's estimations, as [modes]")
    files = {p.parent.name for layer in chain for p in (layer.folder / covariance.FOLDER).glob("*/*.*")}
    out = []
    for i, name in enumerate(raw):
        at = f"{where}:{lines.get(('vary', ESTIMATIONS, i), lines[('vary', ESTIMATIONS)])}"
        if name in raw[:i]:
            raise SpecError(f"{at}: vary: {ESTIMATIONS}: names {name} twice")
        rel = f"{covariance.FOLDER}/{name}/{covariance.FILE}"
        path = extends.find(chain, rel) if _NAME.fullmatch(name) else None
        if path is None and name in files:
            raise SpecError(
                f"{at}: vary: {ESTIMATIONS}: there is no {rel}, which says how the numbers of {name} move together: "
                f"`choicegraph estimate {name}`, then `choicegraph estimate {name} --accept`, writes it"
            )
        if path is None:
            others = f"; it has {', '.join(sorted(files))}" if files else ""
            raise SpecError(f"{at}: vary: {ESTIMATIONS}: no estimation {name!r}{closest(name, sorted(files), others)}")
        out.append((covariance.read(path, name), at))
    return tuple(out)


def _varied(raw: dict, where: str, lines: dict[tuple, int]) -> tuple[Varied, ...]:
    """The entries of vary:, each with its range and the name of its input."""
    if not raw:
        headings = ", ".join(f"{h}:" for h in (*HEADINGS, ESTIMATIONS))
        raise SpecError(f"{where}:{lines[('vary',)]}: vary: says what varies, under {headings}")
    found = list(_entries(raw, where, lines))
    # what the results call each input: its name:, else the entry's own name, with its model where two have the same
    count = Counter(e.get("name", what) for _, _, what, e, _ in found if "as" not in e)
    called: dict[str, tuple[Range, str]] = {}  # input -> its range, and where it is given
    whose: list[str] = []
    for heading, model, what, entry, at in found:
        full = f"{model}.{what}" if model else what
        if "as" in entry:
            whose.append("")
            continue
        here = ": ".join(x for x in (at, "vary", heading, model, what) if x)
        name = entry.get("name")
        if name == ESTIMATED:
            raise SpecError(f"{here}: name: {ESTIMATED!r} is what the results call those of {ESTIMATIONS}:")
        if name is not None and not name.strip():
            raise SpecError(f"{here}: name: is what the results call the input, not blank")
        input_ = name or (full if count[what] > 1 else what)
        if input_ in called:
            raise SpecError(f"{here}: {called[input_][1]} is called {input_!r} too; give one of them another name:")
        range_ = uncertain_numbers.parse({k: v for k, v in entry.items() if k != "name"}, here)
        if heading == SKIMS and not range_.percent:
            raise SpecError(f"{here}: a skim changes by a percent, as {{from: -20%, to: +20%}}")
        if heading != OPTIONS and range_.names:
            raise SpecError(f"{here}: values: are numbers or percents; only an option takes names")
        if heading == OPTIONS and range_.shape != "values":
            raise SpecError(f"{here}: an option takes values:, as {{values: [low, high]}}")
        if heading == OPTIONS and range_.percent:
            raise SpecError(f"{here}: values: of an option are the values themselves, not percents")
        called[input_] = (range_, f"{at}: {what}")
        whose.append(input_)
    by_full: dict[str, list[str]] = {}
    for (_, model, what, *_), input_ in zip(found, whose):
        if input_:
            by_full.setdefault(f"{model}.{what}" if model else what, []).append(input_)
    out = []
    for (heading, model, what, entry, at), input_ in zip(found, whose):
        if not input_:
            here = ": ".join(x for x in (at, "vary", heading, model, what) if x)
            input_ = _moves_with(entry, heading, here, called, by_full)
        out.append(Varied(heading, model, what, called[input_][0], input_, at))
    return tuple(out)


def _entries(raw: dict, where: str, lines: dict[tuple, int]) -> Iterator[tuple[str, str | None, str, dict, str]]:
    """(heading, model, what varies, the entry, file:line) for each entry of vary:."""
    for heading, entries in raw.items():
        if heading == ESTIMATIONS:
            continue
        if heading not in HEADINGS:
            all_ = (*HEADINGS, ESTIMATIONS)
            hint = near(str(heading), all_, f"; it takes {', '.join(all_)}")
            raise SpecError(f"{where}:{lines.get(('vary', str(heading)), 1)}: vary: no key {heading!r}{hint}")
        at = f"{where}:{lines[('vary', heading)]}: vary: {heading}"
        if not entries:
            what = "a model to its coefficients" if heading == COEFFICIENTS else "a name to its range"
            raise SpecError(f"{at}: maps {what}, as {{name: {{from: -20%, to: +20%}}}}")
        models: dict = entries if heading == COEFFICIENTS else {None: entries}
        for model, those in models.items():
            path = ("vary", heading) if model is None else ("vary", heading, str(model))
            if not those:
                raise SpecError(f"{at}: {model}: maps a coefficient to its range, as {{coef_ivt: {{sd: 10%}}}}")
            for what, entry in those.items():
                line = f"{where}:{lines.get((*path, str(what)), 1)}"
                yield heading, None if model is None else str(model), str(what), entry or {}, line


def _moves_with(entry: dict, heading: str, where: str, called: dict, by_full: dict[str, list[str]]) -> str:
    """The input that `as:` names: by what the results call it, or by its model and coefficient."""
    if set(entry) != {"as"}:
        raise SpecError(f"{where}: as: stands alone: the entry takes the range and the draws of the one it names")
    name = str(entry["as"])
    fits = [name] if name in called else by_full.get(name, [])
    if len(fits) > 1:
        raise SpecError(f"{where}: as: {name!r} is an entry of two headings: name its input, {' or '.join(fits)}")
    if not fits:
        others = f"; the inputs are {', '.join(called)}" if called else "; one entry at least has a range of its own"
        raise SpecError(f"{where}: as: no input {name!r}{closest(name, [*called, *by_full], others)}")
    if heading == OPTIONS or not called[fits[0]][0].percent:
        raise SpecError(f"{where}: as: {name}: only entries that change by a percent can move together")
    return fits[0]
