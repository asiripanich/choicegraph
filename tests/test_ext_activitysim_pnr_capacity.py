"""tour_mode_choice with park and ride lot capacity (kind activitysim.mode with pnr:):
tours at full lots choose a lot and a mode again, as ActivitySim's
ITERATE_WITH_TOUR_MODE_CHOICE does."""

import polars as pl
import pytest

import choicegraph
from choicegraph.errors import SpecError
from pnr_capacity_project import PNR, make, run


def test_latest_tours_leave_a_full_lot_for_the_next_lot(tmp_path):
    cg, tours = run(make(tmp_path, PNR % "latest"))
    pnr = tours.filter(pl.col("tour_mode") == "PNR")
    at1 = pnr.filter(pl.col("pnr_zone") == 1)
    assert at1.height == 20  # exactly lot 1's spaces stay
    # those who chose lot 1 again were the latest starts
    again = cg.log.view("park_and_ride_lot_choice_1")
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
    again = cg.log.view("park_and_ride_lot_choice_1")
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
