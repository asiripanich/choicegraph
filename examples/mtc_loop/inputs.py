"""Input adapter: ActivitySim's prototype_mtc input files into the world.

Does what ActivitySim's input_table_list in settings.yaml does: reads the three
CSV files and renames and keeps the same columns. The skims come from skims: in
project.yaml. The alternatives files
that project.yaml lists under alternatives (kept with the specs in packages/activitysim/models)
go into their tables through the extension's read_alternatives. Zones keep
their TAZ numbers (1..25), which is how the skims are numbered too.
"""

from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.extensions.activitysim.inputs import read_alternatives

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
    alternatives,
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

    lu = pl.read_csv(data / "land_use.csv").rename(LAND_USE)
    world.add("zones", keep("zones", lu), year)

    hh = pl.read_csv(data / "households.csv").rename(HOUSEHOLDS)
    hh = world.sample("households", hh, households)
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

    read_alternatives(world, year, root, alternatives)


_build = build


def build(world, year, *, links, data_dir, **options):
    from choicegraph.extensions.aequilibrae import read_links

    _build(world, year, data_dir=data_dir, **options)
    # the network numbers its zone centroids 1 to 1,475; the example's 25 zones are the first 25
    read_links(world, year, links, zones=world.skims_for(year).zone_ids.tolist(), centroids=(1, 1475))
