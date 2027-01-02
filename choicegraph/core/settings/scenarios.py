"""Scenarios: `scenarios/<name>.yaml` in a project, the project run with a few things changed.

    # scenarios/dearer_driving.yaml
    description: driving costs 25 cents a mile
    extends: 2050                           # the scenario that it starts from; without it, the project
    constants:
      costPerMile: 25                       # a constant, as constants.yaml names it
    coefficients:
      tour_mode_choice: {coef_ivt: -0.02}   # a few values, or a CSV of the changed rows (name, index, value) beside
                                            # this file, tour_mode_choice: dearer_driving.csv
    specs: cars_in_a_nest                   # a folder beside this file with its own copy of some models' specs and their
                                            # coefficients, as packages/ has them (core.settings.scenario_specs)
    inputs:
      land_use: land_use_2030.csv           # another file; its rename:, links: and python: stay the project's
    skims: skims_2030.omx                   # the skims:, replaced whole; or a list, each file laid over the ones before it:
    # skims: [skims.omx, new_line.omx]      # here the base's, and a few new matrices over them; or, of the project's own,
    # skims: {times: {"*_FAR": 1.2}}        # some of them read times a number (core.world.skim_catalog.Scaling)
    options:
      parking_cost: high                         # a data option
    groups:                                      # changes for a segment of segments.yaml alone (core.settings.groups)
      over_65: {skims: {times: {"*_FAR": 0}}}
    steps:                                       # how a model's shadow prices are found, and no other setting of a step
      school_location: {shadow_pricing: {method: daysim}}
    parts:                                       # names for what it changes, to tell what did what (core.settings.scenario_parts)
      dearer driving: costPerMile

`choicegraph run . --scenario dearer_driving` runs the base project with these changes and saves the run
to `runs/dearer_driving/`. A scenario holds only what changes; everything else is the base project's.
`--scenario studies/made/dearer_07.yaml` runs a file that is not in `scenarios/`: a path, which ends in .yaml. The
scenario is then called dearer_07, its coefficient CSVs are beside the file, and the files that `inputs:` and `skims:`
name are found as the project's are.

A scenario never changes how the run is made: its seed, method, run order, packages, steps or the
household sample. Of a step it may say one thing, as `steps:` of project.yaml does: how its shadow prices are found, so that
two methods can be compared in one project. The seed and the sample stay the base's, so the scenario's households draw the same random
numbers as the base run's and the two runs differ only by what the scenario changes. A change of structure is
a project of its own with `extends:` (core.settings.extends).

Settings are read in this order, each over the one before: project.yaml, local.yaml, the scenario file,
`--option`. A scenario is looked up through the `extends:` chain, nearest project first, so a child project
runs its parent's scenarios.

`extends:` names one scenario of `scenarios/` that this one starts from, and which may start from another. Its file is
then read first and this one over it, as one scenario is over the project: a constant by its name and the key of its table,
a coefficient by its row, a group by its name and what it changes, an entry of `inputs:` and `steps:` key by key, an option by its name, a skim's number by the nearest pattern
that fits it. The nearest file that names the skims' stores names all of them, and no number of `times:` below it counts.
So 2050 is one file with that year's people, land use and skims, and a policy in 2050 one with the policy alone.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from ..._closest_name import closest, near
from ..._yaml import load_yaml, read_yaml, to_yaml
from ...errors import SpecError
from ...yaml_lines import key_lines
from ..packages import step_changes
from ..world.skim_catalog import Scaling, take_scaling
from . import ai_chat, coefficient_rows, extends, groups, scenario_parts, scenario_specs
from .groups import Group
from .options import refuse_settings

if TYPE_CHECKING:
    from ..tables.constants import Constants
    from .extends import Layer

FOLDER = "scenarios"
SUFFIX = ".yaml"
EXTENDS = "extends"  # the key that names the scenario one starts from
STEPS = step_changes.KEY
KEYS = (
    "description",
    EXTENDS,
    "constants",
    "coefficients",
    "specs",
    "inputs",
    "skims",
    "options",
    "groups",
    STEPS,
    "parts",
)
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_STRUCTURE = "a change of structure is a project of its own that extends: this one"
# keys of project.yaml a scenario may not hold, and why
FIXED = {
    "seed": "a scenario runs with its base's seed, so that both runs draw the same random numbers and differ only "
    "by what the scenario changes",
    "method": "a scenario draws its choices the way its base does, so that the two runs can be compared",
    "run": f"a scenario runs its base's steps; {_STRUCTURE}",
    "sample": "a scenario runs its base's households; the household sample is the base's sample:",
    "name": "a scenario's name is its file's name",
    ai_chat.KEY: "who may read of the households is said in project.yaml alone",
}


@dataclass(frozen=True)
class Scenario:
    """A scenario, read and checked: what its file changes in the project, over what those that it starts from change."""

    name: str  # its file's name, without .yaml
    file: Path  # whole
    given: str  # as --scenario had it: the name, or the path of a file, which ends in .yaml
    description: str | None = None
    constants: dict = field(default_factory=dict)
    rows: coefficient_rows.Rows = field(default_factory=list)  # what coefficients: changes, in the order they apply
    specs: scenario_specs.Specs | None = None  # its own folder of specs; `layers` have those of the ones below
    # table -> what changes in its entry (core.world.inputs.changed); ProjectDecl.load has those of several files as one
    inputs: dict = field(default_factory=dict)
    skims: object = None  # the skims: block but its times:, replacing the base's whole (None: the base's)
    scaling: Scaling | None = None  # times: of skims:, which goes with its store, or alone with the base's
    options: dict = field(default_factory=dict)
    parts: dict[str, tuple[str, ...]] = field(default_factory=dict)  # a name -> the changes that it stands for
    extends: str | None = None  # the scenario it starts from, None for the project
    layers: tuple[Scenario, ...] = ()  # what each file says by itself, the farthest first and its own last
    groups: dict[str, Group] = field(default_factory=dict)  # what changes for a segment alone, the first in front
    # a step -> {shadow_pricing: what changes in how they are found}; ProjectDecl.load has full names here, not in `layers`
    steps: dict[str, dict] = field(default_factory=dict)

    @property
    def label(self) -> str:
        """How messages and `choicegraph config` name the file."""
        return shown(self.given)

    @property
    def ref(self) -> str:
        """What reads this scenario again from any folder: its name, or the whole path of a file given by its path."""
        return str(self.file) if is_path(self.given) else self.name

    @property
    def changes_models(self) -> bool:
        """Whether it changes a coefficient or a spec, or one that it starts from does."""
        return bool(self.rows) or any(layer.specs is not None for layer in self.layers)

    @property
    def below(self) -> list[str]:
        """The names of the scenarios that it starts from, the nearest first."""
        return [layer.name for layer in reversed(self.layers[:-1])]

    def files(self) -> Iterator[tuple[Path, str]]:
        """Its own file, the CSVs of coefficients that this names and its specs, each with its name from the file's folder."""
        yield self.file, self.file.name
        if self.specs is not None:
            yield from ((file, f"{self.specs.name}/{rel}") for rel, file in self.specs.files.items())
        for csv in dict.fromkeys(named.file for named in self.rows if named.value is None and named.by == self.label):
            yield csv, csv.relative_to(self.file.parent.resolve()).as_posix()  # read keeps them there


