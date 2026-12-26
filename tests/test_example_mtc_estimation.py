"""examples/mtc_estimation: the adapters that make ActivitySim's survey files what the models read, and the fit of the models
of car ownership and free parking beside the estimates that ActivitySim publishes. The survey of that fit is checked in
(tests/data/asim_estimation); the download is never part of a test (the example's README has the commands)."""

import math
import shutil
from pathlib import Path

import h5py
import numpy as np
import polars as pl
import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core.world.inputs import adapter
from mtcdata import DATA, asim_configs

SAVED = "hh_work_auto_savings_ratio"
SHOPS = "entities: {zones: {key: zone_id, attrs: [auPkRetail, auOpRetail, trPkRetail, trOpRetail, nmRetail]}}\n"
SURVEY = Path(__file__).resolve().parents[1] / "examples" / "mtc_estimation" / "survey"


def _adapter(name: str):
    return adapter([SURVEY], f"adapters.py:{name}")


def test_the_draw_behind_the_value_of_time_is_the_one_activitysim_makes() -> None:
    df = _adapter("households")(
        None, pl.DataFrame({"household_id": [125886, 841891, 990869], "auto_ownership": [0, 1, 2]})
    )
    made = [
        m * 0.684 * math.exp(0.85 * z) for m, z in zip((6.01, 8.81, 8.81), df["hh_value_of_time_draw"], strict=True)
    ]
    assert made == pytest.approx([4.852066, 9.008306, 14.893171], abs=1e-6)  # hh_value_of_time of an ActivitySim run
    assert df["auto_ownership_input"].to_list() == [0, 1, 2]


def test_no_school_is_a_blank_zone() -> None:
    df = _adapter("persons")(None, pl.DataFrame({"school_zone_id": [-1, 12], "workplace_zone_id": [7, -1]}))
    assert df.rows() == [(None, 7), (12, None)]


def test_tours_have_their_length_their_party_and_their_number(tmp_path) -> None:
    pl.DataFrame({"tour_id": [2, 2, 2], "person_id": [1, 2, 3]}).write_csv(tmp_path / "joint_tour_participants.csv")
    tours = {
        "tour_id": [1, 2, 3, 4],
        "person_id": [7, 1, 7, 7],
        "parent_tour_id": [None, None, None, 1],
        "tour_type": ["shopping", "eatout", "escort", "eat"],
        "tour_category": ["non_mandatory", "joint", "non_mandatory", "atwork"],
        "start": [8, 10, 18, 12],
        "end": [17, 10, 19, 13],
    }
    df = _adapter("tours")(None, pl.DataFrame(tours), tmp_path)
    assert df.select("duration", "number_of_participants").rows() == [(9, 1), (0, 3), (1, 1), (1, 1)]
    # escorting is made before shopping, whatever the tours' own numbers
    assert df["tour_num"].to_list() == [2, 1, 1, 1] and df["tour_count"].to_list() == [2, 1, 2, 1]
    assert df["tour_type_num"].to_list() == [1, 1, 1, 1] and df["tour_type_count"].to_list() == [1, 1, 1, 1]


def test_trips_are_counted_for_each_direction_of_a_tour() -> None:
    df = _adapter("trips")(None, pl.DataFrame({"tour_id": [1, 1, 1, 2], "outbound": [True, False, False, True]}))
    assert df["trip_count"].to_list() == [1, 2, 2, 1]


def test_the_survey_names_every_adapter_it_has() -> None:
    inputs = yaml.safe_load((SURVEY / "project.yaml").read_text())["inputs"]
    named = {entry["python"] for entry in inputs.values() if "python" in entry}
    assert named == {f"adapters.py:{name}" for name in ("households", "persons", "tours", "trips")}


