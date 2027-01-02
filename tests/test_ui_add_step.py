"""`choicegraph ui`, a step added to the run: a ready one, one of another starter, or a new one of each kind, written into
the project's files, listed with its changes and taken back with the files that the app made."""

import shutil

import pytest

import choicegraph
from choicegraph.core.editing.spec_edits import EditError
from choicegraph.core.packages.extensions import starters
from choicegraph.ui import add_step
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

BLANKS = {
    "yes_or_no": {"name": "owns_ebike", "who": "persons", "says": "Each person owns an e-bike, or not."},
    "one_of_a_list": {"name": "coffees", "who": "persons", "options": "none, one, more"},
    "one_of_the_zones": {"name": "gym_zone", "who": "persons", "where": "zones", "size": "parking_cost"},
    "shares": {"name": "shoes", "who": "persons", "options": "walking, running"},
    "python": {"name": "steps_a_day", "who": "persons"},
}


@pytest.fixture
def city(tmp_path):
    return copy_city(tmp_path / "city")


@pytest.fixture
def region(tmp_path):
    folder = tmp_path / "region"
    folder.mkdir()
    (folder / "project.yaml").write_text("name: region\nextends: activitysim/mtc\n")
    return folder


def blank(kind, after, **more):
    return {"from": "blank", "kind": kind, "after": after, **BLANKS[kind], **more}


def add(ws, args):
    return ws.edit("", None, "add_step", args)


def files(project):
    return {str(f.relative_to(project).as_posix()): f.read_text() for f in project.rglob("*") if f.is_file()}


def items(out):
    return [(i["kind"], i["name"], i["was"], i["now"]) for g in out["changes"]["groups"] for i in g["items"]]


def labels(ws):
    return [s["label"] for s in ws.steps()["steps"]]


@pytest.mark.parametrize("kind", BLANKS)
def test_a_new_step_of_each_kind_fits_and_runs(city, kind):
    ws, name = Workspace(city), BLANKS[kind]["name"]
    out = add(ws, blank(kind, "travel.make_tours"))
    assert out["added"] == f"travel.{name}" and not out["step"].get("error")
    assert labels(ws)[1] == name and not ws.project()["problems"]
    run = choicegraph.open(city, options={"households": 60, "firms": 40})
    run.simulate()
    assert run.view("persons")[name].null_count() == 0


def test_the_new_step_is_one_change_and_its_undo_takes_the_files_too(city):
    ws, before = Workspace(city), files(city)
    out = add(ws, blank("yes_or_no", "travel.make_tours"))
    assert items(out) == [("step", "the step", None, "after make_tours")]
    assert labels(ws)[labels(ws).index("make_tours") + 1] == "owns_ebike"
    made = files(city)
    assert set(made) - set(before) == {f"packages/travel/models/owns_ebike.{x}" for x in ("yaml", "csv")}
    out = ws.undo({"items": [out["changes"]["groups"][0]["items"][0]["id"]]})
    assert not out["changes"]["total"] and files(city) == before
    ws.undo({"bring_back": True})
    assert files(city) == made and "owns_ebike" in labels(ws)


def test_what_is_edited_in_a_new_step_is_listed_beside_it_and_goes_with_it(city):
    ws, before = Workspace(city), files(city)
    sid = add(ws, blank("yes_or_no", "travel.make_tours"))["added"]
    out = ws.edit(sid, None, "set_cells", {"cells": [{"line": 2, "expect": "asc", "column": "yes", "value": "-1.5"}]})
    assert ("number", "asc", "0", "-1.5") in items(out)
    ws.undo({"all": True})
    assert files(city) == before


def test_a_step_that_was_taken_out_is_ready_again(city):
    ws = Workspace(city)
    sid = add(ws, blank("yes_or_no", "travel.make_tours"))["added"]
    ws.undo({"all": True})
    assert "owns_ebike" not in [r["name"] for r in add_step.ready(ws)["own"]]  # its files are gone
    ws.undo({"bring_back": True})
    project = city / "project.yaml"
    project.write_text(project.read_text().partition("steps:")[0])
    ws = Workspace(city)
    row = next(r for r in add_step.ready(ws)["own"] if r["name"] == "owns_ebike")
    assert row["says"] == BLANKS["yes_or_no"]["says"] and row["package"] == "travel"
    assert add(ws, {"from": "own", "name": "owns_ebike", "after": "travel.tour_mode"})["added"] == sid


