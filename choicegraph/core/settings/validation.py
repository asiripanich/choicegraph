"""The validation file: `validation/validation.yaml`, what a base run is held against, with its CSVs beside it.

    # validation/validation.yaml
    description: the 2025 base, against what no calibration saw
    run: base                        # the saved run it reads (base)
    measures:
      cars:                          # a summary written here, beside its CSV
        summary: {from: households, share_of: auto_ownership}
        file: cars.csv
        tolerance: 0.05
        source: census 2021
      work_modes:                    # worked out from a survey project, as a calibration's target is
        summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}
        survey: ../../survey
        tolerance: 0.02
      screenlines:                   # traffic counts, beside what the road assignment put on those links
        counts: screenlines.csv
        by: [screenline, period]
        tolerance: 10%
        at_least: 85%                # share of the rows that must be inside (all of them)
        source: counts of March 2025
      sites:
        counts: sites.csv
        rmse: 40%                    # of the mean count
        source: counts of March 2025

A measure's keys, and the CSVs behind them, are those of a calibration's target (core.settings.calibration), with three
limits of its own: `rmse:` (counts only), `at_least:` and `tolerance: geh 5` (counts only: GEH of the hourly volumes).
`used: true` says that a calibration used these data, where choicegraph cannot see it (core.validation.data_used_before).

There is one file for a project, so it has no name. Nothing in it moves a model.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..._yaml import read_yaml
from ...errors import SpecError
from ...yaml_lines import at_file
from . import calibration, extends

if TYPE_CHECKING:
    from .extends import Layer

FOLDER = "validation"
FILE = "validation.yaml"
REL = f"{FOLDER}/{FILE}"
BASE = "base"  # the run that is validated when run: does not say
KEYS = ("description", "run", "measures")
MEASURE_KEYS = (
    "summary",
    "file",
    "counts",
    "by",
    "survey",
    "value",
    "tolerance",
    "rmse",
    "at_least",
    "source",
    "widen",
    "warn",
    "used",
)
# keys of a calibration's target that say how a model is moved
REFUSED = ("weight", "loss", "objective", "link")
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_GEH = re.compile(r"^\s*geh\s+([0-9]*\.?[0-9]+)\s*$", re.IGNORECASE)
_PERCENT = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*%\s*$")


@dataclass(frozen=True)
class Measure:
    """One entry of measures:. goal: what it compares, as a calibration's target (its tolerance is None where the limit
    is geh or rmse alone)."""

    name: str
    goal: calibration.Goal
    survey: calibration.Survey | None = None
    rmse: float | None = None  # the most the RMSE may be, as a share of the mean count
    at_least: float | None = None  # the share of rows that must be inside (None: all)
    geh: float | None = None  # the most a row's GEH may be
    used: bool = False

    @property
    def where(self) -> str:
        return self.goal.where


@dataclass(frozen=True)
class Validation:
    file: Path
    description: str | None
    run: str
    measures: tuple[Measure, ...]


def find(chain: list[Layer]) -> Path | None:
    """The validation file of the first project of the chain that has one."""
    return extends.find(chain, REL)


def read(chain: list[Layer]) -> Validation:
    path = find(chain)
    if path is None:
        raise SpecError(
            f"the project has no {REL}: write one with measures:, what the base run is held against "
            f"(docs/validation.md shows how)"
        )
    with at_file(path):
        return parse(read_yaml(path, kind="validation"), path)


def parse(raw, path: Path) -> Validation:
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{REL}: holds measures:, what the run is held against (and description:, run:)")
    for key in raw:
        if key not in KEYS:
            close = difflib.get_close_matches(str(key), KEYS, n=1)
            raise SpecError(
                f"{REL}: {key}: no key {key!r}"
                + (f"; did you mean {close[0]!r}?" if close else f"; it holds {', '.join(KEYS)}")
            )
    description = raw.get("description")
    if description is not None and not isinstance(description, str):
        raise SpecError(f"{REL}: description: is text")
    run = raw.get("run", BASE)
    if not isinstance(run, str) or not _NAME.fullmatch(run):
        raise SpecError(f"{REL}: run: is the name of a saved run, a folder of runs/; got {run!r}")
    measures = raw.get("measures")
    if not isinstance(measures, dict) or not measures:
        raise SpecError(
            f"{REL}: needs measures:, such as cars: {{summary: {{from: households, share_of: auto_ownership}}, "
            f"file: cars.csv, tolerance: 0.05, source: census}}"
        )
    return Validation(path, description, run, tuple(_measure(n, b, path) for n, b in measures.items()))


def _measure(name, body, path: Path) -> Measure:
    at = f"{REL}: measures.{name}"
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise SpecError(f"{at}: a measure's name is made of letters, digits, '-', '_' and '.'")
    if not isinstance(body, dict) or not body:
        raise SpecError(f"{at}: is a mapping of {', '.join(MEASURE_KEYS)}")
    for key in body:
        if key in REFUSED:
            raise SpecError(
                f"{at}: {key}: is how a calibration moves a model; a validation only compares, so take it out"
            )
        if key not in MEASURE_KEYS:
            close = difflib.get_close_matches(str(key), MEASURE_KEYS, n=1)
            raise SpecError(
                f"{at}: unknown key {key!r}"
                + (f"; did you mean {close[0]!r}?" if close else "")
                + f". A measure takes {', '.join(MEASURE_KEYS)}"
            )
    counts, by = calibration.counts_of(body, at)
    summary, file = body.get("summary"), body.get("file")
    if summary is not None and (not isinstance(summary, dict) or not summary):
        raise SpecError(f"{at}: summary: is a summary as summaries.yaml writes one, such as {{from: tours, ...}}")
    if file is not None and (not isinstance(file, str) or not file.strip()):
        raise SpecError(f"{at}: file: is a CSV beside {FILE}, such as file: {name}.csv")
    survey = calibration.survey_of(body.get("survey"), f"{at}: survey", path)
    sources = [k for k, v in (("file", file), ("survey", survey), ("counts", counts)) if v is not None]
    if len(sources) != 1:
        raise SpecError(
            f"{at}: says what it is held against with one of file: (a CSV beside {FILE}), survey: (a survey project) "
            f"or counts: (traffic counts)" + (f"; it has {' and '.join(sources)}" if sources else "")
        )

    tolerance, geh = body.get("tolerance"), None
    if isinstance(tolerance, str) and (found := _GEH.match(tolerance)):
        geh, tolerance = float(found[1]), None
        if counts is None:
            raise SpecError(f"{at}: tolerance: geh is a limit of traffic counts; give a share or a number here")
        if geh <= 0:
            raise SpecError(f"{at}: tolerance: geh is above 0")
    rmse = _share(body.get("rmse"), f"{at}: rmse")
    if rmse is not None and counts is None:
        raise SpecError(f"{at}: rmse: is a limit of traffic counts (counts:); a summary's rows have tolerance:")
    at_least = _share(body.get("at_least"), f"{at}: at_least")
    if at_least is not None and at_least > 1:
        raise SpecError(f"{at}: at_least: is a share of the rows, such as 85%; got {body['at_least']!r}")
    if tolerance is None and geh is None:
        if at_least is not None:
            raise SpecError(f"{at}: at_least: goes with tolerance:, the limit of a row")
        if rmse is None:
            raise SpecError(
                f"{at}: needs a limit, which you set: tolerance: (such as 0.02, 5% or, for counts, geh 5), or rmse: "
                f"for counts"
            )
    used = body.get("used", False)
    if not isinstance(used, bool):
        raise SpecError(f"{at}: used: is true when a calibration or estimation used these data")
    source = body.get("source")
    if survey is None and (source is None or not str(source).strip()):
        raise SpecError(f"{at}: needs source:, where the numbers come from, such as source: census 2021")

    goal = calibration.Goal(
        name,
        summary,
        file,
        tolerance,
        None if body.get("value") is None else str(body["value"]),
        None if source is None else str(source),
        where=at,
        widen=body.get("widen"),
        warn=body.get("warn"),
        surveyed=survey is not None,
        counts=counts,
        by=by,
    )
    return Measure(name, goal, survey, rmse, at_least, geh, used)


def _share(raw, where: str) -> float | None:
    """40% or 0.4, above 0."""
    if raw is None:
        return None
    if isinstance(raw, str) and (found := _PERCENT.match(raw)):
        value = float(found[1]) / 100
    elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
        value = float(raw)
    else:
        raise SpecError(f"{where}: is a share, such as 40% or 0.4; got {raw!r}")
    if not value > 0:
        raise SpecError(f"{where}: is above 0; got {raw!r}")
    return value
