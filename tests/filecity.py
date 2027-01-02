"""The travel package of the test city with its data in files, and a project that extends it, for the tests of the Data page."""

from pathlib import Path

import polars as pl

from choicegraph.core.project import Project
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.skimstore import SkimStoreWriter
from surveydata import make_city, tables_of

PROJECT = """name: city
seed: 42
run: [travel]
skims: base
inputs:
  zones: {file: zones, rename: {TAZ: zone_id}}
  households: {file: households, rename: {HHID: hh_id, INC: income, VEHICL: cars, TAZ: home_zone}}
  persons: persons
"""
SURVEY = {"hh_id": "hhno", "income": "hh_income", "cars": "autos", "home_zone": "home_taz"}  # ours -> another survey's


def make(root: Path, households: int = 200) -> Path:
    """`root/city`, whose files are in its inputs/, and `root/mine`, which extends it and has only the skims and a household
    file with other column names: my_households.csv."""
    city, mine = make_city(root / "city", households), root / "mine"
    made = Project(ProjectDecl.load(city))
    tables, skims = tables_of(made, "zones", "households", "persons"), made.world.skim_catalog.current()
    for folder in (city, mine):
        (folder / "inputs").mkdir(parents=True)
        with SkimStoreWriter(folder / "inputs/base", skims.zone_ids) as store:
            for name in sorted(skims.names()):
                for period in skims.periods():
                    store.add(name, period, skims.matrix(name, period))
    (city / "project.yaml").write_text(PROJECT, encoding="utf-8")
    zones, homes = tables["zones"].drop("weight"), tables["households"].drop("weight")
    zones.rename({"zone_id": "TAZ"}).write_csv(city / "inputs/zones.csv")
    theirs = homes.rename({"hh_id": "HHID", "income": "INC", "cars": "VEHICL", "home_zone": "TAZ"})
    theirs.write_csv(city / "inputs/households.csv")
    tables["persons"].drop("weight").write_csv(city / "inputs/persons.csv")
    for name in ("zones", "persons"):
        (mine / f"inputs/{name}.csv").write_bytes((city / f"inputs/{name}.csv").read_bytes())
    homes.with_columns(pl.lit("x").alias("note")).rename(SURVEY).write_csv(mine / "inputs/my_households.csv")
    (mine / "project.yaml").write_text("name: mine\nextends: ../city\n", encoding="utf-8")
    return mine
