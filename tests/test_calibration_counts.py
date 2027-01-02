"""Traffic counts as a target of `choicegraph calibrate`: the file of counts, and a calibration of a small city whose
drivers go round a ring of roads, against counts made up from a run with a known constant."""

import json

import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.core.settings import calibration
from choicegraph.core.tables import road_counts
from choicegraph.errors import DataError, SpecError
from roads_city import needs_aequilibrae, project

COUNTS = """# made up
link_id,period,count,error,screenline,use
1,AM,100,10%,river,
2,AM,300,0.05,river,yes
1,PM,200,,river,
2,PM,50,,river,no
3,PM,80,,rail,no
"""
VOLUMES = pl.DataFrame(
    {"link_id": [1, 2, 3, 1, 2, 3], "period": ["AM"] * 3 + ["PM"] * 3, "volume": [90.0, 330, 7, 210, 60, 70]}
)


@pytest.fixture
def file(tmp_path):
    path = tmp_path / "traffic.csv"
    path.write_text(COUNTS)
    return path


def met(file, by, tolerance=0.1, relative=True, widen=True):
    return road_counts.target(file, by, tolerance, relative, widen, 2.0, "here").to_dicts()


def test_the_counts_of_a_sum_are_added_up_on_both_sides(file):
    by = ("screenline", "period")
    am, pm, rail = met(file, by)
    # 10% of 100 and 5% of 300 have nothing to do with each other: the root of 10 x 10 + 15 x 15 of 400
    assert (am["screenline"], am["period"], am["target"]) == ("river", "AM", 400)
    assert am["error"] == pytest.approx(325**0.5 / 400) and am["tolerance"] == am["asked"] == 40
    # a count that is not used is in neither side, and a sum with none to use is there to look at
    assert (pm["target"], pm["use"], rail["target"], rail["use"]) == (200, True, 80, False)
    run = road_counts.modelled(file, by, VOLUMES, "here")
    assert run.rows() == [("river", "AM", 420.0), ("river", "PM", 210.0), ("rail", "PM", 70.0)]


def test_a_sum_is_held_no_tighter_than_twice_its_error(file):
    tight = met(file, ("period",), tolerance=0.01)[0]
    assert tight["asked"] == 4 and tight["tolerance"] == pytest.approx(2 * 325**0.5)
    assert met(file, ("period",), tolerance=0.01, widen=False)[0]["tolerance"] == 4


def test_a_blank_period_is_the_whole_day_and_no_by_is_each_row_alone(tmp_path):
    path = tmp_path / "day.csv"
    path.write_text("link_id,count\n1,300\n3,70\n")
    assert road_counts.groups(path, None, "here") == ("link_id",)
    assert road_counts.modelled(path, ("link_id",), VOLUMES, "here").rows() == [(1, 300.0), (3, 77.0)]
    assert road_counts.modelled(path, (), VOLUMES, "here").rows() == [(377.0,)]
    path.write_text("link_id,period,count\n1,,300\n3,AM,70\n")
    assert road_counts.groups(path, None, "here") == ("link_id", "period")
    assert road_counts.modelled(path, ("link_id", "period"), VOLUMES, "here").rows() == [
        (1, "day", 300.0),
        (3, "AM", 7.0),
    ]


@pytest.mark.parametrize(
    "text, by, problem",
    [
        ("link,count\n1,2\n", None, "has no column link_id"),
        ("link_id,count\n", None, "has no rows"),
        ("link_id,count\n1,2\nx,3\n", None, "link_id is the number of a link, on every row. Row 2 is not so"),
        ("link_id,count\n1,-2\n", None, "count is vehicles"),
        ("link_id,count,error\n1,2,5\n", None, "error is a share such as 5%"),
        ("link_id,count,use\n1,2,maybe\n", None, "use is yes or no"),
        ("link_id,count\n1,2\n", ("line",), "by: line: traffic.csv has link_id"),
        ("link_id,count,line\n1,2,\n", ("line",), "line is blank on some rows"),
        ("link_id,period,count\n1,AM,2\n1,AM,3\n", ("period",), "link 1 is counted twice in one sum"),
        ("link_id,period,count\n1,AM,2\n1,,3\n", (), "link 1 is counted twice in one sum"),
        ("link_id,count\n1,0\n", None, "no vehicle was counted"),
    ],
)
def test_a_file_of_counts_that_cannot_be_used_says_why(file, text, by, problem):
    file.write_text(text)
    with pytest.raises(SpecError, match=problem.replace("(", r"\(")):
        met(file, road_counts.groups(file, by, "here"))


def test_a_count_where_the_assignment_has_nothing_stops(file):
    with pytest.raises(DataError, match="the roads have no link 3"):
        road_counts.modelled(file, ("screenline", "period"), VOLUMES.filter(pl.col("link_id") < 3), "here")
    with pytest.raises(SpecError, match="has no period PM; its periods are AM, and a blank one is the whole day"):
        road_counts.modelled(file, ("period",), VOLUMES.filter(pl.col("period") == "AM"), "here")


