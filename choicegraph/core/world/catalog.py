"""The skims catalog: which skims a model reads.

project.yaml's `skims:` names the run's skim store (a run is one year, so there is one state of it):

    skims: skims.omx                                # inputs/skims.omx, converted on first use to the store inputs/skims/
    skims: skims/base                               # a store that is made already
    skims: {store: base, omx: [am.omx, md.omx]}     # several OMX files, converted to one store
    skims: [skims.omx, trucks.omx]                  # stores laid over one another: a matrix is read from the last that has it

    skims:                                          # some skims read times a number, every period of them
      store: base
      times: {"*_FAR": 1.2, "SOV_BTOLL|HOV2_BTOLL": 1.1}   # * any text, a|b either; names without their period

times: is mostly a scenario's, where it may stand alone: the store is then the project's own, mapped as it is and
shared with every other run (`Scaling`), and it goes over the project's times: pattern by pattern. It is for all the
stores of a list, where it stands as the last entry: [skims.omx, trucks.omx, {times: {"*_FAR": 1.2}}].

With zones at two levels (docs/two-zone.md), store: holds the skims between large zones
and small_zones: the folder with the small zones and the skims between pairs of them.

Files are looked up in the project's inputs/ folder, or in the one that `inputs_dir:` in local.yaml or --inputs-dir
names. Stores are there too, unless `skims_dir:` in local.yaml or --skims-dir names another folder for them (a
fast disk). A store is opened once, when a model first needs it, and never edited. A run that starts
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

import functools
import hashlib
import json
import math
import warnings
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, cast

import numpy as np

from ..._near import closest
from ...data import Skims
from ...errors import DataError, SpecError
from ...machine.files import delete
from ...own_numbers import pattern as skim_pattern

if TYPE_CHECKING:
    from ...skimstore import SkimStore

# settings of local.yaml that a run takes as options, each with a flag of its own (--skims-dir)
INPUTS_OPTION = "inputs_dir"  # the folder of the input files
SKIMS_OPTION = "skims_dir"  # the folder of the skim stores
SAID = 6  # skims that are named of those that are read times one number


@dataclass(frozen=True)
class Scaling:
    """`times:` of skims:, the numbers that some skims are read times. The project, the scenarios that a scenario starts
    from and the scenario itself may each have one, laid over one another: a skim takes the number of the nearest that has a
    pattern for it."""

    factors: dict[str, float]  # a pattern of skim names -> the number, in the patterns' order
    where: str  # the file that says so, for messages
    below: Scaling | None = None  # the one that this lies over

    @property
    def layers(self) -> list[Scaling]:
        """What each file says, the nearest last."""
        return [*(self.below.layers if self.below is not None else []), self]

    @property
    def patterns(self) -> dict[str, float]:
        """The numbers of every layer by their pattern, the nearest's where several have one."""
        return {pattern: factor for layer in self.layers for pattern, factor in layer.factors.items()}

    def of(self, names: Collection[str]) -> dict[str, float]:
        """`within`, when every pattern fits one of these skims at least."""
        problems = self.problems(names)
        if problems:
            raise SpecError("\n".join(problems))
        return self.within(names)

    def within(self, names: Collection[str]) -> dict[str, float]:
        """{skim: its number}, for those of these skims, of one store of several, that are read times another than 1."""
        return {name: factor for name, factor in self.given(names).items() if factor != 1}

    def given(self, names: Collection[str]) -> dict[str, float]:
        """`within`, with the skims that a pattern gives a 1."""
        below = {} if self.below is None else self.below.given(names)
        return below | {name: factor for pattern, factor in self.factors.items() for name in _fits(pattern, names)}

    def said(self, names: Collection[str]) -> str:
        """What these skims are read times, in the same words whichever patterns and files say it; "" for nothing. A run
        keeps it, so that one that reads the same skims is not taken for another."""
        by: dict[float, list[str]] = {}
        for name, factor in sorted(self.within(names).items()):
            by.setdefault(factor, []).append(name)
        out = []
        for factor, mine in sorted(by.items()):
            left = mine[SAID:]
            more = f" and {len(left)} more ({hashlib.sha256(' '.join(left).encode()).hexdigest()[:8]})" if left else ""
            out.append(f"{factor!r} for {', '.join(mine[:SAID])}{more}")
        return "; ".join(out)

    def in_one(self, names: Collection[str] | None) -> dict[str, float]:
        """times: of one file that says what these layers do together: their patterns, and for one that fits a skim of a nearer
        layer's too, the other skims that it fits, by name. names: the skims there are, None when nobody can say yet: a pattern
        is then left out where a nearer layer has one that stands for all of it."""
        if names is not None:
            said, free = dict[str, str](), set(names)
            for layer in reversed(self.layers):
                for pattern in layer.factors:
                    its = _fits(pattern, names)
                    mine = [name for name in its if name in free]
                    if pattern not in said and (mine or not its):
                        said[pattern] = pattern if mine == its else "|".join(mine)
                    free -= set(mine)
            return {said[pattern]: factor for pattern, factor in self.patterns.items() if pattern in said}
        out: dict[str, float] = {}
        for layer in self.layers:
            left = {_left(pattern, layer.factors): factor for pattern, factor in out.items()}
            out = {pattern: factor for pattern, factor in left.items() if pattern} | layer.factors
        return out

    def problems(self, names: Collection[str]) -> list[str]:
        """What is wrong with the patterns, for a store that holds these skims."""
        return [problem for layer in self.layers for problem in (*layer._idle(names), *layer._twice(names))]

    def _idle(self, names: Collection[str]) -> list[str]:
        """The patterns of this layer that fit no skim, or a side of | that does not."""
        some = f"; the store has {', '.join(sorted(names)[:3])}, ..."
        return [
            self._about(part, f"fits no skim{closest(part.replace('*', ''), sorted(names), some)}")
            for pattern in self.factors
            for part in pattern.split("|")
            if not _fits(part, names)
        ]

    def _twice(self, names: Collection[str]) -> list[str]:
        """The patterns of this layer that fit a skim which another of them fits."""
        out, taken = [], dict[str, str]()  # skim -> the pattern that fits it
        for pattern in self.factors:
            twice = {taken[n]: n for n in _fits(pattern, names) if n in taken}
            out += [
                self._about(pattern, f"fits {n}, and so does {other!r}: a skim takes one number")
                for other, n in twice.items()
            ]
            taken |= dict.fromkeys(_fits(pattern, names), pattern)
        return out

    def written(self, names: Collection[str], step: str) -> list[str]:
        """What is wrong with the patterns that fit one of these skims, which a step of the run writes."""
        return [
            layer._about(
                pattern, f"fits {name}, which the step {step} writes: only a skim that no step writes can be scaled"
            )
            for layer in self.layers
            for pattern in layer.factors
            for name in _fits(pattern, names)[:1]
        ]

    def _about(self, pattern: str, says: str) -> str:
        return f"{self.where}: skims: times: {pattern!r} {says}"


