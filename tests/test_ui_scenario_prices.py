"""The shadow prices of a model that a scenario finds another way, on the Scenarios sheet and in the AI chat: the sheet picks
the method, shows its settings, which the file sets, and keeps both through each edit of the scenario."""

import pytest
import yaml

from choicegraph.chat import project_summary
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import ChoicegraphError
from choicegraph.ui import scenario_sheet
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.promote import promote
from shadow_project import make

STEP = "workplace_location"
ROW = f"steps/{STEP}"


@pytest.fixture
def proj(tmp_path):
    root = make(tmp_path / "p", "method: simulation, max_iterations: 4")
    folder = root / "scenarios"
    folder.mkdir()
    both = {"coefficients": {STEP: {"pull": 1.0}}, "steps": {STEP: {"shadow_pricing": {"method": "expected"}}}}
    (folder / "expected.yaml").write_text(yaml.safe_dump(both))
    its = {"extends": "expected", "steps": {f"work.{STEP}": {"shadow_pricing": {"max_iterations": 30}}}}
    (folder / "longer.yaml").write_text(yaml.safe_dump(its))
    (folder / "policy.yaml").write_text("extends: expected\ncoefficients: {workplace_location: {pull: 2}}\n")
    return root


def do(root, op, column, **args):
    return Workspace(root).edit("", "", op, {"column": f"scenario/{column}", **args})


def found(root, name):
    """How a run of the scenario finds the prices."""
    (step,) = ProjectDecl.load(root, scenario=name).load_package("work").steps
    return step.options.get("shadow_pricing")


def test_the_sheet_shows_how_each_scenario_finds_them(proj):
    row = next(r for r in scenario_sheet.sheet(Workspace(proj))["rows"] if r["id"] == ROW)
    assert (row["base"], row["holds"], row["control"]["kind"]) == ("Simulation", "max_iterations 4", "method")
    names = dict(row["control"]["choices"])  # the methods of the step's kind, also in a project that extends no starter
    assert list(names) == ["expected", "simulation", "daysim", "ctramp", "no shadow prices"]
    said = {column: (cell["text"], cell["holds"]) for column, cell in row["cells"].items()}
    assert said == {"scenario/expected": ("expected", ""), "scenario/longer": ("expected", "max_iterations 30")}
    assert row["below"]["scenario/policy"] == {"text": "expected", "holds": "", "from": "expected"}


def pick(root, column, method, **args):
    return do(root, "set_cell", column, row=ROW, value=method, **args)


def test_the_sheet_picks_the_method(proj):
    offered = scenario_sheet.sheet(Workspace(proj))["offers"]["steps"]
    assert [r["id"] for r in offered] == [ROW]
    # another method comes alone, so that it starts from its own defaults; `was` is what the cell showed
    pick(proj, "longer", "ctramp", was="expected")
    assert found(proj, "longer") == {"method": "ctramp"}
    pick(proj, "policy", "no shadow prices")
    assert not found(proj, "policy")
    # the method of what it starts from brings its settings there
    pick(proj, "policy", "expected")
    pick(proj, "longer", "simulation")
    assert found(proj, "policy") == {"method": "expected"}
    assert found(proj, "longer") == {"method": "simulation"}
    pick(proj, "expected", "simulation")
    assert found(proj, "expected") == {"method": "simulation", "max_iterations": 4}
    pick(proj, "expected", "")  # as the project again
    assert "shadow_pricing" not in (proj / "scenarios" / "expected.yaml").read_text()
    for wrong, said in (
        ({"value": "magic"}, "pick one of"),
        ({"value": "ctramp", "was": "expected"}, "changed in the file"),
    ):
        with pytest.raises(ChoicegraphError, match=said):
            do(proj, "set_cell", "longer", row=ROW, **wrong)


def test_a_scenario_that_goes_leaves_them_to_those_that_start_from_it(proj):
    do(proj, "delete_scenario", "expected", others="keep")
    assert found(proj, "longer") == {"method": "expected", "max_iterations": 30}
    assert found(proj, "policy") == {"method": "expected"}


def test_a_renamed_scenario_and_a_copy_keep_them(proj):
    do(proj, "rename_scenario", "expected", name="balanced")
    Workspace(proj).edit("", "", "new_scenario", {"name": "copy", "like": "scenario/balanced"})
    assert found(proj, "balanced") == found(proj, "copy") == {"method": "expected"}


def test_such_a_scenario_is_not_made_the_project(proj):
    with pytest.raises(ChoicegraphError, match="put that under steps: of project.yaml first"):
        promote(proj, "expected", "today")
    assert found(proj, None) == {"method": "simulation", "max_iterations": 4}


def test_the_chat_is_told(proj):
    assert f"how the shadow prices of {STEP} are found (expected)" in project_summary.project(Workspace(proj))
