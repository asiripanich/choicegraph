"""A scenario saved as a project of its own: `choicegraph new ../bay_2050 --from . --scenario 2050`, and "Save as a
project of its own…" in the Scenarios tab.

    bay                                    bay_2050, a folder of its own
    ├── dearer_driving                     the project, as 2050 was in bay
    └── 2050                               └── 2050_dearer_driving
        └── 2050_dearer_driving

The new folder has the settings files of the project with what the scenario changes in them, as where a scenario takes the
place of the project (`promote.turned`), and the scenarios that start from this one. What the project was is not in it, and
no run. The project stays as it is, and from then on the two know nothing of each other. A project that extends a starter
still does; one that extends a project folder becomes one project with the files of both (`core.new.copy_whole`).

The input files stay where they are, and local.yaml of the new project names their folder: both projects read the same
ones. Or they are copied into it, for somebody else or another computer: those that the new project names, for itself or a
scenario. A function of the project's own that takes `inputs_dir` or `project` may read any file there, so then all of them
go along but those that only the scenarios left behind name.

    GET scenarios/own?name=                what the app asks before it does the same (`asked`)
    GET scenarios/own/files?name=&along=   the input files that a copy would have (`counted`)
    POST own {name, as, along, inputs}     saves it beside the project (`make`)
"""

from __future__ import annotations

import inspect
import os
import re
import shutil
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .. import __version__
from ..core import new
from ..core.editing.files import plain, read, settings_files
from ..core.editing.spec_edits import EditError
from ..core.packages import extensions
from ..core.reporting.colour import mark
from ..core.reporting.text_format import few, note, rows_of
from ..core.saved import runs
from ..core.settings import extends, local, scenarios
from ..core.settings.project_settings import ProjectDecl
from ..core.world.inputs import SAMPLE_OPTION, adapter, fill, input_file, sample_file
from ..core.world.skim_catalog import INPUTS_OPTION, SKIMS_OPTION, inputs_folder, skims_folder
from ..errors import SpecError
from ..machine.files import delete, discard
from ..skimstore import MANIFEST, is_store
from ..spec_files import named_file, names_in_spec, with_named_specs
from . import scenario_sheet as sheet
from .numbers_read import every
from .open_folder import shown
from .promote import Turn, matched, turned
from .scenario_sheet import FOLDER, OPTIONS
from .settings import GONE, held, value_at, with_key, with_note, without_key
from .swap_with_project import PROJECT, Files, columns_of, outside

INPUTS = "inputs"  # the folder of a project's input files, where local.yaml names no other
AGAIN = "transposed"  # and what the runs make in it, each when it needs that


@dataclass
class Own:
    """A project that a scenario was saved as."""

    folder: Path
    path: tuple[str, ...]  # the scenarios from the project down to this one
    along: list[str]  # the scenarios that start from it, which went along
    behind: list[str]  # the other scenarios, which are not in it
    studies: list[str]  # nor are these studies, of those scenarios alone
    observed: list[str]  # its calibrations and estimations, whose targets are those of the project that it was in
    inputs: Path | None = None  # where it reads its input files; None when they are in it, or it has none
    copied: "Carried | None" = None  # the input files that were copied into it
    left: list[str] = field(default_factory=list)  # what local.yaml says of the results, which it does not have then

    @property
    def name(self) -> str:
        return self.path[-1]


@dataclass
class Carried:
    """The input files that a project reads."""

    files: dict[str, Path]  # by the path that each has in inputs/ of the new project
    elsewhere: list[str]  # what a setting names by a whole path: it is read there

    @property
    def bytes(self) -> int:
        return sum(path.stat().st_size for path in self.files.values())


