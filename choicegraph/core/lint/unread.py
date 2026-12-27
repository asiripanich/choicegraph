"""What a project holds and nothing uses: a package no flow runs, a spec no step reads, a coefficient row no term reads.
`choicegraph lint` says so (core.lint.graph), since each of them looks fine and quietly does nothing."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path

import polars as pl

from ..._yaml import read_yaml, with_names
from ...spec import ChoiceModel
from ...spec_files import load_logsum_spec, load_sample_spec, load_via_spec
from ..choices.entity_choice import EntityChoice
from ..choices.models import ExtensionModel
from ..packages.decl import PackageDecl
from ..steps.step_checks import BAD_SPEC


def packages_never_run(root: Path, packages: Sequence[str]) -> list[str]:
    """A problem for each folder of the project's own packages/ that no flow of run: names."""
    own = sorted(p.parent.name for p in (Path(root) / "packages").glob("*/package.yaml"))
    return [
        f"project.yaml: run: names no package {name}, so nothing runs packages/{name}; add {name} to run:, or "
        f"delete the folder"
        for name in own
        if name not in packages
    ]


def unread_specs(folders: Sequence[Path], packages: Iterable[PackageDecl]) -> list[str]:
    """A note for each spec that a project has beside a parent's, that the parent has not and that no step has or names:
    a copy whose name is misspelt, or of a file that the parent has no longer. folders: the project's own, then its
    parents'."""
    out = []
    for pkg in packages:
        own, *parents = (folder / "packages" / pkg.name for folder in folders)
        if own not in pkg.roots or not any(folder in pkg.roots for folder in parents):
            continue
        others = [root for root in pkg.roots if root != own]
        labels = {step.label for step in pkg.steps}
        for file in sorted(own.glob("models/**/*.yaml")):
            rel = file.relative_to(own)
            if file.stem in labels or any((root / rel).exists() for root in others):
                continue
            raw = read_yaml(file)
            if isinstance(raw, dict) and "model" in with_names(raw, file) and not _named(file, folders, pkg.roots):
                out.append(
                    f"{_shown(file, folders[0])}: no step reads this spec, so it changes nothing; a step reads the spec "
                    f"of its own name and the ones that this names"
                )
    return out


def _named(file: Path, folders: Sequence[Path], roots: Sequence[Path]) -> bool:
    """Whether another settings file of these projects or of the package has the name of this one, with .yaml or without."""
    name = re.compile(rf"(?<![\w-]){re.escape(file.stem)}(?![\w-])")
    where = [(at, places) for at in folders for places in ("project.yaml", "scenarios/*.yaml", "packages/**/*.yaml")]
    where += [(at, places) for at in roots for places in ("*.yaml", "models/**/*.yaml")]
    every = {path for at, places in where for path in at.glob(places)} - {file}
    return any(name.search(path.read_text(encoding="utf-8", errors="replace")) for path in every)


# --------------------------------------------------------------------------- coefficient rows
def _reads(model, seen: set[int]) -> Iterator[tuple[Path, set[str]]]:
    """(coefficients file, the names read from it) of every spec a step's model holds: itself, an extension model's
    specs, the sub-models whose logsums it reads and the model its sample is drawn with."""
    if model is None or id(model) in seen:
        return
    seen.add(id(model))
    subs: list = []
    if isinstance(model, EntityChoice):
        subs = [model.spec]
    elif isinstance(model, ExtensionModel):  # its specs may read a coefficient from each other's files
        specs = [s for s in model.specs() if s is not None]
        names = set().union(*(s.parameter_names() for s in specs))
        yield from ((Path(s.coefficients), names) for s in specs if s.coefficients)
        subs = [s for s in [*model.parts(), *specs] if isinstance(s, ChoiceModel)]
    elif isinstance(model, ChoiceModel):
        if model.coefficients:
            yield Path(model.coefficients), model.parameter_names()
        try:
            subs = [load_logsum_spec(model, name) for name in model.logsums]
            subs += [load_sample_spec(model)] if model.sample else []
            subs += [load_via_spec(model)] if model.logsum_via else []
        except BAD_SPEC:
            return  # reported where the model is checked
    for sub in subs:
        yield from _reads(sub, seen)


def unread_rows(models: Iterable, root: Path) -> list[str]:
    """A note for each coefficients CSV with rows that no term reads. Several models can share one CSV, so a row counts
    as read when any of them reads it."""
    from ...engine import load_coefficients

    read: dict[Path, set[str]] = {}
    seen: set[int] = set()
    for model in models:
        for path, names in _reads(model, seen):
            read.setdefault(path, set()).update(names)
    out = []
    for path, names in read.items():
        try:
            rows = load_coefficients(path)["name"].unique(maintain_order=True).to_list()
        except (*BAD_SPEC, pl.exceptions.PolarsError):
            continue  # reported where the model is compiled
        unread = [r for r in rows if r not in names]
        if unread:
            shown = ", ".join(unread[:5]) + (f" and {len(unread) - 5} more" if len(unread) > 5 else "")
            out.append(f"{_shown(path, root)}: no term reads {shown}")
    return out


def _shown(path: Path, root: Path) -> str:
    """The path from the project folder, when it is inside."""
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(path)
