"""The columns by which the app shows the day of an imported project: importer/day.py."""

import polars as pl
import pytest

from choicegraph.core.tables import table_formulas as cexpr
from choicegraph.extensions.activitysim.importer.configs import Configs
from choicegraph.extensions.activitysim.importer.day_columns import add_day_columns
from choicegraph.extensions.activitysim.importer.report import Report

LOS = """
skim_time_periods:
  time_window: 1440
  period_minutes: {minutes}
  periods: [{periods}]
  labels: ['EA', 'AM', 'MD', 'PM', 'EV']
"""
SPEC = {
    "alternatives": ["DRIVEALONEFREE", "SHARED2FREE", "BIKE", "WALK", "WALK_LOC", "PNR_ALLTRN"],
    "utilities": ["od.HOV2_TIME + od.SOVTOLL_TIME", "p.b * od.SOV_TIME", {"WALK": "p.w * od.DISTWALK"}, "od.SOV_DIST"],
}


def trips_of(tmp_path, spec: dict, minutes: int = 30, **has: object) -> tuple[dict, Report]:
    ends = [0, 6, 12, 25, 32, 48] if minutes == 30 else [0, 6, 10, 15, 19, 24]
    los = LOS.format(minutes=minutes, periods=", ".join(map(str, ends)))
    (tmp_path / "network_los.yaml").write_text(los)
    entities, report = {"trips": {"key": "trip_id", **has}}, Report()
    add_day_columns(entities, Configs([tmp_path]), spec, report)
    return entities["trips"]["derived"], report


def test_trips_have_a_time_a_length_and_a_car(tmp_path):
    made, report = trips_of(tmp_path, SPEC)
    depart = pl.DataFrame({"depart": [1, 10, 48]})
    assert depart.select(cexpr.to_polars(cexpr.parse(made["clock"])))["literal"].to_list() == [3, 7.5, 26.5]
    assert made["minutes"] == (  # by car, but for those who walk or ride; not by the toll road
        "where(trip_mode == 'WALK', skim('DISTWALK', 'MD', origin, destination) * 20, "
        "where(trip_mode == 'BIKE', skim('SOV_DIST', 'MD', origin, destination) * 5, "
        "skim('SOV_TIME', 'MD', origin, destination)))"
    )
    assert made["uses_car"] == (
        "trip_mode in ['DRIVEALONEFREE', 'PNR_ALLTRN'] or (tour.tour_category == 'joint' and trip_mode in ['SHARED2FREE'])"
    )
    assert len(report.notes) == 2 and "in 30 minutes" in report.notes[0] and "public transport" in report.notes[1]


def test_hours_need_no_clock_and_nothing_is_guessed(tmp_path):
    made, _ = trips_of(tmp_path, SPEC, minutes=60)
    assert "clock" not in made and "'MD'" in made["minutes"]
    made, report = trips_of(tmp_path, {"alternatives": ["HORSE"], "utilities": ["od.HAY"]}, minutes=60)
    assert made == {} and not report.notes  # no time by car, and no car


@pytest.mark.parametrize("where", ["attrs", "derived"])
def test_a_column_that_the_import_has_already_stays(tmp_path, where):
    made, _ = trips_of(tmp_path, SPEC, **{where: {"minutes": "own", "clock": "own"}})
    assert set(made) - {"uses_car"} == ({"minutes", "clock"} if where == "derived" else set())
    assert made.get("minutes", "own") == "own" == made.get("clock", "own")
