"""`choicegraph copy STEP`: put one step's files into the project, to edit them there.

A project that extends another reads its parent's files, and a file with the same path in its own `packages/` is read
in place of the parent's (core.settings.extends). This copies the files of one step there: `models/<step>.yaml` and the
CSV with its numbers (its coefficients, or its table of probabilities), as far as they are not the project's own
already. The other files the spec names (its sample's spec, its logsums, its table of alternatives) stay the parent's,
and are found there (spec.named_file); a spec among them is copied by its own name, `choicegraph copy
trip_destination_sample`.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from .._closest_name import near
from .._yaml import model_file, read_yaml, with_names
from ..errors import SpecError
from .packages.declarations import PackageDecl
from .steps.package_files import MODELS


@dataclass
class Copied:
    step: str  # <package>.<step>
    made: list[Path] = field(default_factory=list)  # the copies, relative to the project
    had: list[Path] = field(default_factory=list)  # the step's files that were the project's own already
    shared: dict[Path, list[str]] = field(default_factory=dict)  # a copy -> the other steps that read it


def files_of(pkg: PackageDecl, start: Path) -> list[Path]:
    """The files of the step whose YAML file is `start`: that file and the CSV with its numbers, each by its path in the
    package. A name starts from the folder of the file that has it."""
    found = pkg.find(start)
    if found is None:
        return []
    raw = model_file(found)[1] if start.suffix in (".yaml", ".yml") else {}
    probabilities = raw.get("probabilities")
    names = [raw.get("coefficients"), probabilities.get("table") if isinstance(probabilities, dict) else None]
    csvs = [start.parent / name for name in names if isinstance(name, str)]
    return [start, *(rel for rel in csvs if pkg.find(rel))]


def _texts(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from _texts(v)


def _read_by(pkg: PackageDecl, start: Path) -> list[Path]:
    """`start` and every file it names, and those they name, each by its path in the package."""
    out: list[Path] = []
    todo = [start]
    while todo:
        rel = todo.pop(0)
        found = pkg.find(rel)
        if rel in out or found is None or not found.is_file():
            continue
        out.append(rel)
        if rel.suffix in (".yaml", ".yml"):
            raw = read_yaml(found)
            texts = _texts(with_names(raw, found) if isinstance(raw, dict) else raw)
            names = {t.partition("#")[0] for t in texts if len(t) < 200}
            todo += [rel.parent / n for n in sorted(names) if Path(n).suffix and not Path(n).is_absolute()]
    return out


def _start(pkg: PackageDecl, label: str) -> Path | None:
    """The file a step's settings and spec are in, by its path in the package: models/<step>.yaml, also for a step the
    package has ready and does not list, or else the spec the step names."""
    own = Path(f"{MODELS}{label}.yaml")
    if pkg.find(own):
        return own
    specs = [s.target for s in pkg.models if s.label == label]
    return pkg.relative(specs[0]) if specs else None


def copy(project: str | Path, name: str) -> Copied:
    """Copy the files of the step `name` (`tour_mode_choice`, or `activitysim.tour_mode_choice` where two packages
    have it) into the project's own `packages/`."""
    from .settings.project_settings import ProjectDecl

    decl = ProjectDecl.load(project)
    packages = decl.declarations().packages
    package, _, label = name.rpartition(".")
    if package and package not in packages:
        raise SpecError(f"{name}: run: names no package {package}{near(package, packages)}")
    looked = {package: packages[package]} if package else packages
    owners = [p for p, pkg in looked.items() if any(s.label == label for s in pkg.steps)]
    owners = owners or [p for p, pkg in looked.items() if _start(pkg, label)]
    if not owners:
        raise SpecError(f"no step {label}{near(label, [s.label for p in looked.values() for s in p.steps])}")
    if len(owners) > 1:
        raise SpecError(f"packages {' and '.join(owners)} both have a step {label}; write {owners[0]}.{label}")
    pkg = packages[owners[0]]
    start = _start(pkg, label)
    if start is None:
        raise SpecError(f"{pkg.name}.{label} has no file to copy; steps: in project.yaml changes its settings")
    own = Path(project) / "packages" / pkg.name
    out = Copied(f"{pkg.name}.{label}")
    for rel in files_of(pkg, start):
        found = pkg.find(rel)
        assert found is not None  # files_of lists files that are there
        there = Path("packages") / pkg.name / rel
        if (own / rel).exists():
            out.had.append(there)
            continue
        (own / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(found, own / rel)
        out.made.append(there)
        others = [s.label for s in pkg.steps if s.label != label and _reads(pkg, s.label, rel)]
        if others:
            out.shared[there] = others
    return out


def _reads(pkg: PackageDecl, label: str, rel: Path) -> bool:
    start = _start(pkg, label)
    return start is not None and rel in _read_by(pkg, start)
