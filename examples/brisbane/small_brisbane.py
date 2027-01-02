"""Cut a small Brisbane from the whole one, for the app in a browser tab (docs/in-your-browser.md).

    uv run --extra aequilibrae python examples/brisbane/small_brisbane.py OUT.tar.gz [--work FOLDER]

It needs what build.py made. OUT has the inputs of a run and the tables of the survey, and README.md, which credits their sources:

    inputs/   the 2,121 zones joined to the 327 suburbs that they are in (SA2 of the census), the travel times between
              those, and 5,000 of the 1.5 million homes of the region with their people
    survey/   5,000 homes of the travel survey, with their people, tours and trips

There is no model in it: scripts/ui_tab/build.py puts these next to the models of calibrated/. Its tables are CSV, as
Python in a tab reads no Parquet. The same inputs give the same file, byte for byte.
"""

from __future__ import annotations

import argparse
import gzip
import io
import shutil
import tarfile
import tempfile
from pathlib import Path

import geopandas as gpd
import h5py
import numpy as np
import polars as pl
import shapely
import zones

HERE = Path(__file__).resolve().parent
HOMES = 5_000
WRITTEN = 1_798_502_400  # 29 December 2026: what the files say. A zip, which the tab makes of the project, has no date before 1980
WALK_PER_KM = (
    0.7  # what a km on foot costs in utility, about: the walk between two suburbs is mostly that of the near pairs
)
COUNTED = ("schools", "colleges", "shops", "food", "health", "personal", "leisure", "offices", "residents", "jobs", "km2", "all_places")  # fmt: skip
AS_THEY_ARE = ("siblings", "bell", "stop_purposes", "stop_hours")  # shares, which name no zone
ANSWERS = ("households", "persons", "tours", "trips", "joint_tour_participants")
PLACES = ("home_zone_id", "workplace_zone_id", "school_zone_id", "workplace_seen", "school_seen", "origin", "destination", "destination_seen")  # fmt: skip
ABOUT = """# A small Brisbane

The data of the Brisbane example of choicegraph (https://github.com/asiripanich/choicegraph), cut down for its app in a browser tab:
327 suburbs in place of 2,121 zones, and 5,000 homes. `examples/brisbane/small_brisbane.py` made it, so **everything here was changed** from
what its publishers have. The homes of `inputs/` are made up: homes of the survey, repeated until they add up to the census. Those of
`survey/` answered the survey, and have no address nearer than their suburb. Do not use any of it for a forecast or a decision.

| Made from | Publisher | Licence |
| --- | --- | --- |
| South East Queensland Travel Survey, 2017 to 2026: `survey/`, `inputs/households.csv`, `persons.csv` and the four tables of shares | (c) State of Queensland (Department of Transport and Main Roads) | CC BY 4.0 |
| Census of 2021 and its areas, people in 2025: homes, `inputs/zones.csv`, `zones.geojson` | Australian Bureau of Statistics; Queensland Government Statistician's Office; areas from absmapsdata | CC BY 4.0 |
| Jobs by suburb: `inputs/zones.csv` | Brisbane City Council | CC BY 4.0 |
| Timetable: transit times in `inputs/skims.omx` | (c) State of Queensland (Department of Transport and Main Roads), Translink | CC BY 4.0 |
| Roads and paths: times by car, on foot and to a stop in `inputs/skims.omx` | (c) OpenStreetMap contributors, through the Overture Maps Foundation | ODbL 1.0 |
| Schools, shops and other places: counts in `inputs/zones.csv` | Overture Maps Foundation, overturemaps.org | CDLA Permissive 2.0 |

`inputs/skims.omx` is offered under the ODbL 1.0 too. The licences: https://creativecommons.org/licenses/by/4.0/,
https://opendatacommons.org/licenses/odbl/1-0/ and https://cdla.dev/permissive-2-0/
"""


