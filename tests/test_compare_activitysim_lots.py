"""choicegraph compare activitysim, for park and ride: lots drawn inside a logsum, and tours that choose again at full
lots. The ActivitySim run is written here, with the numbers ActivitySim's own code draws."""

import numpy as np
import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.extensions.activitysim.compare.activitysim_draws import uniforms
from choicegraph.extensions.activitysim.compare.lot_draws import LotDraws
from compared_project import save
from pnr_capacity_project import PNR, make

IDS = np.arange(1, 301)
START = 5 + IDS % 17
LOT = np.array([-4.0, -12.0])  # the utilities of the two lots, the same for every tour
DRIVE, RIDE = -10.0, np.array([-10.0, -14.0])  # those of driving, and of riding from each lot


def _rounds(cars):
    """Each tour's lot (0 or 1) and whether it rides, as ActivitySim's rounds leave them, by hand. cars: what the first lot
    holds."""
    u = uniforms(0, "tours", "tour_mode_choice_simulate", IDS, 9)
    lot = (uniforms(0, "tours", "park_and_ride_lot_choice", IDS, 1)[:, 0] > 1 / (1 + np.exp(LOT[1] - LOT[0]))) * 1
    drives = lambda lot, u: u < 1 / (1 + np.exp(RIDE[lot] - DRIVE))
    rides, first = ~drives(lot, u[:, 0]), lot.copy()
    at = np.lexsort((IDS, -START))  # the latest first
    over = [i for i in at if rides[i] and lot[i] == 0][: int((rides & (lot == 0)).sum()) - cars]
    assert len(over) > 5
    lot[over] = 1  # the first lot is full, so whatever the second number, it is the other one
    rides[over] = ~drives(lot[over], u[over, 2])  # the third number: the mode again
    return first, lot, rides


def _write_run(folder, first, lot, rides, spaces, rate):
    land = pl.DataFrame({"zone_id": range(4), "_original_zone_id": [1, 2, 3, 4], "pnr_spaces": [spaces, 1000, 0, 0]})
    tours = pl.DataFrame({"tour_id": IDS, "person_id": IDS, "start": START, "period": ["AM"] * len(IDS)})
    tours = tours.with_columns(origin=2, destination=3, tour_category=pl.lit("mandatory"))
    mode = pl.Series(np.where(rides, "PNR", "DRIVE").tolist())
    people = pl.DataFrame({"person_id": IDS, "household_id": IDS})
    homes = people.select("household_id", sample_rate=pl.lit(rate))
    made = {
        "initialize_landuse": {"land_use": land, "households": homes, "persons": people},
        "initialize_households": {"tours": tours},
        "park_and_ride_lot_choice": {"tours": tours.with_columns(pnr_zone_id=pl.Series(first))},
        "tour_mode_choice_simulate": {"tours": tours.with_columns(pnr_zone_id=pl.Series(lot), tour_mode=mode)},
    }
    choosers = dict.fromkeys(("park_and_ride_lot_choice", "tour_mode_choice_simulate"), len(IDS))
    return save(folder, made, choosers=choosers)


@pytest.mark.parametrize("spaces, rate, cars", [(20, 1.0, 20), (280, 0.5, 140)])  # half the households, half the spaces
def test_the_tours_that_choose_again_at_a_full_lot_are_held_against_activitysims(tmp_path, capsys, spaces, rate, cars):
    project = make(tmp_path / "p", PNR % "latest", spaces1=spaces)
    first, lot, rides = _rounds(cars)
    run = _write_run(tmp_path / "run", first, lot, rides, spaces, rate)
    code = main(["compare", "activitysim", str(run), str(project), "-o", str(tmp_path / "out")])
    said, err = capsys.readouterr()
    assert code == 0, said + err
    assert "All 2 models choose what ActivitySim chose" in said and "Nearly every" not in said
    # a mode that ActivitySim would not have chosen, of a tour that chose twice
    moved = int(np.flatnonzero(first != lot)[0])
    rides[moved] = ~rides[moved]
    run = _write_run(tmp_path / "other", first, lot, rides, spaces, rate)
    assert main(["compare", "activitysim", str(run), str(project), "-o", str(tmp_path / "out2")]) == 1
    assert f"tour {IDS[moved]}" in capsys.readouterr().out


def _lots(rows, by=("purpose",), ids=None):
    """The ids that a step gives the rows (tour, period, purpose), seen in two blocks."""
    asked = []
    draws = LotDraws(lambda alike: asked.append(alike) or alike / 1e6, ["period"])
    draws.by = list(by)
    df = pl.DataFrame(rows, schema=["tour", "trip", "period", "purpose"], orient="row")
    blocks = [df[:4], df[4:]]
    ask = lambda: [draws.draw("tours", b["tour"].to_numpy(), b["trip"].to_numpy().astype(np.uint64), b) for b in blocks]
    ask()
    draws.settle()
    return np.rint(np.concatenate(ask())[:, 0] * 1e6).astype(int).tolist()


def test_a_row_of_a_logsum_has_an_id_from_its_tour_and_its_place():
    """id * the most rows a tour of its purpose has, rounded up to ten, + its place: 0, 1, 2 ... by zone."""
    work = [(7, zone, "AM", "work") for zone in (30, 10, 20)]
    school = [(8, zone, "AM", "school") for zone in range(12)]
    got = _lots([*work, *school])
    assert got[:3] == [72, 70, 71]
    assert got[3:] == [8 * 20 + place for place in range(12)]


def test_a_row_seen_twice_is_one_row():
    assert _lots([(7, 1, "AM", "work"), (7, 1, "AM", "work"), (7, 2, "AM", "work"), (9, 1, "AM", "work")]) == [
        70,
        70,
        71,
        90,
    ]


def test_the_departure_times_come_in_the_order_of_the_hours():
    rows = [(7, 1, "PM", "work"), (7, 1, "EV", "work"), (9, 1, "PM", "work"), (9, 1, "EV", "work")]
    assert _lots(rows) == [70, 71, 90, 91]


@pytest.mark.parametrize("open_, want", [(["AM"], [70, 0, 0]), (["AM", "PM"], [70, 71, 0])])
def test_a_row_that_activitysim_leaves_out_has_no_place(open_, want):
    draws = LotDraws(lambda alike: alike / 1e6, ["period"])
    draws.open_to = lambda rows: rows["period"].is_in(open_).to_numpy()
    rows = pl.DataFrame({"period": ["AM", "PM", "EV"]})
    ask = lambda: draws.draw("tours", np.full(3, 7), np.zeros(3, np.uint64), rows)
    ask()
    draws.settle()
    assert np.rint(ask()[:, 0] * 1e6).astype(int).tolist() == want
