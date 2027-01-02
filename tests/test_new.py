"""`choicegraph new`: a project folder from a starter, a full copy of it or one that extends it."""

import re
from pathlib import Path

import pytest
import yaml

from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.core.packages.extensions import starters
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.schema import schema
from citydata import CITY, child_of, copy_city

REPO = Path(__file__).resolve().parent.parent
TRAVEL = Path("packages/travel")
COMMON = "\n# What people change most."  # heads the settings that a new project.yaml lists as comments


def files(folder: Path) -> dict[str, str]:
    """The files of a project folder, by their path in it."""
    found = (p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    return {p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8") for p in found}


def write(folder: Path, texts: dict[str, str]) -> None:
    for name, text in texts.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")


def without_hashes(text: str) -> str:
    """A new project.yaml with every setting that it lists as a comment put to use."""
    head, _, often = text.partition("concepts/packages.html\n")
    return head + "\n" + re.sub(r"(?m)^# ", "", often)


@pytest.mark.parametrize("starter", ["mtc", "sandag"])
def test_a_new_project_has_every_file_of_its_starter(tmp_path, capsys, starter):
    mine = tmp_path / "mine"
    assert main(["new", str(mine), "--from", starter]) == 0
    assert (
        f"a copy of {starter}; its models and their coefficients are in {mine / 'packages'}" in capsys.readouterr().out
    )
    have, theirs = files(mine), files(starters()[f"activitysim/{starter}"])
    own = {"README.md", "inputs/README.md", ".gitignore"}
    assert have.keys() - own == theirs.keys() - {"README.md", "new.yaml"}
    assert [f for f in have.keys() - own - {"project.yaml"} if have[f] != theirs[f]] == []  # comments too
    assert have["project.yaml"].startswith(theirs["project.yaml"] + COMMON)
    assert (mine / "runs").is_dir() and "inputs/" in have[".gitignore"].splitlines()
    named = re.findall(r"(?m)`([^`]+)` \|$", have["README.md"])  # it says where to look
    assert len(named) == 5 and [path for path in named if not (mine / path).exists()] == []


def test_a_project_that_extends_its_starter_holds_only_what_it_changes(tmp_path, capsys):
    thin = tmp_path / "thin"
    assert main(["new", str(thin), "--extends", "mtc"]) == 0
    assert "extends mtc, and holds only what you change" in capsys.readouterr().out
    assert yaml.safe_load((thin / "project.yaml").read_text()) == {"extends": "activitysim/mtc"}
    assert files(thin).keys() == {"README.md", "inputs/README.md", ".gitignore", "project.yaml"}
    assert main(["config", str(thin)]) == 0  # reads the starter through extends:
    assert "extends activitysim/mtc" in capsys.readouterr().out
    # a project folder is a starter too, extended by path
    kid = tmp_path / "kid"
    assert main(["new", str(kid), "--extends", str(thin)]) == 0
    assert "extends: ../thin" in (kid / "project.yaml").read_text()


def test_what_new_refuses(tmp_path, capsys):
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "a").write_text("")
    assert main(["new", str(tmp_path / "taken")]) == 2 and "not empty" in capsys.readouterr().err
    for option in ("--from", "--extends"):
        assert main(["new", str(tmp_path / "x"), option, "nope"]) == 2
        assert "nope is no project folder" in (said := capsys.readouterr().err) and "starters: mtc, sandag" in said
    with pytest.raises(SystemExit):
        main(["new", str(tmp_path / "x"), "--from", "mtc", "--extends", "mtc"])
    assert not (tmp_path / "x").exists()


@pytest.mark.slow  # the check of a whole starter
@pytest.mark.parametrize("starter, kind", [("mtc", "--from"), ("mtc", "--extends"), ("sandag", "--from")])
def test_the_settings_that_a_new_project_lists_as_comments_work(tmp_path, starter, kind):
    root = tmp_path / "mine"
    assert main(["new", str(root), kind, starter]) == 0
    file = root / "project.yaml"
    file.write_text(without_hashes(file.read_text()))
    listed = yaml.safe_load(file.read_text())
    assert listed.keys() >= {"sample", "seed", "save", "inputs", "skims", "steps", "coefficients"}
    data = (
        {"inputs_dir": str(CITY.parent / "mtc")} if starter == "mtc" else {}
    )  # check reads the columns that are there
    assert describe(root, options=data).problems == []
    # the files and columns it shows are the starter's own
    theirs = yaml.safe_load((starters()[f"activitysim/{starter}"] / "project.yaml").read_text())
    assert listed["skims"] == theirs["skims"] and set(listed["inputs"]) == set(theirs["inputs"])
    for table, entry in listed["inputs"].items():
        assert entry["file"] == theirs["inputs"][table]["file"]
        assert entry.get("rename", {}).items() <= theirs["inputs"][table]["rename"].items()


def test_the_page_that_a_new_project_names_has_every_setting():
    page = (REPO / "docs" / "concepts" / "packages.md").read_text(encoding="utf-8")
    assert [key for key in schema("project")["properties"] if f"`{key}:" not in page] == []


def test_a_copy_lists_the_settings_that_it_does_not_have(tmp_path):
    assert main(["new", str(tmp_path / "mine"), "--from", str(CITY)]) == 0
    text = (tmp_path / "mine" / "project.yaml").read_text()  # the city's has seed: and save:
    assert "\nseed: 42\n" in text and "\n# sample: 10% " in text and "\n# seed:" not in text and "\n# save:" not in text
    assert "\nname:" not in text  # a project is called as its folder is
    (tmp_path / "mine" / "project.yaml").write_text(without_hashes(text))
    assert ProjectDecl.load(tmp_path / "mine").options["sample"] == "10%"
    assert main(["new", str(tmp_path / "again"), "--from", str(tmp_path / "mine")]) == 0
    assert (tmp_path / "again" / "project.yaml").read_text().count(COMMON) == 1


MORE = {  # what a project may hold beside its models
    "constants.yaml": "fare: 2      # dollars\n",
    "segments.yaml": "rich: {households: income > 90000}\n",
    "scenarios/dear.yaml": "coefficients: {tour_mode: dear.csv}\n",
    "scenarios/dear.csv": "name,index,value\nb_cost,,-0.5\n",
    "studies/fares.yaml": "runs: 4\nvary: {constants: {fare: {from: 1, to: 3}}}\n",
    "calibrations/modes/calibration.yaml": "targets: {}\n",
    "estimations/modes/estimation.yaml": "survey: ../../survey\n",
}


def test_a_copy_of_a_project_has_all_it_is_made_of_but_its_data_and_its_runs(tmp_path):
    parent = copy_city(tmp_path / "parent")
    write(
        parent, MORE | {"inputs/a.csv": "x\n", "runs/base/run.json": "{}", "local.yaml": "cores: 1\n", "few.csv": ROWS}
    )
    with (parent / "project.yaml").open("a") as f:
        f.write("coefficients:   # tried in May\n  tour_mode: {file: few.csv, b_pass: 0.9}\n")
    assert main(["new", str(tmp_path / "mine"), "--from", str(parent)]) == 0
    have, theirs = files(tmp_path / "mine"), files(parent)
    left_out = {"inputs/a.csv", "runs/base/run.json", "local.yaml"}
    assert have.keys() - {"README.md", "inputs/README.md", ".gitignore"} == theirs.keys() - left_out
    assert [f for f in theirs.keys() - left_out - {"project.yaml"} if have[f] != theirs[f]] == []
    assert "coefficients:   # tried in May\n" in have["project.yaml"]  # as it was written
    assert "a copy of parent (" in have["README.md"]  # and not the path of a folder on this machine


ROWS = "name,index,value\nb_one_car,/shared_ride,-0.6\n"


def test_a_copy_of_a_project_that_extends_another_is_one_project_with_the_files_of_both(tmp_path):
    parent = copy_city(tmp_path / "parent")
    write(parent, MORE)
    child = child_of(parent, tmp_path / "child", coefficients={"tour_mode": {"b_pass": 0.9}})
    own = {
        "constants.yaml": "fare: 3\n",
        "segments.yaml": "poor: {households: income < 30000}\n",
        "scenarios/dear.csv": "name,index,value\nb_cost,,-0.7\n",
    }
    write(child, own)
    mine = tmp_path / "mine"
    assert main(["new", str(mine), "--from", str(child)]) == 0
    have = files(mine)
    assert not re.search(r"(?m)^(extends|coefficients):", have["project.yaml"])
    assert "\nb_pass,,0.9," in have[(TRAVEL / "models/tour_mode.csv").as_posix()]  # the value where the model has it
    assert yaml.safe_load(have["constants.yaml"]) == {"fare": 3}
    assert list(yaml.safe_load(have["segments.yaml"])) == ["poor", "rich"]
    assert have["scenarios/dear.csv"] == own["scenarios/dear.csv"]  # the nearest project's file wins
    assert have["scenarios/dear.yaml"] == MORE["scenarios/dear.yaml"] and "studies/fares.yaml" in have
    assert describe(mine).problems == describe(child).problems == []