class Joined:
    """Which zones go together, one group for each suburb, numbered from 1 in the order of the census's codes."""

    def __init__(self, zone: pl.DataFrame) -> None:
        self.zone = zone = zone.sort("zone_id")
        codes = zone["sa2"].unique().sort()
        self.of = zone["sa2"].replace_strict(codes, range(1, len(codes) + 1), return_dtype=pl.Int64).to_numpy()
        self.count = len(codes)
        # a zone counts for as much of its suburb's trips as people live there and places are there
        self.weight = 20 + zone["residents"].to_numpy() / 50 + zone["all_places"].to_numpy()
        x, y = zone["x"].to_numpy(), zone["y"].to_numpy()
        self.share = np.zeros((self.count, len(zone)), np.float32)
        self.middle = np.zeros(self.count, int)  # the zone that is nearest to the middle of each suburb
        for i in range(self.count):
            rows = np.flatnonzero(self.of == i + 1)
            part = self.weight[rows] / self.weight[rows].sum()
            self.share[i, rows] = part
            self.middle[i] = rows[np.argmin(np.hypot(x[rows] - part @ x[rows], y[rows] - part @ y[rows]))]

    def zones(self) -> pl.DataFrame:
        mean = lambda c: (pl.col(c) * pl.col("weight")).sum() / pl.col("weight").sum()
        by = self.zone.with_columns(of=pl.Series(self.of), weight=pl.Series(self.weight)).group_by("of")
        table = by.agg(pl.col("sa2", "suburb", "council").first(), pl.col(COUNTED).sum(), mean("x"), mean("y"))
        east, north = zones.POST_OFFICE
        far = ((pl.col("x") - east) ** 2 + (pl.col("y") - north) ** 2).sqrt() / 1000
        return table.sort("of").rename({"of": "zone_id"}).with_columns(km_to_city=far)

    def numbers(self, zone_ids: np.ndarray) -> np.ndarray:
        """The suburb of each of these zones; 0 stays 0, which is none."""
        return np.r_[0, self.of][zone_ids.astype(int)]

    def times(self, name: str, matrix: np.ndarray) -> np.ndarray:
        """A matrix between suburbs. By car it is the mean over the pairs of their zones, and on foot one in which the near
        pairs count most. A ride of the timetable can't be a mean of others, so it is that of the middle zones."""
        if name == "WALK_DIST":
            near = self.share @ np.exp(-WALK_PER_KM * matrix.astype(np.float64)) @ self.share.T
            return -np.log(near) / WALK_PER_KM
        if name.startswith(("CAR_", "WALK_")):
            return self.share @ matrix @ self.share.T
        between = matrix[np.ix_(self.middle, self.middle)]
        return self.numbers(between) if name == "STATION" else between


def skims(source: Path, out: Path, joined: Joined) -> None:
    with h5py.File(source) as f, h5py.File(out, "w") as g:
        g.attrs["OMX_VERSION"], g.attrs["SHAPE"] = np.bytes_(b"0.2"), np.array([joined.count] * 2, np.int32)
        g.create_dataset("lookup/zone_id", data=np.arange(1, joined.count + 1, dtype=np.int32))
        for name in f["data"]:
            matrix = np.round(joined.times(name, f["data"][name][()]), 1).astype(np.float32)
            g.create_dataset(f"data/{name}", data=matrix, compression="gzip", shuffle=True)


def outlines(source: Path, out: Path, joined: Joined) -> None:
    """The suburbs for the map, without the bends of less than 60 metres."""
    shapes = gpd.read_parquet(source).sort_values("zone_id")
    shapes = shapes.assign(zone_id=joined.of).dissolve("zone_id").reset_index()[["zone_id", "geometry"]]
    lines = gpd.GeoSeries(shapely.coverage_simplify(shapes.geometry.to_numpy(), 60), crs=shapes.crs)
    shapes.set_geometry(lines).to_crs(4326).to_file(out, driver="GeoJSON", COORDINATE_PRECISION=4)


