"""`choicegraph ui`, the order of the run: stages moved, put into loops and taken out, loops and flows added and taken
away, all written into run: of project.yaml, listed with the project's changes and taken back."""

import pytest

from choicegraph.core.editing.spec_edits import EditError
from choicegraph.ui.project_view import Workspace
from citydata import copy_city, copy_loop

PLAIN = "run: [travel, landuse, housing]   # travel first: landuse and housing read its accessibility\n"


@pytest.fixture
def city(tmp_path):
    return copy_city(tmp_path / "city", "travel", "landuse", "housing")


@pytest.fixture
def loop(tmp_path):
    return copy_loop(tmp_path / "loop")


@pytest.fixture
def child(loop):
    file = loop.parent / "child" / "project.yaml"
    file.parent.mkdir()
    file.write_text("name: child\nextends: ../loop\n")
    return file


def shown(ws, flow=None):
    return ws.arranged(flow)["run"]


def put(ws, run, flow=None, **more):
    return ws.edit("", None, "arrange", {"run": run, "flow": flow, **more})


def items(out):
    return [(i["name"], i["at"], i["was"], i["now"]) for g in out["changes"]["groups"] for i in g["items"]]


def run_lines(project):
    text = (project / "project.yaml").read_text()
    return text[text.index("\nrun:") + 1 :]


def test_two_packages_change_places_and_the_order_goes_back_to_its_own_line(city):
    ws = Workspace(city)
    before = (city / "project.yaml").read_bytes()
    travel, landuse, housing = shown(ws)
    out = put(ws, [travel, housing, landuse], was=[travel, landuse, housing])
    assert run_lines(city) == PLAIN.replace("landuse, housing]", "housing, landuse]")
    assert shown(ws) == [travel, housing, landuse]
    assert items(out) == [("order of the run", "", "travel, landuse, housing", "travel, housing, landuse")]
    (group,) = out["changes"]["groups"]
    assert (group["step"], group["name"]) == ("run:", "Order of the run")

    ws.undo({"items": [group["items"][0]["id"]]})
    assert (city / "project.yaml").read_bytes() == before
    ws.undo({"bring_back": True})
    assert shown(ws) == [travel, housing, landuse]


def test_a_loop_is_put_around_stages_and_taken_out_again(city):
    ws = Workspace(city)
    before = (city / "project.yaml").read_bytes()
    travel, landuse, housing = shown(ws)
    put(ws, [travel, {"loop": "prices", "steps": [landuse, housing]}])
    assert run_lines(city) == (
        "run:   # travel first: landuse and housing read its accessibility\n"
        "  - travel\n"
        "  - loop:\n"
        "      name: prices\n"
        "      max_iterations: 10\n"
        "      until: {demand_change: 0.01}\n"
        "      steps: [landuse, housing]\n"
    )
    (made,) = ws.steps()["loops"]
    assert (made["name"], made["max_iterations"], made["demand_change"]) == ("prices", "10", "1")
    assert put(ws, [travel, landuse, housing])["changes"]["groups"] == []
    assert (city / "project.yaml").read_bytes() == before


def test_a_stage_moves_over_the_edge_of_a_loop_with_the_comments_left_where_they_are(loop):
    ws = Workspace(loop)
    before = run_lines(loop)
    (tours, box) = shown(ws)
    put(ws, [{"loop": "demand_supply", "steps": [tours, *box["steps"]]}])
    assert run_lines(loop) == before.replace("  - travel.tours\n", "").replace(
        "[travel.dem", "[travel.tours, travel.dem"
    )
    put(ws, [tours, box])
    assert run_lines(loop) == before


def test_what_a_run_cannot_be_is_refused_and_nothing_is_written(loop):
    ws = Workspace(loop)
    before = (loop / "project.yaml").read_bytes()
    tours, box = shown(ws)
    for run, why in [
        ([tours, {"loop": "demand_supply", "steps": []}], "take the loop out instead"),
        ([tours, tours, box], "runs once"),
        ([tours, box, "travel.other"], "no stage travel.other"),
        ([tours, {**box, "loop": "a b"}], "not a name"),
        ([], "one at least"),
    ]:
        with pytest.raises(EditError, match=why):
            put(ws, run)
    with pytest.raises(EditError, match="changed in the file meanwhile"):
        put(ws, [box, tours], was=[box, tours])
    assert (loop / "project.yaml").read_bytes() == before


def test_the_last_stage_of_a_package_stays(city):
    ws = Workspace(city)
    travel, landuse, _ = shown(ws)
    with pytest.raises(EditError, match="last stage of housing"):
        put(ws, [travel, landuse])


def test_flows_are_added_arranged_and_taken_out(loop):
    ws = Workspace(loop)
    before = run_lines(loop)
    tours, box = shown(ws)
    out = ws.edit("", None, "add_flow", {"flow": "once"})
    assert ws.arranged("once")["flows"] == ["default", "once"] and shown(ws, "once") == [tours, box]
    assert [i[:3] for i in items(out)] == [("order of the run", "in once", None)]
    put(ws, [tours, *box["steps"]], flow="once")
    assert shown(ws, "once") == [tours, *box["steps"]] and shown(ws) == [tours, box]
    put(ws, [tours], flow="once")
    assert ws.arranged("once")["out"] == box["steps"]
    with pytest.raises(EditError, match="a flow once already"):
        ws.edit("", None, "add_flow", {"flow": "once"})

    ws.edit("", None, "delete_flow", {"flow": "once"})
    assert run_lines(loop) == before
    with pytest.raises(EditError, match="one flow at least"):
        ws.edit("", None, "delete_flow", {"flow": "default"})


def test_a_project_that_extends_gets_run_copied_until_it_runs_the_same_again(child):
    ws = Workspace(child.parent)
    tours, box = shown(ws)
    assert ws.arranged(None)["from"] == "../loop"
    put(ws, [tours, *box["steps"]])
    assert "run:" in child.read_text() and ws.arranged(None)["from"] is None
    put(ws, [tours, box])
    assert child.read_text() == "name: child\nextends: ../loop\n"
    put(ws, [tours, *box["steps"]])
    ws.undo({"all": True})
    assert child.read_text() == "name: child\nextends: ../loop\n"


def test_an_order_from_before_the_app_started_goes_back_to_the_parents(child):
    tours, box = shown(Workspace(child.parent))
    put(Workspace(child.parent), [tours, *box["steps"]])
    ws = Workspace(child.parent)
    (item,) = ws.changes()["groups"][0]["items"]
    assert (item["here"], item["older"]) == (False, True)
    assert items(ws.undo({"all": True})) == [] and shown(ws) == [tours, box]
    assert "max_iterations: 12" in child.read_text()  # the run: it had stays, and the loop has its own limits again
