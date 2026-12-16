"""park_and_ride_lot_choice: each eligible tour picks a lot among the zones with spaces,
computed through the legs via the lot (ActivitySim's test_park_and_ride_models.py data)."""

import numpy as np

import choicegraph
from choicegraph.core.graph import describe

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [pnr_spaces, pnr_lot_full, pnr_eligible]}
  tours:
    key: tour_id
    attrs: [period]
    links: {origin: {to: zones}, destination: {to: zones}, pnr_zone: {to: zones}}
"""

# ActivitySim's park and ride test: lots 1 and 2 (lot 2 nearly full), homes 3 and 4,
# destinations 4 and 5; zone 4 has no transit to a lot, so its tours don't choose
DATA = """
import numpy as np
import polars as pl
from choicegraph import Skims

def build(world, year, **_):
    zones = [1, 2, 3, 4, 5]
    world.add("zones", pl.DataFrame({"zone_id": zones, "pnr_spaces": [10, 10, 0, 0, 0],
        "pnr_lot_full": [0, 1, 0, 0, 0], "pnr_eligible": [False, False, False, False, True]}), year)
    drive, transit = np.full((5, 5), 50.0), np.full((5, 5), 50.0)
    for (o, d), v in {(3, 1): 2, (3, 2): 6, (4, 1): 7, (4, 2): 1}.items():
        drive[o - 1, d - 1] = drive[d - 1, o - 1] = v
    for (o, d), v in {(1, 5): 2, (2, 5): 6, (1, 4): 4, (2, 4): 1}.items():
        transit[o - 1, d - 1] = transit[d - 1, o - 1] = v
    world.use_skims(Skims(zones, {("DRIVE_TIME", "AM"): drive, ("TRANSIT_TIME", "AM"): transit}), "zones")
    n = 4000
    tours = list(range(1, n + 1))
    world.add("tours", pl.DataFrame({"tour_id": tours, "period": ["AM"] * n}), year)
    world.link("tours.origin", tours, [3, 4] * (n // 2), year)
    world.link("tours.destination", tours, [5] * (n // 2) + [4] * (n // 2), year)
"""

SPEC = """
model: park_and_ride_lot_choice
unit: tours
filter: chooser.pnr_eligible
prepare:
  derived:
    pnr_eligible: destination.pnr_eligible   # LANDUSE_COL_FOR_PNR_ELIGIBLE_DEST
alternatives_from: zones
od: {orig: chooser.origin, dest: chooser.destination, via: alt, period: chooser.period, back_period: chooser.period}
coefficients: park_and_ride_lot_choice.csv
alternatives: [zone]
utilities:
  - p.drive * (ov.DRIVE_TIME + vo.DRIVE_TIME)
  - p.transit * (vd.TRANSIT_TIME + dv.TRANSIT_TIME)
  - p.capacity * alt.pnr_lot_full
availability:
  zone: alt.pnr_spaces > 0
"""

COEFS = "name,index,value\ndrive,,-0.5\ntransit,,-0.5\ncapacity,,-1.0\n"


def make(tmp_path):
    pkg = tmp_path / "packages" / "trips"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        "packages: [trips]\nbase_year: 2025\nseed: 1\ndata: data.py:build\nrun: {base: [trips]}\n"
    )
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "models" / "park_and_ride_lot_choice.yaml").write_text(SPEC)
    (pkg / "models" / "park_and_ride_lot_choice.csv").write_text(COEFS)
    (pkg / "package.yaml").write_text(
        "package: trips\nsteps:\n"
        "  - use: activitysim.park_and_ride_lot_choice\n    spec: models/park_and_ride_lot_choice.yaml\n"
    )
    return tmp_path


def test_eligible_tours_choose_a_lot_with_spaces(tmp_path):
    proj = make(tmp_path)
    assert describe(proj).problems == []
    cg = choicegraph.open(proj)
    cg.simulate()
    tours = cg.view("tours", 2025).sort("tour_id")
    n = tours.height
    # tours to zone 4 aren't eligible and get no lot (ActivitySim's -1)
    assert tours["pnr_zone"][n // 2 :].null_count() == n // 2
    chosen = tours[: n // 2]
    assert set(chosen["pnr_zone"].to_list()) <= {1, 2}
    # home 3: lot 1 costs 8 in all, lot 2 costs 24 plus 1 for being full
    # home 4: lot 1 costs 18, lot 2 costs 14 plus 1
    for home, (u1, u2) in {3: (-4.0, -13.0), 4: (-9.0, -8.0)}.items():
        p1 = np.exp(u1) / (np.exp(u1) + np.exp(u2))
        mine = chosen.filter(chosen["origin"] == home)
        got = (mine["pnr_zone"] == 1).mean()
        assert abs(got - p1) < 3 * np.sqrt(p1 * (1 - p1) / mine.height) + 1e-9, (home, got, p1)


def test_a_second_choice_round_keeps_what_the_result_carried():
    """pnr merges the tours that chose again through location's merge, so alternatives,
    capacity, alt_ids, groups and shadow survive (its own copy dropped them)."""
    import polars as pl

    from choicegraph.core.choice import ChoiceResult
    from choicegraph.extensions.activitysim import pnr

    def res(keys, options, **extra):
        one = np.ones(len(keys))
        return ChoiceResult("m", "tours", np.array(keys), np.array(options), one, one, one, "micro", **extra)

    carried = {
        "alternatives": "zones",
        "alt_ids": np.array([7, 8]),
        "groups": pl.DataFrame({"g": [1]}),
        "shadow": pl.DataFrame({"zone": [1]}),
    }
    merged = pnr.merge_results(res([1, 2], [0, 1], **carried), res([2], [0]))
    assert merged.options.tolist() == [0, 0]
    assert merged.alternatives == "zones" and merged.alt_ids.tolist() == [7, 8]
    assert merged.groups is carried["groups"] and merged.shadow is carried["shadow"]
