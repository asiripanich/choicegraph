"""Input adapter: SANDAG ABM3's input files into the world.

Does what ActivitySim's input_table_list in SANDAG's settings.yaml does: reads the
three CSV files and renames and keeps the same columns. A zone here is one of SANDAG's
small zones (MAZs), under its own number; its large zone (TAZ) is a column.

SANDAG's road and transit skims are between large zones, and its walk and bike values
between pairs of small zones near each other. write_skim_store puts both in one skim
store between small zones, by ActivitySim's rule for two zone systems: the pair's own
value where there is one, else the value between the pair's large zones, else 0 when the
large zones have no skim of that name. The store grows with the square of the number of
small zones: fine for the sample's 874, not for the region's 24,333.
"""

from __future__ import annotations

from fnmatch import fnmatch
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.extensions.activitysim.inputs import read_alternatives

HOUSEHOLDS = {
    "hhid": "household_id",
    "persons": "hhsize",
    "hworkers": "num_workers",
    "veh": "auto_ownership_input",
    "mgra": "home_zone",
    "hinc": "income",
    "hht": "HHT",
}
PERSONS = {"hhid": "household_id", "perid": "person_id", "pnum": "PNUM", "pstudent": "pstudent_input"}


def build(
    world, year, *, data_dir, skim_store, zone_skims, ignore_skims, pair_skims, alternatives, households=None, **_
):
    root = Path(__file__).resolve().parent  # paths in project.yaml are relative to the project
    data = (root / data_dir).resolve()
    decl = world.decl

    def keep(entity, df):  # declared columns the inputs lack (a model's choices) start empty
        e = decl.entities[entity]
        return df.select([c for c in df.columns if c in e.columns]).with_columns(
            pl.lit(None).alias(a) for a in e.attrs if a not in df.columns
        )

    lu = pl.read_csv(data / "land_use.csv", infer_schema_length=None).rename({"MAZ": "zone_id"})
    world.add("zones", keep("zones", lu), year)

    store = root / skim_store
    if not (store / "manifest.json").exists():
        write_skim_store(
            store,
            lu["zone_id"].to_numpy(),
            lu["TAZ"].to_numpy(),
            sorted(p for pattern in zone_skims for p in data.glob(pattern)),
            {data / name: skims for name, skims in pair_skims.items()},
            ignore=ignore_skims,
        )

    hh = pl.read_csv(data / "households.csv", infer_schema_length=None).rename(HOUSEHOLDS)
    if isinstance(households, str) and not households.isdigit():
        path = root / households
        ids = pl.read_parquet(path) if path.suffix == ".parquet" else pl.read_csv(path)
        hh = hh.filter(pl.col("household_id").is_in(ids["household_id"].implode()))
    elif households:
        hh = hh.sort("household_id").head(int(households))
    # annotate_households.csv gives a household an e-bike with one uniform draw
    hh = hh.with_columns(ebike_draw=pl.Series(world.draw("ebike", hh["household_id"])))
    world.add("households", keep("households", hh), year)
    world.link("households.home_zone", hh["household_id"], hh["home_zone"], year)

    per = pl.read_csv(data / "persons.csv", infer_schema_length=None).rename(PERSONS)
    per = per.filter(pl.col("household_id").is_in(hh["household_id"].implode()))
    # annotate_persons.csv draws two lognormal time factors; entities.yaml makes them from
    # these standard normal draws
    per = per.with_columns(
        time_factor_work_draw=_normal(world, "time_factor_work", per["person_id"]),
        time_factor_nonwork_draw=_normal(world, "time_factor_nonwork", per["person_id"]),
        naics_code=pl.col("naics2_original_code").replace({"3M": "3000", "4M": "4000", "MIL": "9000"}).cast(pl.Int64),
    )
    world.add("persons", keep("persons", per), year)
    world.link("persons.household", per["person_id"], per["household_id"], year)

    read_alternatives(world, year, root, alternatives)


def _normal(world, name: str, keys) -> pl.Series:
    u1, u2 = world.draw(f"{name}_a", keys), world.draw(f"{name}_b", keys)
    return pl.Series(np.sqrt(-2 * np.log(u1)) * np.cos(2 * np.pi * u2))


def write_skim_store(
    folder: Path, zones, large_zones, omx: list[Path], pairs: dict[Path, list[str]], ignore=()
) -> Path:
    """A skim store between small zones. large_zones is each small zone's large zone, omx the
    skims between large zones, and pairs the skims (columns) of each file with a row per pair
    of small zones (OMAZ, DMAZ). Holds one matrix at a time."""
    import h5py

    from choicegraph.data import DataError
    from choicegraph.skimstore import SkimStoreWriter

    zones, large_zones = np.asarray(zones), np.asarray(large_zones)

    def positions(ids, wanted, what):  # where each wanted zone is in ids
        sort = np.argsort(ids)
        at = sort[np.minimum(np.searchsorted(ids, wanted, sorter=sort), len(ids) - 1)]
        if (bad := ids[at] != wanted).any():
            raise DataError(f"{what}: no zone {np.unique(wanted[bad])[:5].tolist()}")
        return at

    laid_over = {}  # skim -> (origin, destination, value) of its pairs
    for path, names in pairs.items():
        df = pl.read_csv(path, columns=["OMAZ", "DMAZ", *names])
        df = df.filter(pl.col("OMAZ").is_in(zones.tolist()) & pl.col("DMAZ").is_in(zones.tolist()))
        o, d = (positions(zones, df[c].to_numpy(), path.name) for c in ("OMAZ", "DMAZ"))
        laid_over |= {n: (o, d, df[n].to_numpy()) for n in names}

    with SkimStoreWriter(folder, zones, source={"omx": [p.name for p in omx], "pairs": [p.name for p in pairs]}) as w:
        for path in omx:
            with h5py.File(path, "r") as f:
                ids = np.asarray(next(iter(f["lookup"].values())))
                at = positions(ids, large_zones, path.name)
                for key in f["data"]:
                    if any(fnmatch(key, pattern) for pattern in ignore):
                        continue
                    name, _, period = key.partition("__")
                    values = f["data"][key][:][np.ix_(at, at)]
                    if name in laid_over and not period:
                        o, d, v = laid_over.pop(name)
                        values[o, d] = v
                    w.add(name, period or None, values, source=key)
        for name, (o, d, v) in laid_over.items():  # no such skim between large zones
            values = np.zeros(w.shape, np.float32)
            values[o, d] = v
            w.add(name, None, values)
    return folder
