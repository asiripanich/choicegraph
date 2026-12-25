"""The skims catalog: which skims a model reads.

project.yaml's `skims:` names one skim store (a run is one year, so there is one):

    skims: skims.omx                                # inputs/skims.omx, converted on first use to the store inputs/skims/
    skims: skims/base                               # a store that is made already
    skims: {store: base, omx: [am.omx, md.omx]}     # several OMX files, converted to one store

With zones at two levels (docs/two-zone.md), store: holds the skims between large zones
and small_zones: the folder with the small zones and the skims between pairs of them.

Files are looked up in the project's inputs/ folder, or in the one that `inputs_dir:` in local.yaml or --inputs-dir
names. Stores are there too, unless `skims_dir:` in local.yaml or --skims-dir names another folder for them (a
fast disk). The store is opened once, when a model first needs it, and never edited. A run that starts
after its OMX files have changed converts them again.

An input adapter can still give skims it builds in memory with `world.use_skims(skims)`;
these sit in the same catalog.

During a run, a step that declares `skims.NAME` under writes: (a road assignment
in a demand-supply loop) writes a skim version: a store holding only the matrices it
changed, under runs/<run>/skims/iter_NN/. Models then read the newest version laid over
the catalog store (SkimStack). By default the newest two versions are kept on disk (the
final one and the one before it).
"""

from __future__ import annotations

import shutil
import warnings
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import cast

import numpy as np

from ...data import Skims
from ...errors import DataError, SpecError
from ...machine.files import insist

# settings of local.yaml that a run takes as options, each with a flag of its own (--skims-dir)
INPUTS_OPTION = "inputs_dir"  # the folder of the input files
SKIMS_OPTION = "skims_dir"  # the folder of the skim stores


@dataclass
class SkimSource:
    """One catalog entry: a store folder (opened lazily), or skims held in memory."""

    store: Path | None = None
    omx: list[Path] = field(default_factory=list)  # converted into store when it has no manifest
    skims: Skims | None = None  # in-memory skims, or the store once opened
    digest: str | None = None  # the store's digest, once read
    small_zones: Path | None = None  # two zone levels: the small zones laid over the store

    def open(self) -> Skims:
        if self.skims is None:
            from ...omx import make_store
            from ...skimstore import SkimStore

            assert self.store is not None
            if not self.built():
                if not self.omx:
                    raise DataError(f"skims: {self.store} is not a skim store (no manifest.json) and names no omx:")
                make_store(self.store, self.omx)
            self.skims = SkimStore(self.store)
            if self.small_zones is not None:
                from ...twozone import SmallZones, TwoZoneSkims

                self.skims = TwoZoneSkims(self.skims, SmallZones.open(self.small_zones))
        return self.skims

    def built(self) -> bool:
        return self.store is not None and (self.store / "manifest.json").exists()

    def refresh(self) -> None:
        """Convert the omx files again if they are not those the store was made from. For the start of a run: later
        on, and in a saved run, the store is read as it is."""
        if self.store is None or self.skims is not None or not self.omx:
            return
        from ...omx import make_store, omx_changed

        if omx_changed(self.store, self.omx):
            files = ", ".join(str(p) for p in self.omx)
            warnings.warn(
                f"skims: {files} changed after the skim store {self.store} was made from it, so it is converted again",
                stacklevel=2,
            )
            make_store(self.store, self.omx, again=True)

    def describe(self) -> tuple[str, str | None]:
        """(store, digest) for the choice log; in-memory skims have no digest."""
        if self.store is None:
            return "in memory", None
        if self.digest is None:
            from ...skimstore import store_digest

            self.open()
            self.digest = store_digest(self.store)
            if self.small_zones is not None:
                self.digest += "+" + store_digest(self.small_zones)
        return str(self.store) if self.small_zones is None else f"{self.store}+{self.small_zones}", self.digest


@dataclass
class SkimVersion:
    """Skims a step wrote during a run."""

    iteration: int
    folder: Path
    digest: str
    store: Skims  # the opened SkimStore
    borrowed: bool = False  # reopened from a saved run's folder: this catalog never deletes it


