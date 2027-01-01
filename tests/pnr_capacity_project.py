"""A tiny project of tour_mode_choice with park and ride lots that fill up (kind activitysim.mode with pnr:)."""

import choicegraph
from choicegraph.core.check.graph import describe
from projects import write_project

ENTITIES = """
entities:
  households: {key: household_id}
  persons: {key: person_id, links: {household: {to: households}}}
  zones: {key: zone_id, attrs: [pnr_spaces, pnr_lot_full]}
  tours:
    key: tour_id
    attrs: [period, start, tour_category, tour_mode]
    links: {person: {to: persons}, origin: {to: zones}, destination: {to: zones}, pnr_zone: {to: zones}}
"""

# lot 1 is near home 3 and holds {spaces1} cars, few; lot 2 is far and holds {spaces2}
DATA = """
import numpy as np
import polars as pl
from choicegraph.data import Skims

def build(world, **_):
    zones = [1, 2, 3, 4]
    world.add("zones", pl.DataFrame({{"zone_id": zones, "pnr_spaces": [{spaces1}, {spaces2}, 0, 0],
        "pnr_lot_full": [0, 0, 0, 0]}}))
    drive, transit = np.full((4, 4), 30.0), np.full((4, 4), 30.0)
    for (o, d), v in {{(3, 1): 2, (3, 2): 6, (3, 4): 20}}.items():
        drive[o - 1, d - 1] = drive[d - 1, o - 1] = v
    for (o, d), v in {{(1, 4): 2, (2, 4): 6}}.items():
        transit[o - 1, d - 1] = transit[d - 1, o - 1] = v
    world.use_skims(Skims(zones, {{("DRIVE_TIME", "AM"): drive, ("TRANSIT_TIME", "AM"): transit}}), "zones")
    n = 300
    tours = list(range(1, n + 1))
    world.add("households", pl.DataFrame({{"household_id": tours}}))
    world.add("persons", pl.DataFrame({{"person_id": tours}}))
    world.link("persons.household", tours, tours)
    world.add("tours", pl.DataFrame({{"tour_id": tours, "period": ["AM"] * n,
        "start": [5 + t % 17 for t in tours], "tour_category": ["mandatory"] * n, "tour_mode": [None] * n}}))
    world.link("tours.person", tours, tours)
    world.link("tours.origin", tours, [3] * n)
    world.link("tours.destination", tours, [4] * n)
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

STEPS = """\
  - use: activitysim.park_and_ride_lot_choice
    spec: models/lots.yaml
  - use: activitysim.tour_mode_choice
    spec: models/modes.yaml
    with: {with_}
"""


def make(tmp_path, pnr: str, spaces2: int = 1000, asc: float = -8.0, spaces1: int = 20):
    models = {
        "lots.yaml": LOT,
        "lots.csv": "name,index,value\ndrive,,-0.5\ntransit,,-0.5\n",
        "modes.yaml": MODE,
        "modes.csv": f"name,index,value\npnr,,{asc}\ndrive,,-0.5\ntransit,,-0.5\n",
    }
    data, steps = DATA.format(spaces1=spaces1, spaces2=spaces2), STEPS.format(with_=pnr)
    return write_project(tmp_path, data, ENTITIES, steps, models, project="seed: 1\n", package="trips")


PNR = "{pnr: {modes: [PNR], spaces: pnr_spaces, full: pnr_lot_full, resample: %s}}"


def run(proj):
    assert describe(proj).problems == []
    cg = choicegraph.open(proj)
    cg.simulate()
    return cg, cg.view("tours").sort("tour_id")
