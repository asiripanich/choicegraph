"""What a project holds and nothing uses: a package no flow runs, a spec no step reads, a coefficient row or a name under
`labels:` that no term reads. `choicegraph check` says so (core.check.graph), since each of them looks fine and quietly
does nothing."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any

import polars as pl

from ..._closest_name import near
from ..._yaml import read_yaml, with_names
from ...spec import ChoiceModel
from ...spec_files import load_logsum_spec, load_sample_spec, load_via_spec
from ...utility_labels import names_to_label
from ..choices.entity_choice import EntityChoice
from ..choices.models import ExtensionModel, own_file, specs_of
from ..packages.declarations import PackageDecl
from ..settings.extends import Layer
from ..steps.step_checks import BAD_SPEC
from ..tables import constants


def packages_never_run(root: Path, packages: Sequence[str]) -> list[str]:
    """A problem for each folder of the project's own packages/ that no flow of run: names."""
    own = sorted(p.parent.name for p in (Path(root) / "packages").glob("*/package.yaml"))
    return [
        f"project.yaml: run: names no package {name}, so nothing runs packages/{name}; add {name} to run:, or "
        f"delete the folder"
        for name in own
        if name not in packages
    ]


def misspelt_folders(folders: Sequence[Path], packages: Sequence[str]) -> list[str]:
    """A note for each folder of the project's own packages/ that has no package.yaml, is no package that runs, and has
    nearly the name of one: its files change nothing. One that a settings file names holds what packages share."""
    own = [p for p in sorted((folders[0] / "packages").glob("*")) if p.is_dir() and any(p.iterdir())]
    return [
        f"packages/{p.name}: no package of run: has this name, so its files change nothing{near(p.name, packages)}"
        for p in own
        if p.name not in packages and not (p / "package.yaml").exists()
        if near(p.name, packages) and not _named(p, folders, (), p.name)
    ]


def misspelt_keys(chain: Sequence[Layer]) -> list[str]:
    """A note for each key that the project's own constants.yaml adds to a table of a project below it, and that has nearly
    the name of a key there that it does not give: that one keeps its number. A code is a number like any other, so none
    is said to be near."""
    own, below = constants.read(chain[0].folder), constants.load(list(chain[1:])).values
    out = []
    for name, table in own.items():
        held = below.get(name)
        if isinstance(table, dict) and isinstance(held, dict):
            words = [key for key in held if key not in table and not key.lstrip("-").isdigit()]
            out += [
                f"{constants.FILE}: {name}: {key} is a key that the table did not have, so it is added beside the "
                f"others{meant}"
                for key in table
                if key not in held and (meant := near(key, words))
            ]
    return out


def unread_specs(folders: Sequence[Path], packages: Iterable[PackageDecl]) -> list[str]:
    """A note for each spec, and each CSV of coefficients, that a project has beside a parent's, that the parent has not and
    that no step has or names: a copy whose name is misspelt, or of a file that the parent has no longer. folders: the
    project's own, then its parents'."""
    out = []
    for pkg in packages:
        own, *parents = (folder / "packages" / pkg.name for folder in folders)
        if own not in pkg.roots or not any(folder in pkg.roots for folder in parents):
            continue
        others = [root for root in pkg.roots if root != own]
        labels = {step.label for step in pkg.steps}
        for file in sorted([*own.glob("**/*.yaml"), *own.glob("**/*.csv")]):
            rel = file.relative_to(own)
            if any((root / rel).exists() for root in others):
                continue
            there = [p.relative_to(root) for root in others for p in root.glob(f"**/*{file.suffix}")]
            moved = [p.as_posix() for p in there if p.name == file.name]  # one of this name in another folder
            if file.suffix == ".yaml":
                raw = read_yaml(file)
                if (
                    file.stem in labels
                    and not moved
                    or not isinstance(raw, dict)
                    or "model" not in with_names(raw, file)
                ):
                    continue
                said = "no step reads this spec, so it changes nothing"
                why = "a step reads the spec of its own name and the ones that this names"
            else:
                # a spec of its name reads it without naming it
                if any((root / rel.with_suffix(".yaml")).exists() for root in pkg.roots) or not _coefficients(file):
                    continue
                said = "no spec reads these coefficients, so they change nothing"
                why = "a copy has the name and the folder of the file that it stands for"
            # a parent that names a file of this name means its own
            if not (_named(file, folders[:1], (), file.name) if moved else _named(file, folders, pkg.roots, file.stem)):
                meant = f"; did you mean {moved[0]!r}?" if moved else near(file.name, {p.name for p in there})
                out.append(f"{_shown(file, folders[0])}: {said}{meant or '; ' + why}")
    return out


