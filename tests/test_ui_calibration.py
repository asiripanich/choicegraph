"""`choicegraph ui`: the report of a calibration, read from the folder that `choicegraph calibrate` wrote."""

import json
import shutil

import polars as pl
import pytest

import calibration_city
from choicegraph.cli import main
from choicegraph.ui import calibration
from choicegraph.ui.words import Words
from choicegraph.ui.workspace import Workspace

OPT = ["--option", "households=600"]


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """The test city with two calibrations run: `modes` meets its targets, and `tight` may move too little to."""
    return calibration_city.reported(tmp_path_factory.mktemp("report") / "city")


@pytest.fixture
def city(made, tmp_path):
    return shutil.copytree(made, tmp_path / "city")


def report(city, run):
    return Workspace(city).run(run)["calibration"]


def test_a_calibration_shows_each_target_row_before_and_after_and_what_moved_it(made):
    c = report(made, "modes")
    json.dumps(c, allow_nan=False)
    assert (c["met"], c["rows"], c["standing"]) == (7, 7, {"is": "kept", "run": "modes"})
    assert c["met_before"] < 7 and c["reason"] == "every calibrated target row is inside its tolerance"
    target = c["targets"][0]
    assert (target["name"], target["share"], target["source"]) == ("mode_shares", True, "invented")
    train = {r["name"]: r for r in target["rows"]}["train"]
    csv = pl.read_csv(made / "runs" / "modes" / "calibration" / "targets.csv").filter(pl.col("row") == "train")
    assert [train[k] for k in ("target", "before", "after")] == list(csv.select("target", "before", "after").row(0))
    # more on asc {train} is more by train, and it is what brought the row up
    names = [s["name"] for s in c["shifts"]]
    assert max(range(3), key=lambda i: train["moves"][i]) == names.index("asc {train}")
    assert {len(s["cells"]) for s in c["shifts"]} == {1, 2} and c["shifts"][0]["cells"][0]["step"] == "travel.tour_mode"
    assert [w["name"] for w in c["watched"]] == ["modes_by_income"]


def test_a_row_that_is_still_off_and_a_shift_at_its_limit_are_told(made):
    c = report(made, "tight")
    assert c["met"] < c["rows"] and any(s["at_limit"] for s in c["shifts"])
    rows = {r["name"]: r for r in c["targets"][0]["rows"]}
    assert not rows["train"]["met"] and rows["train"]["after"] < rows["train"]["target"]
    shown = c["targets"][1]  # objective: false
    assert (shown["name"], shown["calibrated"], [r["said"] for r in shown["rows"]]) == (
        "by_income",
        False,
        [["Low", "Train"]],
    )
    assert shown["rows"][0]["moves"] == [] and c["rows"] == 7  # it is not one of the rows to meet
    listed = {r["name"]: r["calibration"] for r in Workspace(made).runs()["runs"]}
    assert listed["tight"] == {"met": c["met"], "rows": 7} and listed["modes"] == {"met": 7, "rows": 7}


def test_a_target_row_shows_its_sample_and_whether_it_is_too_small_for_the_tolerance(city):
    rows = {r["name"]: r for r in report(city, "modes")["targets"][0]["rows"]}
    assert [rows[k]["sample"] for k in ("train", "walk", "bike")] == [300, 1_000_000, None]
    # with the standard errors, each a share of its target, and a row that its CSV says not to use
    path = city / "runs" / "modes" / "calibration" / "targets.csv"
    by_row = lambda **of: pl.col("row").replace_strict(of, default=None)
    csv = pl.read_csv(path).with_columns(error=by_row(train=0.2, walk=0.001), use=by_row(bike="no"))
    csv.with_columns(objective=pl.col("objective") & (pl.col("row") != "bike")).write_csv(path)
    target = report(city, "modes")["targets"][0]
    rows = {r["name"]: r for r in target["rows"]}
    assert rows["train"]["chance"] == pytest.approx(0.4 * rows["train"]["target"])
    assert (rows["train"]["small"], rows["walk"]["small"], rows["drive_alone"]["small"]) == (True, False, False)
    assert target["unused"] == ["Bike"] and "bike" not in rows


def test_a_row_of_bins_reads_as_a_range():
    target = {"from": "persons", "by": ["purpose", "lo", "hi"], "bins": "distance_to_work"}
    said = lambda *key: calibration._key_said(list(key), target, Words(), None)
    assert said("work", "0", "2.5")[1:] == ["0 to 2.5"] and said("work", "25", "inf")[1:] == ["25 or more"]
    assert said("work", "-inf", "0")[1:] == ["0 or less"]


def test_the_report_says_where_the_shifts_stand_now(city):
    assert main(["calibrate", "modes", str(city), "--name", "later", *OPT]) == 0
    assert report(city, "modes")["standing"] == {"is": "replaced", "run": "later"}
    csv = city / "packages" / "travel" / "models" / "tour_mode.csv"
    was = csv.read_text()
    assert main(["calibrate", "modes", str(city), "--accept", "--name", "later"]) == 0
    assert report(city, "later")["standing"]["is"] == "accepted"
    csv.write_text(was)
    assert report(city, "later")["standing"]["is"] == "dropped"


def test_a_calibration_of_an_earlier_version_opens_as_any_run(city):
    (city / "runs" / "modes" / "calibration" / "about.json").unlink()
    v = Workspace(city).run("modes")
    assert v["calibration"] is None and v["summaries"]


def test_a_run_that_is_no_calibration_has_no_report(city):
    assert main(["run", str(city), "--name", "plain", "--option", "households=80", "-q", "--no-compile"]) == 0
    assert report(city, "plain") is None
    assert {r["name"]: r["calibration"] for r in Workspace(city).runs()["runs"]}["plain"] is None