def sample(homes: pl.DataFrame, count: int) -> pl.DataFrame:
    return homes.sample(min(count, len(homes)), seed=1).sort("household_id")


def of(rows: pl.DataFrame, others: pl.DataFrame, by: str) -> pl.DataFrame:
    return rows.join(others, on=by, how="semi", maintain_order="left")


def in_suburbs(table: pl.DataFrame, joined: Joined | None) -> pl.DataFrame:
    """The table with suburbs in place of zones, or as it is when none are joined. -1 says that somebody has no such place, and nothing
    that it is not known."""
    if joined is None:
        return table
    to = {zone + 1: int(suburb) for zone, suburb in enumerate(joined.of)} | {-1: -1}
    here = [c for c in PLACES if c in table.columns]
    return table.with_columns(pl.col(here).replace_strict(to, return_dtype=pl.Int64))


def run_inputs(source: Path, out: Path, joined: Joined, homes: int) -> None:
    table = joined.zones()
    table.write_csv(out / "zones.csv")
    table.select("zone_id", "suburb", primary=pl.lit(0), high=pl.lit(0)).write_csv(out / "school_times.csv")
    chosen = sample(pl.read_parquet(source / "households.parquet"), homes)
    in_suburbs(chosen, joined).write_csv(out / "households.csv")
    of(pl.read_parquet(source / "persons.parquet"), chosen, "household_id").write_csv(out / "persons.csv")
    for name in AS_THEY_ARE:
        shutil.copyfile(source / f"{name}.csv", out / f"{name}.csv")


def survey_tables(source: Path, out: Path, joined: Joined | None, homes: int) -> None:
    all_of = {name: pl.read_parquet(source / f"{name}.parquet") for name in ANSWERS}
    part = {"households": sample(all_of["households"].drop("home_sa1", strict=False), homes)}
    part["persons"] = of(all_of["persons"], part["households"], "household_id")
    part["tours"] = of(all_of["tours"], part["persons"], "person_id")
    for name in ("trips", "joint_tour_participants"):
        part[name] = of(all_of[name], part["tours"], "tour_id")
    for name, table in part.items():
        in_suburbs(table, joined).write_csv(out / f"{name}.csv")


def pack(folder: Path, out: Path) -> None:
    """The folder as a file that is the same each time: one date, no owner, names in order."""
    with (
        out.open("wb") as raw,
        gzip.GzipFile("", "wb", mtime=0, fileobj=raw) as packed,
        tarfile.open(fileobj=packed, mode="w") as tar,
    ):
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            body, about = path.read_bytes(), tarfile.TarInfo(path.relative_to(folder).as_posix())
            about.size, about.mtime = len(body), WRITTEN
            tar.addfile(about, io.BytesIO(body))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.partition("\n")[0])
    ap.add_argument("out", type=Path, help="the file to write, such as brisbane-small.tar.gz")
    ap.add_argument("--work", type=Path, default=HERE / "work", help="the folder that build.py worked in")
    args = ap.parse_args()
    source = HERE / "project/inputs"
    joined = Joined(pl.read_parquet(source / "zones.parquet"))
    with tempfile.TemporaryDirectory(prefix="small-brisbane-") as name:
        folder = Path(name)
        for part in ("inputs", "survey"):
            (folder / part).mkdir()
        (folder / "README.md").write_text(ABOUT, encoding="utf-8")
        run_inputs(source, folder / "inputs", joined, HOMES)
        skims(source / "skims.omx", folder / "inputs/skims.omx", joined)
        outlines(args.work / "network/outlines.parquet", folder / "inputs/zones.geojson", joined)
        survey_tables(HERE / "survey/inputs", folder / "survey", joined, HOMES)
        pack(folder, args.out)
    print(f"{args.out}: {joined.count} suburbs, {args.out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
