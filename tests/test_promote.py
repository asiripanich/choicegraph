"""A scenario made the project (ui/promote.py): the tree of scenarios is turned, every scenario reads what it read (ui/swap_with_project.py,
ui/numbers_read.py), and the saved runs go along and need not run again (ui/promote_runs.py)."""

import json
import os
import random
import re
import shutil
from pathlib import Path

import pytest

from choicegraph.cli import main
from choicegraph.core.project import Project
from choicegraph.core.saved import warm_start
from choicegraph.core.settings import calibration
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.status import status
from choicegraph.errors import ChoicegraphError, SpecError
from choicegraph.ui import promote as promote_module, promote_runs
from choicegraph.ui.numbers_read import _given, every, rows_more
from choicegraph.ui.promote import promote
from citydata import copy_city
from dashboard_city import edit_meta
from scenarios_city import OPT, below, chosen, contents, grown, ran as with_runs

DEARER = "# a guess\nconstants:\n  fares: {train: 9}   # dollars\n"


@pytest.fixture()
def tree(tmp_path):
    """2050, a toll in it, rail on top of that; and dearer trains today."""
    root = grown(copy_city(tmp_path / "city"))
    (root / "scenarios" / "dearer.yaml").write_text(DEARER)
    return root


def text(root: Path, name: str) -> str:
    return (root / "scenarios" / f"{name}.yaml").read_text(encoding="utf-8")


# ------------------------------------------------------------------ the settings
@pytest.mark.slow
def test_the_tree_is_turned_and_every_scenario_chooses_as_it_did(tree):
    first, was = contents(tree), chosen(tree, "2050", "toll", "rail", "dearer")
    assert len({str(its) for its in was.values()}) == 5
    numbers = every(tree, tree, ["2050", "toll", "rail"])
    out = promote(tree, "toll", "today")
    assert below(tree) == {"2050": "", "today": "2050", "dearer": "today", "rail": ""}
    assert (out.on_top, out.kept, out.others) == (["2050", "rail"], ["dearer"], [])
    now = chosen(tree, "2050", "today", "rail", "dearer")
    assert now == {**{name: was[name] for name in ("2050", "rail", "dearer")}, "": was["toll"], "today": was[""]}
    assert (tree / "constants.yaml").read_text() == "walk_limit: 2\nfares: {train: 2, bus: 1.5}\n"  # its lines stay
    assert text(tree, "dearer") == DEARER.replace("# a guess\n", "# a guess\nextends: today\n")
    assert not (tree / "scenarios" / "toll.csv").exists()

    promote(tree, "today", "toll")  # the way back
    assert below(tree) == {"2050": "", "toll": "2050", "dearer": "", "rail": "toll"}
    now = contents(tree)
    assert now.keys() == first.keys() - {"scenarios/toll.csv"}
    differ = [name for name in now if now[name] != first[name]]  # three are written another way
    assert differ == ["project.yaml", "scenarios/2050.yaml", "scenarios/toll.yaml"]
    lines = first["project.yaml"].splitlines()
    assert [line for line in now["project.yaml"].splitlines() if line != b"description: today"] == lines
    assert every(tree, tree, ["2050", "toll", "rail"]) == numbers


def test_those_that_follow_the_project_lie_on_its_new_numbers(tree):
    out = promote(tree, "2050", "today", ["dearer"])
    assert below(tree) == {"dearer": "", "rail": "toll", "today": "", "toll": ""} and out.others == ["dearer"]
    assert text(tree, "dearer") == DEARER
    dearer = ProjectDecl.load(tree, scenario="dearer").constants.values
    assert dearer == {"walk_limit": 2, "fares": {"train": 9, "bus": 1.5}}


def test_a_study_runs_what_the_project_was_in_the_place_of_the_scenario(tree):
    (tree / "studies").mkdir()
    each = {"all": "scenarios: [2050, dearer]   # the two\nseeds: 3\n", "other": "scenarios: [rail]\nseeds: 3\n"}
    for name, said in each.items():
        (tree / "studies" / f"{name}.yaml").write_text(said)
    assert promote(tree, "2050", "today").studies == ["all"]
    now = {name: (tree / "studies" / f"{name}.yaml").read_text() for name in each}
    assert now == {**each, "all": "scenarios: [today, dearer]   # the two\nseeds: 3\n"}


