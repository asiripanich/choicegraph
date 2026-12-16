"""The skims catalog: which skims a model reads in each simulated year.

project.yaml maps years to skim stores. A year reads the store of the latest
year at or before it, so a 2031 run with stores for 2026 and 2036 reads 2026's:

    skims:
      2026: skims/2026_base
      2036: {store: skims/2036, omx: assign/2036.omx}   # converted on first use

With zones at two levels (docs/two-zone.md), store: holds the skims between large zones
and small_zones: the folder with the small zones and the skims between pairs of them.

A single path serves every year (`skims: skims/base`). Paths are relative to the
project folder and may name project options in braces (`{data_dir}/skims.omx`),
so `choicegraph run --option data_dir=...` moves them. Stores are opened once,
when a year first needs them, and never edited.

An input adapter can still add skims it builds in memory with
`world.use_skims(skims, year=...)`; these sit in the same catalog.

During a run, a step that declares `skims.NAME` under writes: (a road assignment
in a demand-supply loop) writes a skim version for the year: a store holding only
the matrices it changed, under runs/<run>/skims/<year>/iter_NN/. The year then
reads the newest version laid over its catalog store (SkimStack). By default the
newest two versions are kept on disk (the final one and the one before it).
"""

from __future__ import annotations

import shutil
import string
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import numpy as np

from ..data import DataError, Skims
from ..spec import SpecError

EVERY_YEAR = None  # the key of an entry that serves every year without one of its own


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
            from ..skimstore import SkimStore, convert_omx

            assert self.store is not None
            if not (self.store / "manifest.json").exists():
                if not self.omx:
                    raise DataError(f"skims: {self.store} is not a skim store (no manifest.json) and names no omx:")
                convert_omx([str(p) for p in self.omx], self.store)
            self.skims = SkimStore(self.store)
            if self.small_zones is not None:
                from ..twozone import SmallZones, TwoZoneSkims

                self.skims = TwoZoneSkims(self.skims, SmallZones.open(self.small_zones))
        return self.skims

    def describe(self) -> tuple[str, str | None]:
        """(store, digest) for the choice log; in-memory skims have no digest."""
        if self.store is None:
            return "in memory", None
        if self.digest is None:
            from ..skimstore import store_digest

            self.open()
            self.digest = store_digest(self.store)
            if self.small_zones is not None:
                self.digest += "+" + store_digest(self.small_zones)
        return str(self.store) if self.small_zones is None else f"{self.store}+{self.small_zones}", self.digest


@dataclass
class SkimVersion:
    """Skims a step wrote during a run, for one year."""

    iteration: int
    folder: Path
    digest: str
    store: Skims  # the opened SkimStore
    borrowed: bool = False  # reopened from a saved run's folder: this catalog never deletes it


