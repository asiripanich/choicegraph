"""`specs:` of a scenario: its own copy of some models' specs, read in place of the project's.

    # scenarios/cars_in_a_nest.yaml
    description: the ways by car in one nest
    specs: cars_in_a_nest          # scenarios/cars_in_a_nest/activitysim/models/tour_mode_choice.yaml and its CSV

The folder is beside the scenario's file and is laid out as the project's `packages/`: `<package>/models/<step>.yaml` with
the CSVs that it names. A run reads each file there in place of the project's of the same path, for every step, logsum and
sample that reads it, and every other file stays the project's. So a scenario can have other terms, nests or attributes.

It can't change the steps: a file there has the step's settings (use:, writes:, chunk_mb: ...) of the one that it stands for,
and neither package.yaml, entities.yaml, summaries.yaml nor Python is read from it.

A CSV of coefficients there is whole: the rows of `coefficients:` in project.yaml, or in a scenario that this one starts
from, were for the file that it stands for and don't go over it (`PackageDecl.whole`). The scenario's own `coefficients:` do,
and those of the scenarios that start from it.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ..._closest_name import closest
from ..._yaml import SOLVE_KEYS, model_file
from ...errors import SpecError
from ...spec_files import names_in_spec
from ..packages.step_changes import PRICES

if TYPE_CHECKING:
    from .scenarios import Scenario

KEY = "specs"
SCENARIO = "a scenario"  # what the folder of specs is of
_READ = (".yaml", ".csv")
_FIXED = {
    "package.yaml": "runs its base's steps",
    "entities.yaml": "has its base's tables and columns",
    "summaries.yaml": "has its base's summaries, so that the runs can be compared",
}


@dataclass(frozen=True)
class Specs:
    """The folder that `specs:` of one scenario names."""

    folder: Path
    name: str  # as the scenario's file has it
    at: str  # how a message about it starts: scenarios/cars_in_a_nest.yaml:3: specs
    files: Mapping[str, Path]  # by the path in the folder: activitysim/models/tour_mode_choice.yaml
    what: str = SCENARIO  # that it is the folder of: a specification of an estimation has one too

    @property
    def packages(self) -> list[str]:
        return list(dict.fromkeys(rel.partition("/")[0] for rel in self.files))

    def of(self, package: str) -> dict[Path, Path]:
        """The files of a package, by their paths in it."""
        root = self.folder / package
        return {f.relative_to(root): f for rel, f in self.files.items() if rel.startswith(f"{package}/")}


@dataclass(frozen=True)
class Over:
    """What a scenario lays over a package."""

    roots: list[Path] = field(default_factory=list)  # its folders of the package, the nearest scenario's first
    whole: dict[Path, frozenset[str]] = field(default_factory=dict)  # as PackageDecl.whole


def read(given: object, file: Path, where: str, line: int) -> Specs:
    """The folder that `specs:` of a scenario's file names."""
    at = f"{where}:{line}: {KEY}"
    if (
        isinstance(given, bool) or not isinstance(given, (str, int)) or not str(given).strip()
    ):  # 2050 is a number to YAML
        raise SpecError(
            f"{at}: names one folder beside the scenario's file, with the specs that it changes laid out as packages/ is: "
            f"<package>/models/<step>.yaml; not {given!r}"
        )
    beside, name = file.absolute().parent, str(given).strip().rstrip("/")
    folder = beside / name
    if not folder.resolve().is_relative_to(beside.resolve()) or folder.resolve() == beside.resolve():
        raise SpecError(f"{at}: keep {name} in {Path(where).parent.as_posix()}/, beside the scenario file")
    if not folder.is_dir():
        others = [p.name for p in beside.iterdir() if p.is_dir()]
        raise SpecError(f"{at}: there is no folder {name} beside {where}{closest(name, others)}")
    return of_folder(folder, name, at)