@pytest.mark.slow  # reads two starters
def test_the_page_offers_what_the_files_have_and_the_run_has_not(region):
    out = add_step.ready(Workspace(region))
    own = {r["name"]: r for r in out["own"]}
    assert "trip_scheduling_choice" in own and "cdap_joint_tour" not in own and "cdap" not in own
    assert own["trip_scheduling_choice"]["after"] == "activitysim.trip_scheduling"
    sandag = {r["name"]: r for g in out["others"] if g["starter"] == "activitysim/sandag" for r in g["rows"]}
    assert sandag["work_from_home"]["after"] == "activitysim.auto_ownership"
    assert all(r["says"] and r["after"] for r in [*out["own"], *(r for g in out["others"] for r in g["rows"])])


@pytest.mark.slow  # reads two starters
def test_a_step_of_another_starter_comes_with_its_files(region):
    ws, before = Workspace(region), files(region)
    args = {"from": "activitysim/sandag", "name": "av_ownership", "package": "activitysim"}
    args["after"] = "activitysim.auto_ownership"
    out = add(ws, args)
    assert "packages/activitysim/models/av_ownership.yaml" in files(region)
    assert [i[0] for i in items(out)] == ["step"]
    ws.undo({"all": True})
    assert files(region) == before


def test_looking_whether_a_step_fits_writes_nothing(city):
    ws, before = Workspace(city), files(city)
    assert add_step.checked(ws, blank("yes_or_no", "travel.make_tours")) == {"problems": []} and files(city) == before


@pytest.mark.slow  # reads two starters
def test_what_would_not_fit_is_said_before_the_step_is_added(region):
    args = {"from": "activitysim/sandag", "name": "work_from_home", "after": "activitysim.auto_ownership"}
    said = add_step.checked(Workspace(region), args)["problems"]
    assert said and "persons does not declare" in said[0]


@pytest.mark.parametrize(
    ("args", "says"),
    [
        (blank("yes_or_no", "travel.make_tours", name="Owns ebike"), "is not a name for a step"),
        (blank("yes_or_no", "travel.make_tours", name="tour_mode"), "has a step tour_mode already"),
        (blank("yes_or_no", "travel.make_tours", who="cats"), "no table 'cats'"),
        (blank("one_of_a_list", "travel.make_tours", options="one"), "two alternatives at least"),
        (blank("one_of_a_list", "travel.make_tours", options="a, a"), "the same name"),
        (blank("one_of_the_zones", "travel.make_tours", size="nothing"), "what draws people"),
        (blank("yes_or_no", "travel.nowhere"), "no step travel.nowhere"),
        ({"from": "nowhere", "name": "x", "after": "travel.make_tours"}, "no starter nowhere"),
        ({"from": "own", "name": "x", "after": "travel.make_tours"}, "no file models/x.yaml"),
    ],
)
def test_what_can_not_be_added_is_refused_and_nothing_is_written(city, args, says):
    ws, before = Workspace(city), files(city)
    with pytest.raises(EditError, match=says):
        add(ws, args)
    assert files(city) == before


def test_first_in_the_run(city):
    ws = Workspace(city)
    add(ws, blank("shares", ""))
    assert labels(ws)[0] == "shoes"


def test_a_new_one_can_be_drawn_to_any_column_of_numbers(city):
    tables = {t["name"]: t for t in add_step.ready(Workspace(city))["tables"]}
    assert "parking_cost" in tables["zones"]["numbers"] and "income_group" not in tables["persons"]["numbers"]


def test_a_rule_for_an_option_called_yes_is_written_in_quotes(city):
    ws = Workspace(city)
    sid = add(ws, blank("yes_or_no", "travel.make_tours"))["added"]
    ws.edit(sid, None, "set_formula", {"section": "availability", "under": "yes", "text": "chooser.age >= 18"})
    text = files(city)["packages/travel/models/owns_ebike.yaml"]
    assert "availability:\n  'yes': chooser.age >= 18\n" in text and not ws.project()["problems"]


@pytest.mark.slow  # the whole of a starter
def test_a_project_that_has_its_starters_files_lists_the_step_in_its_package(tmp_path):
    folder = tmp_path / "copy"
    shutil.copytree(starters()["activitysim/mtc"], folder)
    ws, listed = Workspace(folder), "packages/activitysim/package.yaml"
    before = files(folder)
    assert "cdap_joint_tour" not in [r["name"] for r in add_step.ready(ws)["own"]]
    add(ws, {"from": "own", "name": "trip_scheduling_choice", "after": "activitysim.trip_scheduling"})
    after = files(folder)
    assert {f for f in after if after[f] != before.get(f)} == {listed}
    assert labels(ws)[labels(ws).index("trip_scheduling") + 1] == "trip_scheduling_choice"
    ws.undo({"all": True})
    assert files(folder) == before
