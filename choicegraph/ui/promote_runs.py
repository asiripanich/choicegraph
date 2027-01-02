"""The saved runs go along when a scenario becomes the project (`promote`), so that none has to run again.

    runs/base    the project as it was      ->    runs/today
    runs/2050    the scenario               ->    runs/base
    runs/toll    a scenario of today's      ->    runs/toll, a scenario that starts from today

What a run chose stays, and so does what its steps read. What says which run it is gets the new names: its folder, its run.json and
those of its checkpoints, the runs that started from it, and its copy of the project (config/), whose scenarios are turned as the
project's own were. `choicegraph status` finds it up to date then, and `choicegraph compare` says of two runs what it said before.

A scenario that goes on from the project (`Turn.follow`) has other numbers from now on, so its runs stay as they are, and are out of
date. So do those of a study, which stand beside the project as it was.
"""

from __future__ import annotations

import hashlib
import itertools
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property, partial
from pathlib import Path

from ..core import compare
from ..core.saved import extra_run_files, kept_passes, resume, runs, seeds, study_runs
from ..core.settings import extends, local, scenarios
from ..core.settings.project_settings import ProjectDecl
from ..core.tables import constants as constants_file
from ..core.world.run_folder_layout import Layout
from ..errors import SpecError
from ..machine import interrupt
from ..machine.files import insist
from . import scenario_sheet as sheet
from .numbers_read import every
from .promote import Turn, turned
from .scenario_sheet import FOLDER
from .settings import GONE, value_at, with_key
from .swap_with_project import PROJECT, Files, columns_of

RUN = "run.json"


@dataclass
class Moved:
    """What became of the saved runs, and how they go back."""

    along: int = 0  # how many went along: runs, and runs of several seeds
    names: dict[str, str] = field(default_factory=dict)  # a run -> what it is called now, of those called otherwise
    left: dict[str, str] = field(default_factory=dict)  # a run that stays as it was -> why
    studies: list[str] = field(default_factory=list)  # the runs of studies, which stay as they were
    compared: list[str] = field(default_factory=list)  # the runs whose tables of `choicegraph compare` are gone
    copies: list[Files] = field(default_factory=list)  # the files of their config/
    records: dict[Path, bytes] = field(default_factory=dict)  # a run.json -> what it said
    folders: list[tuple[Path, Path]] = field(default_factory=list)  # a folder, and what it is called now

    def back(self) -> None:
        """Put the runs back as they were."""
        with interrupt.held():
            left = list(self.folders)
            try:
                while left:
                    was, now = left[-1]
                    if now.exists() and not was.exists():
                        _rename(now, was)
                    left.pop()
            except SpecError:  # a file of one is open somewhere: all of them keep the names that they have
                for was, now in self.folders[len(left) :]:
                    _rename(was, now)
                raise
            for marker, data in self.records.items():
                insist(partial(marker.write_bytes, data), marker.parent)
            for files in self.copies:
                files.back()


def move(root: Path, turn: Turn, were: Mapping[str, Mapping[str, bytes]]) -> Moved:
    """Turn the saved runs as the project's settings files were turned just now. were: the files of each scenario on the way down to
    the one that is the project now, as they were, by their paths in the project."""
    out = Moved()
    try:
        _Runs(root, turn, were, out).move()
    except BaseException:
        out.back()
        raise
    return out


@dataclass(frozen=True)
class Ahead:
    """What would become of the saved runs."""

    along: int  # how many go along
    names: dict[str, str]  # a run -> what it is called then, of those called otherwise
    old: list[str]  # those that get out of date, of scenarios that go on from the project
    studies: list[str]  # those of studies, which are of the project as it was


def ahead(root: Path, turn: Turn) -> Ahead:
    """What `move` would do, before anything is written. A run whose copy of the project can't be turned shows only then."""
    its = _Runs(root, turn, {}, Moved())
    ran = its.going_along()
    old = [name for name, run in its.ran.items() if run.chain and run.chain[0] in turn.follow]
    return Ahead(len(ran), its.names_of(ran), old, its.studies)


@dataclass
class _Ran:
    """What a folder of runs/ holds the run of, or of a run for each seed."""

    # the scenarios, as they were, from the one that started from the project down; [] for the project itself
    chain: list[str]
    flow: str | None