def _coefficients(file: Path) -> bool:
    """Whether a CSV is made as one of coefficients is."""
    text = file.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    head = next((line for line in text if line.strip() and not line.startswith("#")), "").split(",")
    names = [name.strip().strip('"') for name in head]
    return names[0] == "name" and ("index" in names or "value" in names)


def _named(file: Path, folders: Sequence[Path], roots: Sequence[Path], name: str) -> bool:
    """Whether another settings file, or a Python file, of these projects or of the package has this name for the file."""
    word = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")
    where = [
        (at, places)
        for at in folders
        for places in ("project.yaml", "scenarios/*.yaml", "packages/**/*.yaml", "*.py", "packages/**/*.py")
    ]
    where += [(at, places) for at in roots for places in ("*.yaml", "models/**/*.yaml")]
    every = {path for at, places in where for path in at.glob(places)} - {file}
    return any(word.search(path.read_text(encoding="utf-8", errors="replace")) for path in every)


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
        yield from ((own_file(s), names) for s in specs if s.coefficients)
        subs = [s for s in [*model.parts(), *specs] if isinstance(s, ChoiceModel)]
    elif isinstance(model, ChoiceModel):
        if model.coefficients:
            yield own_file(model), model.parameter_names()
        try:
            subs = [load_logsum_spec(model, name) for name in model.logsums]
            subs += [load_sample_spec(model)] if model.sample else []
            subs += [load_via_spec(model)] if model.logsum_via else []
        except BAD_SPEC:
            return  # reported where the model is checked
    for sub in subs:
        yield from _reads(sub, seen)


def row_readers(models: Iterable[tuple[str, Any]]) -> dict[Path, dict[str, list[str]]]:
    """coefficients file -> name -> the steps that read it, from each step's id and model. Several steps can share one
    CSV. A file is there also when none of its names is read."""
    read: dict[Path, dict[str, list[str]]] = {}
    for step, model in models:
        for path, names in _reads(model, set()):
            of_file = read.setdefault(path, {})
            for name in names:
                if step not in (steps := of_file.setdefault(name, [])):
                    steps.append(step)
    return read


def unread_rows(models: Iterable, root: Path) -> list[str]:
    """A note for each coefficients CSV with rows that no term reads. Several models can share one CSV, so a row counts
    as read when any of them reads it."""
    from ...engine import load_coefficients

    out = []
    for path, names in row_readers(("", model) for model in models).items():
        try:
            rows = load_coefficients(path)["name"].unique(maintain_order=True).to_list()
        except (*BAD_SPEC, pl.exceptions.PolarsError):
            continue  # reported where the model is compiled
        unread = [r for r in rows if r not in names]
        if unread:
            shown = ", ".join(unread[:5]) + (f" and {len(unread) - 5} more" if len(unread) > 5 else "")
            out.append(f"{_shown(path, root)}: no term reads {shown}")
    return out


def unread_labels(models: Iterable[tuple[Path, Any]], root: Path) -> list[str]:
    """A note for each name under a spec's `labels:` that no term reads: a slip, or what a term read that is gone or
    switched off. models: each step's spec file and model. Steps can share a file, so what any of them reads counts."""
    named: dict[Path, dict[str, tuple[str, ...]]] = {}
    read: dict[Path, set[str]] = {}
    for path, model in models:
        for spec in specs_of(model):
            if isinstance(spec, ChoiceModel) and spec.labels:
                named.setdefault(path, {}).update(spec.labels)
                read.setdefault(path, set()).update(names_to_label(spec))
    out = []
    for path, labels in named.items():
        text = path.read_text(encoding="utf-8", errors="replace")
        for label, names in labels.items():
            for name in names:
                if name not in read[path]:
                    # a term that is switched off is a comment: its names are no slips
                    slip = len(re.findall(rf"(?<!\w){re.escape(name)}(?!\w)", text)) < 2
                    meant = near(name, read[path]) if slip else ""
                    out.append(f"{_shown(path, root)}: labels: {label}: no term reads {name}{meant}")
    return out


def _shown(path: Path, root: Path) -> str:
    """The path from the project folder, when it is inside."""
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(path)
