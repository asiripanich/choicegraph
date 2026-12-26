"""The public files the example is made from, each held to the one it was made with.

`sources.csv` has every file's address, licence and checksum. A file that is not the same any more stops the build, which says
which one it is: a model from other data is another model. Two publishers do not keep their old files. Translink puts each new
timetable at the same address, and Overture deletes a release after about two months. The list has the address of a `copy` of
their files, which comes first."""

from __future__ import annotations

import csv
import hashlib
import os
import shutil
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.fs as fs
import pyarrow.parquet as pq

LIST = Path(__file__).resolve().parent / "sources.csv"
RELEASE = "2026-12-16.0"  # of Overture Maps, whose streets are OpenStreetMap's
WEST, SOUTH, EAST, NORTH = 152.3, -28.3, 153.6, -26.1
COLUMNS = {
    "segment": [
        "id",
        "subtype",
        "class",
        "subclass",
        "connectors",
        "speed_limits",
        "access_restrictions",
        "bbox",
        "geometry",
    ],
    "place": ["id", "taxonomy", "confidence", "bbox", "operating_status"],
}


def checksum(path: Path) -> str:
    """The SHA-256 of a file; of a cut of Overture's, that of its sorted ids, as the file itself differs with the writer."""
    if path.suffix == ".parquet":
        ids = sorted(pq.read_table(path, columns=["id"])["id"].to_pylist())
        return hashlib.sha256("\n".join(ids).encode()).hexdigest()
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def overture(theme: str, kind: str, out: Path) -> None:
    """The region cut out of a layer of Overture Maps, reading only the parts of its files that touch it."""
    s3 = fs.S3FileSystem(anonymous=True, region="us-west-2", proxy_options=os.environ.get("HTTPS_PROXY"))
    folder = f"overturemaps-us-west-2/release/{RELEASE}/theme={theme}/type={kind}"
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
        return t.filter(pc.and_(across, pc.and_(pc.less(side["ymin"], NORTH), pc.greater(side["ymax"], SOUTH))))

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
    else:
        shutil.copyfile(address, part)
    part.replace(out)


def get(folder: Path, copies: str | None = None, new: tuple[str, ...] = ()) -> dict[str, list[Path]]:
    """Every file of `sources.csv` in `folder`, downloaded where it is not there, and checked. `new`: files to take as they are today."""
    folder.mkdir(parents=True, exist_ok=True)
    rows, wrong = list(csv.DictReader(LIST.open(encoding="utf-8"))), []
    for row in rows:
        path, name = folder / row["file"], row["file"]
        ours = [f"{copies.rstrip('/')}/{name}"] if copies else []
        tries = [a for a in (*([] if name in new else [*ours, row["copy"]]), row["address"]) if a]
        why = ""
        while not path.exists() or (
            name not in new
            and (why := "it is not the file the example was made with")
            and checksum(path) != row["sha256"]
        ):
            if not tries:
                wrong.append(f"  {name}: {why}\n    {row['address']}")
                break
            address = tries.pop(0)
            print(f"{name}: from {address.split('/dataset/')[0]}", flush=True)
            try:
                fetch(address, path)
            except (OSError, urllib.error.URLError) as e:
                why = f"could not be fetched ({e})"
    if wrong:
        raise SystemExit(
            "The sources have changed since the example was made:\n" + "\n".join(wrong) + "\n"
            "Put the old file in the data folder or give a folder that has it by --copies. To go on with today's file, name it by\n"
            "--new FILE: every table and estimate that comes from it will then differ from the example's."
        )
    return {
        what: [folder / r["file"] for r in rows if r["what"] == what] for what in dict.fromkeys(r["what"] for r in rows)
    }
