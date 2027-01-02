"""`choicegraph ui` loop limits: the most passes of a loop and the share of demand it stops under, written into run: of
project.yaml where they stand, listed with the project's changes and taken back."""

import pytest

from choicegraph.core.editing.spec_edits import EditError
from choicegraph.ui.loop_settings import set_limit
from choicegraph.ui.project_view import Workspace
from citydata import copy_loop

HEAD = "name: p\n"
BLOCK = """run:
  - travel.tours
  - loop:
      name: again
      max_iterations: 10   # at most
      until: {demand_change: 0.01}   # why it stops
      steps: [travel.demand]
"""
ONE_LINE = "run:\n  - loop: {name: again, max_iterations: 10, steps: [travel.demand]}  # the loop\n"
DEEP = """run:
  main:
    - loop:
        name: again
        max_iterations: 10
        until:
          demand_change: 0.01   # why it stops
        steps: [travel.demand]
"""


def limit(body, key, value, flow="default"):
    return set_limit(HEAD + body, flow, "again", key, value).removeprefix(HEAD)


def test_only_the_number_changes_where_it_stands():
    assert limit(BLOCK, "max_iterations", 25) == BLOCK.replace("10   # at most", "25   # at most")
    assert limit(BLOCK, "demand_change", 0.005) == BLOCK.replace("0.01}", "0.005}")
    assert limit(DEEP, "demand_change", 0.2, "main") == DEEP.replace("0.01   # why", "0.2   # why")
    assert limit(ONE_LINE, "max_iterations", 3) == ONE_LINE.replace("10", "3")


def test_no_stopping_rule_is_written_as_an_empty_until_so_that_its_comment_stays():
    off = limit(BLOCK, "demand_change", None)
    assert off == BLOCK.replace("{demand_change: 0.01}", "{}")
    assert limit(off, "demand_change", 0.01) == BLOCK
    assert limit(DEEP, "demand_change", None, "main") == DEEP.replace(
        "until:\n          demand_change: 0.01   # why", "until: {}  # why"
    )


def test_a_loop_without_until_gets_one_under_max_iterations():
    added = "      max_iterations: 10   # at most\n      until: {demand_change: 0.02}\n"
    bare = BLOCK.replace("      until: {demand_change: 0.01}   # why it stops\n", "")
    assert limit(bare, "demand_change", 0.02) == bare.replace("      max_iterations: 10   # at most\n", added)
    assert limit(ONE_LINE, "demand_change", 0.02) == ONE_LINE.replace("10,", "10, until: {demand_change: 0.02},")
    empty = BLOCK.replace("{demand_change: 0.01}   ", "")
    assert limit(empty, "demand_change", 0.02) == BLOCK.replace("0.01}   ", "0.02} ")


def test_a_tab_before_a_comment_which_a_run_reads_stops_no_edit():
    tabs = BLOCK.replace("   #", "\t#")
    assert limit(tabs, "max_iterations", 25) == tabs.replace("10\t# at most", "25\t# at most")
    assert limit(tabs, "demand_change", None) == tabs.replace("{demand_change: 0.01}", "{}")
    deep = DEEP.replace("   #", "\t#")
    assert limit(deep, "demand_change", 0.2, "main") == deep.replace("0.01", "0.2")


def test_a_number_that_another_place_reads_through_an_alias_is_refused():
    body = BLOCK.replace("max_iterations: 10", "max_iterations: &n 10") + "seed: *n\n"
    with pytest.raises(EditError, match="by hand"):
        limit(body, "max_iterations", 3)


@pytest.fixture
def city(tmp_path):
    return copy_loop(tmp_path / "city")


@pytest.fixture
def project(city, tmp_path):
    """The project.yaml of a project that extends the city."""
    file = tmp_path / "child" / "project.yaml"
    file.parent.mkdir()
    file.write_text("name: child\nextends: ../city\n")
    return file


def put(ws, key, value, was=None):
    return ws.edit("", None, "set_loop", {"loop": "demand_supply", "key": key, "value": value, "was": was})


def items(out):
    return [(i["name"], i["was"], i["now"]) for g in out["changes"]["groups"] for i in g["items"]]


def boxes(ws):
    (loop,) = ws.steps()["loops"]
    return loop["max_iterations"], loop["demand_change"], loop["from"]


def test_an_edit_shows_at_once_is_listed_and_goes_back(city):
    ws = Workspace(city)
    project = city / "project.yaml"
    before = project.read_bytes()
    assert boxes(ws) == ("12", "5", None)

    put(ws, "max_iterations", "7", was="12")
    out = put(ws, "demand_change", "0.5 %")
    assert boxes(ws) == ("7", "0.5", None)
    assert items(out) == [("most passes", "12", "7"), ("stop once demand moves under", "5%", "0.5%")]
    (group,) = out["changes"]["groups"]
    assert group["name"] == "Loop demand_supply" and out["changes"]["counts"] == {"loop:demand_supply": 2}

    passes = group["items"][0]["id"]
    assert items(ws.undo({"items": [passes]})) == [("stop once demand moves under", "5%", "0.5%")]
    assert boxes(ws) == ("12", "0.5", None)
    ws.undo({"step": "loop:demand_supply"})
    assert project.read_bytes() == before
    ws.undo({"bring_back": True})
    assert boxes(ws) == ("12", "0.5", None)


