"""What a run of the project needs on this machine and does not find: an input file or a skim store that is not there, a
Python package that a step needs and that is not installed. None of it is a fault of the project, so `choicegraph check`
says it and passes; a run stops before it starts, and the app shows it beside the button that starts one. Each
comes with the command that brings it, when it is known: fetch: of project.yaml has those of the files
(core.settings.fetch), and an extension says what its steps need (core.packages.extensions `Library`). The file of map: is
no such thing, as only the maps of the app read it: check has a note for it (`map_notes`)."""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ...errors import ChoicegraphError, DataError, SpecError
from ...skimstore import is_store
from ..packages.declarations import HOUSEHOLDS
from ..packages.extensions import Library
from ..reporting.text_format import and_
from ..settings import download, zone_files, zone_map
from ..settings.fetch import Fetch, bringing, quoted
from ..settings.project_settings import ProjectDecl
from ..steps.steps import ShippedStep
from ..world.inputs import InputDecl, sample_file, table_file
from ..world.skim_catalog import inputs_folder, store_folders

if TYPE_CHECKING:
    from ..packages.declarations import Declarations
    from .graph import SystemGraph


@dataclass(frozen=True)
class ToGet:
    """One thing to bring before a run, or several that one command brings."""

    text: str  # what is not there
    how: str = ""  # what the command is for: "For the transit lines, run"
    command: str = ""
    steps: tuple[tuple[str, int], ...] | None = None  # (package, index) of those that need it; None: the whole run
    fetch: Fetch | None = None  # the entry of fetch: that the command is of; None for that of a Python package
    files: tuple[Path, ...] = ()  # where the files that are not there were looked for

    def __str__(self) -> str:
        return f"{self.text}. {self.how}:\n      {self.command}" if self.command else self.text


def to_get(g: SystemGraph, decl: Declarations, pdecl: ProjectDecl, options: Mapping) -> list[ToGet]:
    """All that a run needs and does not find, once the steps are drawn (their edges say whether any reads the skims)."""
    entries = {table: d for table, d in pdecl.inputs.items() if table in decl.entities}  # as load_inputs takes them
    read = any(e.src == "skims" for e in g.edges)
    return [*files_to_get(pdecl, entries, dict(options), skims=read), *libraries_to_get(decl, g.plan.steps)]


# ------------------------------------------------------------------------------------------------ files
def missing_inputs(entries: Mapping[str, InputDecl], root: Path, options: dict) -> dict[str, Path]:
    """The tables of inputs: whose file is not there, and where it was looked for."""
    out = {}
    for table, d in entries.items():
        if d.file is None:
            continue
        try:
            path = table_file(d, root, options)
        except SpecError:
            continue  # an option that is not set is reported with the entry
        if not path.exists():
            out[table] = path if Path(d.file).suffix in (".csv", ".parquet") else path.with_suffix("")
    return out


def files_to_get(
    pdecl: ProjectDecl, entries: Mapping[str, InputDecl], options: dict, skims: bool = True
) -> list[ToGet]:
    """The files that are not there of these entries of inputs:, the file of ids that sample: names and, with `skims`,
    what the skims are read or made from. Those that one command brings are one thing to get."""
    gone = list(missing_inputs(entries, pdecl.root, options).values())
    n_tables = len(gone)
    ids = sample_file(options, pdecl.root) if HOUSEHOLDS in entries else None
    if ids is not None and not ids.exists():
        gone.append(ids)
    gone += missing_skims(pdecl, options)[0] if skims else []
    inputs = inputs_folder(pdecl.root, options)
    by: dict[Fetch | None, list[Path]] = {}
    for path in dict.fromkeys(gone):
        by.setdefault(bringing(pdecl.fetch, path, inputs), []).append(path)
    out = []
    for fetch, paths in by.items():
        either = "" if fetch else ".parquet or .csv"  # its command says which it brings
        tables = {p for p in paths if p in gone[:n_tables] and not p.suffix}
        text = f"missing: {and_([_shown(p, pdecl.root) + (either if p in tables else '') for p in paths])}"
        how, command = (f"To bring {fetch.name}, run", fetch.shown(inputs)) if fetch else ("", "")
        out.append(ToGet(text, how, command, fetch=fetch, files=tuple(paths)))
    return out


