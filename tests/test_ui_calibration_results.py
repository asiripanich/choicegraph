"""`choicegraph ui`: the report of a calibration, read from the folder that `choicegraph calibrate` wrote."""

import json
import shutil

import polars as pl
import pytest

import calibration_city
from choicegraph.cli import main
from choicegraph.ui import calibration_results
from choicegraph.ui.plain_names import Words
from choicegraph.ui.project_view import Workspace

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


@pytest.mark.slow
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


def test_a_target_row_shows_its_sample_and_whether_it_is_few(made):
    c = report(made, "modes")
    rows = {r["name"]: r for r in c["targets"][0]["rows"]}
    # its own observations, and all those that its share is of
    assert {r["whole"] for r in rows.values()} == {300}
    assert all(r["sample"] == pytest.approx(300 * r["target"]) for r in rows.values())
    # held to twice its error, which is wider than the tolerance the target asks for
    train = rows["train"]
    assert train["asked"] == 0.005 and train["tolerance"] == pytest.approx(2 * train["error"] * train["target"])
    least = min(rows.values(), key=lambda r: r["target"])
    assert least["few"] >= 1 and rows["drive_alone"]["few"] == 0
    assert [r["few"] for r in rows.values()] == [(r["error"] >= 0.25) + (r["error"] > 0.5) for r in rows.values()]
    assert {r["sample"] for r in report(made, "tight")["targets"][1]["rows"]} == {None}  # a CSV with no n


def test_a_row_that_its_file_says_not_to_use_is_named_and_not_counted(city):
    csv = city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv"
    use = pl.when(pl.col("tour_mode") == "bike").then(pl.lit("no")).otherwise(pl.lit("yes"))
    pl.read_csv(csv).with_columns(use=use).write_csv(csv)
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    c = report(city, "modes")
    assert c["targets"][0]["unused"] == ["Bike"] and c["rows"] == 6 and c["targets"][0]["left_out"] == []


def test_a_row_of_bins_reads_as_a_range():
    target = {"from": "persons", "by": ["purpose", "lo", "hi"], "bins": "distance_to_work"}
    said = lambda *key: calibration_results._key_said(list(key), target, Words(), None)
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


# --------------------------------------------------------------------- what one will do, on the Run screen
def test_a_calibration_says_what_it_will_do_before_it_runs(made):
    ws = Workspace(made)
    assert [(c["name"], c["description"]) for c in ws.calibrations()["calibrations"]] == [
        ("modes", "mode shares to invented targets"),
        ("tight", "mode shares to invented targets"),
    ]
    said = ws.calibration("tight")
    json.dumps(said, allow_nan=False)
    plan = said["plan"]
    assert (said["file"], said["passes"], said["problems"]) == ("calibrations/tight/calibration.yaml", 6, [])
    assert (plan["again"], plan["steps"]) == (["travel.tour_mode"], len(ws.steps()["steps"]))
    aim, only = plan["targets"]
    assert (aim["name"], aim["models"], len(aim["rows"])) == ("mode_shares", ["travel.tour_mode"], 7)
    train = next(r for r in aim["rows"] if r["said"] == ["Train"])
    written = {r["said"][0]: r for r in report(made, "tight")["targets"][0]["rows"]}["Train"]
    same = ("target", "tolerance", "sample", "whole", "few")
    assert {k: train[k] for k in same} == {k: pytest.approx(written[k]) for k in same}
    assert not only["calibrated"] and only["rows"][0]["sample"] is None
    assert [(s["said"], s["steps"], s["lowest"], s["highest"]) for s in plan["shifts"]][0] == (
        "asc: Train",
        ["travel.tour_mode"],
        -0.1,
        0.1,
    )
    # what it declares for itself does not stay in the project the app shows
    assert "by_income" not in ws.state().loaded.declarations.packages["travel"].summaries


def test_a_calibration_that_cannot_run_says_why(city):
    (city / "calibrations" / "modes" / "calibration.yaml").write_text("targets: [mode_shares]\nparameter: []\n")
    path = city / "calibrations" / "tight" / "calibration.yaml"
    path.write_text(path.read_text().replace("asc[*/train|bike|walk]", "ask[*/train]"))
    ws = Workspace(city)
    listed = {c["name"]: c["error"] for c in ws.calibrations()["calibrations"]}
    assert "did you mean 'parameters'" in listed["modes"] and listed["tight"] is None
    said = ws.calibration("tight")
    assert said["plan"] is None and "ask" in said["problems"][0]
