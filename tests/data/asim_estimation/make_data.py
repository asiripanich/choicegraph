"""Cut the test survey from what examples/mtc/estimate/build.py downloads: ActivitySim's estimation example.

    python examples/mtc/estimate/build.py WORK
    python tests/data/asim_estimation/make_data.py WORK

Keeps the households, people, zones and columns that the models of car ownership and free parking read. What those models take
from the travel times (ActivitySim's skims, 40 MB) is worked out here and kept as columns: how well each zone reaches shops,
and the time a household's workers save by car. Also the estimates that ActivitySim's own tests hold its estimation tool
to. Writes beside this script. See README.md.
"""

import io
import sys
import tarfile
import tempfile
from pathlib import Path

import polars as pl

from choicegraph import Project
from choicegraph.core.settings.project_settings import ProjectDecl

OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(OUT.parents[2] / "examples" / "mtc" / "estimate"))
from build import COMMIT

HOUSEHOLDS = ["household_id", "home_zone_id", "income", "hhsize", "HHT", "auto_ownership", "num_workers"]
PERSONS = ["person_id", "household_id", "age", "PNUM", "sex", "pemploy", "pstudent", "ptype", "school_zone_id"]
PERSONS += ["workplace_zone_id", "free_parking_at_work"]
SHOPS = ["auPkRetail", "auOpRetail", "trPkRetail", "trOpRetail", "nmRetail"]
SAVED = "hh_work_auto_savings_ratio"
PUBLISHED = f"activitysim-{COMMIT}/activitysim/estimation/test/test_larch_estimation/test_simple_simulate_%s_BHHH_.csv"


def main(work: Path) -> None:
    inputs = work / "survey" / "inputs"
    with tempfile.TemporaryDirectory() as folder:
        survey = Project(ProjectDecl.load(work / "survey"), run_dir=folder)
        survey.simulate()  # its one step: accessibility
        zones = survey.view("zones", derived=set()).select(pl.col("zone_id").alias("ZONE"), *SHOPS)
        saved = survey.view("households", derived={SAVED}).select("household_id", SAVED)
    households = pl.read_csv(inputs / "households.csv").select(HOUSEHOLDS)
    tables = {
        "households": households.join(saved, on="household_id", maintain_order="left"),
        "persons": pl.read_csv(inputs / "persons.csv").select(PERSONS),
        "land_use": pl.read_csv(inputs / "land_use.csv").join(zones, on="ZONE", maintain_order="left"),
    }
    for name, table in tables.items():
        table.write_parquet(OUT / f"{name}.parquet", compression_level=19)
    found = []
    with tarfile.open(work / "cache" / COMMIT) as tar:
        for model in ("auto_ownership", "free_parking"):
            file = tar.extractfile(PUBLISHED % model)
            assert file is not None
            df = pl.read_csv(io.BytesIO(file.read()))
            moved = df.filter(pl.col("value") != pl.col("initvalue"))  # the others were held, or change no one's choice
            found.append(moved.select(pl.lit(model).alias("model"), coefficient="param_name", value="value"))
    pl.concat(found).write_csv(OUT / "published.csv")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
