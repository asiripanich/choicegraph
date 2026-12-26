"""What a project holds and nothing uses, or could not be checked: a package no flow runs, a coefficient row no term
reads, an input file that is not there. `choicegraph lint` says so (core.lint.graph), since each of them looks fine and
quietly does nothing."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path

import polars as pl

from ...errors import SpecError
from ...spec import ChoiceModel
from ...spec_files import load_logsum_spec, load_sample_spec, load_via_spec
from ..choices.entity_choice import EntityChoice
from ..choices.models import ExtensionModel
from ..steps.step_checks import BAD_SPEC
from ..world.catalog import inputs_folder, store_folders
from ..world.inputs import InputDecl, table_file


def packages_never_run(root: Path, packages: Sequence[str]) -> list[str]:
    """A problem for each folder of the project's own packages/ that no flow of run: names."""
    own = sorted(p.parent.name for p in (Path(root) / "packages").glob("*/package.yaml"))
    return [
        f"project.yaml: run: names no package {name}, so nothing runs packages/{name}; add {name} to run:, or "
        f"delete the folder"
        for name in own
        if name not in packages
    ]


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


# --------------------------------------------------------------------------- input files
def missing_files(entries: Mapping[str, InputDecl], skims, root: Path, options: dict) -> list[str]:
    """One note naming the input files that are not there, whose columns lint could then not check, and one for a
    skim store that is not there."""
    gone = []
    for table, d in entries.items():
        if d.file is None:
            continue
        try:
            path = table_file(d, root, options)
        except SpecError:
            continue  # an option that is not set is reported with the entry
        if not path.exists():
            gone.append(f"{_shown(path, root)} ({table})")
    out = [f"inputs: not there, so their columns were not checked: {', '.join(gone)}"] if gone else []
    inputs = inputs_folder(root, options)
    for entry in skims:
        for i, path in enumerate(store_folders([entry], root, options)):
            if (path / "manifest.json").exists():
                continue
            # the files the store itself is made from, not the small zones laid over it
            lost = [_shown(inputs / f, root) for f in entry[1] if not (inputs / f).exists()] if i == 0 else []
            out.append(
                f"skims: neither the store {_shown(path, root)} nor {', '.join(lost)} is there, so skim names were not "
                f"checked; a path in skims: counts from {_shown(inputs, root)}/"
                if lost
                else f"skims: there is no skim store at {_shown(path, root)} yet, so skim names were not checked"
            )
    return out


def _shown(path: Path, root: Path) -> str:
    """The path from the project folder, when it is inside."""
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(path)