def children(folder: Path, name: str) -> list[Path]:
    """The files of a scenarios/ folder that start from the scenario of this name, of those that can be read."""
    out = []
    for path in sorted(folder.glob(f"*{SUFFIX}")):
        with contextlib.suppress(SpecError, OSError):
            raw = read_yaml(path, kind="scenario")
            if path.stem != name and isinstance(raw, dict) and str(raw.get(EXTENDS)) == name:
                out.append(path)
    return out


def starting_from(text: str, name: str) -> str:
    """The text of a scenario's file that says `extends:`, so that it starts from the scenario of this name, "" for the project."""
    said = name if str(load_yaml(name or "''")) == name else f"'{name}'"  # 2050 is read as a number, which is as good
    raw = load_yaml(text)
    body = {k: load_yaml(said) if k == EXTENDS else v for k, v in raw.items() if name or k != EXTENDS}
    body = body or {"constants": {}}  # an empty file is none
    lines, at = text.splitlines(keepends=True), key_lines(text)[EXTENDS,] - 1
    lines[at : at + 1] = [f"{EXTENDS}: {said}\n"] if name else []
    out = "".join(lines)
    return out if load_yaml(out) == body else to_yaml(body)  # it was on the line of another key, or was all there is


def is_path(scenario: str) -> bool:
    """Whether --scenario gives the path of a file, and not the name of one of scenarios/."""
    return scenario.endswith(SUFFIX)