@pytest.mark.parametrize(
    ("name", "keep", "why"),
    [
        ("2050", "toll", "the project has a scenario toll already"),
        ("2050", "RAIL", "the project has a scenario RAIL already"),  # one file on a Mac
        ("2050", "base", "runs/base is a run of the project already"),
        ("2050", "a year", "say what the project is called as a scenario from then on"),
        ("2050", "", "say what the project is called as a scenario from then on"),
        ("205", "today", "no scenarios/205.yaml; closest: 2050"),
        ("scenarios/2050.yaml", "today", "scenarios/2050.yaml is a file: name a scenario of the project"),
    ],
)
def test_a_name_that_can_not_be_is_refused(tree, name, keep, why):
    was = contents(tree)
    with pytest.raises(ChoicegraphError, match=re.escape(why)):
        promote(tree, name, keep)
    assert contents(tree) == was


def test_a_scenario_that_can_not_be_moved_says_why(tree):
    def why(name: str = "toll") -> str:
        was = contents(tree)
        with pytest.raises(ChoicegraphError) as refused:
            promote(tree, name, "today")
        assert contents(tree) == was
        return str(refused.value)

    (tree / "local.yaml").write_text("options: {firms: 10}\n")
    assert why() == "local.yaml sets firms, which would hide what 2050 says of it: take it out there first"
    (tree / "local.yaml").unlink()
    (tree / "scenarios" / "modes.yaml").write_text(f"{calibration.MARK} modes\nconstants: {{walk_limit: 1}}\n")
    assert why("modes") == "modes holds what the calibration modes found: accept that first, or copy the scenario"
    (tree / "scenarios" / "wrong.yaml").write_text("extends: nowhere\n")
    assert "the project has a scenario that can't be read: scenarios/wrong.yaml" in why()
    (tree / "scenarios" / "wrong.yaml").unlink()
    project, far = (tree / "project.yaml").read_text(encoding="utf-8"), tree.parent / "far.csv"
    far.write_text("name,value\nb_cost,-0.5\n")
    (tree / "project.yaml").write_text("coefficients: {tour_mode: ../far.csv}\n" + project, encoding="utf-8")
    assert why() == "project.yaml:1: far.csv is not in the project's folder: copy it there first"
    (tree / "project.yaml").write_text(project, encoding="utf-8")
    (tree / "runs" / "now").mkdir(parents=True)
    (tree / "runs" / "now" / "run.json").write_text(json.dumps({"status": "running", "pid": os.getppid()}))
    assert why() == "the run now is still going: wait until it ends, or stop it"


def test_a_scenario_for_a_group_of_people_stays_one(tree):
    older = tree / "scenarios/older.yaml"
    older_text = "groups: {older: {constants: {walk_limit: 1}}}\n"
    older.write_text(older_text, encoding="utf-8")
    before = contents(tree)
    with pytest.raises(ChoicegraphError, match=r"older changes things for a group of people alone \(older\)"):
        promote(tree, "older", "today")
    assert contents(tree) == before
    promote(tree, "2050", "today")  # and it lies on what the project was
    assert text(tree, "older") == f"extends: today\n{older_text}"


def test_nothing_is_written_when_a_number_would_be_another_one(tree, monkeypatch):
    """The check comes after the files are written, scenario by scenario, so they go back."""
    was, settle, left = contents(tree), promote_module.settle, [3]

    def fails(*args) -> None:
        settle(*args)
        left[0] -= 1
        if not left[0]:
            raise SpecError("rail can't keep its numbers")

    monkeypatch.setattr(promote_module, "settle", fails)
    with pytest.raises(ChoicegraphError, match="toll can't be made the project: rail can't keep its numbers"):
        promote(tree, "toll", "today")
    assert contents(tree) == was


def test_a_scenario_of_a_parent_project_is_copied_when_what_it_starts_from_has_another_name(tree, tmp_path):
    mine = tmp_path / "mine"
    (mine / "scenarios").mkdir(parents=True)
    (mine / "project.yaml").write_text("extends: ../city\n")
    (mine / "scenarios" / "slow.yaml").write_text("constants: {walk_limit: 1}\n")
    with pytest.raises(ChoicegraphError, match="2050 is of a project that this one extends: copy it"):
        promote(mine, "2050", "today")
    parent, was = contents(tree), chosen(mine, "2050", "slow")
    promote(mine, "slow", "today")
    assert below(mine) == {"2050": "today", "dearer": "today", "rail": "toll", "today": "", "toll": "2050"}
    assert chosen(mine, "2050", "today") == {"": was["slow"], "2050": was["2050"], "today": was[""]}
    assert {p.name for p in (mine / "scenarios").iterdir()} == {"2050.yaml", "dearer.yaml", "today.yaml"}
    assert contents(tree) == parent