class SkimCatalog:
    def __init__(self) -> None:
        self._sources: dict[int | None, SkimSource] = {}
        self._versions: dict[int, list[SkimVersion]] = {}  # year -> versions, oldest first
        self._stacks: dict[tuple[int, int], Skims] = {}  # (year, iteration) -> stack, so stores warm once

    def __bool__(self) -> bool:
        return bool(self._sources)

    def add(self, year: int | None, source: SkimSource) -> None:
        self._sources[year] = source

    def stores(self) -> list[Path]:
        """The store folders the entries name, whether or not they are built yet."""
        return [s.store for s in self._sources.values() if s.store is not None]

    def copy(self) -> SkimCatalog:
        out = SkimCatalog()
        out._sources = dict(self._sources)  # sources are shared, so a store opens once
        out._versions = {y: list(v) for y, v in self._versions.items()}
        return out

    # ---------------------------------------------------------------- versions
    def versions(self, year: int) -> list[SkimVersion]:
        return list(self._versions.get(year, []))

    def next_iteration(self, year: int) -> int:
        have = self._versions.get(year)
        return have[-1].iteration + 1 if have else 1

    def add_version(self, year: int, folder: Path, keep: int | None = 2) -> SkimVersion:
        """Lay the store just written in `folder` over the year's skims. Keep the newest
        `keep` versions on disk and delete older ones (None keeps every version)."""
        from ..skimstore import SkimStore, store_digest

        version = SkimVersion(self.next_iteration(year), Path(folder), store_digest(folder), SkimStore(folder))
        base = self.base(year)
        if base is not None and not np.array_equal(np.asarray(base.whole.zone_ids), version.store.zone_ids):
            raise DataError(f"skim version {folder} has other zone ids than the skims of {year}")
        self._versions.setdefault(year, []).append(version)
        if keep is not None:
            old, self._versions[year] = self._versions[year][:-keep], self._versions[year][-keep:]
            for v in old:
                if not v.borrowed:
                    shutil.rmtree(v.folder)  # a version this catalog wrote, under the run folder
        return version

    def version_records(self) -> dict[int, list[dict]]:
        """The versions written so far, as a saved run keeps them: year -> iteration, folder, digest."""
        return {
            y: [{"iteration": v.iteration, "folder": str(v.folder), "digest": v.digest} for v in vs]
            for y, vs in self._versions.items()
            if vs
        }

    def reopen(self, records: dict) -> list[str]:
        """Lay the versions of version_records over this catalog again, from the folders where
        they were written. A folder that is gone, or no longer holds what it did, is left out
        and named in what comes back, so the caller can say the skims differ."""
        from ..skimstore import SkimStore, store_digest

        problems = []
        for year, versions in records.items():
            for v in versions:
                folder = Path(v["folder"])
                if not (folder / "manifest.json").exists():
                    problems.append(f"{year}: skim version {v['iteration']} is gone: {folder}")
                elif store_digest(folder) != v["digest"]:
                    problems.append(f"{year}: skim version {v['iteration']} in {folder} has changed since the run")
                else:
                    self._versions.setdefault(int(year), []).append(
                        SkimVersion(int(v["iteration"]), folder, v["digest"], SkimStore(folder), borrowed=True)
                    )
        return problems

    def as_read_at(self, year: int, iteration: int | None) -> SkimCatalog:
        """A copy whose skims for `year` are those a step read at skim version `iteration`
        (None or 0: the catalog's own, before any version was written)."""
        out = self.copy()
        out._versions[year] = [v for v in out._versions.get(year, []) if iteration and v.iteration <= iteration]
        return out

    def base(self, year: int) -> Skims | None:
        found = self.entry(year)
        return None if found is None else found[1].open()

    def years(self) -> list[int]:
        return sorted(y for y in self._sources if y is not None)

    def entry(self, year: int) -> tuple[int | None, SkimSource] | None:
        """(the catalog year that serves `year`, its source), or None when no entry does."""
        before = [y for y in self.years() if y <= year]
        if before:
            return before[-1], self._sources[before[-1]]
        if EVERY_YEAR in self._sources:
            return EVERY_YEAR, self._sources[EVERY_YEAR]
        return None

    def for_year(self, year: int) -> Skims | None:
        """The skims of `year`. A year before the catalog's first gets skims that raise
        when read, so models that read no skims still run in it."""
        versions = self._versions.get(year)
        if versions:
            newest = versions[-1]
            key = (year, newest.iteration)
            if key not in self._stacks:
                from ..skimstore import SkimStack, SkimStore
                from ..twozone import TwoZoneSkims

                self._stacks = {k: v for k, v in self._stacks.items() if k[0] != year}
                base, store = self.base(year), cast(SkimStore, newest.store)
                self._stacks[key] = base.over(store) if isinstance(base, TwoZoneSkims) else SkimStack(base, store)
            return self._stacks[key]
        found = self.entry(year)
        if found is not None:
            return found[1].open()
        if self._sources:
            return cast(Skims, MissingSkims(f"skims: no store at or before {year}; skims: starts in {self.years()[0]}"))
        return None

    def record(self, year: int) -> dict | None:
        """What the choice log keeps about the skims a year reads."""
        found = self.entry(year)
        versions = self._versions.get(year)
        if found is None and not versions:
            return None
        out: dict = {"skims_year": None, "store": None, "digest": None}
        if found is not None:
            store, digest = found[1].describe()
            out = {"skims_year": found[0], "store": store, "digest": digest}
        newest = versions[-1] if versions else None
        out["version"] = None if newest is None else str(newest.folder)
        out["version_digest"] = None if newest is None else newest.digest
        out["iteration"] = None if newest is None else newest.iteration
        return out


class MissingSkims:
    """Stands in for the skims of a year the catalog doesn't reach: any read raises."""

    def __init__(self, message: str):
        self._message = message

    def __getattr__(self, name: str):
        raise DataError(self._message)


# an entry of skims:, unformatted: (store, [omx, ...], small_zones or None)
Entry = tuple[str, list[str], str | None]


def parse_catalog(raw, where: str) -> dict[int | None, Entry]:
    """project.yaml's skims: as {year (None: every year): its entry}."""
    if raw is None:
        return {}
    if isinstance(raw, str):
        return {EVERY_YEAR: _entry(raw, f"{where}: skims")}
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{where}: skims must be a store folder or a mapping of years to stores")
    out: dict[int | None, Entry] = {}
    for year, entry in raw.items():
        if isinstance(year, bool) or not isinstance(year, int):
            raise SpecError(f"{where}: skims: {year!r} is not a year; write years as whole numbers (2026:)")
        out[year] = _entry(entry, f"{where}: skims.{year}")
    return out


def _entry(entry, where: str) -> Entry:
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
    raise SpecError(f"{where}: give a store folder, or store: and omx:")


def build_catalog(spec: dict[int | None, Entry], root: Path, options: dict) -> SkimCatalog:
    """Fill each path's {option} from the project's options and open nothing yet."""

    def path(text: str, year) -> Path:
        names = {n for _, n, _, _ in string.Formatter().parse(text) if n}
        missing = sorted(names - set(options))
        if missing:
            raise SpecError(f"skims.{year}: {text!r} names options {missing} that the project does not set")
        return root / text.format(**{n: options[n] for n in names})

    cat = SkimCatalog()
    for year, (store, omx, small) in spec.items():
        source = SkimSource(path(store, year), [path(p, year) for p in omx])
        source.small_zones = None if small is None else path(small, year)
        cat.add(year, source)
    return cat