def shown(scenario: str) -> str:
    """The file of a scenario in a message: scenarios/<name>.yaml, or the path as given."""
    return scenario if is_path(scenario) else f"{FOLDER}/{scenario}{SUFFIX}"


def names(chain: list[Layer]) -> list[str]:
    """The scenarios a project has, its own and the projects' it extends."""
    return sorted({p.stem for layer in chain for p in (layer.folder / FOLDER).glob("*.yaml")})


def problems(chain: list[Layer]) -> list[str]:
    """What is wrong with the files of a project's scenarios, by themselves: one that can't be read, or that starts from none
    there is. One of a file that others start from is said once."""
    out: list[str] = []
    for name in names(chain):
        try:
            read(chain, name)
        except (SpecError, OSError) as exc:
            out.append(str(exc))
    return list(dict.fromkeys(out))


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
    """The scenario that --scenario gives, over those that it starts from: the name of a file of scenarios/, or the path of
    a file, which ends in .yaml."""
    given = str(scenario)
    layers = [_read(_at(chain, given) if is_path(given) else _named(chain, given), given)]
    while layers[0].extends is not None:
        layers.insert(0, _below(chain, layers))
    _kept_together(layers)
    return _as_one(layers)


def _read(path: Path, given: str) -> Scenario:
    """What one file says."""
    where, name = shown(given), path.stem
    raw = read_yaml(path, kind="scenario")
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{where}: a scenario is a mapping of what it changes: {', '.join(KEYS[2:-1])}")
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
    if description is not None and (isinstance(description, bool) or not isinstance(description, (str, int))):
        raise SpecError(f"{where}: description: is text")
    below = raw.get(EXTENDS)
    if EXTENDS in raw and (isinstance(below, bool) or not isinstance(below, (str, int))):
        raise SpecError(
            f"{where}: {EXTENDS}: names one scenario, not {below!r}; leave it out to start from the project"
        )

    def csv(model: str, file: str) -> Path:
        found = (path.parent / file).resolve()
        if not found.is_relative_to(path.parent.resolve()):
            raise SpecError(
                f"{where}: coefficients.{model}: keep {file} in {Path(where).parent.as_posix()}/, beside the scenario file"
            )
        if not found.is_file():
            raise SpecError(f"{where}: coefficients.{model}: no file {file} beside {where}")
        return found

    rows = coefficient_rows.parse(raw.get(coefficient_rows.KEY) or {}, path.absolute(), where, csv)
    lines = key_lines(path.read_text(encoding="utf-8"))
    own_specs = None
    if scenario_specs.KEY in raw:
        own_specs = scenario_specs.read(raw[scenario_specs.KEY], path, where, lines[(scenario_specs.KEY,)])
    skims, scaling = take_scaling(raw.get("skims"), f"{where}:{lines.get(('skims', 'times'), 1)}")
    return Scenario(
        name,
        path.absolute(),  # the current folder may change
        given,
        None if description is None else str(description),
        dict(raw.get("constants") or {}),
        rows,
        own_specs,
        dict(raw.get("inputs") or {}),
        skims,
        scaling,
        dict(raw.get("options") or {}),
        scenario_parts.parse(raw.get(scenario_parts.KEY), where),
        None if below is None else str(below),  # 2050 is a number to YAML, and a name here
        groups=groups.parse(raw.get(groups.KEY), where, lines),
        steps=_steps(raw.get(STEPS), where, lines),
    )