class SkimCatalog:
    def __init__(self) -> None:
        self._source: SkimSource | None = None
        self._versions: list[SkimVersion] = []  # oldest first
        self._stack: tuple[int, Skims] | None = None  # (iteration, stack), so stores warm once

    def __bool__(self) -> bool:
        return self._source is not None

    def add(self, source: SkimSource) -> None:
        self._source = source
        self._stack = None

    def stores(self) -> list[Path]:
        """The store folder the entry names, whether or not it is built yet."""
        return [self._source.store] if self._source is not None and self._source.store is not None else []

    @property
    def two_zones(self) -> bool:
        """The entry names small zones, laid over the store."""
        return self._source is not None and self._source.small_zones is not None

    def refresh(self) -> None:
        """Convert the store's omx files again if they changed since it was made (`SkimSource.refresh`)."""
        if self._source is not None:
            self._source.refresh()

    def build_stores(self) -> None:
        """Make the store ready for a run: convert its omx files if it is not built yet, as the first model that
        reads its skims would, or if they changed since; a store with nothing to convert from is left alone
        (opening it says so)."""
        source = self._source
        if source is not None and source.store is not None and (source.omx or source.built()):
            source.refresh()
            source.open()

    def digest(self) -> str | None:
        """The digest of the store, read from its manifest without opening it. None when it is not built yet, and
        for skims held in memory."""
        return self._source.describe()[1] if self._source is not None and self._source.built() else None

    def copy(self) -> SkimCatalog:
        out = SkimCatalog()
        out._source = self._source  # shared, so a store opens once
        out._versions = list(self._versions)
        return out

    def same_as(self, other: SkimCatalog) -> bool:
        """Whether a model reads the same skims from both. Opens no store."""
        return self._source is other._source and self._versions[-1:] == other._versions[-1:]

    # ---------------------------------------------------------------- versions
    def versions(self) -> list[SkimVersion]:
        return list(self._versions)

    def next_iteration(self) -> int:
        return self._versions[-1].iteration + 1 if self._versions else 1

    def add_version(self, folder: Path, keep: int | None = 2) -> SkimVersion:
        """Lay the store just written in `folder` over the skims. Keep the newest
        `keep` versions on disk and delete older ones (None keeps every version)."""
        from ...skimstore import SkimStore, store_digest

        version = SkimVersion(self.next_iteration(), Path(folder), store_digest(folder), SkimStore(folder))
        base = self.base()
        if base is not None and not np.array_equal(np.asarray(base.whole.zone_ids), version.store.zone_ids):
            raise DataError(f"skim version {folder} has other zone ids than the skims")
        self._versions.append(version)
        if keep is not None:
            old, self._versions = self._versions[:-keep], self._versions[-keep:]
            self._stack = None  # it may lie over an old version
            for v in old:
                if not v.borrowed:
                    release = getattr(v.store, "release", None)
                    if release is not None:
                        release()  # unmap its data file, so that deleting it frees the disk space
                    insist(partial(shutil.rmtree, v.folder), v.folder)  # this catalog wrote it, under the run folder
        return version

    def version_records(self) -> list[dict]:
        """The versions written so far, as a saved run keeps them: iteration, folder, digest."""
        return [{"iteration": v.iteration, "folder": str(v.folder), "digest": v.digest} for v in self._versions]

    def reopen(self, records: list[dict]) -> list[str]:
        """Lay the versions of version_records over this catalog again, from the folders where
        they were written. A folder that is gone, or no longer holds what it did, is left out
        and named in what comes back, so the caller can say the skims differ."""
        from ...skimstore import SkimStore, store_digest

        problems = []
        for v in records:
            folder = Path(v["folder"])
            if not (folder / "manifest.json").exists():
                problems.append(f"skim version {v['iteration']} is gone: {folder}")
            elif store_digest(folder) != v["digest"]:
                problems.append(f"skim version {v['iteration']} in {folder} has changed since the run")
            else:
                self._versions.append(
                    SkimVersion(int(v["iteration"]), folder, v["digest"], SkimStore(folder), borrowed=True)
                )
        return problems

    def set_versions(self, records: list[dict]) -> None:
        """Make the versions exactly these records (version_records of another process: a run in blocks keeps the
        list, core.parallel.passes), every one borrowed so that this catalog deletes none of them."""
        self._versions = []
        self._stack = None
        problems = self.reopen(records)
        if problems:
            raise DataError(problems[0])

    def as_read_at(self, iteration: int | None) -> SkimCatalog:
        """A copy whose skims are those a step read at skim version `iteration`
        (None or 0: the catalog's own, before any version was written)."""
        out = self.copy()
        out._versions = [v for v in out._versions if iteration and v.iteration <= iteration]
        return out

    def base(self) -> Skims | None:
        return None if self._source is None else self._source.open()

    def current(self) -> Skims | None:
        """The skims a model reads: the newest version laid over the store, or the store."""
        if self._versions:
            newest = self._versions[-1]
            if self._stack is None or self._stack[0] != newest.iteration:
                from ...skimstore import SkimStack, SkimStore
                from ...twozone import TwoZoneSkims

                base, store = self.base(), cast(SkimStore, newest.store)
                stack = base.over(store) if isinstance(base, TwoZoneSkims) else SkimStack(base, store)
                self._stack = (newest.iteration, stack)
            return self._stack[1]
        return None if self._source is None else self._source.open()

    def record(self) -> dict | None:
        """What the choice log keeps about the skims a model reads."""
        if self._source is None and not self._versions:
            return None
        out: dict = {"store": None, "digest": None}
        if self._source is not None:
            store, digest = self._source.describe()
            out = {"store": store, "digest": digest}
        newest = self._versions[-1] if self._versions else None
        out["version"] = None if newest is None else str(newest.folder)
        out["version_digest"] = None if newest is None else newest.digest
        out["iteration"] = None if newest is None else newest.iteration
        return out


