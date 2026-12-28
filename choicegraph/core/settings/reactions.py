"""Reactions: `reactions.yaml` at the project root, small changes whose effects are known from real life.

    # reactions.yaml
    dearer_driving:
      description: Driving costs 10% more a mile
      by: 1.1                          # each constant and skim of the test is read times this
      constants: [costPerMile]
      share: 0.6                       # only this part of the constants changes: here, the part that is fuel
      reacts:
        car_miles:
          summary: total_vmt           # a table of the Results screen
          range: [-0.35, -0.15]        # what the elasticity is in real life, by this source
          range_for: fuel              # what the range is about, when that is a part of what the constants hold
          source: UK Department for Transport, TAG unit M2.1, table 6
          link: https://www.gov.uk/...
    dearer_transit:
      description: Transit fares are 10% higher
      skims: ["*_FAR"]                 # names of skims, without the period, as `times:` of a scenario has them
      reacts:
        transit_trips: {summary: trip_mode_choice, rows: [TRANSIT]}   # values of the table, or nests of the model

`choicegraph react` makes one run for each test and says how strongly each result reacts (core.react): the elasticity,
ln(result after / before) / ln(by). A range is never a pass mark: it is what was seen in some places and years.

A project that `extends:` another has its tests too. Of a test with one name, each key of the nearest project counts, so a
project that only knows the share of fuel writes `dearer_driving: {share: 0.6}`; a test or a result that is `null` is out.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from ..._near import near
from ..._yaml import read_yaml
from ...errors import SpecError
from ...yaml_lines import at_file, key_lines, shown
from ..steps.steps import ModelStep

if TYPE_CHECKING:
    from ..packages.decl import Declarations
    from ..tables.constants import Constants
    from .extends import Layer

FILE = "reactions.yaml"
BY = 1.1
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")  # a run has it


@dataclass(frozen=True)
class Result:
    """What is looked at in the runs of a test."""

    name: str
    summary: str  # a table of the Results screen: a summary, or the decision of a model
    rows: list | dict[str, list] | None = None  # which of its rows: values, or by column; None: all of them
    value: str | None = None  # the column; None: the count, or the number that the table has
    range: tuple[float, float] | None = None
    range_for: str = ""  # the part of the constants that the range is about, which `share` measures
    source: str = ""
    link: str = ""
    note: str = ""

    @property
    def title(self) -> str:
        return self.name.replace("_", " ")


@dataclass(frozen=True)
class Reaction:
    name: str
    description: str
    by: float
    constants: list[str]
    skims: list[str]
    share: float | None
    reacts: list[Result]
    at: str = field(default="", compare=False)  # the file and line, for messages

    @property
    def title(self) -> str:
        return self.description or self.name.replace("_", " ")

    def new_constants(self, constants: Constants) -> dict[str, Any]:
        """The constants of the test's run."""
        times = 1.0 + (1.0 if self.share is None else self.share) * (self.by - 1.0)
        out: dict[str, Any] = {}
        for name in self.constants:
            if name not in constants:
                raise SpecError(f"{self.at}: {self.name}: constants: no constant {name!r}{constants.near(name)}")
            was = constants.values[name]
            out[name] = {k: _times(v, times) for k, v in was.items()} if isinstance(was, dict) else _times(was, times)
        return out


def _times(value: float, times: float) -> float:
    return float(f"{value * times:.10g}")


def read(chain: list[Layer]) -> dict[str, Reaction]:
    """name -> test, of the project and the projects it extends, in the order of the one furthest away."""
    bodies, places = merged(chain)
    return {name: _parsed(name, body, places[name]) for name, body in bodies.items()}


def merged(chain: list[Layer]) -> tuple[dict[str, dict], dict[str, str]]:
    """name -> what the files say of the test together, and where the nearest of them says it."""
    out: dict[str, dict] = {}
    places: dict[str, str] = {}
    for layer in reversed(chain):
        path = layer.folder / FILE
        if not path.is_file():
            continue
        with at_file(path):
            raw = read_yaml(path, kind="reactions") or {}
        lines = key_lines(path.read_text(encoding="utf-8"))
        for name, body in raw.items():
            name = str(name)
            if body is None:
                out.pop(name, None)
                continue
            was = out.get(name, {})
            reacts = {**was.get("reacts", {})}
            for result, said in (body.get("reacts") or {}).items():
                if said is None:
                    reacts.pop(str(result), None)
                else:
                    reacts[str(result)] = {**reacts.get(str(result), {}), **said}
            out[name] = {**was, **body, "reacts": reacts}
            places[name] = f"{shown(path)}:{lines.get((name,), 1)}"
    return out, places


