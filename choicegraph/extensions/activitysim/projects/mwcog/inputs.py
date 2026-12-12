"""Input adapter: ActivitySim's prototype_mwcog input files into the world.

Does what input_table_list in MWCOG's settings.yaml does: reads the land use,
household and person CSV files, renames the same columns, and loads the skims.
Zones keep their TAZ numbers, which is how skims.omx numbers them and how
ActivitySim writes zone ids in its output tables.
"""
from pathlib import Path

import polars as pl

from choicegraph.skimstore import SkimStore, convert_omx

HOUSEHOLDS = {"NP": "hhsize", "VEH": "auto_ownership_input", "TAZ": "home_zone", "hhincadj": "income"}
PERSONS = {"AGEP": "age"}


def build(world, year, *, data_dir, skim_store, households=None, workplaces=None, **_):
    root = Path(__file__).resolve().parent         # paths in project.yaml are relative to the project
    data = (root / data_dir).resolve()
    decl = world.decl

    def keep(entity, df):
        return df.select([c for c in df.columns if c in decl.entities[entity].columns])

    store = root / skim_store
    if not (store / "manifest.json").exists():
        convert_omx(data / "skims.omx", store)
    world.use_skims(SkimStore(store), "zones")

    lu = pl.read_csv(data / "LU_taz3722_rnd91a_2018_adj_enrollment.csv").rename({"TAZ": "zone_id"})
    world.add("zones", keep("zones", lu), year)

    hh = pl.read_csv(data / "combined_synthetic_hh_2018.csv").rename(HOUSEHOLDS)
    if households:
        hh = hh.sort("household_id").head(int(households))
    world.add("households", keep("households", hh), year)
    world.link("households.home_zone", hh["household_id"], hh["home_zone"], year)

    per = pl.read_csv(data / "combined_synthetic_per_2018.csv", infer_schema_length=None).rename(PERSONS)
    per = per.filter(pl.col("household_id").is_in(hh["household_id"].implode()))
    if workplaces:
        path = (root / workplaces).resolve()
        work = pl.read_parquet(path) if path.suffix == ".parquet" else pl.read_csv(path, infer_schema_length=None)
        work = work.select("person_id", "workplace_zone_id", "workplace_location_logsum")
        work = work.with_columns(work_zone=pl.when(pl.col("workplace_zone_id") >= 0)
                                 .then(pl.col("workplace_zone_id")))          # -1: no work place
        per = per.join(work.drop("workplace_zone_id"), on="person_id", how="left")
    else:
        per = per.with_columns(work_zone=pl.lit(None, pl.Int64), workplace_location_logsum=pl.lit(None, pl.Float64))
    world.add("persons", keep("persons", per), year)
    world.link("persons.household", per["person_id"], per["household_id"], year)
    w = per.filter(pl.col("work_zone").is_not_null())
    world.link("persons.work_zone", w["person_id"], w["work_zone"], year)
