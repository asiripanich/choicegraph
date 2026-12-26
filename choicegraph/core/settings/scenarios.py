"""Scenarios: `scenarios/<name>.yaml` in a project, the project run with a few things changed.

    # scenarios/dearer_driving.yaml
    description: driving costs 25 cents a mile
    constants:
      costPerMile: 25                       # a constant, as constants.yaml names it
    coefficients:
      tour_mode_choice: dearer_driving.csv  # only the changed rows (name, index, value), beside this file
    inputs:
      land_use: {file: land_use_2030.csv}   # an inputs: entry, replaced whole
    skims: skims_2030.omx                   # the skims:, replaced whole; or a list, each file laid over the ones before it:
    # skims: [skims.omx, new_line.omx]      # here the base's, and a few new matrices over them; or, of the project's own,
    # skims: {times: {"*_FAR": 1.2}}        # some of them read times a number (core.world.catalog.Scaling)
    options:
      parking_cost: high                         # a data option

`choicegraph run . --scenario dearer_driving` runs the base project with these changes and saves the run
to `runs/dearer_driving/`. A scenario holds only what changes; everything else is the base project's.
`--scenario studies/made/dearer_07.yaml` runs a file that is not in `scenarios/`: a path, which ends in .yaml. The
scenario is then called dearer_07, its coefficient CSVs are beside the file, and the files that `inputs:` and `skims:`
name are found as the project's are.

A scenario never changes how the run is made: its seed, method, run order, packages, steps, specs or the
household sample. The seed and the sample stay the base's, so the scenario's households draw the same random
numbers as the base run's and the two runs differ only by what the scenario changes. A change of structure is
a project of its own with `extends:` (core.settings.extends).

Settings are read in this order, each over the one before: project.yaml, local.yaml, the scenario file,
`--option`. A scenario is looked up through the `extends:` chain, nearest project first, so a child project
runs its parent's scenarios.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from ..._near import closest, near
from ..._yaml import read_yaml
from ...errors import SpecError
from ...yaml_lines import key_lines
from ..world.catalog import Scaling, take_scaling
from . import extends
from .options import refuse_settings

if TYPE_CHECKING:
    from ..tables.constants import Constants
    from .coefficient_rows import Rows
    from .extends import Layer

FOLDER = "scenarios"
SUFFIX = ".yaml"
KEYS = ("description", "constants", "coefficients", "inputs", "skims", "options")
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_STRUCTURE = "a change of structure is a project of its own that extends: this one"
# keys of project.yaml a scenario may not hold, and why
FIXED = {
    "seed": "a scenario runs with its base's seed, so that both runs draw the same random numbers and differ only "
    "by what the scenario changes",
    "method": "a scenario draws its choices the way its base does, so that the two runs can be compared",
    "run": f"a scenario runs its base's steps; {_STRUCTURE}",
    "steps": f"a scenario runs its base's steps; {_STRUCTURE}",
    "specs": f"a scenario reads its base's specs and changes coefficients: or constants:; {_STRUCTURE}",
    "sample": "a scenario runs its base's households; the household sample is the base's sample:",
    "extends": "a scenario is read with its project; a project that extends: another is a project, not a scenario",
    "name": "a scenario's name is its file's name",
}


@dataclass(frozen=True)
class Scenario:
    """One scenario file, read and checked."""

    name: str  # its file's name, without .yaml
    file: Path  # whole
    given: str  # as --scenario had it: the name, or the path of a file, which ends in .yaml
    description: str | None = None
    constants: dict = field(default_factory=dict)
    coefficients: dict[str, Path] = field(default_factory=dict)  # model -> the CSV of its changed rows
    inputs: dict = field(default_factory=dict)  # table -> an inputs: entry, replacing the base's whole
    skims: object = None  # the skims: block but its times:, replacing the base's whole (None: the base's)
    scaling: Scaling | None = None  # times: of skims:, which goes with its store, or alone with the base's
    options: dict = field(default_factory=dict)

    @property
    def label(self) -> str:
        """How messages and `choicegraph config` name the file."""
        return shown(self.given)

    @property
    def ref(self) -> str:
        """What reads this scenario again from any folder: its name, or the whole path of a file given by its path."""
        return str(self.file) if is_path(self.given) else self.name

    @property
    def rows(self) -> Rows:
        """The CSVs of changed rows it names (core.settings.coefficient_rows)."""
        from .coefficient_rows import Named  # here to avoid an import cycle

        lines = key_lines(self.file.read_text(encoding="utf-8"))
        return [Named(m, f, self.label, lines.get(("coefficients", m), 1)) for m, f in self.coefficients.items()]

    def coefficient_changes(self, model: str) -> pl.DataFrame:
        """The changed coefficient rows of one model: columns name, index and value."""
        return read_coefficients(self.coefficients[model], f"{self.label}: coefficients.{model}")


def is_path(scenario: str) -> bool:
    """Whether --scenario gives the path of a file, and not the name of one of scenarios/."""
    return scenario.endswith(SUFFIX)


def shown(scenario: str) -> str:
    """The file of a scenario in a message: scenarios/<name>.yaml, or the path as given."""
    return scenario if is_path(scenario) else f"{FOLDER}/{scenario}{SUFFIX}"


def names(chain: list[Layer]) -> list[str]:
    """The scenarios a project has, its own and the projects' it extends."""
    return sorted({p.stem for layer in chain for p in (layer.folder / FOLDER).glob("*.yaml")})