# an entry of skims:, as written: (store, [omx, ...], small_zones or None)
Entry = tuple[str, list[str], str | None]


def parse_catalog(raw, where: str) -> Entry | None:
    """project.yaml's skims: as its one entry, or None when it names none."""
    if raw is None:
        return None
    if isinstance(raw, dict) and raw and all(isinstance(k, int) and not isinstance(k, bool) for k in raw):
        raise SpecError(f"{where}: skims: a run is one year, so skims: names one store, not a store per year")
    return _entry(raw, f"{where}: skims")


def _entry(entry, where: str) -> Entry:
    if isinstance(entry, str) and entry.endswith(".omx"):
        return entry.removesuffix(".omx"), [entry], None
    if isinstance(entry, str):
        return entry, [], None
    if isinstance(entry, dict):
        unknown = set(entry) - {"store", "omx", "small_zones"}
        if unknown:
            raise SpecError(f"{where} has unknown keys {sorted(unknown)}; allowed: store, omx, small_zones")
        if not isinstance(entry.get("store"), str):
            raise SpecError(f"{where}: store: names the skim store folder")
        omx = entry.get("omx") or []
        omx = [omx] if isinstance(omx, str) else list(omx)
        if not all(isinstance(p, str) for p in omx):
            raise SpecError(f"{where}: omx: is a file or a list of files")
        small = entry.get("small_zones")
        if small is not None and not isinstance(small, str):
            raise SpecError(f"{where}: small_zones: names the small zones folder")
        return entry["store"], omx, small
    raise SpecError(f"{where}: give an OMX file (skims.omx) or a store folder, or store: and omx:")


def inputs_folder(root: Path, options: dict) -> Path:
    """The folder of the project's input files: --inputs-dir, else local.yaml's inputs_dir:, else inputs/ in the project."""
    return Path(root) / Path(str(options.get(INPUTS_OPTION) or "inputs")).expanduser()


def skims_folder(root: Path, options: dict) -> Path:
    """The folder the skim stores are in: --skims-dir, else local.yaml's skims_dir:, else the inputs folder."""
    named = options.get(SKIMS_OPTION)
    return Path(root) / Path(str(named)).expanduser() if named else inputs_folder(root, options)


def store_folders(entry: Entry | None, root: Path, options: dict) -> list[Path]:
    """The folder of the store skims: names, and of its small zones when it has two levels."""
    return [skims_folder(root, options) / f for f in (entry[0], entry[2]) if f is not None] if entry else []


def build_catalog(entry: Entry | None, root: Path, options: dict) -> SkimCatalog:
    """The run's skims, with nothing opened yet."""
    cat = SkimCatalog()
    if entry is not None:
        store, *small = store_folders(entry, root, options)
        source = SkimSource(store, [inputs_folder(root, options) / f for f in entry[1]])
        source.small_zones = small[0] if small else None
        cat.add(source)
    return cat