def _steps(raw: object, where: str, lines: Mapping[tuple, int]) -> dict[str, dict]:
    """`steps:` of a scenario's file: of each step how its shadow prices are found, or null to find none."""
    if raw is None:
        return {}
    example = f"such as school_location: {{{step_changes.PRICES}: {{method: daysim}}}}"
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: {STEPS}: maps a step to how its shadow prices are found, {example}")
    out = {}
    for name, change in raw.items():
        at = f"{where}:{lines.get((STEPS, str(name)), 1)}: {STEPS}: {name}:"
        if change is None:
            raise SpecError(f"{at} a scenario can't take a step out: it runs its base's steps; {_STRUCTURE}")
        others = [str(k) for k in change if k != step_changes.PRICES] if isinstance(change, dict) else []
        if others:
            raise SpecError(
                f"{at} {others[0]}: cannot change in a scenario, which sets only {step_changes.PRICES}: of a step; "
                f"{_STRUCTURE}"
            )
        prices = change.get(step_changes.PRICES, ()) if isinstance(change, dict) else ()
        if prices is not None and (not isinstance(prices, dict) or not prices):
            raise SpecError(f"{at} says how the step's shadow prices are found, {example}, or null to find none")
        out[str(name)] = {step_changes.PRICES: prices}
    return out


# --------------------------------------------------------------------------- a scenario that starts from another
def _below(chain: list[Layer], layers: list[Scenario]) -> Scenario:
    """The scenario that the first of these starts from."""
    top, have = layers[0], names(chain)
    name = str(top.extends)
    where = f"{top.label}:{key_lines(top.file.read_text(encoding='utf-8')).get((EXTENDS,), 1)}: {EXTENDS}:"
    if is_path(name):
        raise SpecError(f"{where} is the name of a scenario of {FOLDER}/, without {SUFFIX}, not the path {name}")
    path = extends.find(chain, shown(name)) if _NAME.fullmatch(name) else None
    if path is None and name == "base":
        raise SpecError(f"{where} base is the project itself: leave {EXTENDS}: out to start from it")
    if path is None:
        others = [n for n in have if n != top.name]
        there = f"; it has {', '.join(others)}" if others else ""
        raise SpecError(f"{where} the project has no {shown(name)}{closest(name, others, there)}")
    if path.resolve() == top.file.resolve():
        raise SpecError(f"{where} {name} is this scenario itself")
    if path.resolve() in [s.file.resolve() for s in layers]:
        circle = " -> ".join([*(s.name for s in reversed(layers)), name])
        raise SpecError(f"{where} the scenarios start from one another in a circle: {circle}")
    return _read(path, name)


def _kept_together(layers: list[Scenario]) -> None:
    """Refuse files of one name in two folders: a run keeps a copy of all of them in one (core.saved.runs.write_config)."""
    kept: dict[str, tuple[Path, Scenario]] = {}
    for scenario in reversed(layers):
        for file, name in scenario.files():
            other, by = kept.setdefault(name.casefold(), (file, scenario))
            if other != file:
                raise SpecError(
                    f"{by.label}: starts from {scenario.label}, and both have a file {name}: a run keeps the two in one "
                    "folder, so give one of them another name"
                )


def _as_one(layers: list[Scenario]) -> Scenario:
    """What the last of these changes in the project, with all that those below it change."""
    out = replace(layers[0], constants={}, inputs={}, options={}, rows=[], scaling=None, groups={}, steps={})
    for own in layers:
        constants = dict(out.constants)
        for name, value in own.constants.items():
            was = constants.get(name)
            if isinstance(was, dict) and isinstance(value, dict):
                value = {str(k): v for k, v in (*was.items(), *value.items())}
            constants[name] = value
        skims, scaling = laid_over(own, out.skims, out.scaling)
        out = replace(
            own,
            constants=constants,
            rows=[*out.rows, *own.rows],
            inputs={**out.inputs, **own.inputs},
            skims=skims,
            scaling=scaling,
            options={**out.options, **own.options},
            groups=groups.laid_over(own.groups, out.groups),
            steps=step_changes.combine(out.steps, own.steps),
        )
    return replace(out, layers=tuple(layers))


def laid_over(scenario: Scenario, skims: object, scaling: Scaling | None) -> tuple[object, Scaling | None]:
    """The stores of skims:, and the numbers that they are read times, of what a scenario lies over, with its own over
    them. Stores that it names are read as they are."""
    if scenario.skims is not None:
        skims, scaling = scenario.skims, None
    return skims, scaling if scenario.scaling is None else replace(scenario.scaling, below=scaling)


def apply_constants(constants: Constants, scenario: Scenario) -> Constants:
    """The base's constants with those of one scenario file in place. A table may give only the keys it changes."""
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