def by_name(numbers: Mapping[str, float]) -> dict[str, float]:
    """times: that gives each of these skims its number, those of one number in one line."""
    together: dict[float, list[str]] = {}
    for name, number in sorted(numbers.items()):
        together.setdefault(number, []).append(name)
    return {"|".join(mine): number for number, mine in together.items()}


def _fits(pattern: str, names: Iterable[str]) -> list[str]:
    """The names that a pattern fits, sorted: * is any text, a|b either."""
    fits = skim_pattern(pattern).fullmatch
    return sorted(n for n in names if fits(n))


def stands_for(patterns: Iterable[str], one: str) -> bool:
    """Whether these patterns fit every skim that another one fits, as far as their texts say: BUS_* all of BUS_*_WAIT."""
    return not _left(one, patterns)


def may_meet(one: str, other: str) -> bool:
    """Whether a skim could be called so that both patterns fit it: *_FAR and BUS_* fit BUS_FAR."""

    @functools.cache
    def fits(a: str, b: str) -> bool:
        if a[:1] == "*":
            return fits(a[1:], b) or b != "" and fits(a, b[1:])
        if b[:1] == "*":
            return fits(b, a)
        return a == b if "" in (a, b) else a[0] == b[0] and fits(a[1:], b[1:])

    return any(fits(x, y) for x in one.split("|") for y in other.split("|"))