def test_the_rows_more_give_every_key_the_number_that_it_had():
    """Tables with rows for one kind, for one mode, for both and for all; where two rows that fit differ, any number will do."""
    draw, keys = random.Random(5), [(kind, mode) for kind in ("low", "high") for mode in ("bus", "train")]
    rows = [(kind, mode) for kind in ("low", "high", "*") for mode in ("bus", "train", "*")]

    def table() -> dict:
        return {name: {row: draw.randint(1, 3) for row in rows if draw.random() < 0.3} for name in ("asc", "b")}

    needed = 0
    for _ in range(300):
        was, now = table(), table()
        more = rows_more(now, was)
        needed += bool(more)
        for name in ("asc", "b"):
            then = {**now[name], **{row: x for (its, row), x in more.items() if its == name}}
            for key in keys:
                assert (had := _given(was[name], key)) is None or _given(then, key) == had
    assert needed > 100


# ------------------------------------------------------------------ the saved runs
@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """The runs base, 2050 and rail in the city whose cars slow the roads."""
    return with_runs(tmp_path_factory.mktemp("promoted") / "loop")


@pytest.fixture()
def ran(made, tmp_path):
    return shutil.copytree(made, tmp_path / "loop")


def meta(root: Path, name: str) -> dict:
    return json.loads((root / "runs" / name / "run.json").read_text(encoding="utf-8"))


def said(root: Path) -> dict[str, list]:
    """The scenarios that each saved run is of, from its own up to the one that starts from the project."""
    each = {folder.name: meta(root, folder.name) for folder in sorted((root / "runs").iterdir())}
    assert {name: m["name"] for name, m in each.items()} == {name: name for name in each}
    return {
        name: [m["scenario"], *m.get("scenario_extends", [])] if m.get("scenario") else [] for name, m in each.items()
    }


def stale(root: Path, *names: str) -> list[str]:
    """What changed since these runs were made."""
    return [s.reason for name in names for s in status(root / "runs" / name).stale]


def compared(root: Path, base: str, capsys) -> list[str]:
    """The numbers that compare prints of rail beside a run, in words, without the name of that one."""
    capsys.readouterr()
    assert main(["compare", "rail", str(root), "--base", base]) == 0
    tables = capsys.readouterr().out.partition("changes are in percent")[0]
    return [word for word in tables.split() if word != base]


@pytest.mark.slow
def test_the_saved_runs_go_along_and_none_has_to_run_again(ran):
    out = promote(ran, "2050", "today").runs
    assert (out.along, out.names, out.left) == (3, {"2050": "base", "base": "today"}, {})
    assert said(ran) == {"base": [], "today": ["today"], "rail": ["rail", "toll"]}
    assert stale(ran, "base", "today", "rail") == []
    assert meta(ran, "rail")["warm_start"]["base"] == "runs/base"  # it started from the roads of 2050
    assert meta(ran, "base")["warm_start"]["base"] == "runs/today"
    kept = {p.name: p.read_text() for p in (ran / "runs" / "today" / "config" / "scenarios").iterdir()}
    assert kept == {"today.yaml": text(ran, "today")}
    project = Project(ProjectDecl.load(ran, scenario="toll"), options={"households": 30}, build=False)
    assert warm_start.find(project, "micro").lines[0].startswith("loop: starts from the final road times of runs/base ")


@pytest.mark.slow
def test_what_a_run_says_of_itself_is_what_a_new_one_says(ran):
    promote(ran, "2050", "today")
    for name, scenario in {"base": None, "today": "today", "rail": "rail"}.items():
        assert main(["run", str(ran), *(["--scenario", scenario] if scenario else []), "--name", "new", *OPT]) == 0
        old, new = meta(ran, name), meta(ran, "new")
        for key in ("scenario", "scenario_extends", "options", "option_sources", "extends", "flow"):
            assert old.get(key) == new.get(key), key
        assert (old["state"]["changed"], old["state"]["reads"]) == (new["state"]["changed"], new["state"]["reads"])
        kept, made = (contents(ran / "runs" / run / "config" / "scenarios") for run in (name, "new"))
        assert kept == made


@pytest.mark.slow
def test_compare_says_the_same_of_two_runs_as_before(ran, capsys):
    was = compared(ran, "2050", capsys)
    promote(ran, "2050", "today")
    assert compared(ran, "base", capsys) == was and len(was) > 50


@pytest.mark.slow
def test_the_undo_puts_every_run_back(ran):
    was = contents(ran)
    promote(ran, "2050", "today").back()
    assert contents(ran) == was


@pytest.mark.slow
def test_the_runs_go_three_steps_and_back(ran):
    promote(ran, "rail", "today")  # toll, between the two, has no run
    assert said(ran) == {"base": [], "today": ["today", "2050", "toll"], "2050": ["2050", "toll"]}
    assert stale(ran, "2050") == []
    promote(ran, "today", "rail")
    assert said(ran) == {"base": [], "2050": ["2050"], "rail": ["rail", "toll", "2050"]}


