"""The data of the San Diego (SANDAG) run of the release benchmark, made once from SANDAG's public full-scale data.

    uv run --with h5py --with hdf5plugin python benchmarks/release/sandag_data.py ~/choicegraph-bench/sandag/work

It downloads the population and skims (30 GB, ActivitySim/sandag-abm3-example release v0.2.0, checked by sha256;
needs `curl`, `zstd` and `tar`), makes the skim stores in WORK/skfull (57.9 GB) and the tables in WORK/fullin, and lets
matrices that are byte for byte equal share one copy. A step that is done is not done again. The OMX files in
WORK/full can be deleted afterwards; keep the Parquet files, which fullin/ links to.
"""

import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent / "sandag"
URL = "https://github.com/ActivitySim/sandag-abm3-example/releases/download/v0.2.0/data-full.tar.zst.part{:03d}"
PAIRS = {"maz_maz_walk": ["DISTWALK", "walkTime"], "maz_maz_bike": ["BIKE_LOGSUM", "BIKE_TIME"]}


def fetch(work: Path) -> None:
    """Unpack as the parts arrive, so that at most a few of them are on the disk."""
    shas = json.loads((HERE / "parts.sha256.json").read_text())["parts"]
    for tool in ("curl", "zstd", "tar"):
        if not shutil.which(tool):
            raise SystemExit(f"error: {tool} is needed")
    downloads, full = work / "download", work / "full"
    downloads.mkdir(parents=True, exist_ok=True)
    full.mkdir(exist_ok=True)
    ready: queue.Queue = queue.Queue(maxsize=2)

    def get(i: int) -> Path:
        part = downloads / f"part{i:03d}"
        for _ in range(40):  # a long download may be cut; curl goes on where it stopped
            if subprocess.run(["curl", "-sSfL", "-C", "-", "-o", str(part), URL.format(i)]).returncode == 0:
                break
            time.sleep(3)
        with open(part, "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != shas[i]:
                raise SystemExit(f"error: {part} is not the published file; delete it and run again")
        print(f"part {i + 1} of {len(shas)}", flush=True)
        return part

    def download() -> None:
        try:
            for i in range(len(shas)):
                ready.put(get(i))
            ready.put(None)
        except BaseException as e:  # hand it to the thread that waits
            ready.put(e)

    threading.Thread(target=download, daemon=True).start()
    zstd = subprocess.Popen(["zstd", "-dc", "--long=31"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    tar = subprocess.Popen(["tar", "-x", "-o", "-C", str(full), "-f", "-"], stdin=zstd.stdout)
    zstd.stdout.close()
    while (part := ready.get()) is not None:
        if isinstance(part, BaseException):
            zstd.kill()
            raise part
        with open(part, "rb") as f:
            shutil.copyfileobj(f, zstd.stdin, 1 << 22)
        part.unlink()
    zstd.stdin.close()
    if zstd.wait() or tar.wait():
        raise SystemExit("error: the archive could not be unpacked")


def store(work: Path) -> None:
    """The skim stores, without the matrices that no model reads (sandag/unused.json)."""
    import hdf5plugin

    # the OMX files are blosc2, also in the converting processes
    os.environ["HDF5_PLUGIN_PATH"] = hdf5plugin.PLUGIN_PATH
    import polars as pl

    from choicegraph.two_zone_skims import write_two_zone_store

    full = work / "full"
    unused = json.loads((HERE / "unused.json").read_text())
    ignore = [f"{name}__*" for name in unused] + ["BIKE_TIME__*", "BIKE_LOGSUM__*"]
    for name, columns in PAIRS.items():  # choicegraph reads these as CSV
        pairs = pl.read_parquet(full / f"{name}.parquet", columns=["OMAZ", "DMAZ", *columns])
        pairs.with_columns(pl.col("OMAZ", "DMAZ").cast(pl.Int64)).write_csv(full / f"{name}.csv")
    zones = pl.read_parquet(full / "land_use.parquet")
    write_two_zone_store(
        work / "skfull" / "skims",
        zones["MAZ"].to_numpy(),
        zones["TAZ"].to_numpy(),
        sorted(full.glob("*.omx")),
        {full / f"{name}.csv": columns for name, columns in PAIRS.items()},
        ignore=ignore,
    )
    tables = work / "fullin"
    tables.mkdir(exist_ok=True)
    for name in ("households", "persons", "land_use"):
        if not (tables / f"{name}.parquet").exists():
            (tables / f"{name}.parquet").symlink_to(f"../full/{name}.parquet")


def share_equal(work: Path) -> None:
    """Matrices that are byte for byte equal point at one copy, which a run then reads once. Only the manifest changes."""
    folder = work / "skfull" / "skims" / "large"
    manifest = json.loads((folder / "manifest.json").read_text())
    cells = manifest["shape"][0] * manifest["shape"][1]
    width = {"uint8": 1, "uint16": 2, "float32": 4}

    def digest(entry: dict) -> str:
        left, found = cells * width[entry["dtype"]], hashlib.blake2b(digest_size=16)
        with open(folder / "skims.bin", "rb") as f:
            f.seek(entry["offset"])
            while left:
                block = f.read(min(left, 1 << 24))
                left -= len(block)
                found.update(block)
            if "codes" in entry:
                f.seek(entry["values_offset"])
                found.update(f.read(4 * entry["distinct"]))
        return found.hexdigest()

    with ThreadPoolExecutor(4) as pool:
        digests = list(pool.map(digest, manifest["matrices"]))
    first: dict = {}
    shared = 0
    for found, entry in zip(digests, manifest["matrices"], strict=True):
        keep = first.setdefault((found, entry["dtype"]), entry)
        if keep is not entry:
            shared += 1
            entry["offset"] = keep["offset"]
            if "values_offset" in keep:
                entry["values_offset"] = keep["values_offset"]
    (folder / "manifest.json").write_text(json.dumps(manifest))
    print(f"{shared} of {len(manifest['matrices'])} matrices share a copy")


def main() -> None:
    work = Path(sys.argv[1]).expanduser().resolve()
    work.mkdir(parents=True, exist_ok=True)
    if not (work / "fullin" / "land_use.parquet").exists():  # the last table that store() makes
        if not (work / "full" / "land_use.parquet").exists() or (work / "download").exists():
            fetch(work)
            (work / "download").rmdir()
        store(work)
    if not (work / "shared").exists():
        share_equal(work)
        (work / "shared").touch()
    print(f"{work} has the data")


if __name__ == "__main__":
    main()