def _left(pattern: str, others: Iterable[str]) -> str:
    """The sides of a pattern that these others don't stand for, as a pattern; "" for none."""
    each = "|".join(others)
    return "|".join(side for side in pattern.split("|") if not _fits(each, [side]))


def held_periods(folders: Iterable[Path]) -> dict[str, set[str]]:
    """The periods of each skim that these stores hold, from their manifests alone."""
    out: dict[str, set[str]] = {}
    for folder in folders:
        for e in json.loads((folder / "manifest.json").read_bytes())["matrices"]:
            out.setdefault(e["name"], set()).add(e["period"])
    return out


def held_skims(folders: Iterable[Path]) -> set[str]:
    """The names of the skims in these stores and small zones folders, from their manifests alone."""
    return {e["name"] for f in folders for e in json.loads((f / "manifest.json").read_bytes())["matrices"]}


@dataclass(eq=False)
class SkimSource:
    """One entry of skims:: a store folder (opened lazily), or skims held in memory."""

    store: Path | None = None
    omx: list[Path] = field(default_factory=list)  # converted into store when it has no manifest
    skims: Skims | None = None  # in-memory skims, or the store once opened
    digest: str | None = None  # the store's digest, once read
    small_zones: Path | None = None  # two zone levels: the small zones laid over the store
    scaling: Scaling | None = None  # the skims to read times a number

    def open(self) -> Skims:
        if self.skims is None:
            from ...omx import make_store
            from ...skimstore import SkimStore

            assert self.store is not None
            if not self.built():
                if not self.omx:
                    raise DataError(f"skims: {self.store} is not a skim store (no manifest.json) and names no omx:")
                make_store(self.store, self.omx)
            times = {} if self.scaling is None else self.scaling.within(held_skims(self.folders()))
            self.skims = SkimStore(self.store, times=times)
            if self.small_zones is not None:
                from ...twozone import SmallZones, TwoZoneSkims

                self.skims = TwoZoneSkims(self.skims, SmallZones.open(self.small_zones, times))
        return self.skims

    def folders(self) -> list[Path]:
        """The folder of the store, and of its small zones."""
        return [f for f in (self.store, self.small_zones) if f is not None]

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
        """(store, digest) for the choice log; in-memory skims have no digest. The digest of skims read times a number
        ends with the numbers, as they are not those of the store. A store that is there is not opened for it."""
        if self.store is None:
            return "in memory", None
        if self.digest is None or self.skims is None:  # until it is open, another store may take its place
            from ...skimstore import store_digest

            if not self.built():
                self.open()
            self.digest = store_digest(self.store)
            if self.small_zones is not None:
                self.digest += "+" + store_digest(self.small_zones)
            if self.scaling is not None and (said := self.scaling.said(held_skims(self.folders()))):
                self.digest += f" times {{{said}}}"
        return str(self.store) if self.small_zones is None else f"{self.store}+{self.small_zones}", self.digest


@dataclass
class SkimVersion:
    """Skims a step wrote during a run."""

    iteration: int
    folder: Path
    digest: str
    store: SkimStore
    borrowed: bool = False  # reopened from a saved run's folder: this catalog never deletes it
    over: tuple[int, ...] = ()  # the versions before it, by iteration, that still answer for a skim: it lies over them


def newest_versions(records: list[dict], keep: int | None) -> list[dict]:
    """The records (`SkimCatalog.version_records`) of the newest `keep` versions and of those they lie over; None: all."""
    if keep is None:
        return records
    newest = records[-keep:]
    needed = {v["iteration"] for v in newest}.union(*(v["over"] for v in newest))
    return [v for v in records if v["iteration"] in needed]


