"""Whether the numbers of a model make sense as the behaviour of people: what to doubt in a calibration or an estimation.

A result can meet every target, or fit a survey better than any other, and say that people like to wait. `doubts` looks at the
coefficients and says so, in words a developer can act on. It is counted here once, so that Python, the command line and the AI
chat warn alike. A warning stops nothing: there are reasons for most of them, and the developer knows them.

What a coefficient is of is read from its name and its term (coefficients.py), and the ranges are those of reference.yaml.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from . import reference
from .coefficients import CONSTANT, GROUP, NEST, TIME, Coefficient, goes_with, minute, of_model

if TYPE_CHECKING:
    from ..project import Project

FILE = "warnings.csv"  # beside what a calibration or an estimation found
HOUR = 60.0  # minutes of riding that a constant may move by before it is doubted
FAR = 10.0  # a coefficient of a constant this far from 0 all but decides the choice
CLEAR = 1.96  # the t of a coefficient that the survey tells from 0
MANY = 4.0  # minutes of riding for one of walking or waiting
SOME = 6  # the coefficients that a line names
BURDENS = (TIME, "walk", "wait", "transfer", "cost")
_WHAT = {TIME: "time", "walk": "walking", "wait": "waiting", "transfer": "transfers", "cost": "cost"}
_SAVED = re.compile(r"sav(ed|ing)|benefit|logsum|ratio", re.IGNORECASE)  # of a term where more is better

Key = tuple[str, str, str, str]  # model, name, index, alternative


@dataclass(frozen=True)
class Doubt:
    """One thing that does not make sense, or that the data hardly say."""

    rule: str
    coefficients: tuple[str, ...]
    says: str


def key(cell) -> Key:
    return cell.model, cell.name, cell.index, cell.alt


def with_values(all_: Sequence[Coefficient], values: Mapping[Key, float]) -> list[Coefficient]:
    """The coefficients of a model with these values in place of its own."""
    return [replace(c, cells=tuple(replace(x, value=values.get(key(x), x.value)) for x in c.cells)) for c in all_]


def doubts(all_: Sequence[Coefficient], before: Mapping[Key, float] | None = None) -> list[Doubt]:
    """What to doubt in the coefficients of a model. before: the cells that a result changed, and the value that each had: the
    others are then left alone, and how far these moved is looked at too."""
    its = [(c, x) for c in all_ for x in c.cells if before is None or key(x) in before]
    out = [*_signs(its), *_ratios(all_, before), *_nests(its)]
    return out + ([] if before is None else [*_flips(its, before), *_far(its, before, all_)])


def _named(cells: Iterable) -> tuple[str, ...]:
    return tuple(dict.fromkeys(f"{x.model}/{x.written}" for x in cells))


def _list(parts: Sequence[str]) -> str:
    return "; ".join(parts[:SOME]) + (f"; and {len(parts) - SOME} more" if len(parts) > SOME else "")


def _signs(its) -> list[Doubt]:
    out = []
    for kind in BURDENS:
        odd = [
            x
            for c, x in its
            if c.kind == kind and not _SAVED.search(f"{c.name} {c.of}") and (x.value < 0 if c.inside else x.value > 0)
        ]
        if odd:
            numbers = _list([f"{x.written} is {x.value:.4g}" for x in odd])
            out.append(
                Doubt(
                    "sign",
                    _named(odd),
                    f"More {_WHAT[kind]} makes a choice more likely, and people avoid it: {numbers}",
                )
            )
    return out


def _ratios(all_: Sequence[Coefficient], before: Mapping[Key, float] | None) -> list[Doubt]:
    """Minutes of walking and waiting beside those of riding."""
    out = []
    rides = [(c, x) for c in all_ if c.kind == TIME for x in c.cells if x.value]
    for kind in ("walk", "wait"):
        odd, said = [], []
        for c in all_:
            for x in c.cells if c.kind == kind else ():
                beside = [r for of, r in rides if of.inside == c.inside and goes_with(x, r)]
                if (
                    not beside
                    or not x.value
                    or (before is not None and not {key(x), *map(key, beside)} & before.keys())
                ):
                    continue
                ratio = x.value / (sum(r.value for r in beside) / len(beside))
                if 0 < ratio < 1 or ratio > MANY:
                    odd.append(x)
                    said.append(f"{x.written} counts {ratio:.2g}")
        if odd:
            known = next((r for r in reference.ranges([kind])), None)
            usual = (
                f" ({known.low:g} to {known.high:g} in {known.source.title.partition(',')[0]}, {known.place})"
                if known
                else ""
            )
            out.append(
                Doubt(
                    "minutes",
                    _named(odd),
                    f"A minute of {_WHAT[kind]} in minutes of riding is unusual{usual}: {_list(said)}",
                )
            )
    return out


def _nests(its) -> list[Doubt]:
    odd = [x for c, x in its if c.kind == NEST and not 0 < x.value <= 1]
    if not odd:
        return []
    numbers = _list([f"{x.written} is {x.value:.4g}" for x in odd])
    return [
        Doubt(
            "nest",
            _named(odd),
            f"The scale of a nest is between 0 and 1, else its alternatives do not belong together: {numbers}",
        )
    ]


def _flips(its, before: Mapping[Key, float]) -> list[Doubt]:
    odd = [x for c, x in its if c.kind not in (CONSTANT, GROUP, NEST) and before[key(x)] * x.value < 0]
    if not odd:
        return []
    numbers = _list([f"{x.written} from {before[key(x)]:.4g} to {x.value:.4g}" for x in odd])
    return [Doubt("flip", _named(odd), f"Changed from above 0 to below it, or back: {numbers}")]


def _far(its, before: Mapping[Key, float], all_: Sequence[Coefficient]) -> list[Doubt]:
    """Constants that moved by more than an hour of travel, or that all but decide the choice."""
    long: dict[tuple[str, str, str], list] = {}  # the cells of one coefficient that moved alike
    whole = []
    for c, x in its:
        if c.kind not in (CONSTANT, GROUP):
            continue
        one = minute(x, all_)
        by = x.value - before[key(x)]
        if one is not None and abs(by / one) > HOUR:
            said = f"by {by:+.2f}, as much as {abs(by / one):,.0f} minutes"
            long.setdefault((x.model, x.name, said), []).append(x)
        elif abs(x.value) > FAR and abs(by) > 1e-9:
            whole.append(x)
    out = []
    if long:
        each = [
            f"{xs[0].written}{f' and {len(xs) - 1} more of it' if len(xs) > 1 else ''} {said}"
            for (_, _, said), xs in long.items()
        ]
        text = f"Moved by more than an hour of riding is worth, so it may stand for something that the model lacks: {_list(each)}"
        out.append(Doubt("worth", _named(x for xs in long.values() for x in xs), text))
    if whole:
        numbers = _list([f"{x.written} is {x.value:.4g}" for x in whole])
        out.append(Doubt("large", _named(whole), f"So far from 0 that it all but decides the choice: {numbers}"))
    return out


# ---------------------------------------------------------------------------- beside what was found
HEAD = {"rule": pl.String, "coefficients": pl.String, "says": pl.String}


def write(folder: Path, found: Sequence[Doubt]) -> None:
    rows = [{"rule": d.rule, "coefficients": "; ".join(d.coefficients), "says": d.says} for d in found]
    pl.DataFrame(rows, schema=HEAD).write_csv(folder / FILE)


def read(folder: Path) -> pl.DataFrame:
    """The warnings of a result; none for one that was made before choicegraph gave any."""
    file = folder / FILE
    return pl.read_csv(file, schema_overrides=HEAD) if file.is_file() else pl.DataFrame(schema=HEAD)


def after_calibration(project: Project, folder: Path) -> list[Doubt]:
    """What to doubt in what a calibration found. folder: where it wrote it, runs/NAME/calibration."""
    text = dict.fromkeys(("shift", "model", "name", "index", "alt"), pl.String)
    cells = pl.read_csv(folder / "cells.csv", schema_overrides={**text, "before": pl.Float64, "after": pl.Float64})
    shifts = pl.read_csv(folder / "shifts.csv", schema_overrides={"shift": pl.String}, infer_schema_length=None)
    about = json.loads((folder / "about.json").read_text(encoding="utf-8"))
    at_limit = shifts.filter(pl.col("at_limit"))["shift"].to_list()
    return [
        *_changed(project, cells),
        *_data("limit", at_limit, "Stands at the end of the range that it may move in, so the targets ask for more"),
        *(Doubt("loose", (), _sentence(said)) for said in about.get("loose", ())),
        *(Doubt("few", (), _sentence(said)) for said in about.get("few", ())),
    ]


def after_estimation(project: Project, folder: Path, packages: Mapping[str, str]) -> list[Doubt]:
    """What to doubt in what a fit found. project: ours, with the specification that was fitted laid over it. folder: where
    the fit wrote it. packages: the one that each model is of, as two may have one of a name."""
    cells = pl.read_csv(
        folder / "cells.csv",
        schema_overrides={**dict.fromkeys(("coefficient", "model", "name", "index", "alt"), pl.String)},
        infer_schema_length=None,
    )
    numbers = {"t": pl.Float64, "value": pl.Float64}
    estimates = pl.read_csv(folder / "estimates.csv", schema_overrides=numbers, infer_schema_length=None)
    weak = estimates.filter((pl.col("status") == "fitted") & (pl.col("t").abs() < CLEAR))
    found, named = _changed(project, cells, packages), _constants(project, cells, packages)
    weak = weak.filter(
        ~pl.col("coefficient").is_in(named)
    )  # a constant near 0 says that the rest of the model explains it
    said = [f"{name} (t {t:.1f})" for name, t in weak.select("coefficient", "t").iter_rows()]
    return [
        *found,
        *_worse(folder),
        *_data("weak", weak["coefficient"].to_list(), "The survey can't tell it from 0", said),
    ]


def _worse(folder: Path) -> list[Doubt]:
    """Fits that say what people chose less well than the values that they started from: one number in place of several."""
    odd = []
    for fit in json.loads((folder / "fit.json").read_text(encoding="utf-8"))["fits"]:
        if fit["not_fitted"] is None and (at := fit["log_likelihood"])["fitted"] < at["now"] - 0.5:
            odd.append(f"{', '.join(fit['models'])}, log-likelihood {at['fitted']:,.1f}, and {at['now']:,.1f} before")
    says = (
        "Says what people chose less well than the values that the model has now, as where one number takes the place of "
        "several that differ: let each group have its own"
    )
    return [Doubt("worse", (), f"{says}: {_list(odd)}")] if odd else []


def _constants(project: Project, cells: pl.DataFrame, packages: Mapping[str, str]) -> list[str]:
    """The fitted numbers that are constants, by the name that the fit gives them."""
    out = []
    for (model,), part in cells.group_by(["model"], maintain_order=True):
        kinds = {c.name: c.kind for c in of_model(project, _full(str(model), packages))}
        out += [name for name, of in part.select("coefficient", "name").iter_rows() if kinds.get(of) == CONSTANT]
    return [*dict.fromkeys(out)]


def _full(model: str, packages: Mapping[str, str]) -> str:
    return f"{packages[model]}.{model}" if model in packages else model


def _changed(project: Project, cells: pl.DataFrame, packages: Mapping[str, str] = {}) -> list[Doubt]:
    out: list[Doubt] = []
    for (model,), part in cells.group_by(["model"], maintain_order=True):
        at = [(str(model), r["name"], r["index"] or "", r["alt"] or "") for r in part.iter_rows(named=True)]
        now = with_values(of_model(project, _full(str(model), packages)), dict(zip(at, part["after"])))
        out += doubts(now, dict(zip(at, part["before"])))
    return out


def _data(rule: str, names: Sequence[str], says: str, said: Sequence[str] | None = None) -> list[Doubt]:
    """A doubt that the data, and not the values, give."""
    return [Doubt(rule, tuple(names), f"{says}: {_list(said or names)}")] if names else []


def held_loosely(shifts: Iterable[str], lines: Sequence[str]) -> list[str]:
    """Which shifts the targets barely hold, as the lines of `loose` name them: `walk (-0.514, could be 1.2 off)`."""
    return [name for name in shifts if any(f"{name} (" in line for line in lines)]


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def lines(found: Sequence[Doubt]) -> list[str]:
    """The warnings for the console, under a line that says what they are."""
    if not found:
        return ["makes sense: no coefficient has an odd sign or size"]
    return [
        f"look at {'this' if len(found) == 1 else f'these {len(found)}'} before you keep it:",
        *(f"  - {d.says}" for d in found),
    ]