class _Runs:
    """The runs of a project, as they are turned."""

    def __init__(self, root: Path, turn: Turn, were: Mapping[str, Mapping[str, bytes]], out: Moved) -> None:
        self.root, self.turn, self.were, self.out = root, turn, were, out
        self.home = runs.run_folder(root, None).parent
        self.folders = sorted(p for p in self.home.glob("*") if p.is_dir())
        self.records = {folder.name: {marker: _said(marker) for marker in _own(folder)} for folder in self.folders}
        self.studies = [folder.name for folder in self.folders if study_runs.is_study(folder)]
        self.said: dict[Path, dict] = {}  # a run.json -> what it says from now on
        self.known: dict[tuple, dict[str, bytes | None]] = {}  # copies that are the same are turned once

    @cached_property
    def ran(self) -> dict[str, _Ran]:
        """What each folder holds the run of, but for those that ran a file of their own over the project."""
        metas = {name: list(each.values()) for name, each in self.records.items()}
        own = {name: each for name, each in metas.items() if each and not any("scenario_file" in m for m in each)}
        return {name: _Ran(_chain(each[0]), each[0].get("flow")) for name, each in own.items()}

    def going_along(self) -> dict[str, _Ran]:
        """The runs that are turned: all but those of a scenario that goes on from the project, or of one with the name that
        the project is kept by."""
        along = {}
        for name, its in self.ran.items():
            if self.turn.keep in its.chain:
                self.out.left[name] = f"it ran another scenario of the name {self.turn.keep}"
            elif not its.chain or its.chain[0] not in self.turn.follow:
                along[name] = its
        return along

    def move(self) -> None:
        ran = {name: its for name, its in self.going_along().items() if self._turn(self.home / name, its)}
        self.out.along, self.out.names, self.out.studies = len(ran), self.names_of(ran), self.studies
        self._refer()
        for marker, meta in self.said.items():
            self.out.records[marker] = marker.read_bytes()
            runs.put(marker, meta)
        self._rename()
        for folder in sorted(p for p in self.home.glob("*") if p.is_dir()):
            if _without_tables(folder / compare.FOLDER):
                self.out.compared.append(folder.name)

    # ------------------------------------------------------------------ what a run is of
    def _turn(self, folder: Path, ran: _Ran) -> bool:
        """Turn what a folder says of its run, or of its run for each seed. Whether it could be."""
        each = self.records[folder.name]
        said, copies = dict[Path, dict](), [Files(marker.parent / runs.CONFIG) for marker in each]
        self.out.copies += copies
        try:
            for (marker, meta), files in zip(each.items(), copies):
                decl = self._copy(files, meta)
                within = Layout.of(marker.parent)
                saved = [within.checkpoints.glob(f"**/{RUN}"), kept_passes.root(marker.parent).glob(f"**/{RUN}")]
                for its in (marker, *sorted(itertools.chain(*saved))):
                    said[its] = _of(decl, _said(its))
        except SpecError as exc:
            for files in copies:
                files.back()
            self.out.left[folder.name] = str(exc)
            return False
        if seeds.is_seeds(folder):
            now = self.turn.now(ran.chain)
            said[folder / seeds.FILE] = {**seeds.read(folder), "scenario": now[-1] if now else None}
        self.said |= said
        return True

    def _copy(self, files: Files, meta: dict) -> ProjectDecl:
        """A run's copy of the project with its scenarios turned, as the run reads it from now on. One that stopped before a step
        (--until) has no copy: it goes on with the project as it is then."""
        chain = _chain(meta)
        now, key = self.turn.now(chain), (*chain, _digest(files.folder))
        if not files.folder.is_dir():
            return ProjectDecl.load(self.root, flow=meta.get("flow"), scenario=now[-1] if now else None)
        if key in self.known:
            for rel, data in self.known[key].items():
                files.write(rel, data)
        else:
            self._turn_copy(files, chain, now)
            self.known[key] = {
                path.relative_to(files.folder).as_posix(): path.read_bytes() if path.is_file() else None
                for path in files.was
            }
        return ProjectDecl.load(self.root, files.folder, meta.get("flow"), now[-1] if now else None)

    def _turn_copy(self, files: Files, chain: Sequence[str], now: Sequence[str]) -> None:
        path, config = self.turn.path, files.folder
        read = files.text(constants_file.FILE)  # with those of its scenarios, and so the run reads them from now on
        files.put(constants_file.FILE, self._without(read, config, chain))
        if tuple(chain[: len(path)]) == path:  # it ran what the project is now
            turned(files, self.root, Turn(path), every(self.root, config, chain))
        else:
            try:
                for name in path:
                    if not (config / scenarios.shown(name)).is_file():
                        for rel, data in self.were[name].items():
                            files.write(rel, data)
                whole = Turn(path, self.turn.keep)
                turned(files, self.root, whole, every(self.root, config, dict.fromkeys((*path, *chain))))
            except SpecError:  # an older project, which the scenario of today can't be laid over
                files.back()
                for below, name in zip(("", *now), now):
                    rel = scenarios.shown(name)
                    files.put(rel, sheet._starting_from(files.text(rel), below))
        files.put(constants_file.FILE, read)
        columns = columns_of(config)
        gone = [c for c in columns if c.name not in now]
        for rel in (*(c.rel for c in gone), *(f"{FOLDER}/{f}" for f in sheet._own_files(columns, *gone))):
            files.put(rel, None)

    def _without(self, text: str, config: Path, chain: Sequence[str]) -> str:
        """The constants of a run's copy as they are without those of its scenarios: as the project had them, which is what it
        is kept as now."""
        given = scenarios.read([extends.Layer(config)], chain[-1]).constants if chain else {}
        for name, value in given.items():
            for at in [(name, key) for key in value] if isinstance(value, dict) else [(name,)]:
                own = value_at(self._constants, tuple(map(str, at)))
                text = text if own is GONE else with_key(text, at, own)
        return text

    @cached_property
    def _constants(self) -> dict:
        return ProjectDecl.load(self.root, scenario=self.turn.keep).constants.values

    # ------------------------------------------------------------------ what it is called
    def names_of(self, ran: Mapping[str, _Ran]) -> dict[str, str]:
        """What each run is called from now on, of those called otherwise: as the run of a scenario and a flow is usually called, where it was
        called so. Where another run keeps that name, it stays as it is called."""
        decl, names = ProjectDecl.load(self.root), dict[str, str]()
        for run, its in ran.items():
            of, now = replace(decl, flow=its.flow or decl.flow), self.turn.now(its.chain)
            called = run.removesuffix(runs.BEFORE)
            if called == runs.usual_name(of, its.chain[-1] if its.chain else None):
                new = runs.usual_name(of, now[-1] if now else None) + run[len(called) :]
                if new != run:
                    names[run] = new
        while taken := [run for run, new in names.items() if new not in names and (self.home / new).exists()]:
            for run in taken:
                del names[run]
        return names

    def _refer(self) -> None:
        """Have each run say its own name, and those of the runs that it names, as they are called now."""
        names, places = self.out.names, dict[Path, Path]()
        for run, new in names.items():
            was, now = self.home / run, self.home / new
            places[was] = now
            if runs.real(was) == was:  # what a link leads to stays where it is
                places[Path(runs.in_project(was, self.root))] = Path(runs.in_project(now, self.root))
        for folder in self.folders if names else ():
            own = {folder.name.removesuffix(runs.BEFORE): names.get(folder.name, folder.name).removesuffix(runs.BEFORE)}
            for marker in (
                *sorted(folder.rglob(RUN)),
                folder / seeds.FILE,
                *sorted(folder.rglob(extra_run_files.FILE)),
            ):
                meta = self.said.get(marker) or _said(marker)
                if marker.name == extra_run_files.FILE:
                    now_ = _beside(meta, marker.parent, places, names)
                else:
                    now_ = _naming(meta, places, names) | (
                        {"name": _called(meta["name"], own)} if "name" in meta else {}
                    )
                if now_ != meta:
                    self.said[marker] = now_

    def _rename(self) -> None:
        left = dict(self.out.names)
        while left:
            # there always is one, as the ways are no circle: keep is a new name
            run = next(run for run, new in left.items() if new not in left)
            was, now = self.home / run, self.home / left.pop(run)
            self.out.folders.append((was, now))
            _rename(was, now)