@pytest.mark.slow
def test_the_estimates_are_those_that_activitysim_publishes(tmp_path, capsys) -> None:
    """2,000 households and 2,582 workers, from an import of ActivitySim's configs to estimates.csv."""
    project, survey, data = tmp_path / "project", tmp_path / "survey", DATA / "asim_estimation"
    assert main(["import", "activitysim", str(asim_configs("prototype_mtc")), str(project)]) == 0
    # what the two models take from the travel times is in the survey's tables, and the skims file is all 0
    entities = project / "packages" / "activitysim" / "entities.yaml"
    columns = yaml.safe_load(entities.read_text(encoding="utf-8"))
    del columns["entities"]["households"]["derived"][SAVED]
    columns["entities"]["households"]["attrs"][SAVED] = None
    entities.write_text(yaml.safe_dump(columns, sort_keys=False), encoding="utf-8")
    shutil.copytree(SURVEY, survey, ignore=shutil.ignore_patterns("__pycache__", "packages"))
    settings = yaml.safe_load((survey / "project.yaml").read_text(encoding="utf-8"))
    del settings["skims"]
    settings["inputs"] = {t: settings["inputs"][t] for t in ("zones", "households", "persons")}  # they read no tour
    (survey / "project.yaml").write_text(yaml.safe_dump(settings, sort_keys=False), encoding="utf-8")
    (survey / "packages" / "activitysim").mkdir(parents=True)
    (survey / "packages" / "activitysim" / "entities.yaml").write_text(SHOPS, encoding="utf-8")
    (survey / "inputs").mkdir()
    for table in ("households", "persons", "land_use"):
        pl.read_parquet(data / f"{table}.parquet").write_csv(survey / "inputs" / f"{table}.csv")
    with h5py.File(survey / "inputs" / "skims.omx", "w") as omx:
        omx.attrs["OMX_VERSION"] = np.bytes_("0.2")
        omx.attrs["SHAPE"] = np.array([190, 190], dtype=np.int32)
        omx.create_group("data").create_dataset("DIST", data=np.zeros((190, 190), np.float32))
    folder = project / "estimations" / "cars"
    folder.mkdir(parents=True)
    observed = "auto_ownership: {observed: households.auto_ownership}\n  free_parking: {observed: persons.free_parking_at_work}"
    (folder / "estimation.yaml").write_text(f"survey: ../../../survey\nmodels:\n  {observed}\n", encoding="utf-8")
    assert main(["estimate", "cars", str(project)]) == 0, capsys.readouterr().out

    ours = pl.read_csv(project / "runs/cars/estimation/estimates.csv", infer_schema_length=None)
    both = ours.join(pl.read_csv(data / "published.csv"), on=["model", "coefficient"], suffix="_theirs")
    value, theirs, error = (
        dict(both.select("coefficient", c).iter_rows()) for c in ("value", "value_theirs", "standard_error")
    )
    fitted = [c for c, status in both.select("coefficient", "status").iter_rows() if status == "fitted"]
    # All live in San Francisco, and no household with one driver has four cars: only sums of these constants count. We hold
    # one of each sum, where ActivitySim lets them run off against each other (one is 568).
    town = {n: f"coef_cars{n}_asc_san_francisco" for n in (1, 2)} | dict.fromkeys(
        (3, 4), "coef_cars34_asc_san_francisco"
    )
    sums = {f"coef_cars{n}_asc": (f"coef_cars{n}_asc", town[n]) for n in (1, 2, 3)}
    sums["coef_cars4_asc"] = ("coef_cars4_asc", town[4], "coef_cars4_drivers_2")
    apart = [c for c in fitted if abs(value[c] - theirs[c]) > 0.05 * error[c]]
    assert len(fitted) == 55 and set(apart) == {*sums, "coef_cars4_drivers_3", "coef_cars4_drivers_4_up"}
    for name, terms in sums.items():
        assert sum(value[c] for c in terms) == pytest.approx(sum(theirs[c] for c in terms), abs=0.05 * error[name]), (
            name
        )
    for more in ("coef_cars4_drivers_3", "coef_cars4_drivers_4_up"):
        gap = [x[more] - x["coef_cars4_drivers_2"] for x in (value, theirs)]
        assert gap[0] == pytest.approx(gap[1], abs=0.1 * error[more]), more