def missing_skims(pdecl: ProjectDecl, options: dict) -> tuple[list[Path], list[str]]:
    """The OMX files and the stores that are not there and that somebody has to bring, and a note for each store that a run
    may make itself: from its OMX files, or by the project's own code that reads the inputs."""
    root, inputs = pdecl.root, inputs_folder(pdecl.root, options)
    own_code = pdecl.data is not None or any(d.python for d in pdecl.inputs.values())
    gone: list[Path] = []
    notes: list[str] = []
    for entry in pdecl.skims:
        for i, store in enumerate(store_folders([entry], root, options)):
            if is_store(store):
                continue
            # the files the store itself is made from, not the small zones laid over it
            lost = [inputs / f for f in entry[1] if not (inputs / f).exists()] if i == 0 else []
            if lost and pdecl.data is None:
                gone += lost
            elif lost or entry[1] or own_code:
                without = f", nor {and_([_shown(f, root) for f in lost])} to make it from" if lost else " yet"
                notes.append(
                    f"skims: there is no skim store at {_shown(store, root)}{without}, so skim names were not checked"
                )
            else:
                gone.append(store)
    return gone, notes


def other_versions(pdecl: ProjectDecl, options: dict) -> list[str]:
    """A note for each entry of fetch: whose files are here from another archive than it names now."""
    inputs = inputs_folder(pdecl.root, options)
    return [
        f"the files of {fetch.name} in {_shown(fetch.folder(inputs), pdecl.root)} are of another version than "
        f"project.yaml names. To bring the ones it names, over them, run:\n      {fetch.shown(inputs)} --again"
        for fetch in pdecl.fetch
        if download.is_other(fetch, inputs)
    ]


def map_notes(pdecl: ProjectDecl, options: dict) -> list[str]:
    """What is wrong with the files of map:, as far as that is seen without reading them whole."""
    return [str(note) for notes in map_says(pdecl, options) for note in notes]


def map_says(pdecl: ProjectDecl, options: dict) -> tuple[list[ToGet], list[ToGet]]:
    """`map_notes` of the shapes of the zones, and of the points of the network."""
    given = pdecl.zone_map
    if given is None:
        return [], []
    return _zones_notes(pdecl, given, options) if given.places else [], _nodes_notes(pdecl, given, options)


def _nodes_notes(pdecl: ProjectDecl, given: zone_map.ZoneMap, options: dict) -> list[ToGet]:
    if given.nodes is None or given.nodes.is_file():
        return []
    text = (
        f"{zone_map.KEY}: {_shown(given.nodes, pdecl.root)} is not there, so `choicegraph ui` can't draw the roads and the "
        "transit lines"
    )
    return [_with_command(pdecl, text, given.nodes, inputs_folder(pdecl.root, options))]


def _with_command(pdecl: ProjectDecl, text: str, file: Path, inputs: Path) -> ToGet:
    """The text, with the command of fetch: that brings the file, where there is one."""
    fetch = bringing(pdecl.fetch, file, inputs)
    if fetch is None:
        return ToGet(text, files=(file,))
    return ToGet(text, f"To bring {fetch.name}, run", fetch.shown(inputs), fetch=fetch, files=(file,))


def _zones_notes(pdecl: ProjectDecl, given: zone_map.ZoneMap, options: dict) -> list[ToGet]:
    file, inputs = _shown(given.file, pdecl.root), inputs_folder(pdecl.root, options)
    if not given.file.is_file():
        text = (
            f"{zone_map.KEY}: {file} is not there, so `choicegraph ui` draws its maps without the shapes of the zones"
        )
        return [_with_command(pdecl, text, given.file, inputs)]
    try:
        seen = zone_files.look(given.file, given.layer)
    except (DataError, OSError) as exc:
        return [ToGet(f"{zone_map.KEY}: {str(exc).replace(str(given.file), file)}")]
    has, notes = seen.names, []
    if seen.without:
        said = f"{file} may be drawn without a scale: {seen.without}. Shapes in degrees are drawn right"
        notes.append(ToGet(f"{zone_map.KEY}: {said}"))
    if given.of:
        notes += _no_larger(pdecl, given.of)
    if has is None or given.id in (*has, "id"):  # id may be the feature's own
        return notes
    if given.id:
        return [*notes, ToGet(f"{zone_map.KEY}: {zone_map.lacks(file, given.id, has)}")]
    key = given.of or _key_of_zones(pdecl, has)
    if not key or seen.numbered is not False:
        return notes
    return [*notes, ToGet(f"{zone_map.KEY}: {zone_map.unnamed(file, key, has)}")]