def _rename(was: Path, now: Path) -> None:
    """Give a run's folder another name."""
    try:
        insist(partial(was.rename, now), was)
    except OSError as error:
        raise SpecError(
            f"{was.parent.name}/{was.name} can't be renamed ({error.strerror}). On Windows, and on a network drive, this is so "
            "while another program has a file of it open, such as a notebook that loaded the run or a spreadsheet: close it "
            "first"
        ) from None


# ---------------------------------------------------------------------- what the files of a run say
def _own(folder: Path) -> list[Path]:
    """The run.json of the run in a folder of runs/, or of its run for each seed; none for a study or a batch."""
    if (folder / RUN).is_file():
        return [folder / RUN]
    return sorted(folder.glob(f"{seeds.PREFIX}*/{RUN}")) if seeds.is_seeds(folder) else []


def _said(marker: Path) -> dict:
    """What a run.json says; nothing of one that is not there, or was cut short."""
    try:
        return runs.said(marker)
    except (OSError, ValueError):
        return {}


def _chain(meta: dict) -> list[str]:
    """The scenarios of a run, from the one that started from the project down; [] for a run of the project itself."""
    return [*reversed(meta.get("scenario_extends") or ()), meta["scenario"]] if meta.get("scenario") else []


def _digest(folder: Path) -> str:
    """The hash of the files in a folder, with their names."""
    said = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            said.update(f"{path.relative_to(folder).as_posix()} {len(data)}\n".encode() + data)
    return said.hexdigest()


