"""What a project holds and nothing uses, or could not be checked: a package no flow runs, a coefficient row no term
reads, an input file that is not there. `choicegraph lint` says so (core.graph), since each of them looks fine and
quietly does nothing."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path

import polars as pl

from ..spec import ChoiceModel, SpecError, load_sample_spec, load_spec
from .choice import EntityChoice, ExtensionModel
from .inputs import InputDecl, fill, input_file
from .runplan import RunEntry, make_run_plan


def packages_never_run(
    declarations, flows: Mapping[str, Sequence[RunEntry] | None], packages: Sequence[str]
) -> list[str]:
    """A problem for each package that has steps and that no flow of run: names."""
    runs: set[str] = set()
    for run in flows.values():
        try:
            runs.update(make_run_plan(declarations, run, packages, packages=packages).packages)
        except SpecError:
            return []  # a broken run: is reported by itself, and says nothing about what it would run
    out = []
    for name in packages:
        pkg = declarations.packages.get(name)
        if pkg is not None and pkg.steps and name not in runs:
            n = len(pkg.steps)
            out.append(
                f"project.yaml: run: nothing runs package {name}, which has {n} step{'s' if n > 1 else ''}; "
                f"add {name} to run:, or take it out of packages:"
            )
    return out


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
            subs = [load_spec(path, name=name) for name, path in model.logsums.items()]
            subs += [load_sample_spec(model)] if model.sample else []
        except (SpecError, OSError, KeyError, TypeError, ValueError):
            return  # reported where the model is checked
    for sub in subs:
        yield from _reads(sub, seen)


def unread_rows(models: Iterable, root: Path) -> list[str]:
    """A note for each coefficients CSV with rows that no term reads. Several models can share one CSV, so a row counts
    as read when any of them reads it."""
    from ..engine import load_coefficients

    read: dict[Path, set[str]] = {}
    seen: set[int] = set()
    for model in models:
        for path, names in _reads(model, seen):
            read.setdefault(path, set()).update(names)
    out = []
    for path, names in read.items():
        try:
            rows = load_coefficients(path)["name"].unique(maintain_order=True).to_list()
        except (SpecError, OSError, KeyError, TypeError, ValueError, pl.exceptions.PolarsError):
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
            path = input_file(root / fill(d.file, options, table))
        except SpecError:
            continue  # an option that is not set is reported with the entry
        if not path.exists():
            gone.append(f"{_shown(path, root)} ({table})")
    out = [f"inputs: not there, so their columns were not checked: {', '.join(gone)}"] if gone else []
    if skims is not None:
        store, _, small = skims
        for text in (store, small):
            if text is None:
                continue
            try:
                path = root / fill(text, options, "skims")
            except SpecError:
                continue
            if not (path / "manifest.json").exists():
                out.append(f"skims: there is no skim store at {_shown(path, root)} yet, so skim names were not checked")
    return out


def _shown(path: Path, root: Path) -> str:
    """The path from the project folder, when it is inside."""
    try:
        return str(path.resolve().relative_to(Path(root).resolve()))
    except ValueError:
        return str(path)