@pytest.mark.slow
def test_a_run_with_other_numbers_stays_as_it_was(ran):
    """That of a scenario that follows the project. One with a name of its own keeps the name."""
    (ran / "scenarios" / "slow.yaml").write_text("constants: {walk_limit: 1}\n")
    assert main(["run", str(ran), "--scenario", "slow", *OPT]) == 0
    (ran / "runs" / "rail").rename(ran / "runs" / "trains")
    edit_meta(ran / "runs" / "trains", name="trains")
    out = promote(ran, "2050", "today", ["slow"])
    assert (out.runs.along, out.others) == (3, ["slow"])
    assert said(ran) == {"base": [], "slow": ["slow"], "today": ["today"], "trains": ["rail", "toll"]}
    assert stale(ran, "trains") == [] and set(stale(ran, "slow")) == {"changed for the whole run: firms 2000, now 1500"}


@pytest.mark.slow
def test_a_run_that_can_not_be_renamed_leaves_everything_as_it_was(ran, monkeypatch):
    was, rename, left = contents(ran), promote_runs._rename, [2]

    def fails(old: Path, new: Path) -> None:
        left[0] -= 1
        if not left[0]:
            raise SpecError(f"runs/{old.name} can't be renamed")
        rename(old, new)

    monkeypatch.setattr(promote_runs, "_rename", fails)
    with pytest.raises(ChoicegraphError, match="2050 can't be made the project: runs/2050 can't be renamed"):
        promote(ran, "2050", "today")
    assert contents(ran) == was


@pytest.mark.slow
def test_runs_of_seeds_go_along_and_a_study_stays(ran):
    (ran / "studies").mkdir()
    (ran / "studies" / "both.yaml").write_text(
        "scenarios: ['2050']\nruns: 1\nvary: {constants: {walk_limit: {sd: 10%}}}\n"
    )
    assert main(["run", str(ran), "--scenario", "toll", "--seeds", "2", *OPT]) == 0
    assert main(["study", "both", str(ran), "--option", "households=30"]) == 0
    before = contents(ran / "runs" / "both")
    out = promote(ran, "2050", "today").runs
    assert (out.along, out.studies) == (4, ["both"]) and contents(ran / "runs" / "both") == before
    for seed in (ran / "runs" / "toll").glob("seed_*"):
        assert status(seed).stale == [] and "scenario_extends" not in json.loads((seed / "run.json").read_text())
    assert "2050" not in (ran / "runs" / "toll" / "seeds.json").read_text()


@pytest.mark.slow
def test_a_checkpoint_of_a_run_in_blocks_goes_along(tree):
    """The shares that its blocks saved, each with a run.json, are turned too."""

    def finished(name: str) -> list[tuple]:
        after = ["--resume-after", "make_tours", "--blocks", "3", "-q", "--no-compile"]
        assert main(["run", "--from", str(tree / "runs" / "part"), "--name", name, *after]) == 0
        assert stale(tree, name) == []
        return Project.load(tree / "runs" / name).log.choices().drop("run").sort("model", "key").rows()

    with (tree / "project.yaml").open("a") as f:
        f.write("steps:\n  travel.accessibility: {blocks: 1}\n")
    asked = ["--scenario", "2050", "--name", "part", "--blocks", "2", "--checkpoint", "all"]
    assert main(["run", str(tree), *asked, *OPT]) == 0
    was = finished("before")
    promote(tree, "2050", "today")
    assert finished("after") == was
    assert said(tree)["after"] == []  # the project as it is now


@pytest.mark.slow
def test_a_run_carries_on_from_a_checkpoint_that_went_along(ran):
    """A run that stopped before a step has no copy of the project: it goes on with the project as it is. Only a run of a scenario
    starts from the road times of another."""

    def finished(name: str) -> str:
        assert main(["run", "--from", str(ran / "runs" / "half"), "--name", name, "--cold", "-q", "--no-compile"]) == 0
        assert stale(ran, name) == []
        return (ran / "runs" / name / "outputs/travel/summaries/mode_share.csv").read_text()

    assert main(["run", str(ran), "--scenario", "2050", "--name", "half", "--until", "make_tours", "--cold", *OPT]) == 0
    was = finished("before")
    assert promote(ran, "2050", "today").runs.along == 5
    assert finished("after") == was
    assert said(ran) == {
        **{name: [] for name in ("after", "base", "before", "half")},
        "rail": ["rail", "toll"],
        "today": ["today"],
    }