def _of(decl: ProjectDecl, meta: dict) -> dict:
    """A run.json as the run writes it that reads this copy of the project: its scenario, those that it starts from, and what
    each file gave it."""
    out = {k: v for k, v in meta.items() if k not in ("scenario_extends", "scenario_groups")} | runs.scenario_record(
        decl
    )
    if "option_sources" in meta:
        now = decl.option_sources
        out["option_sources"] = {k: _source(was, now.get(k, PROJECT)) for k, was in meta["option_sources"].items()}
    if "changed" in (meta.get("state") or {}):
        packages = {name: decl.load_package(name) for name in decl.packages}
        out["state"] = {**meta["state"], "changed": resume.changed_by_scenario(decl, packages)}
    return out


def _source(was: str, now: str) -> str:
    """The file that gave a run an option: a scenario, or else the project, for one that a scenario gave it before."""
    if was in ("--option", local.FILE):
        return was
    return now if now.startswith(f"{FOLDER}/") else PROJECT if was.startswith(f"{FOLDER}/") else was


def _naming(meta: dict, places: Mapping[Path, Path], names: Mapping[str, str]) -> dict:
    """A run.json that names the runs that this one started from, or carried on, as they are called now."""
    out = dict(meta)
    if start := meta.get("warm_start"):
        out["warm_start"] = {**start, "base": _place(start["base"], places)}
    out |= {key: _place(meta[key], places) for key in ("warm_prices", "base_run") if meta.get(key)}
    if on := meta.get("carried_on"):
        out["carried_on"] = {**on, "run": _called(str(on["run"]), names)}
    return out


def _beside(meta: dict, folder: Path, places: Mapping[Path, Path], names: Mapping[str, str]) -> dict:
    """A batch.json that names the run that its own stand beside, and those that it took, as they are called now."""

    def at(said: dict) -> dict:
        its = {
            key: Path(_place(str(runs.absolute(said[key], folder)), places))
            for key in ("folder", "taken")
            if key in said
        }
        return {
            **said,
            **{
                key: runs.relative_to(path, folder)
                for key, path in its.items()
                if path != runs.absolute(said[key], folder)
            },
        }

    if "base" not in meta:
        return meta
    base = at(meta["base"]) | {"name": _called(meta["base"]["name"], names)}
    return {**meta, "base": base, "runs": {name: at(run) for name, run in (meta.get("runs") or {}).items()}}


def _place(text: str, places: Mapping[Path, Path]) -> str:
    """Where a run is now, or a file in it."""
    path = Path(text)
    for was, now in places.items():
        if path == was or was in path.parents:
            new = now / path.relative_to(was)
            return str(new) if new.is_absolute() else new.as_posix()
    return text


def _called(text: str, names: Mapping[str, str]) -> str:
    """What NAME, or NAME/seed_K, is called now."""
    name, slash, seed = text.partition("/")
    return f"{names.get(name, name)}{slash}{seed}"


def _without_tables(folder: Path) -> bool:
    """Take away the tables that `choicegraph compare` wrote to a run's folder, which call the runs what they were called. It makes
    them again. Whether there were any."""
    made: Iterable[Path] = [f.parent for f in (*folder.glob("*/compare.json"), *folder.glob("compare.json"))]
    for its in made:
        insist(partial(compare.clear, its), its)
        if not any(its.iterdir()):
            insist(its.rmdir, its)
    return bool(made)
