"""Skims for a model whose zones are smaller than the zones most skims are between.

TwoZoneSkims stands where a SkimStore would: it takes small zones everywhere and reads
each skim at the level it is stored at. The skims between large zones stay in their own
store; SmallZones holds the large zone of each small zone, and the skims that are known
only for near pairs of small zones. docs/two-zone.md gives the reasons.

Layout of a small zones folder (format "choicegraph-small-zones/1")
-------------------------------------------------------------------
    manifest.json      format, the files, and each pair skim with the pair list it is on
    zones.npy          small zone ids
    large_zones.npy    the large zone of each
    pairs<k>_start.npy where each origin's pairs start in pair list k (zones + 1 values)
    pairs<k>_dest.npy  the destination of each pair, as a position in zones.npy, int32
    <NAME>__ALL.npy    one float32 value per pair
    transposed/<digest>/pairs<k>/   pair list k by destination in place of origin (start.npy, dest.npy and a
                       <NAME>__ALL.npy for each of its skims), made when a kernel first asks
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property, partial
from pathlib import Path

import numpy as np

from .ahead import Cells
from .data import PARALLEL_GATHER_MIN, CodedMatrix, Skims
from .errors import DataError
from .kernels.worth import pays
from .skimstore import ALL, SkimStack, SkimStore, _digest, _newer, check_name, let_go, scaled, unlocked

FORMAT = "choicegraph-small-zones/1"
TURN_PAIRS = 1 << 20  # pairs of a list that `_turn` holds at once


@dataclass
class PairSkim:
    """A skim between listed pairs of zones: origin o's pairs are start[o] to start[o + 1],
    in order of destination."""

    start: np.ndarray  # int64, zones + 1
    dest: np.ndarray  # int32 positions
    values: np.ndarray  # float32; NaN where this skim lacks the pair
    times: float | None = None  # the number the skim is read times (skims: times:)

    @cached_property
    def read(self) -> np.ndarray:
        """The values as a model reads them. Times a number they are a copy, made at the first read."""
        return self.values if self.times is None else scaled(self.values, self.times)

    def overlay(self, o: np.ndarray, d: np.ndarray, out: np.ndarray) -> None:
        """out[i] = the value of pair (o[i], d[i]), for the pairs that have one."""
        if not len(self.dest):
            return
        if pays(o.size, PARALLEL_GATHER_MIN):
            from .kernels.gather import overlay

            overlay(
                np.asarray(self.start),
                np.asarray(self.dest),
                np.asarray(self.read),
                np.ascontiguousarray(o, dtype=np.int64),
                np.ascontiguousarray(d, dtype=np.int64),
                out,
            )
            return
        lo, end = self.start[o], self.start[o + 1]
        hi = end.copy()
        last = len(self.dest) - 1
        while (looking := lo < hi).any():  # a binary search per pair, all at once
            mid = (lo + hi) >> 1
            before = self.dest[np.minimum(mid, last)] < d
            lo, hi = np.where(looking & before, mid + 1, lo), np.where(looking & ~before, mid, hi)
        at = np.minimum(lo, last)
        v = self.read[at]
        found = (lo < end) & (self.dest[at] == d) & ~np.isnan(v)
        out[found] = v[found]

    def of(self, origins: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(i, j) of every pair (origins[i], j) in the list."""
        row, at = self._at(origins)
        return row, self.dest[at]

    def fill(self, origins: np.ndarray, out: np.ndarray) -> None:
        """out[i, j] = the value of pair (origins[i], j), for the pairs that have one."""
        row, at = self._at(origins)
        v = self.read[at]
        ok = ~np.isnan(v)
        out[row[ok], self.dest[at][ok]] = v[ok]

    def _at(self, origins: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The pairs of these origins: (the place in `origins`, the place in the list)."""
        first, count = self.start[origins], self.start[origins + 1] - self.start[origins]
        row = np.repeat(np.arange(len(origins)), count)
        return row, np.arange(len(row)) + np.repeat(first - np.r_[0, np.cumsum(count)[:-1]], count)


@dataclass
class SmallZones:
    """The small zones, the large zone each is in, and the skims between near pairs."""

    zone_ids: np.ndarray
    large_ids: np.ndarray
    pairs: dict[str, PairSkim] = field(default_factory=dict)
    folder: Path | None = None  # where they are mapped from
    lists: dict[str, int] = field(default_factory=dict)  # skim -> the number of its pair list in the folder
    digest: str = ""  # of the folder's manifest
    _turned: dict[str, PairSkim] = field(default_factory=dict, repr=False)

    @classmethod
    def open(cls, folder: str | Path, times: Mapping[str, float] = {}) -> "SmallZones":
        """The folder's arrays, memory mapped: read where touched, shared by processes. times: {skim: the number it is
        read times}."""
        folder = Path(folder)
        mf = folder / "manifest.json"
        if not mf.exists():
            raise DataError(f"{folder} is not a small zones folder (no manifest.json)")
        manifest = json.loads(mf.read_bytes())
        if manifest.get("format") != FORMAT:
            raise DataError(f"{mf}: expected format {FORMAT!r}, found {manifest.get('format')!r}")
        lists: dict[int, tuple[np.ndarray, np.ndarray]] = {}
        pairs = {}
        for e in manifest["matrices"]:
            k = e["pairs"]
            if k not in lists:
                lists[k] = (
                    np.load(folder / f"pairs{k}_start.npy"),
                    np.load(folder / f"pairs{k}_dest.npy", mmap_mode="r"),
                )
            pairs[e["name"]] = PairSkim(*lists[k], np.load(folder / e["file"], mmap_mode="r"), times.get(e["name"]))
        numbers = {e["name"]: e["pairs"] for e in manifest["matrices"]}
        ids = np.load(folder / "zones.npy"), np.load(folder / "large_zones.npy")
        return cls(*ids, pairs, folder, numbers, _digest(mf.read_bytes()))

    def transposed(self, name: str) -> PairSkim:
        """The pair skim by destination in place of origin: `start` says where each destination's pairs start and `dest`
        holds their origins, in order. A kernel that reads from every zone to one walks along such a row. Like
        `SkimStore.transposed`, the first process that asks makes it, as files that every later one maps; it is
        held in memory where the folder cannot be written to."""
        if name not in self._turned:
            pair = self.pairs[name]
            start, dest, values = self._turned_list(name)
            self._turned[name] = PairSkim(start, dest, values, pair.times)
        return self._turned[name]

    def _turned_list(self, name: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        pair, zones = self.pairs[name], len(self.zone_ids)
        if self.folder is not None:
            file = f"{name}__{ALL}.npy"
            made = self.folder / "transposed" / self.digest / f"pairs{self.lists[name]}"
            with contextlib.suppress(OSError):
                if not _newer(made / "start.npy", self.folder / "manifest.json"):
                    same = [n for n, k in self.lists.items() if k == self.lists[name]]  # the skims of its list
                    _write_turned(made, pair, {f"{n}__{ALL}.npy": self.pairs[n].values for n in same}, zones)
                return (
                    np.load(made / "start.npy"),
                    np.load(made / "dest.npy", mmap_mode="r"),
                    np.load(made / file, mmap_mode="r"),
                )
        dest, values = np.empty(len(pair.dest), np.int32), np.empty(len(pair.dest), pair.values.dtype)
        return _turn(pair, zones, dest, [(pair.values, values)]), dest, values


def _turn(pair: PairSkim, zones: int, dest: np.ndarray, skims: list[tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
    """Write the pairs of a list by destination: their origins into `dest`, and each (values, into) of `skims`. Gives
    where each destination's pairs start. It goes through the list in the order of the origins, a part at a time, so
    that no more than that part is in memory beside the files."""
    n = len(pair.dest)
    parts = [slice(a, min(a + TURN_PAIRS, n)) for a in range(0, n, TURN_PAIRS)]
    count = np.zeros(zones, np.int64)
    for part in parts:
        count += np.bincount(pair.dest[part], minlength=zones)
    start = np.concatenate([[0], np.cumsum(count)])
    room = start[:-1].copy()  # where the next pair of each destination goes
    for part in parts:
        origin = np.searchsorted(pair.start, np.arange(part.start, part.stop), side="right") - 1
        order = np.argsort(pair.dest[part], kind="stable")
        to = np.asarray(pair.dest[part])[order]
        here = np.bincount(to, minlength=zones)
        at = room[to] + np.arange(len(to)) - (np.cumsum(here) - here)[to]
        dest[at] = origin[order]
        for values, into in skims:
            into[at] = values[part][order]
        room += here
    return start


def _write_turned(made: Path, pair: PairSkim, files: dict[str, np.ndarray], zones: int) -> None:
    """`_turn` into the folder `made`, whole or not at all: under another name first."""
    made.parent.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(dir=made.parent, suffix=".tmp"))
    try:
        n = len(pair.dest)
        create = lambda file, dtype: np.lib.format.open_memmap(scratch / file, mode="w+", dtype=dtype, shape=(n,))
        dest = create("dest.npy", np.int32) if n else np.empty(0, np.int32)
        skims = [(v, create(file, v.dtype) if n else np.empty(0, v.dtype)) for file, v in files.items()]
        np.save(scratch / "start.npy", _turn(pair, zones, dest, skims))
        if not n:  # an empty file cannot be mapped while it is written
            for file, empty in (("dest.npy", dest), *zip(files, (into for _, into in skims))):
                np.save(scratch / file, empty)
        del dest, skims  # Windows moves no folder with a mapped file
        scratch.chmod(0o755)
        shutil.rmtree(made, ignore_errors=True)  # older than the zones it is of
        try:
            scratch.rename(made)
        except OSError:
            if not (made / "start.npy").exists():  # else another process made it meanwhile
                raise
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


class SmallZonesWriter:
    """Write a small zones folder; it becomes valid when the `with` block ends.

    with SmallZonesWriter("skims/small", zone_ids, large_zone_ids) as w:
        w.add_pairs(orig, dest, {"DISTWALK": miles, "walkTime": minutes})
    """

    def __init__(self, folder: str | Path, zone_ids, large_zone_ids, *, overwrite: bool = False):
        self.folder = Path(folder)
        if (self.folder / "manifest.json").exists() and not overwrite:
            raise FileExistsError(f"{self.folder} already holds small zones (pass overwrite=True)")
        self.zone_ids, self.large_ids = np.asarray(zone_ids), np.asarray(large_zone_ids)
        if self.zone_ids.ndim != 1 or self.zone_ids.shape != self.large_ids.shape:
            raise DataError("small zones: give one large zone for each small zone")
        if len(np.unique(self.zone_ids)) != len(self.zone_ids):
            raise DataError("small zone ids are not unique")
        self.folder.mkdir(parents=True, exist_ok=True)
        let_go(self.folder, sorted(p.name for p in self.folder.glob("*.npy")))
        (self.folder / "manifest.json").unlink(missing_ok=True)
        shutil.rmtree(self.folder / "transposed", ignore_errors=True)
        self._zones = Skims(self.zone_ids, {})
        self._entries: list[dict] = []
        self._files: list[str] = []
        self._lists = 0
        self.source: list[dict] = []  # the files the skims are from (omx.file_records)
        self.asked: dict | None = None  # what was taken from them (write_two_zone_store)

    def _save(self, name: str, array: np.ndarray) -> None:
        tmp = self.folder / f"{name}.partial"
        with open(tmp, "wb") as out:
            np.save(out, array)
        unlocked(self.folder, partial(os.replace, tmp, self.folder / name))  # who has the old one mapped keeps it
        self._files.append(name)

    def add_pairs(self, orig, dest, skims: dict) -> None:
        """Skims known for the same pairs of small zones, each pair listed once, in any
        order. A NaN is a pair that skim lacks."""
        for name in skims:
            check_name(name)
            if any(e["name"] == name for e in self._entries):
                raise DataError(f"pair skim {name} added twice")
        o, d = self._zones.positions(orig), self._zones.positions(dest)
        if o.ndim != 1 or any(np.shape(v) != o.shape for v in (d, *skims.values())):
            raise DataError("pairs: orig, dest and every skim need one value per pair")
        order = np.lexsort((d, o))
        o, d = o[order], d[order]
        if ((o[1:] == o[:-1]) & (d[1:] == d[:-1])).any():
            raise DataError(f"pairs of {', '.join(skims)}: a pair of zones is listed more than once")
        k, self._lists = self._lists, self._lists + 1
        self._save(f"pairs{k}_start.npy", np.searchsorted(o, np.arange(len(self.zone_ids) + 1)).astype(np.int64))
        self._save(f"pairs{k}_dest.npy", d.astype(np.int32))
        for name, values in skims.items():
            file = f"{name}__{ALL}.npy"
            self._save(file, np.asarray(values, dtype=np.float32)[order])
            self._entries.append({"name": name, "period": ALL, "file": file, "pairs": k})

    def close(self) -> Path:
        self._save("zones.npy", self.zone_ids)
        self._save("large_zones.npy", self.large_ids)
        manifest: dict = {"format": FORMAT, "files": self._files, "matrices": self._entries}
        manifest |= {"source": self.source, "asked": self.asked}
        tmp = self.folder / "manifest.json.tmp"
        tmp.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        os.replace(tmp, self.folder / "manifest.json")
        return self.folder

    def __enter__(self) -> "SmallZonesWriter":
        return self

    def __exit__(self, exc_type, *_) -> None:
        if exc_type is None:
            self.close()


def write_two_zone_store(
    folder: str | Path,
    zones,
    large_zones,
    omx,
    pairs: dict[Path, list[str]],
    *,
    ignore=(),
    mapping: str | None = None,
    overwrite: bool = False,
) -> Path:
    """The skims at two zone levels, from files as zone systems of this kind come. An input adapter calls it on every
    run: it does nothing when ``folder`` already holds the skims asked for of these files and zones, and writes them again
    when a file, the zones, ``pairs``, ``ignore`` or ``mapping`` changed (``overwrite`` writes them always).

    folder/large is a store of the OMX files' skims between the large zones the model has
    zones in (``omx.convert_omx``, so each matrix is checked for what float32
    storage changed; ``ignore`` lists name patterns to leave out). folder/small holds each
    small zone's large zone (``zones`` and ``large_zones``, one of each per small zone) and
    the skims of each CSV in ``pairs`` ({file: its columns}), with a row per pair of small
    zones (OMAZ, DMAZ); rows outside ``zones`` are dropped. Holds one matrix at a time.
    """
    import polars as pl

    from .omx import convert_omx, file_records, files_changed
    from .skimstore import writing

    folder = Path(folder)
    zones, large_zones = np.asarray(zones), np.asarray(large_zones)
    files = [Path(p) for p in (*omx, *pairs)]
    asked = {  # what is taken from the files, as the manifest keeps it
        "pairs": {Path(p).name: list(names) for p, names in pairs.items()},
        "ignore": [ignore] if isinstance(ignore, str) else list(ignore),
        "mapping": mapping,
    }

    def current() -> bool:
        if not all((folder / level / "manifest.json").exists() for level in ("large", "small")):
            return False
        made = SmallZones.open(folder / "small")
        same = np.array_equal(made.zone_ids, zones) and np.array_equal(made.large_ids, large_zones)
        manifest = json.loads((folder / "small" / "manifest.json").read_bytes())
        return same and manifest.get("asked") == asked and not files_changed(manifest["source"], files)

    if not overwrite and current():
        return folder
    with writing(folder):
        if not overwrite and current():  # another process wrote it meanwhile
            return folder
        convert_omx(
            [Path(p) for p in omx],
            folder / "large",
            zones=np.unique(large_zones),  # the large zones the model has zones in
            exclude=ignore,
            mapping=mapping,
            overwrite=True,
        )
        with SmallZonesWriter(folder / "small", zones, large_zones, overwrite=True) as w:
            w.source, w.asked = file_records(files), asked
            for path, names in pairs.items():
                floats = dict.fromkeys(names, pl.Float64)  # polars goes by the first rows, which may be whole numbers
                df = pl.read_csv(path, columns=["OMAZ", "DMAZ", *names], schema_overrides=floats).with_columns(
                    pl.col("OMAZ", "DMAZ").cast(pl.Int64)  # a file that writes its zone numbers as 22635.0 (SEMCOG's)
                )
                df = df.filter(pl.col("OMAZ").is_in(zones.tolist()) & pl.col("DMAZ").is_in(zones.tolist()))
                w.add_pairs(df["OMAZ"], df["DMAZ"], {n: df[n] for n in names})
    return folder


class TwoZoneSkims(Skims):
    """Skims between small zones, read from skims between large zones and from pairs of
    small zones. A pair's own value comes first, then the value between the two large
    zones, then 0 when there is no skim of that name between large zones."""

    def __init__(self, large: Skims, small: SmallZones):
        super().__init__(small.zone_ids, {})
        self.large, self.small = large, small
        self.large_at = large.positions(small.large_ids).astype(np.int64)  # each small zone's row in the large skims
        names = large.names()
        by_period = []
        for name in sorted(names & set(small.pairs)):
            try:
                large.matrix(name, "")  # only a skim without a period answers for any label
            except DataError:
                by_period.append(name)
        if by_period:
            raise DataError(
                f"skims {by_period} are between pairs of small zones and, by period, between large zones; "
                f"rename one of them or leave it out of its store"
            )
        self._large_names = names

    @property
    def whole(self) -> Skims:
        return self.large

    @cached_property
    def unpaired(self) -> "TwoZoneSkims":
        """These skims with no pair of small zones listed: 0 where a skim is not between large zones either."""
        none = PairSkim(np.zeros(len(self.zone_ids) + 1, np.int64), np.empty(0, np.int32), np.empty(0, np.float32))
        only = set(self.small.pairs) - self._large_names
        return TwoZoneSkims(self.large, SmallZones(self.zone_ids, self.small.large_ids, dict.fromkeys(only, none)))

    def over(self, version: SkimStore) -> "TwoZoneSkims":
        """These skims with a version laid over the ones between large zones."""
        return TwoZoneSkims(SkimStack(self.large, version), self.small)

    def between_large(self, name: str) -> bool:
        """Whether a skim is between large zones, with or without pairs of small ones."""
        self._check(name)
        return name in self._large_names

    def names(self) -> set[str]:
        return self._large_names | set(self.small.pairs)

    def periods(self) -> list[str]:
        return self.large.periods()

    def has(self, name: str, period: str) -> bool:
        return name in self.small.pairs or self.large.has(name, period)

    def matrix(self, name: str, period: str) -> np.ndarray:
        raise DataError(
            f"skim {name!r}: there is no whole matrix between small zones ({len(self.zone_ids)} of them); "
            f"read pairs with lookup(), part of it with block(), or the large zones' with whole.matrix()"
        )

    def parts(
        self, name: str, period: str, transposed: bool = False
    ) -> tuple["np.ndarray | CodedMatrix | None", np.ndarray, PairSkim | None]:
        """What a skim is read from, for a kernel: (its matrix between large zones, or None; the row of it that each
        small zone reads; its pairs of small zones, or None). transposed: from the second zone to the first."""
        self._check(name)
        pairs = None
        if name in self.small.pairs:
            pairs = self.small.transposed(name) if transposed else self.small.pairs[name]
        if name not in self._large_names:
            return None, self._first_row, pairs
        return (self.large.transposed if transposed else self.large.matrix)(name, period), self.large_at, pairs

    @cached_property
    def _first_row(self) -> np.ndarray:
        return np.zeros_like(self.large_at)

    def _check(self, name: str) -> None:
        if name not in self._large_names and name not in self.small.pairs:
            raise DataError(f"skim {name!r}: no such skim, between large zones or pairs of small zones")

    def gather(self, name: str, o: np.ndarray, d: np.ndarray, period) -> np.ndarray:
        self._check(name)
        o, d = np.broadcast_arrays(o, d)
        if name in self._large_names:
            out = self.large.gather(name, self.large_at[o], self.large_at[d], period)
        else:
            out = np.zeros(o.shape)
        pairs = self.small.pairs.get(name)
        if pairs is not None:
            flat = out.reshape(-1)
            pairs.overlay(o.ravel(), d.ravel(), flat)
            out = flat.reshape(o.shape)
        return out

    def block(self, name: str, period: str, orig, dest=None) -> np.ndarray:
        self._check(name)
        origins = np.arange(len(self.zone_ids))[orig]
        pairs = self.small.pairs.get(name)
        every = dest is None or pairs is not None  # a pair is laid at its place among all zones
        to = self.large_at if every else self.large_at[dest]
        if name in self._large_names:
            out = self.large.block(name, period, self.large_at[origins])[:, to]
        else:
            out = np.zeros((len(origins), len(to)), np.float32)
        if pairs is not None:
            pairs.fill(origins, out)
            if dest is not None:
                out = out[:, dest]
        return out

    def block_back(self, name: str, period: str, orig, dest) -> np.ndarray:
        self._check(name)
        paired = name in self.small.pairs
        to = self.large_at if paired else self.large_at[dest]
        if name in self._large_names:
            every = np.arange(len(self.large.zone_ids))
            out = self.large.block_back(name, period, self.large_at[orig], every)[:, to]
        else:
            out = np.zeros((len(orig), len(to)), np.float32)
        if paired:
            self.small.transposed(name).fill(np.asarray(orig), out)
            out = out[:, dest]
        return out

    def expect(self, reads) -> None:
        """Between large zones. The lists of pairs are small, and are left to the operating system."""
        by_large: dict[int, Cells] = {}

        def large(cells: Cells) -> Cells:
            if id(cells) not in by_large:

                def find():
                    row, column = cells.at
                    return self.large_at[row], None if column is None else self.large_at[column]

                by_large[id(cells)] = Cells(find)
            return by_large[id(cells)]

        self.large.expect([(n, p, turned, large(cells)) for n, p, turned, cells in reads if n in self._large_names])

    def warm(self, names, periods=None) -> float:
        warm = getattr(self.large, "warm", None)
        return 0.0 if warm is None else warm(set(names) & self._large_names, periods)

    def __repr__(self) -> str:
        return (
            f"TwoZoneSkims({len(self.zone_ids)} small zones, {len(self.small.pairs)} pair skims, over {self.large!r})"
        )