def save(root: Path, name: str, folder: Path, along: bool = True, inputs: bool = False) -> Own:
    """Save a scenario of the project at `root` as a project in a new folder. along: with the scenarios that start from it.
    inputs: with a copy of the input files. All of it is written, or nothing."""
    root, there = Path(root).resolve(), folder.exists()
    path = way_to(root, name)
    if why := new.why_not(folder):
        raise EditError(why)
    try:
        out = _settings(root, path, folder, along)
        if inputs:
            _copy_inputs(root, out)
        else:
            _this_computer(root, out)
        _furnish(root, out)
    except BaseException as error:
        if folder.exists():
            delete(folder)
        if there:
            folder.mkdir()
        if isinstance(error, OSError):
            raise EditError(f"{folder} can't be written: {error.strerror}") from None
        raise
    return out


def input_files(root: Path, name: str, along: bool = True) -> Carried:
    """The input files that `save` would copy."""
    root = Path(root).resolve()
    folder = Path(tempfile.mkdtemp())
    try:
        return _carried(root, _settings(root, way_to(root, name), folder / INPUTS, along))
    finally:
        discard(folder)


def way_to(root: Path, name: str) -> tuple[str, ...]:
    """The scenarios on the way from the project down to one that is to be a project of its own; an error where it can't be."""
    if scenarios.is_path(name):
        raise EditError(f"{name} is a file: name a scenario of the project, such as 2050")
    decl = ProjectDecl.load(root, scenario=name)
    assert decl.scenario is not None
    if why := outside(root, decl):
        raise EditError(why)
    return tuple(layer.name for layer in decl.scenario.layers)


def default_name(root: Path, name: str) -> str:
    """What the folder of the new project may be called: the project and the scenario, with a number where there is such a
    folder already."""
    said = re.sub(r"[^A-Za-z0-9_.-]+", "_", f"{root.name}_{name}").lstrip(".-")
    names = (said, *(f"{said}_{k}" for k in range(2, 1000)))
    return next((one for one in names if not (root.parent / one).exists()), "")


# ---------------------------------------------------------------------- the settings
def _settings(root: Path, path: tuple[str, ...], folder: Path, along: bool) -> Own:
    """Write the settings of the new project."""
    folder.mkdir(parents=True, exist_ok=True)
    decl = ProjectDecl.load(root)
    starters = {starter.resolve() for starter in extensions.starters().values()}
    if root in starters or any(layer.folder.resolve() not in starters for layer in decl.chain[1:]):
        new.copy_whole(root, folder)
    else:
        for file in _of_its_own(decl):
            to = folder / file.relative_to(root)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, to)
    said = folder / PROJECT
    said.write_bytes(new.unnamed(read(said)).encode("utf-8"))
    files = Files(folder)
    behind = _leave_behind(files, path, along)
    columns = columns_of(folder)
    its = [
        c.name for c in columns if path[-1] in (b.name for b in sheet._starts_from(c, columns)) and c.name != path[-1]
    ]
    was = every(folder, folder, [*path, *its])
    turned(files, folder, Turn(path), was)
    studies = _studies(files, path[-1], {*path[:-1], *behind})
    observed = matched(folder) if was[path[-1]].values != was[""].values else []
    return Own(folder, path, its, [*path[:-1], *behind], studies, observed)


def _of_its_own(decl: ProjectDecl) -> Iterator[Path]:
    """The files in the folder of the project that its settings are, or name."""
    root, options = decl.root, decl.options
    data = (inputs_folder(root, options), skims_folder(root, options), runs.run_folder(root, None).parent)
    packages = root / "packages"
    each = (
        *settings_files(root, data),
        *(packages / rel for rel in extends.package_files(packages)),
        *_named_by_specs(decl),
        *_of_the_map(decl),
    )
    for path in dict.fromkeys(each):
        if path.is_relative_to(root) and path != root / local.FILE:
            yield path


def _named_by_specs(decl: ProjectDecl) -> Iterator[Path]:
    """The files that the specs of the project's own name, such as a table of probabilities that a script wrote to inputs/."""
    for package in decl.packages:
        for step in decl.load_package(package).steps:
            folders = getattr(step, "folders", ())
            for spec in with_named_specs(step.target, folders) if folders else ():
                if spec.resolve().is_relative_to(decl.root):
                    named = (named_file(spec, name, folders).resolve() for name in names_in_spec(spec))
                    yield from (file for file in named if file.is_file())


