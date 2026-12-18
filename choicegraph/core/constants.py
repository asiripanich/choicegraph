"""Named constants: `constants.yaml` at the project root, read in specs and formulas as `c.name`.

    costPerMile: 18.29                                                   # cents per mile
    Taxi_waitTime_mean: {1: 5.5, 2: 9.5, 3: 13.3, 4: 17.3, 5: 26.5}      # by area type: c.Taxi_waitTime_mean[chooser.area]
    fare_factor: {WALK_LOC: 1.0, WALK_HVY: 1.0}                          # by alternative: c.fare_factor[alt]

A value is a number or a table of numbers keyed by a code (a whole number or a word); no text, no
lists, no nesting. Notes go in YAML comments. Names are flat. A name is used as `c.name` in spec
utilities, attributes, availability, filters, `prepare:` formulas, `entities.yaml` derived columns and
checks, and `inputs:` expressions, and indexed as `p.name[...]` is.

A project that `extends:` another uses every constants.yaml of the chain; for a name given twice the nearest
project wins, as entities.yaml adds to the one below it. So a child that holds only `costPerMile: 25` is
a scenario of its parent.

A constant is never calibrated: calibration writes coefficients. A number to calibrate is a `p.` row.
A spec reads a constant from the parameter path (the coefficients array a compiled kernel reads), so
changing a constant never makes a kernel compile again.

    constants = load(chain)              # the merged constants, each name with the project that gave it
    constants.rows(names)                # the coefficient-style rows a compiled model reads
    constants.digest("costPerMile")      # a hash of one value, for `choicegraph status`
"""

from __future__ import annotations

import difflib
import functools
import hashlib
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from .._yaml import load_yaml
from ..spec import ALT, CONSTANT, CONSTANT_PREFIX, FUNCTIONS, NAMESPACES, OLD_NAMESPACES, PARAM, SpecError

if TYPE_CHECKING:
    from .extends import Layer

FILE = "constants.yaml"
NAME = CONSTANT  # `c.costPerMile`: the namespace constants are read under
PREFIX = CONSTANT_PREFIX  # the name a compiled model gives a constant among its parameters

Number = int | float  # a whole number stays one: `age - c.child_age` stays a whole number
Value = Number | dict[str, Number]  # a number, or a table keyed by code (always text here: a key is compared as text)


def parameter(name: str) -> str:
    """The name a constant has among a model's parameters: `c.costPerMile`."""
    return PREFIX + name


def reserved(name: str) -> bool:
    """A name a constant, attribute, key or column of a spec cannot have, because `c.` is read as a constant."""
    return name == NAME


@dataclass(frozen=True)
class Constants:
    """The constants of a project: name -> value, and which project of the `extends:` chain gave each."""

    values: dict[str, Value] = field(default_factory=dict)
    origins: dict[str, str] = field(default_factory=dict)  # name -> the project that gave it (as `config` names it)

    def __bool__(self) -> bool:
        return bool(self.values)

    def __contains__(self, name: object) -> bool:
        return name in self.values

    def __iter__(self):
        return iter(self.values)

    def names(self) -> list[str]:
        return list(self.values)

    @functools.cached_property
    def fingerprint(self) -> str:
        """A hash of every value, for the caches that keep compiled models."""
        return hashlib.sha256(json.dumps(self.values, sort_keys=True).encode()).hexdigest()[:16]

    def digest(self, name: str) -> str:
        """A hash of one constant's value, as `choicegraph status` compares it."""
        return hashlib.sha256(json.dumps(self.values[name], sort_keys=True).encode()).hexdigest()

    def near(self, name: str) -> str:
        """`; did you mean c.x?` for a name the project does not have, or what it has."""
        close = difflib.get_close_matches(name, list(self.values), n=1)
        if close:
            return f"; did you mean {PREFIX}{close[0]}?"
        return f"; the project has {', '.join(PREFIX + n for n in self.values)}" if self.values else ""

    def with_changes(self, changes: dict, where: str = "constants", origin: str = "changed") -> "Constants":
        """These constants with `changes` ({name: value}) in place of the same names. A name the project does not
        have is an error, and so is a value of another shape (a number for a table). origin: what
        `choicegraph config` says gave the new values."""
        out = dict(self.values)
        for name, value in changes.items():
            if name not in self.values:
                raise SpecError(f"{where}: no constant {name!r}{self.near(str(name))}")
            new = _value(value, f"{where}: {name}")
            if isinstance(new, dict) != isinstance(self.values[name], dict):
                shape = "a table keyed by code" if isinstance(self.values[name], dict) else "one number"
                raise SpecError(f"{where}: {PREFIX}{name} is {shape}")
            out[name] = new
        return Constants(out, {**self.origins, **dict.fromkeys(changes, origin)})

    def rows(self, wanted: dict[str, bool], where: str = "constants") -> list[tuple[str, str, float, str]]:
        """The rows (name, index, value, alt) of a model's coefficient table for the constants it reads.
        `wanted` maps a name to whether the model reads it by alternative (`c.name[alt]`). A table read by
        alternative has one row per key, as a column of that alternative; a table read by data, one row per key."""
        rows: list[tuple[str, str, float, str]] = []
        for name, by_alt in wanted.items():
            value = self.values[name]
            if isinstance(value, dict):
                rows += [
                    (parameter(name), "" if by_alt else key, float(v), key if by_alt else "")
                    for key, v in value.items()
                ]
            else:
                rows.append((parameter(name), "", float(value), ""))
        return rows