def of_folder(folder: Path, name: str, at: str, what: str = SCENARIO, but: Collection[str] = ()) -> Specs:
    """The specs of a folder that is laid out as packages/ is. but: files at its top that are none of them."""
    files = {
        p.relative_to(folder).as_posix(): p
        for p in sorted(folder.rglob("*"))
        if p.is_file() and not any(part.startswith((".", "__pycache__")) for part in p.relative_to(folder).parts)
    }
    files = {rel: path for rel, path in files.items() if rel not in but}
    if not files:
        raise SpecError(f"{at}: {name} has no files: copy the spec to change into {name}/<package>/models/")
    for rel, path in files.items():
        if why := _FIXED.get(path.name):
            raise SpecError(f"{at}: {name}/{rel}: cannot change in {what}: {what} {why}")
        if path.suffix not in _READ:
            raise SpecError(f"{at}: {name}/{rel}: holds specs (.yaml) and the CSVs that they name, and nothing else")
        if rel.count("/") < 2:
            raise SpecError(f"{at}: {name}/{rel}: is laid out as packages/ is: {name}/<package>/models/{path.name}")
    return Specs(folder, name, at, files, what)


def files_of(scenario: Scenario) -> dict[str, Path]:
    """The specs of a scenario and of those that it starts from as one folder has them: the nearest one's of each path."""
    each = [layer.specs.files for layer in scenario.layers if layer.specs is not None]
    return {rel: path for files in each for rel, path in files.items()}


def over(scenario: Scenario | None, package: str, roots: Sequence[Path]) -> Over:
    """What a scenario, with those that it starts from, lays over a package. roots: the package's folders without it."""
    out = Over()
    layers = scenario.layers if scenario is not None else ()
    for i, layer in enumerate(layers):  # the farthest first
        mine = layer.specs.of(package) if layer.specs is not None else {}
        if layer.specs is None or not mine:
            continue
        _check(layer.specs, package, mine, [*out.roots, *roots])
        out.roots.insert(0, layer.specs.folder / package)
        out.whole.update({rel: frozenset(one.label for one in layers[i:]) for rel in mine if rel.suffix == ".csv"})
    return out


def _check(specs: Specs, package: str, mine: dict[Path, Path], roots: Sequence[Path]) -> None:
    """Refuse a file that nothing reads, and one that changes the step. roots: where the file that each stands for is."""
    below = {rel: next((r / rel for r in roots if (r / rel).is_file()), None) for rel in mine}
    named = {
        (path.parent / name).resolve()
        for path in mine.values()
        if path.suffix == ".yaml"
        for name in names_in_spec(path)
    }
    for rel, path in mine.items():
        said = f"{specs.at}: {specs.name}/{package}/{rel.as_posix()}"
        was = below[rel]
        if was is None and path.resolve() not in named:
            have = sorted({p.relative_to(r).as_posix() for r in roots for p in r.glob(f"models/**/*{rel.suffix}")})
            raise SpecError(
                f"{said}: stands for no file of the package {package}, and no spec beside it names it"
                f"{closest(rel.as_posix(), have)}"
            )
        if was is None or path.suffix != ".yaml":
            continue
        (now, _, solve), (before, _, solved) = model_file(path), model_file(was)
        for key in dict.fromkeys([*now, *solve, *before, *solved]):
            one, other = ({**s, **t}.get(key) for s, t in ((now, solve), (before, solved)))
            if key != "description" and one != other:
                how = ""
                if key in SOLVE_KEYS:
                    how = f"; how shadow prices are found goes in the scenario's file: steps: {rel.stem}: {{{PRICES}: ...}}"
                raise SpecError(
                    f"{said}: {key}: is a setting of the step, and {specs.what} runs its base's steps: leave it as the "
                    f"project has it ({'without it' if other is None else other}){how}"
                )


def unknown(scenario: Scenario | None, packages: Sequence[str]) -> list[str]:
    """A problem for each folder of `specs:` that is called as none of the project's packages."""
    layers, have = scenario.layers if scenario is not None else (), ", ".join(packages)
    return [
        f"{layer.specs.at}: {layer.specs.name}/{name}: the project has no package {name}"
        f"{closest(name, packages, f'; it has {have}')}"
        for layer in layers
        if layer.specs is not None
        for name in layer.specs.packages
        if name not in packages
    ]
