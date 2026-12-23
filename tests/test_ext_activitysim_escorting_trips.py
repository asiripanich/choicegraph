"""School escorting: the trips each bundle makes for its chauffeur and children."""

import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest

import choicegraph
from choicegraph.core.project import Project
from choicegraph.core.project_decl import ProjectDecl
from choicegraph.extensions.activitysim.escorting import _bundle_trips

MTC = Path(choicegraph.__file__).parent / "extensions/activitysim/projects/mtc"
EXAMPLE = MTC / "prototype_mtc"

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
    # (tour, outbound, purpose, origin, destination, depart, escort_participants, num_escortees)
    return [(t[0], t[3], t[4], t[5], t[6], t[7], t[8], t[9]) for t in _bundle_trips(row, "bundle_id")]


def test_ride_share_drop_off_ends_at_work_and_each_child_rides_to_its_school():
    assert trips(direction="outbound", escort_type="ride_share") == [
        (50, True, "escort", 1, 10, 8, "7_8", 2),
        (50, True, "escort", 10, 20, 8, "8", 1),
        (50, True, "work", 20, 30, 8, "", 0),
        (70, True, "school", 1, 10, 8, "7_8", 2),
        (80, True, "escort", 1, 10, 8, "7_8", 2),
        (80, True, "school", 10, 20, 8, "8", 1),
    ]


def test_pure_escort_pick_up_goes_out_to_the_first_school_and_children_ride_home():
    assert trips(direction="inbound", escort_type="pure_escort") == [
        (50, True, "escort", 1, 10, 16, "", 0),
        (50, False, "escort", 10, 20, 16, "7", 1),
        (50, False, "home", 20, 1, 16, "7_8", 2),
        (70, False, "escort", 10, 20, 16, "7", 1),
        (70, False, "home", 20, 1, 16, "7_8", 2),
        (80, False, "home", 20, 1, 16, "7_8", 2),
    ]


def test_ride_share_pick_up_starts_at_work():
    made = trips(direction="inbound", escort_type="ride_share")
    assert made[0] == (50, False, "escort", 30, 10, 16, "", 0)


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
    p = Project(decl, options={"inputs_dir": str(kids), "skims_dir": str(tmp_path / "skims")})
    p.simulate()
    bundles, tours, trips = (p.view(t) for t in ("escort_bundles", "tours", "trips"))
    assert bundles.height > 0
    esc = trips.filter(pl.col("school_escort"))
    assert esc["bundle"].n_unique() == bundles.height
    # every tour's trips are numbered 1..count on each half
    n = trips.group_by("tour", "outbound").agg(pl.len(), pl.col("trip_num").max(), pl.col("trip_count").max())
    assert (n["len"] == n["trip_num"]).all() and (n["len"] == n["trip_count"]).all()
    # stop_frequency agrees with the trips, and escorted children travel by their chauffeur's mode
    sf = trips.group_by("tour").agg(o=pl.col("outbound").sum() - 1, i=(~pl.col("outbound")).sum() - 1)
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


def test_pure_escort_pick_up_chain_joins_up_from_the_tours_destination():
    """The tour's way out ends at its destination, the first school; its inbound trips start there."""
    from choicegraph.extensions.activitysim.escorting import _pure_escort_tours

    ents = {"tours": SimpleNamespace(key="tour_id", attrs=[])}
    ctx = SimpleNamespace(
        project=SimpleNamespace(declarations=SimpleNamespace(entities=ents)),
        world=SimpleNamespace(add=lambda *a: None, link=lambda *a: None),
        new_keys=lambda name, chauffeur, num: chauffeur * 100 + num,
    )
    b = pl.DataFrame(
        {
            "bundle_id": [1, 2],
            "household": [1, 1],
            "chauffeur": [5, 5],
            "direction": ["inbound", "outbound"],
            "escort_type": ["pure_escort"] * 2,
            "num_escortees": [2, 2],
            "school_destinations": [[10, 20]] * 2,
            "school_starts": [[8, 9]] * 2,
            "school_ends": [[15, 16]] * 2,
        }
    )
    pe = _pure_escort_tours(ctx, b).sort("bundle_id")
    assert pe["destination"].to_list() == [10, 20]  # pick-up: first school; drop-off: last
    inbound = [t for t in trips(direction="inbound", escort_type="pure_escort") if t[0] == 50 and not t[1]]
    assert inbound[0][3] == pe["destination"][0]  # the first inbound trip starts where the way out ended
    assert all(a[4] == b[3] for a, b in zip(inbound, inbound[1:]))