EMPTY = Constants()


def _value(value: object, where: str) -> Value:
    """One constant's value: a number, or a table of numbers keyed by code."""
    if isinstance(value, dict):
        if not value:
            raise SpecError(f"{where}: an empty table; give at least one key")
        out: dict[str, Number] = {}
        for key, v in value.items():
            if isinstance(key, bool) or not isinstance(key, int | str):
                raise SpecError(f"{where}: a table is keyed by whole numbers or words, not {key!r}")
            if str(key) in out:
                raise SpecError(f"{where}: the key {key!r} is given twice")
            if any(c in str(key) for c in "/|*") or not str(key).strip():
                raise SpecError(
                    f"{where}: the key {key!r} may not hold / | or * (a coefficient index reads them) or be blank"
                )
            out[str(key)] = _number(v, f"{where}[{key}]")
        return out
    if isinstance(value, list):
        raise SpecError(
            f"{where}: a constant is a number or a table of numbers, not a list; a list of modes stays in the spec"
        )
    return _number(value, where)


def _number(value: object, where: str) -> Number:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SpecError(
            f"{where}: a constant is a number or a table of numbers, not {value!r}; text and codes stay in the spec"
        )
    return value


def check_name(name: object, where: str) -> str:
    text = str(name)
    taken = (PARAM, ALT, NAME, *NAMESPACES, *OLD_NAMESPACES, *FUNCTIONS)
    if not text.isidentifier() or text in taken:
        raise SpecError(
            f"{where}: {text!r} is not a valid constant name (a plain name, not one the spec language uses)"
        )
    return text


def parse(raw: object, where: str = FILE) -> dict[str, Value]:
    """The values in a constants.yaml's text, checked."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(
            f"{where}: constants.yaml is a mapping of names to numbers or tables, such as costPerMile: 18.29"
        )
    return {check_name(k, where): _value(v, f"{where}: {k}") for k, v in raw.items()}


def read(folder: Path) -> dict[str, Value]:
    """The constants one project holds, from its own constants.yaml (none: an empty mapping)."""
    path = folder / FILE
    if not path.is_file():
        return {}
    return parse(load_yaml(path.read_text()), str(path))


def load(chain: "list[Layer]") -> Constants:
    """The constants of a project and the projects it extends: the nearest project's value wins for a name
    (a table is replaced whole, not merged). `chain` is nearest first."""
    values: dict[str, Value] = {}
    origins: dict[str, str] = {}
    for layer in reversed(chain):
        for name, value in read(layer.folder).items():
            values[name] = value
            origins[name] = layer.label
    return Constants(values, origins)


def dump(constants: Constants) -> str:
    """The resolved constants.yaml a saved run keeps in its config/."""
    import yaml

    code = lambda key: int(key) if key.lstrip("-").isdigit() else key  # a code that is a whole number is written as one
    body = yaml.safe_dump(
        {k: {code(a): b for a, b in v.items()} if isinstance(v, dict) else v for k, v in constants.values.items()},
        sort_keys=False,
        width=120,
    )
    return f"# the project's constants resolved over the projects it extends\n{body}"


def only(constants: Constants, names: set[str]) -> Constants:
    return replace(
        constants,
        values={n: v for n, v in constants.values.items() if n in names},
        origins={n: o for n, o in constants.origins.items() if n in names},
    )