def _named(chain: list[Layer], name: str) -> Path:
    """scenarios/<name>.yaml, from the first project of the chain that has it."""
    if not _NAME.fullmatch(name) or name.endswith(".yml"):
        raise SpecError(
            f"--scenario {name!r}: name a file of scenarios/ without .yaml (letters, digits, '-', '_' and '.'), or give "
            "the path of a scenario file, which ends in .yaml"
        )
    path = extends.find(chain, shown(name))
    if path is None:
        have = names(chain)
        others = f"; it has {', '.join(have)}" if have else "; write the file, listing only what the scenario changes"
        raise SpecError(f"--scenario {name}: the project has no {shown(name)}{closest(name, have, others)}")
    return path


def _at(chain: list[Layer], given: str) -> Path:
    """The scenario file at a path, from the current folder."""
    path = Path(given)
    if not path.is_file():
        if path.stem in names(chain):
            other = f"; the project's own {shown(path.stem)} is --scenario {path.stem}"
        else:
            other = closest(path.name, [p.name for p in path.parent.glob(f"*{SUFFIX}")])
        raise SpecError(f"--scenario {given}: there is no such file{other}")
    if not _NAME.fullmatch(path.stem):
        raise SpecError(
            f"--scenario {given}: a scenario is called as its file is, so the file's name is letters, digits, '-', '_' "
            "and '.', and does not start with '-' or a dot"
        )
    return path


def read(chain: list[Layer], scenario: str | Path) -> Scenario:
    """The scenario that --scenario gives: the name of a file of scenarios/, or the path of a file, which ends in
    .yaml."""
    given = str(scenario)
    path = _at(chain, given) if is_path(given) else _named(chain, given)
    where, name = shown(given), path.stem
    raw = read_yaml(path, kind="scenario")
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{where}: a scenario is a mapping of what it changes: {', '.join(KEYS[1:])}")
    for key in raw:
        if key in FIXED:
            raise SpecError(f"{where}: {key}: cannot change in a scenario: {FIXED[key]}")
        if key not in KEYS:
            raise SpecError(f"{where}: no key {key!r}" + near(key, KEYS, f"; a scenario holds {', '.join(KEYS)}"))
    for key in ("constants", "coefficients", "inputs", "options"):
        if key in raw and not isinstance(raw[key], dict):
            raise SpecError(f"{where}: {key}: is a mapping, not {raw[key]!r}")
    refuse_settings(raw.get("options") or {}, f"{where}: options")
    description = raw.get("description")
    if description is not None and not isinstance(description, str):
        raise SpecError(f"{where}: description: is text")
    coefficients: dict[str, Path] = {}
    for model, file in (raw.get("coefficients") or {}).items():
        if not isinstance(file, str):
            raise SpecError(
                f"{where}: coefficients.{model}: name a CSV beside the scenario file, as {model}: {name}_{model}.csv"
            )
        csv = (path.parent / file).resolve()
        if not csv.is_relative_to(path.parent.resolve()):
            raise SpecError(
                f"{where}: coefficients.{model}: keep {file} in {Path(where).parent.as_posix()}/, beside the scenario file"
            )
        if not csv.is_file():
            raise SpecError(f"{where}: coefficients.{model}: no file {file} beside {where}")
        coefficients[str(model)] = csv
    line = key_lines(path.read_text(encoding="utf-8")).get(("skims", "times"), 1)
    skims, scaling = take_scaling(raw.get("skims"), f"{where}:{line}")
    return Scenario(
        name,
        path.absolute(),  # the current folder may change
        given,
        description,
        dict(raw.get("constants") or {}),
        coefficients,
        dict(raw.get("inputs") or {}),
        skims,
        scaling,
        dict(raw.get("options") or {}),
    )


def read_coefficients(path: Path, where: str) -> pl.DataFrame:
    """A scenario's coefficient CSV: the rows it changes, in the columns name, index (optional) and value."""
    try:
        text = {"name": pl.String, "index": pl.String}
        table = pl.read_csv(path, schema_overrides=text, comment_prefix="#", infer_schema_length=None)
    except (pl.exceptions.PolarsError, OSError) as exc:
        raise SpecError(f"{where}: cannot read {path.name}: {exc}") from None
    missing = [c for c in ("name", "value") if c not in table.columns]
    extra = sorted(set(table.columns) - {"name", "index", "value"})
    if missing or extra:
        raise SpecError(
            f"{where}: {path.name} has the columns name, index and value (the changed rows only); got {table.columns}"
        )
    if table.is_empty():
        raise SpecError(f"{where}: {path.name} has no rows; leave the model out of coefficients:")
    try:
        table = table.with_columns(pl.col("value").cast(pl.Float64, strict=True))
    except pl.exceptions.PolarsError:
        raise SpecError(f"{where}: {path.name}: value is a number on every row") from None
    if "index" not in table.columns:
        table = table.with_columns(index=pl.lit(""))
    return table.select("name", pl.col("index").fill_null("").str.strip_chars(), "value")


def apply_constants(constants: Constants, scenario: Scenario) -> Constants:
    """The base's constants with the scenario's in place. A table may give only the keys it changes."""
    changes: dict = {}
    for name, value in scenario.constants.items():
        old = constants.values.get(name)
        if isinstance(old, dict) and isinstance(value, dict):
            unknown = [k for k in value if str(k) not in old]
            if unknown:
                raise SpecError(
                    f"{scenario.label}: constants.{name}: no key {unknown[0]!r}; the table has {', '.join(old)}"
                )
            value = {**old, **{str(k): v for k, v in value.items()}}
        changes[name] = value
    return constants.with_changes(changes, f"{scenario.label}: constants", origin=scenario.label)