def _key_of_zones(pdecl: ProjectDecl, has: Collection[str]) -> str | None:
    """The key of the table that the maps of the app show: where trips start, or else where households live. None where there
    is none, or where one of these properties is called as the key of some table, which may be it."""
    try:
        decl = pdecl.declarations()
    except ChoicegraphError:  # said where the packages are read
        return None
    if {entity.key for entity in decl.entities.values()} & set(has):
        return None
    table = _zones_of(decl)
    return decl.entities[table].key if table else None


def _zones_of(decl: Declarations) -> str | None:
    starts = [link.target for link in decl.links.values() if link.name == "origin" and not link.many]
    homes = [link.target for link in decl.one_links(HOUSEHOLDS)] if HOUSEHOLDS in decl.entities else []
    return next((table for table in (*starts, *homes) if table in decl.entities), None)


def _no_larger(pdecl: ProjectDecl, column: str) -> list[ToGet]:
    """What to say when the table of the zones does not have the column that `of:` names, as no run keeps it then."""
    try:
        decl = pdecl.declarations()
    except ChoicegraphError:
        return []
    table = _zones_of(decl)
    if table is None or column in decl.entities[table].attrs:
        return []
    said = f"of: names {column}, which is not among the columns of {table} in entities.yaml: write it there"
    return [ToGet(f"{zone_map.KEY}: {said}")]


def _shown(path: Path, root: Path) -> str:
    """The path from the project folder, when it is inside."""
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return os.path.normpath(path)


# ------------------------------------------------------------------------------------------------ packages
def libraries_to_get(decl: Declarations, steps: Collection[tuple[str, int]]) -> list[ToGet]:
    """The Python packages that steps of the run need and that are not installed."""
    needed: dict[Library, list[tuple[str, int]]] = {}
    for package, index in steps:
        step = decl.packages[package].steps[index]
        for library in step.shipped.libraries if isinstance(step, ShippedStep) else ():
            needed.setdefault(library, []).append((package, index))
    out = []
    for library, users in needed.items():
        if _installed(library.module):
            continue
        labels = list(dict.fromkeys(f"{p}.{decl.packages[p].steps[i].label}" for p, i in users))
        text = f"{library.name} is not installed, and {and_(labels)} {'needs' if len(labels) == 1 else 'need'} it"
        out.append(ToGet(text, "To install it, run", _install(library), tuple(users)))
    return out


def _installed(module: str) -> bool:
    if module in sys.modules:
        return sys.modules[module] is not None
    importlib.invalidate_caches()  # the app goes on while it is installed
    return importlib.util.find_spec(module) is not None


def _install(library: Library) -> str:
    """The command that installs a package beside this choicegraph."""
    clone = Path(__file__).resolve().parents[3]
    python, extra = quoted(sys.executable), library.requirement.removeprefix("choicegraph[").removesuffix("]")
    if extra != library.requirement and (clone / "uv.lock").exists() and Path(sys.prefix).is_relative_to(clone):
        command = f"uv sync --inexact --project {quoted(str(clone))} --extra {extra}"  # inexact: leaves what is there
    elif importlib.util.find_spec("pip") is not None:
        command = f'{python} -m pip install "{library.requirement}"'
    else:  # an environment that uv made has no pip
        command = f'uv pip install --python {python} "{library.requirement}"'
    return f"{library.mac_first} && {command}" if library.mac_first and sys.platform == "darwin" else command