def _of_the_map(decl: ProjectDecl) -> Iterator[Path]:
    """The files of `map:` in the project's folder; those in inputs/ go with the other input files."""
    for file in _shapes(decl):
        if not file.is_relative_to((decl.root / INPUTS).resolve()):
            yield file


def _shapes(decl: ProjectDecl) -> Iterator[Path]:
    """The files that `map:` names, a shapefile with those beside it that belong to it."""
    shapes = decl.zone_map
    for file in (shapes.file if shapes.places else None, shapes.nodes) if shapes else ():
        if file is not None and file.is_file():
            file = file.resolve()
            yield from sorted(file.parent.glob(f"{file.stem}.*")) if file.suffix.lower() == ".shp" else [file]


def _leave_behind(files: Files, path: tuple[str, ...], along: bool) -> list[str]:
    """Take away the scenarios of the folder that neither lead to this one nor, with along, start from it: their names."""
    columns, name = columns_of(files.folder), path[-1]
    gone = [
        c
        for c in columns
        if (files.folder / c.rel).is_file()
        and c.name not in path
        and not (along and name in (b.name for b in sheet._starts_from(c, columns)))
    ]
    for rel in (*(c.rel for c in gone), *(f"{FOLDER}/{csv}" for csv in sheet._own_files(columns, *gone))):
        files.put(rel, None)
    return [c.name for c in gone]


def _studies(files: Files, name: str, behind: set[str]) -> list[str]:
    """A study that runs the scenario is one of the project now. One that ran only scenarios that are not there goes: their
    names."""
    gone = []
    for path in sorted((files.folder / "studies").glob("*.yaml")):
        rel, text = f"studies/{path.name}", files.text(f"studies/{path.name}")
        its = value_at(held(text), ("scenarios",))
        if not isinstance(its, list):
            continue
        left = [one for one in its if str(one) != name and str(one) not in behind]
        if left:
            files.put(rel, text if left == its else with_key(text, ("scenarios",), left))
        elif name in map(str, its):
            files.put(rel, without_key(text, ("scenarios",)))
        else:
            files.put(rel, None)
            gone.append(path.stem)
    return gone


def _this_computer(root: Path, out: Own) -> None:
    """local.yaml as the project has it, and the folder of its input files. An option in it that the scenario sets too would
    hide that from now on, so it goes."""
    text = plain(read(root / local.FILE)) if (root / local.FILE).is_file() else ""
    decl = ProjectDecl.load(root)
    given = {option for c in columns_of(root) if c.name in out.path for option in sheet._mapping(c.raw, OPTIONS)}
    for at in (("runs_dir",), *((OPTIONS, option) for option in sorted(given))):
        if value_at(held(text), at) is not GONE:
            text = without_key(text, at)
    if _reads(out.folder, ["", *out.along]):
        out.inputs = Path(os.path.abspath(inputs_folder(root, decl.options)))
        places = {INPUTS_OPTION: out.inputs}
        if decl.options.get(SKIMS_OPTION):
            places[SKIMS_OPTION] = Path(os.path.abspath(skims_folder(root, decl.options)))
        for key, place in places.items():
            text = with_note(with_key(text, (key,), place.as_posix()), (key,), f"that of {root.name}: both read it")
    if text:
        Files(out.folder).put(local.FILE, text)


# ---------------------------------------------------------------------- the input files
def _decls(root: Path, names: Iterable[str]) -> Iterator[ProjectDecl]:
    """A project ("") and some of its scenarios."""
    return (ProjectDecl.load(root, scenario=name or None) for name in names)


def _reads(root: Path, names: Iterable[str]) -> bool:
    """Whether a project has input files at all, with these scenarios."""
    decls = list(_decls(root, names))
    return any(_reads_by_itself(d) or next(_named(d, Path(), Path(), []), None) is not None for d in decls)


