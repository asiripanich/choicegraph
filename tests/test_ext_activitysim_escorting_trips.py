"""School escorting: the trips each bundle makes for its chauffeur and children."""

import os
from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph.core.project import Project, ProjectDecl
from choicegraph.extensions.activitysim.escorting import _bundle_trips

MTC = Path(choicegraph.__file__).parent / "extensions/activitysim/projects/mtc"
EXAMPLE = Path(__file__).resolve().parents[1] / "examples/activitysim_mtc/activitysim/prototype_mtc"

# home 1, schools 10 and 20, work 30; chauffeur 5 on tour 50; children 7 and 8 on school tours 70 and 80
BASE = {
    "bundle_id": 9,
    "escortees": [7, 8],
    "school_destinations": [10, 20],
    "school_starts": [8, 9],
    "school_ends": [15, 16],
    "school_tour_ids": [70, 80],
    "chauffeur": 5,
    "chauffeur_tour": 50,
    "_home": 1,
    "_work": 30,
    "_purpose": "work",
}


def trips(**kw):
    row = BASE | kw
    # (tour, direction, purpose, origin, destination, depart, escort_participants, num_escortees)
    return [(t[0], t[3], t[4], t[5], t[6], t[7], t[8], t[9]) for t in _bundle_trips(row, "bundle_id")]


def test_ride_share_drop_off_ends_at_work_and_each_child_rides_to_its_school():
    assert trips(direction="outbound", escort_type="ride_share") == [
        (50, "out", "escort", 1, 10, 8, "7_8", 2),
        (50, "out", "escort", 10, 20, 8, "8", 1),
        (50, "out", "work", 20, 30, 8, "", 0),
        (70, "out", "school", 1, 10, 8, "7_8", 2),
        (80, "out", "escort", 1, 10, 8, "7_8", 2),
        (80, "out", "school", 10, 20, 8, "8", 1),
    ]


def test_pure_escort_pick_up_goes_out_to_the_first_school_and_children_ride_home():
    assert trips(direction="inbound", escort_type="pure_escort") == [
        (50, "out", "escort", 1, 10, 16, "", 0),
        (50, "in", "escort", 10, 20, 16, "7", 1),
        (50, "in", "home", 20, 1, 16, "7_8", 2),
        (70, "in", "escort", 10, 20, 16, "7", 1),
        (70, "in", "home", 20, 1, 16, "7_8", 2),
        (80, "in", "home", 20, 1, 16, "7_8", 2),
    ]


def test_ride_share_pick_up_starts_at_work():
    made = trips(direction="inbound", escort_type="ride_share")
    assert made[0] == (50, "in", "escort", 30, 10, 16, "", 0)


@pytest.mark.slow
@pytest.mark.benchmark
def test_mtc_households_with_children_get_escort_tours_and_trips(tmp_path):
    """The MTC project on 40 households of four or more, about 40 s."""
    data = Path(os.environ.get("ASIM_EXAMPLE", EXAMPLE)) / "data"
    if not (data / "skims.omx").exists():
        pytest.skip("needs ActivitySim's prototype_mtc data")
    kids = tmp_path / "data"
    kids.mkdir()
    for f in ("land_use.csv", "persons.csv", "skims.omx"):
        (kids / f).symlink_to(data / f)
    hh = pl.read_csv(data / "households.csv")
    hh.filter(pl.col("PERSONS") >= 4).sort("HHID").head(40).write_csv(kids / "households.csv")
    decl = replace(ProjectDecl.load(MTC), seed=1)
    p = Project(decl, data_dir=str(kids), skim_store=str(tmp_path / "skims"))
    p.simulate()
    year = decl.base_year
    bundles, tours, trips = (p.view(t, year) for t in ("escort_bundles", "tours", "trips"))
    assert bundles.height > 0
    esc = trips.filter(pl.col("school_escort"))
    assert esc["bundle"].n_unique() == bundles.height
    # every tour's trips are numbered 1..count on each half
    n = trips.group_by("tour", "direction").agg(pl.len(), pl.col("trip_num").max(), pl.col("trip_count").max())
    assert (n["len"] == n["trip_num"]).all() and (n["len"] == n["trip_count"]).all()
    # stop_frequency agrees with the trips, and escorted children travel by their chauffeur's mode
    sf = trips.group_by("tour").agg(
        o=(pl.col("direction") == "out").sum() - 1, i=(pl.col("direction") == "in").sum() - 1
    )
    t = tours.join(sf, left_on="tour_id", right_on="tour", how="inner")
    assert (t["stop_frequency"] == t.select(pl.format("{}out_{}in", "o", "i"))[:, 0]).all()
    pure = tours.filter(pl.col("school_escort_direction").is_not_null())
    assert (pure["tour_type"] == "escort").all()
    chauffeur = esc.join(bundles.select("bundle_id", "chauffeur"), left_on="bundle", right_on="bundle_id")
    kid_trips = chauffeur.filter(pl.col("person") != pl.col("chauffeur"))
    ride = kid_trips.join(
        chauffeur.filter(pl.col("person") == pl.col("chauffeur")).select(
            "bundle", "destination", "escort_participants", chauf_mode="trip_mode"
        ),
        on=["bundle", "destination", "escort_participants"],
    )
    assert ride.height > 0 and (ride["trip_mode"] == ride["chauf_mode"]).all()