def dump(chain: list[Layer]) -> str:
    """The tests of a project and those it extends, as one file."""
    return yaml.safe_dump(merged(chain)[0], sort_keys=False, allow_unicode=True, width=120)


def _parsed(name: str, body: Mapping[str, Any], at: str) -> Reaction:
    here = f"{at}: {name}"
    if not _NAME.fullmatch(name):
        raise SpecError(f"{here}: a test's name is letters, digits, '-', '_' and '.', and does not start with a dot")
    said = {k: v for k, v in body.items() if v is not None}
    by = float(said.get("by", BY))
    if not by > 0 or by == 1:
        raise SpecError(f"{here}: by: is what the constants and the skims are read times: above 0, and not 1")
    constants, skims = list(said.get("constants", ())), list(said.get("skims", ()))
    if not constants and not skims:
        raise SpecError(f"{here}: a test changes something: name its constants: or its skims:")
    share = said.get("share")
    if share is not None and not 0 < share <= 1:
        raise SpecError(f"{here}: share: is the part of the constants that changes, above 0 and at most 1")
    if share is not None and not constants:
        raise SpecError(f"{here}: share: is of the constants, and the test changes skims only")
    reacts = [_result(f"{here}: reacts: {key}", key, one) for key, one in said["reacts"].items()]
    if not reacts:
        raise SpecError(f"{here}: reacts: names no result to look at")
    text = " ".join(str(said.get("description", "")).split())
    return Reaction(name, text, by, constants, skims, share, reacts, at)


def _result(where: str, name: str, body: Mapping[str, Any]) -> Result:
    said = {k: v for k, v in body.items() if v is not None}
    if "summary" not in said:
        raise SpecError(f"{where}: summary: names the table to look at")
    span = said.get("range")
    if span is not None:
        low, high = map(float, span)
        if not low < high or not math.isfinite(high - low):
            raise SpecError(f"{where}: range: is the lower end and then the higher, as [-0.35, -0.15]")
        said["range"] = (low, high)
    return Result(name=name, **said)


# --------------------------------------------------------------------------- lint
def lint(chain: list[Layer], decl: Declarations) -> list[str]:
    """Everything that is wrong with the tests, each with its file and line. What the file's schema tells is left out. A project
    may lack the models that a test of the starter looks at: that is no mistake of the project."""
    try:
        tests, own = merged(chain), merged(chain[:1])[0]
    except SpecError:
        return []
    out = []
    for name, body in tests[0].items():
        try:
            test = _parsed(name, body, tests[1][name])
        except SpecError as exc:
            out.append(str(exc))
            continue
        if name in own:
            out += problems(test, decl)
    return out


def problems(test: Reaction, decl: Declarations) -> list[str]:
    """What is wrong with a test for this project: a constant or a table that it does not have."""
    here, out = f"{test.at}: {test.name}", []
    if decl.constants is not None:
        lacks = [n for n in test.constants if n not in decl.constants]
        out += [f"{here}: constants: no constant {n!r}{decl.constants.near(n)}" for n in lacks]
    have = tables(decl)
    known = {*have, *(f"{p}.{n}" for p in decl.packages for n in have)}
    for one in test.reacts:
        if one.summary not in known:
            out.append(f"{here}: reacts: {one.name}: no summary or decision {one.summary!r}{near(one.summary, have)}")
    return out


def tables(decl: Declarations) -> list[str]:
    """The tables that a test can look at: the decision of each model, and the summaries."""
    each = [(*(s.label for s in p.steps if _is_model(s)), *p.summaries) for p in decl.packages.values()]
    return list(dict.fromkeys(n for names in each for n in names))


def _is_model(step: object) -> bool:
    return isinstance(step, ModelStep)


def file_of(root: Path) -> Path:
    return Path(root) / FILE