def _carried(root: Path, out: Own) -> Carried:
    """The input files that the new project reads, where the old one has them."""
    options, whole = ProjectDecl.load(root).options, list[str]()
    places = inputs, skims = inputs_folder(root, options), skims_folder(root, options)
    decls = list(_decls(out.folder, ["", *out.along]))
    paths = dict.fromkeys(path for decl in decls for path in _named(decl, inputs, skims, whole))
    if any(map(_reads_by_itself, decls)):
        others = {path for decl in _decls(root, ["", *out.behind]) for path in _named(decl, inputs, skims, [])}
        only = others - paths.keys()
        paths |= dict.fromkeys(path for path in _all(inputs) if path not in only)
    files = dict[str, Path]()
    for path in paths:
        if path.is_file():
            rel = next(path.relative_to(place) for place in places if path.is_relative_to(place))
            files.setdefault(rel.as_posix(), path)
    files.pop("README.md", None)  # the new project has one of its own
    return Carried(files, list(dict.fromkeys(whole)))


def _named(decl: ProjectDecl, inputs: Path, skims: Path, whole: list[str]) -> Iterator[Path]:
    """The input files that a project names, in the folders where they are. What it names by a whole path goes to `whole`."""
    options = decl.options

    def inside(said: object) -> bool:
        if absolute := Path(str(said)).expanduser().is_absolute():
            whole.append(str(said))
        return not absolute

    for table, entry in decl.inputs.items():
        if entry.file is not None and inside(file := fill(entry.file, options, f"inputs.{table}")):
            yield input_file(inputs / file)
    if sample_file(options, decl.root) is not None and inside(options[SAMPLE_OPTION]):
        yield inputs / str(options[SAMPLE_OPTION])
    for store, omx, small in decl.skims:
        its = [inputs / file for file in omx if inside(file)]
        yield from its
        again = bool(omx) and len(its) == len(omx) and all(file.is_file() for file in its)
        for folder in (None if again else store, small):  # a run makes the store again from the files that it is of
            if folder is not None and inside(folder):
                yield from (
                    _all(skims / folder, stores=True) if (skims / folder).is_dir() else [skims / folder / MANIFEST]
                )
    at = (decl.root / INPUTS).resolve()
    yield from (inputs / file.relative_to(at) for file in _shapes(decl) if file.is_relative_to(at))


def _reads_by_itself(decl: ProjectDecl) -> bool:
    """Whether a function of the project's own takes the folder of the input files, or the project's: it may read any file
    there."""
    for ref in (decl.data, *(entry.python for entry in decl.inputs.values())):
        if ref:
            try:
                takes = inspect.signature(adapter(decl.folders, ref)).parameters
            except (SpecError, ValueError):  # a file that does not read; check says so
                return True
            if INPUTS_OPTION in takes or "project" in takes:
                return True
    return False


def _all(folder: Path, stores: bool = False) -> Iterator[Path]:
    """Every file under a folder, but for the skims that a run makes again from the file beside them. stores: these too."""
    been = set[str]()
    for at, inside, names in os.walk(folder, followlinks=True):
        if (real := os.path.realpath(at)) in been:  # a link that leads back
            inside.clear()
            continue
        been.add(real)
        here = Path(at)
        again = {n for n in inside if (here / f"{n}.omx").is_file() and is_store(here / n) and not stores}
        again |= {AGAIN} if MANIFEST in names else set()
        inside[:] = sorted(d for d in inside if d not in again and not d.startswith("."))
        yield from (here / name for name in sorted(names) if not name.startswith("."))


def _copy_inputs(root: Path, out: Own) -> None:
    """Copy the input files into the new project, which reads those from then on."""
    out.copied = _carried(root, out)
    if (free := shutil.disk_usage(out.folder).free) < out.copied.bytes:
        raise EditError(
            f"its input files are {_size(out.copied.bytes)}, and {_size(free)} is free in {out.folder.parent}"
        )
    for rel, path in out.copied.files.items():
        to = out.folder / INPUTS / rel
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, to)
    said = held(plain(read(root / local.FILE))) if (root / local.FILE).is_file() else {}
    out.left = [key for key in (SAMPLE_OPTION, OPTIONS) if said.get(key)]