def test_a_wrong_number_and_one_that_changed_meanwhile_are_refused(city):
    ws = Workspace(city)
    before = (city / "project.yaml").read_bytes()
    for key, value, why in [
        ("max_iterations", "0", "whole number of 1 or more"),
        ("max_iterations", "2.5", "whole number"),
        ("max_iterations", "", "not blank"),
        ("demand_change", "0", "above 0"),
        ("demand_change", "soon", "above 0"),
    ]:
        with pytest.raises(EditError, match=why):
            put(ws, key, value)
    with pytest.raises(EditError, match="changed in the file while you typed: it is 12 now"):
        put(ws, "max_iterations", "3", was="10")
    assert (city / "project.yaml").read_bytes() == before


def test_a_number_typed_over_one_that_was_just_saved_is_no_change_of_the_file_meanwhile(city):
    """The page says what the box held, which is what was typed there: the file has 0.005 for 0.5 %."""
    ws = Workspace(city)
    put(ws, "demand_change", "0.5 %", was="5")
    put(ws, "demand_change", "0.60", was="0.5 %")
    put(ws, "demand_change", "", was="0.60")
    put(ws, "demand_change", "1", was="")
    put(ws, "max_iterations", "07", was="12")
    put(ws, "max_iterations", "8", was="07")
    assert boxes(ws) == ("8", "1", None)
    with pytest.raises(EditError, match="changed in the file while you typed: it is 1 now"):
        put(ws, "demand_change", "2", was="")


def test_a_project_that_extends_gets_run_copied_until_it_says_the_same_again(city, project):
    parent = (city / "project.yaml").read_bytes()
    ws = Workspace(project.parent)
    assert boxes(ws) == ("12", "5", "../city")

    assert items(put(ws, "max_iterations", "4")) == [("most passes", "12", "4")]
    assert "max_iterations: 4" in project.read_text() and "# stop when under 5%" in project.read_text()
    assert boxes(ws) == ("4", "5", None) and (city / "project.yaml").read_bytes() == parent
    assert items(put(ws, "max_iterations", "12")) == []
    assert project.read_text() == "name: child\nextends: ../city\n"

    put(ws, "demand_change", "")
    assert items(put(ws, "max_iterations", "4")) == [
        ("most passes", "12", "4"),
        ("stop once demand moves under", "5%", "off"),
    ]
    ws.undo({"all": True})
    assert project.read_text() == "name: child\nextends: ../city\n"


def test_the_comments_that_end_a_new_project_stay_when_run_goes_again(project):
    listed = "extends: ../city\n\n# seed: 1\n\n# coefficients:\n#   tour_mode:\n#     asc[walk]: 1\n"
    project.write_text(listed)
    ws = Workspace(project.parent)
    put(ws, "max_iterations", "4")
    assert project.read_text().startswith(listed + "\n") and boxes(ws) == ("4", "5", None)
    ws.undo({"all": True})
    assert project.read_text() == listed

    put(ws, "max_iterations", "4")
    project.write_text(project.read_text().replace("# seed: 1", "seed: 1"))  # by hand, beside it
    ws.undo({"all": True})
    assert project.read_text() == listed.replace("# seed: 1", "seed: 1")


def test_a_number_changed_before_the_app_started_can_go_back_to_that_or_to_the_parents(project):
    put(Workspace(project.parent), "max_iterations", "8")  # an app that has stopped since
    before = project.read_text()

    ws = Workspace(project.parent)
    out = put(ws, "max_iterations", "4")
    (item,) = out["changes"]["groups"][0]["items"]
    assert (item["was"], item["now"], item["held"], item["here"], item["older"]) == ("12", "4", "8", True, True)
    assert items(ws.undo({"all": True, "made_here": True})) == [("most passes", "12", "8")]
    assert project.read_text() == before
    assert items(ws.undo({"all": True})) == [] and boxes(ws) == ("12", "5", None)  # the run: it had stays


def test_what_a_loop_keeps_and_is_for_are_set_and_leave_no_line_behind(city):
    ws, project = Workspace(city), city / "project.yaml"
    before = project.read_bytes()
    (loop,) = ws.steps()["loops"]
    assert (loop["keep_versions"], loop["description"]) == ("2", "")
    put(ws, "keep_versions", "all")
    out = put(ws, "description", "until travel times: settle", was="")
    text = project.read_text(encoding="utf-8")
    assert "keep_versions: all\n" in text and "description: 'until travel times: settle'\n" in text
    assert items(out) == [
        ("versions of the skims kept", "2", "all"), ("what the loop is for", "nothing", "until travel times: settle"),
    ]  # fmt: skip
    assert [ws.steps()["loops"][0][k] for k in ("keep_versions", "description")] == [
        "all",
        "until travel times: settle",
    ]
    put(ws, "keep_versions", "")  # the standard again, which needs no line
    put(ws, "description", "")
    assert project.read_bytes() == before
    put(ws, "keep_versions", "3")
    ws.undo({"step": "loop:demand_supply"})
    assert project.read_bytes() == before
    with pytest.raises(EditError, match="1 or more, or all, not none"):
        put(ws, "keep_versions", "none")


def test_a_setting_that_the_file_writes_is_replaced_where_it_stands():
    body = "run:\n  - loop:\n      name: again\n      max_iterations: 10\n      keep_versions: 3  # disk\n      description: |\n        Two\n        lines\n      steps: [travel.demand]\n"
    assert limit(body, "keep_versions", 2).splitlines()[-5] == "      keep_versions: 2  # disk"
    assert "      description: one\n      steps:" in limit(body, "description", "one")
