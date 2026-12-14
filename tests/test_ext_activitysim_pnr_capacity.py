"""tour_mode_choice with park and ride lot capacity (kind activitysim.mode with pnr:):
tours at full lots choose a lot and a mode again, as ActivitySim's
ITERATE_WITH_TOUR_MODE_CHOICE does."""

import polars as pl
import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [pnr_spaces, pnr_lot_full]}
  tours:
    key: tour_id
    attrs: [period, start, tour_category, tour_mode]
    links: {origin: {to: zones}, destination: {to: zones}, pnr_zone: {to: zones}}
"""

# lot 1 is near home 3 and holds few cars; lot 2 is far and holds {spaces2}
DATA = """
import numpy as np
import polars as pl
from choicegraph import Skims

def build(world, year, **_):
    zones = [1, 2, 3, 4]
    world.add("zones", pl.DataFrame({{"zone_id": zones, "pnr_spaces": [20, {spaces2}, 0, 0],
        "pnr_lot_full": [0, 0, 0, 0]}}), year)
    drive, transit = np.full((4, 4), 30.0), np.full((4, 4), 30.0)
    for (o, d), v in {{(3, 1): 2, (3, 2): 6, (3, 4): 20}}.items():
        drive[o - 1, d - 1] = drive[d - 1, o - 1] = v
    for (o, d), v in {{(1, 4): 2, (2, 4): 6}}.items():
        transit[o - 1, d - 1] = transit[d - 1, o - 1] = v
    world.use_skims(Skims(zones, {{("DRIVE_TIME", "AM"): drive, ("TRANSIT_TIME", "AM"): transit}}), "zones")
    n = 300
    tours = list(range(1, n + 1))
    world.add("tours", pl.DataFrame({{"tour_id": tours, "period": ["AM"] * n,
        "start": [5 + t % 17 for t in tours], "tour_category": ["mandatory"] * n, "tour_mode": [None] * n}}), year)
    world.link("tours.origin", tours, [3] * n, year)
    world.link("tours.destination", tours, [4] * n, year)
"""

LOT = """
model: park_and_ride_lot_choice
unit: tours
alternatives_from: zones
od: {orig: chooser.origin, dest: chooser.destination, via: alt, period: chooser.period, back_period: chooser.period}
coefficients: lots.csv
alternatives: [zone]
utilities:
  - p.drive * (ov.DRIVE_TIME + vo.DRIVE_TIME)
  - p.transit * (vd.TRANSIT_TIME + dv.TRANSIT_TIME)
availability:
  zone: alt.pnr_spaces > 0 and alt.pnr_lot_full == 0
"""

MODE = """
model: tour_mode_choice
unit: tours
od: {orig: chooser.origin, dest: chooser.destination, via: chooser.pnr_zone, period: chooser.period, back_period: chooser.period}
coefficients: modes.csv
alternatives: [DRIVE, PNR]
attributes:
  DRIVE: {is_DRIVE: 1}
  PNR: {is_PNR: 1}
utilities:
  - is_DRIVE * p.drive * od.DRIVE_TIME
  - is_PNR * p.pnr
  - is_PNR * p.drive * ov.DRIVE_TIME
  - is_PNR * p.transit * vd.TRANSIT_TIME
availability:
  PNR: chooser.pnr_zone > 0
"""

STEPS = """
package: trips
steps:
  - use: activitysim.park_and_ride_lot_choice
    spec: models/lots.yaml
  - use: activitysim.tour_mode_choice
    spec: models/modes.yaml
    with: {with_}
"""


def make(tmp_path, pnr: str, spaces2: int = 1000, asc: float = -8.0):
    pkg = tmp_path / "packages" / "trips"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        "packages: [trips]\nbase_year: 2025\nseed: 1\ndata: data.py:build\nrun: {base: [trips]}\n"
    )
    (tmp_path / "data.py").write_text(DATA.format(spaces2=spaces2))
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "models" / "lots.yaml").write_text(LOT)
    (pkg / "models" / "lots.csv").write_text("name,index,value\ndrive,,-0.5\ntransit,,-0.5\n")
    (pkg / "models" / "modes.yaml").write_text(MODE)
    (pkg / "models" / "modes.csv").write_text(f"name,index,value\npnr,,{asc}\ndrive,,-0.5\ntransit,,-0.5\n")
    (pkg / "package.yaml").write_text(STEPS.format(with_=pnr))
    return tmp_path


PNR = "{pnr: {modes: [PNR], spaces: pnr_spaces, full: pnr_lot_full, resample: %s}}"


def run(proj):
    assert describe(proj).problems == []
    cg = choicegraph.open(proj)
    cg.simulate()
    return cg, cg.view("tours", 2025).sort("tour_id")


def test_latest_tours_leave_a_full_lot_for_the_next_lot(tmp_path):
    cg, tours = run(make(tmp_path, PNR % "latest"))
    pnr = tours.filter(pl.col("tour_mode") == "PNR")
    at1 = pnr.filter(pl.col("pnr_zone") == 1)
    assert at1.height == 20  # exactly lot 1's spaces stay
    # those who chose lot 1 again were the latest starts
    again = cg.log.view("park_and_ride_lot_choice_1", year=2025)
    assert again.height > 100
    moved = tours.filter(pl.col("tour_id").is_in(again["key"].implode()))
    assert set(moved["pnr_zone"].to_list()) == {2}  # lot 1 was full, so all took lot 2
    assert at1["start"].max() <= moved["start"].min()
    # nothing changed for the tours that drove at first: their lot is still lot 1
    assert tours.filter(pl.col("tour_mode") == "DRIVE")["pnr_zone"].null_count() == 0


def test_random_resampling_brings_a_lot_near_its_spaces(tmp_path):
    _, tours = run(make(tmp_path, PNR % "random"))
    at1 = tours.filter((pl.col("tour_mode") == "PNR") & (pl.col("pnr_zone") == 1)).height
    assert 5 <= at1 <= 30, at1  # each round takes the overflow's share on average


def test_tours_get_no_lot_when_every_lot_is_full(tmp_path):
    cg, tours = run(make(tmp_path, PNR % "latest", spaces2=5, asc=4.0))  # all want park and ride
    again = cg.log.view("park_and_ride_lot_choice_1", year=2025)
    assert again.height  # the first rerun still found lot 2 open
    none = tours.filter(pl.col("pnr_zone").is_null())
    assert none.height > 100
    assert set(none["tour_mode"].to_list()) == {"DRIVE"}  # no lot, no park and ride
    pnr = tours.filter(pl.col("tour_mode") == "PNR")
    assert pnr.filter(pl.col("pnr_zone") == 1).height <= 20
    assert pnr.filter(pl.col("pnr_zone") == 2).height <= 5


def test_without_pnr_the_kind_is_a_plain_choice(tmp_path):
    _, tours = run(make(tmp_path, "{}"))
    assert tours.filter((pl.col("tour_mode") == "PNR") & (pl.col("pnr_zone") == 1)).height > 100


@pytest.mark.parametrize(
    "pnr, msg",
    [
        ("{pnr: {modes: [PNR]}}", "needs modes, spaces and full"),
        ("{pnr: {modes: [PNR], spaces: pnr_spaces, full: pnr_lot_full, resample: soon}}", "latest or random"),
        ("{pnr: {modes: [PNR], spaces: lots, full: pnr_lot_full}}", "not a zones column"),
        ("{other: 1}", "takes pnr:"),
    ],
)
def test_pnr_options_are_checked(tmp_path, pnr, msg):
    cg = choicegraph.open(make(tmp_path, pnr))
    with pytest.raises(SpecError, match=msg):
        cg.simulate()