def _furnish(root: Path, out: Own) -> None:
    parent = value_at(held(plain(read(out.folder / PROJECT))), (extends.KEY,))
    about = f"A choicegraph project that began as the scenario {out.name} of {root.name} (choicegraph {__version__})."
    if parent is not GONE:
        about += (
            f"\nIt extends {parent}: `project.yaml` and `packages/` hold only what it changes, and `choicegraph config`"
            "\nshows every setting and the file it comes from."
        )
    if out.inputs is not None:
        where = (
            f"On this computer it reads the input files of {root.name} (`local.yaml`). On another one, put them in\n"
            "`inputs/`: its README.md says which."
        )
        new.furnish(out.folder, about, where)
    elif out.copied is not None and out.copied.files:
        new.furnish(out.folder, about, "Its input files are in `inputs/`.")
    else:
        new.furnish(out.folder, about)


# ---------------------------------------------------------------------- what is said of it
def lines(root: Path, out: Own) -> list[str]:
    """What was made, as the command says it."""
    was = Path(root).resolve().name
    rows = [("scenarios", few(out.along, 6))] if out.along else []
    if out.inputs is not None:
        where = f"read where they are, in {shown(out.inputs)}, by both projects (local.yaml)"
        rows.append(("input files", where))
    elif out.copied is not None:
        its = out.copied
        said = f"{len(its.files):,} copied into it, {_size(its.bytes)}" if its.files else "none is there to copy"
        rows.append(("input files", said))
    rows.append(
        ("not in it", ", ".join([*_named_few("scenario", out.behind), *_named_few("study", out.studies), "the runs"]))
    )
    text = [f"{mark('good', f'made {out.folder}')}: the project, as {out.name} is in {was}", rows_of(rows)]
    if out.copied is not None and out.copied.elsewhere:
        text.append(note(f"{few(out.copied.elsewhere)}: named by a whole path, and read there as before"))
    if out.left:
        keys = " and ".join(f"{key}:" for key in out.left)
        text.append(note(f"{keys} of {was}'s local.yaml: not in it, as that is of this computer alone"))
    if out.observed:
        text.append(note(f"{few(out.observed)}: what was observed is of {was}, while this project is its {out.name}"))
    return text


def _named_few(what: str, names: list[str]) -> list[str]:
    """`the scenarios a, b and 2 more`; nothing for none."""
    many = f"{what.removesuffix('y')}ies" if what.endswith("y") else f"{what}s"
    return [f"the {what if len(names) == 1 else many} {few(names)}"] if names else []


def _size(n: int) -> str:
    return f"{n / 1e9:,.1f} GB" if n >= 1e9 else f"{n / 1e6:,.0f} MB" if n >= 1e6 else f"{max(n / 1e3, 1):,.0f} kB"


# ---------------------------------------------------------------------- the question of the app
def asked(root: Path, name: str) -> dict:
    """What the question says and offers: the name of the new project, the folder that it goes in, the scenarios that may go along,
    and whether there are input files to ask about."""
    way_to(root, name)
    columns = columns_of(root)
    along = [c.name for c in columns if name in (b.name for b in sheet._starts_from(c, columns)) and c.name != name]
    place = shown(root.parent)
    return {"as": default_name(root, name), "place": place, "along": along, "reads": _reads(root, [name, *along])}


def counted(root: Path, name: str, along: bool) -> dict:
    """The input files that a copy would have: how many are there, how much room they take, and those named by a whole path."""
    its = input_files(root, name, along)
    return {"files": len(its.files), "bytes": its.bytes, "elsewhere": its.elsewhere}


def make(root: Path, args: Mapping) -> dict:
    """Save it beside the project: {name, as: what it is called, along, inputs: with a copy of the input files}."""
    called = str(args.get("as") or "").strip()
    if not called or re.search(r"[/\\]", called):
        raise EditError(f"{called!r} is a path: give a name" if called else "give the new project a name")
    folder = root.parent / called
    save(root, str(args.get("name") or ""), folder, bool(args.get("along", True)), bool(args.get("inputs")))
    return {"as": called, "folder": str(folder), "shown": shown(folder)}
