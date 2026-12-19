"""parking_location_choice: each drive trip to a CBD zone with parking chooses where to
park (prototype_arc's spec, kept in tests/data/parking_location)."""

import shutil
from pathlib import Path

import numpy as np
import pytest
import polars as pl

import choicegraph
from choicegraph.core.graph import describe

SPEC = Path(__file__).parent / "data" / "parking_location"

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [areatype, PARKTOT, PROPFREE, PARKLNG, PARKRATE, PARKING_ZONE]}
  persons: {key: person_id, attrs: [free_parking_at_work]}
  tours: {key: tour_id, attrs: [tour_type, tour_category]}
  trips:
    key: trip_id
    attrs: [trip_mode]
    links:
      tour: {to: tours}
      person: {to: persons}
      origin: {to: zones}
      destination: {to: zones}
      parking_zone: {to: zones}
"""

# zones 1 and 2 are CBD parking zones, zone 3 is home; 4000 shopping trips drive to
# zone 1, 1000 drive home and 1000 walk to zone 1
DATA = """
import numpy as np
import pytest
import polars as pl
from choicegraph.data import Skims

def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3], "areatype": [1, 1, 3],
        "PARKTOT": [100, 50, 0], "PROPFREE": [0.2, 0.8, 0.0], "PARKLNG": [10, 0, 0],
        "PARKRATE": [2.0, 1.0, 0.0], "PARKING_ZONE": [1, 1, 0]}))
    dist = np.array([[0.1, 0.4, 2.0], [0.4, 0.1, 3.0], [2.0, 3.0, 0.1]])
    world.use_skims(Skims([1, 2, 3], {("SOV_FREE_DISTANCE", "MD"): dist}), "zones")
    world.add("persons", pl.DataFrame({"person_id": [1], "free_parking_at_work": [False]}))
    world.add("tours", pl.DataFrame({"tour_id": [1], "tour_type": ["shopping"],
        "tour_category": ["non_mandatory"]}))
    n = 6000
    trips = list(range(1, n + 1))
    world.add("trips", pl.DataFrame({"trip_id": trips,
        "trip_mode": ["DRIVEALONEFREE"] * 5000 + ["WALK"] * 1000}))
    world.link("trips.tour", trips, [1] * n)
    world.link("trips.person", trips, [1] * n)
    world.link("trips.origin", trips, [3] * n)
    world.link("trips.destination", trips, [1] * 4000 + [3] * 1000 + [1] * 1000)
"""


def make(tmp_path):
    pkg = tmp_path / "packages" / "trips"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [trips]\nseed: 1\ndata: data.py:build\nrun: [trips]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    for f in SPEC.iterdir():
        shutil.copy(f, pkg / "models" / f.name)
    (pkg / "package.yaml").write_text(
        "package: trips\nsteps:\n"
        "  - use: activitysim.parking_location_choice\n    spec: models/parking_location_choice.yaml\n"
    )
    return tmp_path


def test_drive_trips_to_the_cbd_choose_a_parking_zone(tmp_path):
    proj = make(tmp_path)
    assert describe(proj).problems == []
    cg = choicegraph.open(proj)
    cg.simulate()
    trips = cg.view("trips").sort("trip_id")
    eligible = trips[:4000]
    # driving home (not the CBD) and walking don't park: ActivitySim's -1
    assert trips[4000:]["parking_zone"].null_count() == 2000
    assert set(eligible["parking_zone"].to_list()) <= {1, 2}
    # prototype_arc's nonmandatory column, by hand, for a 1.7 hour shopping stop
    u1 = -0.2572 * 2.0 - 3.181 * 0.1 + 5 - 1.025 * 0.2 + 0.1441 * np.log(11) - 2.291 * 1.7 * 2.0 + 0.4377
    u2 = -0.2572 * 3.0 - 3.181 * 0.4 - 1.025 * 0.8 + 0.1441 * np.log(1) - 2.291 * 1.7 * 1.0 + 0.4377
    p1 = 1 / (1 + np.exp(u2 - u1))
    log = cg.log.view("parking_location_choice", name="option")
    assert np.allclose(log.filter(pl.col("option") == 1)["prob"].to_numpy(), p1)
    got = (eligible["parking_zone"] == 1).mean()
    assert abs(got - p1) < 3 * np.sqrt(p1 * (1 - p1) / 4000), (got, p1)


def test_allow_zero_probs_leaves_a_trip_with_no_parking_zone_unparked(tmp_path):
    """A trip with no parking zone available parks nowhere (ActivitySim's allow_zero_probs) instead of stopping the run."""
    proj = make(tmp_path)
    path = proj / "packages" / "trips" / "models" / "parking_location_choice.yaml"
    text = path.read_text().replace(
        "zone: alt.PARKING_ZONE == 1", "zone: alt.PARKING_ZONE == 1 and ov.SOV_FREE_DISTANCE < 1"
    )
    (proj / "data.py").write_text(
        DATA.replace(
            '[3] * n)\n    world.link("trips.destination"',
            '[3] * 3000 + [1] * (n - 3000))\n    world.link("trips.destination"',
        )
    )
    path.write_text(text)
    with pytest.raises(Exception, match="no available alternative"):
        choicegraph.open(proj).simulate()
    path.write_text("allow_zero_probs: true\n" + text)
    cg = choicegraph.open(proj)
    cg.simulate()
    trips = cg.view("trips").sort("trip_id")
    assert trips[:3000]["parking_zone"].null_count() == 3000
    assert trips[3000:4000]["parking_zone"].null_count() == 0
