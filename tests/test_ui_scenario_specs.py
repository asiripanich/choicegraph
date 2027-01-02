"""A scenario with specs of its own on the Scenarios sheet: its files are renamed, copied and deleted with it."""

import pytest
import yaml

from choicegraph.core.editing.spec_edits import EditError
from choicegraph.core.settings.coefficient_rows import cells
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.ui import swap_with_project
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

SPEC, CSV = "travel/models/tour_mode.yaml", "travel/models/tour_mode.csv"
TERM, ROW = "  - p.b_one_car[alt] * (hh.cars == 1)\n", "b_one_car,,,-0.4,,,,,,,\n"


@pytest.fixture
def city(tmp_path):
    """The test city with the scenario `fewer`, whose mode choice has a term less."""
    root = copy_city(tmp_path / "city")
    folder = root / "scenarios/fewer/travel/models"
    folder.mkdir(parents=True)
    for file, old in ((SPEC, TERM), (CSV, ROW)):
        text = (root / "packages" / file).read_text()
        assert old in text
        (root / "scenarios/fewer" / file).write_text(text.replace(old, ""))
    say(root, "fewer", {"specs": "fewer", "coefficients": {"tour_mode": {"b_pass": 0.9}}})
    return root


def say(root, name, body):
    (root / "scenarios" / f"{name}.yaml").write_text(yaml.safe_dump(body, sort_keys=False))


def do(root, op, column="", **args):
    return Workspace(root).edit("", "", op, {"column": f"scenario/{column}", **args})


def there(root):
    home = root / "scenarios"
    return sorted(p.relative_to(home).as_posix() for p in home.rglob("*"))


def files(name):
    folders = [f"{name}/travel/models", f"{name}/travel", name]
    return sorted([f"{name}.yaml", f"{name}/{SPEC}", f"{name}/{CSV}", *folders])


def numbers(root, name):
    return {c.shown: c.value for c in cells(ProjectDecl.load(root, scenario=name).load_package("travel"), "tour_mode")}


def test_the_sheet_says_what_it_brings(city):
    heads = {c["name"]: c for c in Workspace(city).edit("", "", "new_scenario", {"name": "plain"})["sheet"]["columns"]}
    assert heads["fewer"]["specs"] == [CSV, SPEC] and heads["plain"]["specs"] == []
    assert heads["fewer"]["files"] == ["scenarios/fewer.yaml", f"scenarios/fewer/{CSV}", f"scenarios/fewer/{SPEC}"]


def test_its_folder_goes_with_it(city):
    was = numbers(city, "fewer")
    do(city, "new_scenario", name="copy", like="scenario/fewer")
    assert there(city) == sorted([*files("copy"), *files("fewer")]) and numbers(city, "copy") == was
    do(city, "rename_scenario", "fewer", name="other")
    assert there(city) == sorted([*files("copy"), *files("other")]) and numbers(city, "other") == was
    do(city, "delete_scenario", "copy")
    assert there(city) == files("other")


def test_what_starts_from_it_keeps_its_models_when_it_goes(city):
    say(city, "dear", {"extends": "fewer", "coefficients": {"tour_mode": {"b_cost": -0.7}}})
    was = numbers(city, "dear")
    do(city, "delete_scenario", "fewer", others="keep")
    assert there(city) == files("dear") and numbers(city, "dear") == was
    assert "b_one_car[drive_alone]" not in was and (was["b_cost"], was["b_pass"]) == (-0.7, 0.9)


def test_one_of_a_project_that_this_one_extends_is_copied_whole(city, tmp_path):
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text(yaml.safe_dump({"extends": str(city)}))
    was = numbers(child, "fewer")
    do(child, "describe_scenario", "fewer", says="a term less")
    assert there(child) == files("fewer") and numbers(child, "fewer") == was


def test_it_does_not_become_the_project(city):
    with pytest.raises(EditError, match="fewer has models of its own .travel/models/tour_mode.yaml.: put those files"):
        swap_with_project.swap(swap_with_project.Files(city), city, "fewer")
