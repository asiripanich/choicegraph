"""The public files the example is made from, each compared with the one it was made with.

`sources.csv` has every file's address, licence and checksum. The files come from their publishers. Two of these do not keep old
ones: Translink puts a new timetable at the same address every day, and Overture deletes a release after about two months. The build
then goes on with the newest, and says which files are other ones, as a model from other data is a little different."""

from __future__ import annotations

import csv
import hashlib
import os
import shutil
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.fs as fs
import pyarrow.parquet as pq

LIST = Path(__file__).resolve().parent / "sources.csv"
RELEASE = "2026-12-16.0"  # of Overture Maps, whose streets are OpenStreetMap's; the newest, when this one is gone
WEST, SOUTH, EAST, NORTH = 152.3, -28.3, 153.6, -26.1
COLUMNS = {
    "segment": [
        "id",
        "subtype",
        "class",
        "subclass",
        "names",
        "connectors",
        "speed_limits",
        "access_restrictions",
        "bbox",
        "geometry",
    ],
    "infrastructure": ["id", "class", "bbox"],  # the traffic lights alone
    "place": ["id", "taxonomy", "confidence", "bbox", "operating_status"],
}


KINDS = {
    "roads": "segment",
    "lights": "infrastructure",
    "places": "place",
}  # of Overture's layers, by `what` of sources.csv


def checksum(path: Path) -> str:
    """The SHA-256 of a file; of a cut of Overture's, that of its sorted ids, as the file itself differs with the writer."""
    if path.suffix == ".parquet":
        ids = sorted(pq.read_table(path, columns=["id"])["id"].to_pylist())
        return hashlib.sha256("\n".join(ids).encode()).hexdigest()
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def usable(path: Path, what: str) -> bool:
    """Whether the file is there, and has the columns that the build reads if it is a cut of Overture's: an earlier build may have left
    some out."""
    if path.suffix != ".parquet" or not path.exists():
        return path.exists()
    return set(COLUMNS[KINDS[what]]) <= set(pq.read_schema(path).names)


def overture(theme: str, kind: str, out: Path) -> None:
    """The region cut out of a layer of Overture Maps, reading only the parts of its files that touch it."""
    s3 = fs.S3FileSystem(anonymous=True, region="us-west-2", proxy_options=os.environ.get("HTTPS_PROXY"))
    there = sorted(f.base_name for f in s3.get_file_info(fs.FileSelector("overturemaps-us-west-2/release")))
    release = RELEASE if RELEASE in there else there[-1]
    folder = f"overturemaps-us-west-2/release/{release}/theme={theme}/type={kind}"
    files = [f.path for f in s3.get_file_info(fs.FileSelector(folder)) if f.is_file]

    def parts(path: str) -> list[tuple[str, int]]:
        meta = pq.ParquetFile(path, filesystem=s3).metadata
        at = {meta.schema.column(i).path: i for i in range(len(meta.schema))}

        def touches(g: int) -> bool:
            low, high = ({k: getattr(meta.row_group(g).column(at[f"bbox.{k}"]).statistics, m) for k in ("xmin", "xmax", "ymin", "ymax")}
                         for m in ("min", "max"))  # fmt: skip
            return low["xmin"] <= EAST and high["xmax"] >= WEST and low["ymin"] <= NORTH and high["ymax"] >= SOUTH

        return [(path, g) for g in range(meta.num_row_groups) if touches(g)]

    def read(part: tuple[str, int]) -> pa.Table:
        t = pq.ParquetFile(part[0], filesystem=s3).read_row_group(part[1], columns=COLUMNS[kind])
        side = {k: pc.struct_field(t["bbox"], k) for k in ("xmin", "xmax", "ymin", "ymax")}
        across = pc.and_(pc.less(side["xmin"], EAST), pc.greater(side["xmax"], WEST))
        t = t.filter(pc.and_(across, pc.and_(pc.less(side["ymin"], NORTH), pc.greater(side["ymax"], SOUTH))))
        return t.filter(pc.equal(t["class"], "traffic_signals")) if kind == "infrastructure" else t

    with ThreadPoolExecutor(12) as pool:
        table = pa.concat_tables(pool.map(read, [p for found in pool.map(parts, files) for p in found]))
    pq.write_table(table.sort_by("id"), out)


def fetch(address: str, out: Path) -> None:
    """A file from a web address, a folder, or Overture's bucket, written whole or not at all."""
    part = out.with_name(out.name + ".part")
    if address.startswith("overture:"):
        overture(*address.removeprefix("overture:").split("/"), part)
    elif address.startswith("https://"):
        # some publishers turn a request away that does not say what program it comes from
        ask = urllib.request.Request(address, headers={"User-Agent": "choicegraph-example"})
        with urllib.request.urlopen(ask, timeout=60) as r, part.open("wb") as f:
            shutil.copyfileobj(r, f)
            if r.length:
                raise OSError(f"{r.length:,} bytes short")
    else:
        shutil.copyfile(address, part)
    part.replace(out)


def get(folder: Path, copies: str | None = None) -> tuple[dict[str, list[Path]], list[str]]:
    """Every file of `sources.csv` in `folder`, downloaded where it is not there, and the names of those that are not the files the
    example was made with. `copies`: a folder or web address to look in before the publisher's."""
    folder.mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(LIST.open(encoding="utf-8")))
    files: dict[str, list[Path]] = {}
    missing, others = [], []
    for row in rows:
        path, name = folder / row["file"], row["file"]
        files.setdefault(row["what"], []).append(path)
        there = lambda path=path, what=row["what"]: usable(path, what)
        same = there() and checksum(path) == row["sha256"]
        for address in [*([f"{copies.rstrip('/')}/{name}"] if copies else []), row["address"]]:
            if same or (there() and address == row["address"]):
                break  # a file that is there stays, unless `copies` has the right one
            print(f"{name}: from {address.split('/dataset/')[0]}", flush=True)
            try:
                fetch(address, path)
                same, why = there() and checksum(path) == row["sha256"], ""
            except OSError as e:
                why = str(e)
        if not path.exists():
            missing.append(f"  {name}: {why}\n    {row['address']}")
        elif not same:
            others.append(name)
    if missing:
        raise SystemExit(
            "These files could not be fetched:\n" + "\n".join(missing) + "\n"
            "Put them in the data folder yourself, or give a folder that has them by --copies."
        )
    return files, others


def warning(others: list[str]) -> str:
    """What to know when some of the files are not those of the example."""
    return (
        f"WARNING: {', '.join(others)}: not the same as when the example was made, most likely newer. "
        "Travel times and all that comes from them will differ a little from the numbers in the repository and the docs."
    )