def test_what_a_target_of_counts_takes(tmp_path):
    path = tmp_path / "calibration.yaml"

    def goal(**body):
        return calibration.parse({"targets": {"traffic": body}, "parameters": [{"rows": {"m": "asc"}}]}, "c", path)

    good = goal(counts="traffic.csv", by="screenline", tolerance="10%").targets[0]
    assert (good.counts, good.by, good.surveyed) == ("traffic.csv", ("screenline",), False)
    assert goal(counts="traffic.csv", by=[], tolerance="10%").targets[0].by == ()  # everything added up
    for body, problem in [
        ({"counts": "traffic.csv"}, "needs tolerance:"),
        ({"counts": 3, "tolerance": 1}, "is a CSV of traffic counts beside"),
        ({"counts": "a.csv", "file": "b.csv", "tolerance": 1}, "file: does not go with counts:"),
        ({"file": "b.csv", "by": ["period"], "tolerance": 1}, "by: goes with counts:"),
    ]:
        with pytest.raises(SpecError, match=problem):
            goal(**body)


# ------------------------------------------------------------------ the whole command
OPT = ["--option", "households=300"]
CALIBRATION = """
targets:
  traffic: {counts: traffic.csv, by: [period], tolerance: 5%}
  kept: {counts: kept.csv, by: [], tolerance: 15%, objective: false}
parameters:
- {rows: {tour_mode: 'asc[*/bus]'}, name: bus, move: [-4, 4], link: {target: traffic, direction: down}}
"""


@needs_aequilibrae
@pytest.mark.slow
def test_a_constant_is_found_again_from_the_traffic_on_the_roads(tmp_path, capsys):
    """The counts are the traffic of a run whose bus constant is 2 higher: the calibration finds it from two sums of
    them, and the roads it was not shown come right too."""
    city = project(tmp_path, capacity=10.0)
    (city / "scenarios").mkdir(exist_ok=True)
    (city / "scenarios" / "truth.yaml").write_text("coefficients:\n  tour_mode: {'asc[*/bus]': 1.9}\n")
    assert main(["run", str(city), "--scenario", "truth", "--name", "truth", *OPT]) == 0
    volumes = pl.read_parquet(city / "runs" / "truth" / "outputs" / "aequilibrae" / "links.parquet")
    counted = volumes.filter(pl.col("volume") > 0).select("link_id", "period", count="volume")
    folder = city / "calibrations" / "roads"
    folder.mkdir(parents=True)
    counted.filter(pl.col("link_id") % 3 != 0).write_csv(folder / "traffic.csv")
    counted.filter(pl.col("link_id") % 3 == 0).write_csv(folder / "kept.csv")
    file = folder / "calibration.yaml"
    file.write_text(CALIBRATION)
    capsys.readouterr()

    # what check says before anything runs
    assert main(["check", str(city), "--calibration", "roads", *OPT]) == 0
    said = capsys.readouterr().out
    assert "traffic is counted from each rerun, up to assign" in said and "runs the loop demand_supply whole" in said
    for old, new, problem in [
        (", link: {target: traffic, direction: down}", "", "traffic on the roads cannot be worked out from"),
        ("traffic.csv", "nowhere.csv", "no file nowhere.csv beside calibration.yaml"),
    ]:
        file.write_text(CALIBRATION.replace(old, new))
        assert main(["check", str(city), "--calibration", "roads", *OPT]) == 1
        assert problem in capsys.readouterr().out
    file.write_text(CALIBRATION)
    good = (folder / "kept.csv").read_text()
    (folder / "kept.csv").write_text("link_id,count\n987654,5\n")
    assert main(["calibrate", "roads", str(city), *OPT]) == 1
    assert "kept.csv: the roads have no link 987654" in capsys.readouterr().err
    (folder / "kept.csv").write_text(good)

    assert main(["calibrate", "roads", str(city), *OPT]) == 0
    capsys.readouterr()
    found = pl.read_csv(city / "runs" / "roads" / "calibration" / "targets.csv")
    assert found["summary"].to_list() == ["traffic", "traffic", "kept"] and set(found["inside"].to_list()) == {True}
    assert found["gap_before"].abs().min() > 0
    shifts = pl.read_csv(city / "runs" / "roads" / "calibration" / "shifts.csv")
    assert shifts["value"].item() == pytest.approx(2.0, abs=0.4)

    # the app shows the counts beside the traffic of a run, and does not type them
    from choicegraph.ui.answers import Answers
    from choicegraph.ui.project_view import Workspace

    app = Answers(Workspace(city))
    status, text = app.to_question("calibration/setup", {"name": "roads", "run": "truth"})
    assert status == 200, text
    traffic, kept = json.loads(text)["targets"]
    assert traffic["counts"] and not traffic["error"] and not traffic["no_model"]
    assert [float(r["target"]) for r in traffic["rows"]] == [r["model"] for r in traffic["rows"]]
    assert [r["key"] for r in traffic["rows"]] == [["AM"], ["IP"]] and kept["rows"][0]["model"] > 0
    rows = [{"key": ["AM"], "cells": {"target": "3"}}]
    status, text = app.to_order("calibration", {"op": "rows", "name": "roads", "target": "traffic", "rows": rows})
    assert status != 200 and "the counts of traffic are in traffic.csv" in text