class SkimCatalog:
    def __init__(self) -> None:
        self._sources: list[SkimSource] = []  # each laid over the ones before it
        self._base: Skims | None = None  # the sources, once opened
        self._versions: list[SkimVersion] = []  # oldest first
        self._stack: tuple[int, Skims] | None = None  # (iteration, stack), so stores warm once

    def __bool__(self) -> bool:
        return bool(self._sources)

    def add(self, source: SkimSource) -> None:
        """Lay a source over those the catalog has."""
        self._sources.append(source)
        self._base = self._stack = None

    def stores(self) -> list[Path]:
        """The store folders that skims: names, whether or not they are built yet."""
        return [s.store for s in self._sources if s.store is not None]

    @property
    def small_zones(self) -> Path | None:
        """The folder of small zones that an entry lays over its store: there are two zone levels then."""
        return next((s.small_zones for s in self._sources if s.small_zones is not None), None)

    def refresh(self) -> None:
        """Convert the stores' omx files again if they changed since they were made (`SkimSource.refresh`)."""
        for source in self._sources:
            source.refresh()

    def build_stores(self) -> None:
        """Make the stores ready for a run: convert a store's omx files if it is not built yet, as the first model
        that reads its skims would, or if they changed since; a store with nothing to convert from is left alone
        (opening it says so)."""
        for source in self._sources:
            if source.store is not None and (source.omx or source.built()):
                source.refresh()
                source.open()

    def digest(self) -> str | None:
        """The digest of the stores, read from their manifests without opening them. None when one is not built yet,
        and for skims held in memory."""
        return self._describe()[1] if self._sources and all(s.built() for s in self._sources) else None

    def _describe(self) -> tuple[str, str | None]:
        """(stores, digests), each joined by +."""
        stores, digests = zip(*(s.describe() for s in self._sources), strict=True)
        return "+".join(stores), None if None in digests else "+".join(digests)

    def copy(self) -> SkimCatalog:
        out = SkimCatalog()
        out._sources, out._base = list(self._sources), self._base  # shared, so a store opens once
        out._versions = list(self._versions)
        return out

    def same_as(self, other: SkimCatalog) -> bool:
        """Whether a model reads the same skims from both. Opens no store."""
        return self._sources == other._sources and self._versions[-1:] == other._versions[-1:]

    # ---------------------------------------------------------------- versions
    def versions(self) -> list[SkimVersion]:
        return list(self._versions)

    def next_iteration(self) -> int:
        return self._versions[-1].iteration + 1 if self._versions else 1

    def add_version(self, folder: Path, keep: int | None = 2) -> SkimVersion:
        """Lay the store just written in `folder` over the skims, and over the versions before it: a skim that it does
        not hold is the newest one written. Keep the newest `keep` versions on disk, and those they lie over, and delete
        the others (None keeps every version)."""
        from ...skimstore import SkimStore, store_digest

        store = SkimStore(folder)
        version = SkimVersion(self.next_iteration(), Path(folder), store_digest(folder), store, over=self._under(store))
        base = self.base()
        if base is not None and not np.array_equal(np.asarray(base.whole.zone_ids), version.store.zone_ids):
            raise DataError(f"skim version {folder} has other zone ids than the skims")
        self._versions.append(version)
        self.prune(keep)
        return version

    def prune(self, keep: int | None) -> None:
        """Keep the newest `keep` versions and those they lie over, and delete the others (None keeps every one)."""
        if keep is None:
            return
        needed = {v["iteration"] for v in newest_versions(self.version_records(), keep)}
        old = [v for v in self._versions if v.iteration not in needed]
        self._versions = [v for v in self._versions if v.iteration in needed]
        self._stack = None  # it may lie over an old version
        for v in old:
            if not v.borrowed:
                release = getattr(v.store, "release", None)
                if release is not None:
                    release()  # unmap its data file, so that deleting it frees the disk space
                delete(v.folder)  # a version this catalog wrote, under the run folder; a save may have dropped it

    def _under(self, store: SkimStore) -> tuple[int, ...]:
        """The versions there are that hold a matrix which neither `store` nor a newer one of them does."""
        above, out = [store], []
        for v in reversed(self._versions):
            if any(not any(s.has(*key) for s in above) for key in v.store.keys_for()):
                out.append(v.iteration)
            above.append(v.store)
        return tuple(sorted(out))

    def gone(self, iteration: int) -> list[int]:
        """The versions that a step which read version `iteration` read, that and those it lies over, and that are no
        longer here."""
        have = {v.iteration: v for v in self._versions}
        return [i for i in (*(have[iteration].over if iteration in have else ()), iteration) if i not in have]

    def version_records(self) -> list[dict]:
        """The versions written so far, as a saved run keeps them: iteration, folder, digest, and the iterations of
        those it lies over."""
        return [
            {"iteration": v.iteration, "folder": str(v.folder), "digest": v.digest, "over": list(v.over)}
            for v in self._versions
        ]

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
                over = tuple(v.get("over", ()))
                self._versions.append(
                    SkimVersion(int(v["iteration"]), folder, v["digest"], SkimStore(folder), borrowed=True, over=over)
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
        """The skims that skims: names, before any version: each store laid over the ones before it."""
        if self._base is None and self._sources:
            first, *others = self._sources
            self._base = first.open()
            for source in others:
                self._base = _over(self._base, source.open())
            if first.scaling is not None:  # the same for every source: a pattern that fits no skim of any is refused
                first.scaling.of(held_skims(f for s in self._sources for f in s.folders()))
        return self._base

    def current(self) -> Skims | None:
        """The skims a model reads: the newest version, over the earlier ones that hold a skim it does not, over the
        stores; or the stores."""
        if not self._versions:
            return self.base()
        newest = self._versions[-1]
        if self._stack is None or self._stack[0] != newest.iteration:
            stack = self.base()
            for v in self._layers():
                stack = _over(stack, v.store)
            assert stack is not None
            self._stack = (newest.iteration, stack)
        return self._stack[1]

    def _layers(self) -> list[SkimVersion]:
        """The versions that a model reads, the oldest first."""
        newest = self._versions[-1:]
        return [v for v in self._versions if any(v.iteration in n.over for n in newest)] + newest

    def record(self) -> dict | None:
        """What the choice log keeps about the skims a model reads."""
        if not self._sources and not self._versions:
            return None
        out: dict = {"store": None, "digest": None}
        if self._sources:
            out["store"], out["digest"] = self._describe()
        newest = self._versions[-1] if self._versions else None
        out["version"] = None if newest is None else str(newest.folder)
        out["version_digest"] = "+".join(v.digest for v in self._layers()) or None
        out["iteration"] = None if newest is None else newest.iteration
        return out


def _over(below: Skims | None, store: Skims) -> Skims:
    """A store laid over other skims; with two zone levels, over the ones between large zones."""
    from ...skimstore import SkimStack, SkimStore
    from ...twozone import TwoZoneSkims

    top = cast(SkimStore, store)
    return below.over(top) if isinstance(below, TwoZoneSkims) else SkimStack(below, top)


# an entry of skims:, as written: (store, [omx, ...], small_zones or None)
Entry = tuple[str, list[str], str | None]


def take_scaling(raw, where: str) -> tuple[object, Scaling | None]:
    """skims: as written, in two: without its times:, None when it holds nothing else, and what times: says."""
    if isinstance(raw, list):  # an entry of its own, for the skims of every store in the list
        said = [e for e in raw if isinstance(e, dict) and "times" in e]
        if any(set(e) != {"times"} for e in said) or len(said) > 1:
            raise SpecError(
                f"{where}: skims: in a list, times: is one entry of its own, for the skims of all the stores"
            )
        scaling = take_scaling(said[0], where)[1] if said else None
        return [e for e in raw if e not in said] or (None if said else raw), scaling
    if not isinstance(raw, dict) or "times" not in raw:
        return raw, None
    times = raw["times"]
    if not isinstance(times, dict) or not times:
        raise SpecError(f'{where}: skims: times: maps skim names to a number, as {{"*_FAR": 1.2}}')
    for pattern, number in times.items():
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not 0 <= number < math.inf:
            raise SpecError(f"{where}: skims: times: {pattern}: a number of 0 or more, not {number!r}")
    factors = {str(pattern): float(times[pattern]) for pattern in sorted(times, key=str)}
    return {k: v for k, v in raw.items() if k != "times"} or None, Scaling(factors, where)


def parse_catalog(raw, where: str) -> list[Entry]:
    """project.yaml's skims: as its entries, each laid over the ones before it; none when it names none."""
    if raw is None:
        return []
    if isinstance(raw, dict) and raw and all(isinstance(k, int) and not isinstance(k, bool) for k in raw):
        raise SpecError(f"{where}: skims: a run is one year, so skims: names one store, not a store per year")
    entries = [_entry(e, f"{where}: skims") for e in (raw if isinstance(raw, list) and raw else [raw])]
    if any(small is not None for _, _, small in entries[1:]):
        raise SpecError(f"{where}: skims: small_zones: goes with the first store; the others lie over its large zones")
    stores = [store for store, _, _ in entries]
    if twice := sorted({s for s in stores if stores.count(s) > 1}):
        raise SpecError(
            f"{where}: skims: lists the store {twice[0]} twice; name all its files in one entry, under omx:"
        )
    return entries


def _entry(entry, where: str) -> Entry:
    if isinstance(entry, str) and entry.endswith(".omx"):
        return entry.removesuffix(".omx"), [entry], None
    if isinstance(entry, str):
        return entry, [], None
    if isinstance(entry, dict):
        unknown = set(entry) - {"store", "omx", "small_zones"}
        if unknown:
            raise SpecError(f"{where} has unknown keys {sorted(unknown)}; allowed: store, omx, small_zones, times")
        if not isinstance(entry.get("store"), str):
            raise SpecError(f"{where}: store: names the skim store folder")
        if entry["store"].endswith(".omx"):
            folder = entry["store"].removesuffix(".omx")
            raise SpecError(
                f"{where}: store: names a folder, and {entry['store']} is an OMX file; write omx: {entry['store']}, and "
                f"store: {folder} for the folder that it is converted to"
            )
        omx = entry.get("omx") or []
        omx = [omx] if isinstance(omx, str) else list(omx)
        if not all(isinstance(p, str) for p in omx):
            raise SpecError(f"{where}: omx: is a file or a list of files")
        small = entry.get("small_zones")
        if small is not None and not isinstance(small, str):
            raise SpecError(f"{where}: small_zones: names the small zones folder")
        return entry["store"], omx, small
    raise SpecError(f"{where}: give an OMX file (skims.omx) or a store folder, or store: and omx:, or a list of these")


def inputs_folder(root: Path, options: dict) -> Path:
    """The folder of the project's input files: --inputs-dir, else local.yaml's inputs_dir:, else inputs/ in the project."""
    return Path(root) / Path(str(options.get(INPUTS_OPTION) or "inputs")).expanduser()


def skims_folder(root: Path, options: dict) -> Path:
    """The folder the skim stores are in: --skims-dir, else local.yaml's skims_dir:, else the inputs folder."""
    named = options.get(SKIMS_OPTION)
    return Path(root) / Path(str(named)).expanduser() if named else inputs_folder(root, options)


def store_folders(entries: list[Entry], root: Path, options: dict) -> list[Path]:
    """The folders of the stores skims: names, and of the small zones when it has two levels."""
    return [skims_folder(root, options) / f for store, _, small in entries for f in (store, small) if f is not None]


def build_catalog(entries: list[Entry], root: Path, options: dict, scaling: Scaling | None = None) -> SkimCatalog:
    """The run's skims, with nothing opened yet."""
    cat = SkimCatalog()
    for entry in entries:
        store, *small = store_folders([entry], root, options)
        source = SkimSource(store, [inputs_folder(root, options) / f for f in entry[1]], scaling=scaling)
        source.small_zones = small[0] if small else None
        cat.add(source)
    return cat
