"""Input adapter: ActivitySim's prototype_mtc input files into the world.

Does what ActivitySim's input_table_list in settings.yaml does: reads the three
CSV files, renames and keeps the same columns, and loads the skims. It also reads
the alternatives tables that project.yaml names (tour_departure_and_duration_alternatives.csv,
vehicle_type_data.csv and others), kept with the specs in packages/activitysim/models. Zones keep
their TAZ numbers (1..25), which is how the skims are numbered too.
"""

from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.skimstore import SkimStore, convert_omx

LAND_USE = {"TAZ": "zone_id", "COUNTY": "county_id"}
HOUSEHOLDS = {
    "HHID": "household_id",
    "PERSONS": "hhsize",
    "workers": "num_workers",
    "VEHICL": "auto_ownership_input",
    "TAZ": "home_zone",
}
PERSONS = {"PERID": "person_id", "pstudent": "pstudent_input"}  # pstudent is corrected in entities.yaml


def build(
    world,
    year,
    *,
    data_dir,
    skim_store,
    vehicle_types,
    tdd_alts,
    nmtf_alts,
    escort_alts,
    jtfc_alts,
    households=None,
    **_,
):
    root = Path(__file__).resolve().parent  # paths in project.yaml are relative to the project
    data = (root / data_dir).resolve()
    decl = world.decl

    def keep(entity, df):  # declared columns the inputs lack (cdap_activity) start empty
        e = decl.entities[entity]
        return df.select([c for c in df.columns if c in e.columns]).with_columns(
            pl.lit(None).alias(a) for a in e.attrs if a not in df.columns
        )

    store = root / skim_store
    if not (store / "manifest.json").exists():
        convert_omx(data / "skims.omx", store)
    world.use_skims(SkimStore(store), "zones")

    lu = pl.read_csv(data / "land_use.csv").rename(LAND_USE)
    world.add("zones", keep("zones", lu), year)

    hh = pl.read_csv(data / "households.csv").rename(HOUSEHOLDS)
    if households:
        hh = hh.sort("household_id").head(int(households))
    # a standard normal draw per household for its value of time (annotate_households.csv
    # draws a lognormal; entities.yaml turns this draw into hh_value_of_time)
    u1, u2 = world.draw("vot_a", hh["household_id"]), world.draw("vot_b", hh["household_id"])
    hh = hh.with_columns(vot_draw=pl.Series(np.sqrt(-2 * np.log(u1)) * np.cos(2 * np.pi * u2)))
    world.add("households", keep("households", hh), year)
    world.link("households.home_zone", hh["household_id"], hh["home_zone"], year)

    per = pl.read_csv(data / "persons.csv").rename(PERSONS)
    per = per.filter(pl.col("household_id").is_in(hh["household_id"].implode()))
    world.add("persons", keep("persons", per), year)
    world.link("persons.household", per["person_id"], per["household_id"], year)

    # vehicle_type_choice's alternatives, one row each, numbered in file order
    vt = pl.read_csv(root / vehicle_types).with_row_index("vehicle_type_id")
    world.add("vehicle_types", keep("vehicle_types", vt.with_columns(pl.col("vehicle_type_id").cast(pl.Int64))), year)

    # tour scheduling's start-end alternatives, numbered from 0 in file order (ActivitySim's tdd)
    tdd = pl.read_csv(root / tdd_alts).with_row_index("tdd").with_columns(pl.col("tdd").cast(pl.Int64))
    world.add("tdd_alts", keep("tdd_alts", tdd), year)

    # non-mandatory tour frequency's alternatives: tour counts by type, numbered from 0 in file order
    nm = pl.read_csv(root / nmtf_alts).with_row_index("alt").with_columns(pl.col("alt").cast(pl.Int64))
    world.add("nmtf_alts", keep("nmtf_alts", nm), year)

    # school escorting's alternatives, keyed by the file's Alt (1 is no escorting)
    ea = pl.read_csv(root / escort_alts).rename({"Alt": "alt"}).with_columns(pl.col("alt").cast(pl.Int64))
    world.add("escort_alts", keep("escort_alts", ea), year)

    # joint tour frequency with composition's alternatives, keyed by the file's alt (from 1)
    jt = pl.read_csv(root / jtfc_alts).with_columns(pl.col("alt").cast(pl.Int64))
    world.add("jtfc_alts", keep("jtfc_alts", jt), year)
