"""A scenario that starts from another one (`extends:` in scenarios/NAME.yaml): what its files say together
(core.settings.scenarios), its run and what that starts from (core.saved.warm_start), when it goes (core.several_runs), and the run
that compare puts beside it."""

import json
import shutil
from pathlib import Path

import pytest

import choicegraph
from choicegraph.cli import main
from choicegraph.core import several_runs
from choicegraph.core.check.graph import describe
from choicegraph.core.project import Project
from choicegraph.core.saved import warm_start
from choicegraph.core.settings import scenarios
from choicegraph.core.settings.extends import config_rows
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.status import status
from choicegraph.errors import SpecError
from choicegraph.machine.files import delete
from citydata import copy_city, copy_loop
from dashboard_city import edit_meta
from scenarios_city import FILES, FLAT, grown, ran as with_runs


@pytest.fixture()
def tree(tmp_path):
    return grown(copy_city(tmp_path / "city"))


# ------------------------------------------------------------------ what the files say together
def test_a_number_of_households_is_another_share_of_those_that_a_scenario_reads_from_a_file_of_its_own(tree):
    """`compare` refuses such a pair, so check and the run say it before. A policy in 2050 has the households of 2050."""
    project = tree / "project.yaml"
    project.write_text(project.read_text() + "inputs: {households: {file: today.csv}}\n")
    (tree / "scenarios" / "2050.yaml").write_text("inputs: {households: {file: those_of_2050.csv}}\n")

    def said(scenario: str | None, sample: int | str) -> list[str]:
        graph = describe(tree, options={"sample": sample}, scenario=scenario)
        return [line for line in graph.said_by_run if line in graph.notes]

    [line] = said("2050", 5000)
    assert line.startswith("sample: 5000 is another share of 2050's own households than of the project's")
    assert said("2050", "10%") == said("toll", 5000) == said(None, 5000) == []


def test_each_file_lies_over_the_one_it_starts_from_as_one_scenario_that_says_it_all(tree):
    (tree / "scenarios" / "flat.yaml").write_text(FLAT)
    flat, rail = (ProjectDecl.load(tree, scenario=name) for name in ("flat", "rail"))
    assert rail.constants.values == flat.constants.values == {"walk_limit": 2, "fares": {"train": 2, "bus": 1.5}}
    assert rail.options == flat.options and rail.options["firms"] == 1000
    models = [{k: v.read_text() for k, v in d.load_package("travel").changed.items()} for d in (flat, rail)]
    assert models[0] == models[1] != {}
    assert (rail.scenario.name, rail.scenario.below) == ("rail", ["toll", "2050"])


def test_config_names_the_file_that_each_value_is_from(tree, capsys):
    assert main(["config", str(tree), "--scenario", "rail"]) == 0
    first = capsys.readouterr().out.splitlines()[0]
    assert first.endswith(" with scenarios/rail.yaml over scenarios/toll.yaml over scenarios/2050.yaml")
    rows = {name: (value, whose) for name, value, whose in config_rows(ProjectDecl.load(tree, scenario="rail"))}
    assert rows["constants.walk_limit"] == ("2", "scenarios/2050.yaml")
    assert rows["constants.fares"] == ('{"train": 2, "bus": 1.5}', "scenarios/toll.yaml; bus: scenarios/2050.yaml")
    assert rows["options.firms"] == ("1000", "scenarios/rail.yaml")
    assert rows["coefficients.tour_mode"] == ("1 row from toll.csv", "scenarios/toll.yaml")


def test_an_entry_of_inputs_is_laid_over_key_by_key(tree):
    project = tree / "project.yaml"
    entry = "inputs: {zones: {file: zones.csv, rename: {area: AREA}}}\nskims: skims"
    project.write_text(project.read_text().replace("data: data.py:build", entry))
    (tree / "scenarios" / "2050.yaml").write_text("inputs: {zones: {file: z2050.csv, rename: {jobs: JOBS_50}}}\n")
    (tree / "scenarios" / "toll.yaml").write_text("extends: 2050\ninputs: {zones: {rename: {homes: HOMES_T}}}\n")
    zones = ProjectDecl.load(tree, scenario="toll").inputs["zones"]
    assert (zones.file, zones.rename) == ("z2050.csv", {"area": "AREA", "jobs": "JOBS_50", "homes": "HOMES_T"})


def test_a_scenario_of_a_child_project_starts_from_one_of_its_parents(tree, tmp_path):
    child = tmp_path / "child"
    (child / "scenarios").mkdir(parents=True)
    (child / "project.yaml").write_text("extends: ../city\n")
    (child / "scenarios" / "ferry.yaml").write_text("extends: toll\nconstants: {walk_limit: 1}\n")
    constants = ProjectDecl.load(child, scenario="ferry").constants.values
    assert constants == {"walk_limit": 1, "fares": {"train": 2, "bus": 1.5}}


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("extends: other", "scenarios/other.yaml:1: extends: other is this scenario itself"),
        ("extends: 2051", r"extends: the project has no scenarios/2051.yaml; closest: 2050"),
        ("extends: base", "base is the project itself: leave extends: out"),
        ("extends: scenarios/2050.yaml", "is the name of a scenario of scenarios/, without .yaml, not the path"),
        ("extends: [2050, toll]", r"extends: names one scenario, not \[2050, 'toll'\]"),
        ("extends:", "extends: names one scenario, not None"),
    ],
)
def test_what_no_scenario_can_start_from_is_refused(tree, body, why):
    (tree / "scenarios" / "other.yaml").write_text(body + "\n")
    with pytest.raises(SpecError, match=why):
        ProjectDecl.load(tree, scenario="other")


def test_scenarios_that_start_from_one_another_are_told_by_name_and_check_finds_them(tree, capsys):
    assert main(["check", str(tree)]) == 0
    (tree / "scenarios" / "2050.yaml").write_text("extends: rail\n")
    circle = (
        "scenarios/toll.yaml:1: extends: the scenarios start from one another in a circle: 2050 -> rail -> toll -> 2050"
    )
    with pytest.raises(SpecError, match=circle):
        ProjectDecl.load(tree, scenario="2050")
    capsys.readouterr()
    assert main(["check", str(tree)]) == 1
    assert "in a circle" in capsys.readouterr().out


def test_two_files_of_one_name_cannot_be_kept_in_the_folder_of_one_run(tree, monkeypatch):
    monkeypatch.chdir(tree.parent)
    Path("toll.yaml").write_text("extends: toll\n")
    with pytest.raises(SpecError, match="toll.yaml: starts from scenarios/toll.yaml, and both have a file toll.yaml"):
        ProjectDecl.load(tree, scenario="toll.yaml")


def test_a_scenario_that_is_let_go_keeps_its_lines_and_starts_from_another_one(tree):
    toll = tree / "scenarios" / "toll.yaml"
    assert [p.name for p in scenarios.children(tree / "scenarios", "2050")] == ["toll.yaml"]
    for text, free in {
        "# a toll\nextends: 2050\nconstants:\n  fuel: 3  # dollars\n": "# a toll\nconstants:\n  fuel: 3  # dollars\n",
        "{extends: 2050, constants: {fuel: 3}}\n": "constants:\n  fuel: 3\n",
        "extends: 2050\n": "constants: {}\n",  # a file that says nothing is none
    }.items():
        toll.write_text(text)
        assert scenarios.starting_from(text, "") == free
    text = "# a toll\nextends: 2050   # as it was\nconstants:\n  fuel: 3  # dollars\n"
    for name, line in {"today": "extends: today", "2035": "extends: 2035", "007": "extends: '007'"}.items():
        now = scenarios.starting_from(text, name)
        assert now == f"# a toll\n{line}\nconstants:\n  fuel: 3  # dollars\n"
        toll.write_text(now)
        assert scenarios.children(tree / "scenarios", name) == [toll]


# ------------------------------------------------------------------ its run
@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """The tree in the city whose cars slow the roads, and its runs base, 2050 and rail."""
    return with_runs(tmp_path_factory.mktemp("tree") / "loop")


@pytest.fixture()
def ran(made, tmp_path):
    return shutil.copytree(made, tmp_path / "loop")


def meta(root: Path, name: str) -> dict:
    return json.loads((root / "runs" / name / "run.json").read_text())


def test_a_run_keeps_every_file_and_reads_back_without_the_projects(ran):
    kept = ran / "runs" / "rail" / "config" / "scenarios"
    assert {p.name for p in kept.iterdir()} == {"2050.yaml", "toll.yaml", "toll.csv", "rail.yaml"}
    assert (meta(ran, "rail")["scenario"], meta(ran, "rail")["scenario_extends"]) == ("rail", ["toll", "2050"])
    assert "scenario_extends" not in meta(ran, "2050")
    shutil.rmtree(ran / "scenarios")
    back = choicegraph.load(ran / "runs" / "rail").decl
    assert back.constants.values["walk_limit"] == 2 and back.scenario.below == ["toll", "2050"]


def test_a_run_is_up_to_date_however_its_scenario_is_written(ran):
    folder, file = ran / "runs" / "rail", ran / "scenarios" / "rail.yaml"
    file.write_text(FLAT)
    assert status(folder).stale == []
    file.write_text(FILES["rail.yaml"])
    assert status(folder).stale == []
    (ran / "scenarios" / "2050.yaml").write_text(FILES["2050.yaml"].replace("walk_limit: 2", "walk_limit: 1"))
    assert status(folder).stale[0].reason == "constant changed: c.walk_limit"


def start(root: Path, name: str, **more) -> str:
    """Where the loop of a scenario's run would start, as it says on its first lines."""
    project = Project(ProjectDecl.load(root, scenario=name), options={"households": 30}, build=False)
    return warm_start.find(project, "micro", **more).lines[0].removeprefix("loop: starts from ")


def test_a_run_starts_from_the_nearest_run_that_it_can(ran):
    assert start(ran, "2050").startswith("the final road times of runs/base ")
    assert start(ran, "rail").startswith("the final road times of runs/2050 ")  # toll was not run
    edit_meta(ran / "runs" / "2050", seed=7)
    assert start(ran, "rail").startswith("the final road times of runs/base ")
    edit_meta(ran / "runs" / "base", status="failed")
    assert start(ran, "rail") == "the project's skims: runs/2050 ran with seed 7, this run with 42"


def test_roads_of_its_own_are_lent_to_the_scenarios_that_start_from_it(ran):
    """The skims of 2050 are other roads than the project's: runs/base says nothing about them, and runs/2050 does."""
    with (ran / "scenarios" / "2050.yaml").open("a") as f:
        f.write("skims: roads_2050\n")
    assert start(ran, "rail").startswith("the final road times of runs/2050 ")
    delete(ran / "runs" / "2050")
    said = "scenarios/2050.yaml names its own skims, so the road times of runs/base are not its roads'"
    assert start(ran, "rail") == f"the project's skims: {said}"


def test_a_run_that_carries_on_keeps_the_run_that_it_started_from(ran):
    """The run of toll came after rail began, and is nearer."""
    shutil.copytree(ran / "runs" / "2050", ran / "runs" / "toll")
    edit_meta(ran / "runs" / "toll", scenario="toll", scenario_extends=["2050"])
    assert start(ran, "rail").startswith("the final road times of runs/toll ")
    assert start(ran, "rail", ran=meta(ran, "rail")).startswith("the final road times of runs/2050 ")


# ------------------------------------------------------------------ several at once, and side by side
class Going:
    """A child process that ends when it is asked for the third time."""

    def __init__(self, name: str, events: list[str]):
        self.name, self.events, self.asked, self.returncode = name, events, 0, None
        events.append(f"{name} starts")

    def poll(self):
        self.asked += 1
        if self.asked == 3:
            self.returncode = 0
            self.events.append(f"{self.name} ends")
        return self.returncode

    def wait(self):
        return self.returncode


def test_a_scenario_waits_for_the_one_it_starts_from(tree, tmp_path, monkeypatch):
    events: list[str] = []
    monkeypatch.setattr(several_runs, "start", lambda argv, _: Going(argv[argv.index("--scenario") + 1], events))
    (tree / "scenarios" / "dear.yaml").write_text("constants: {fares: {bus: 3}}\n")
    loop = shutil.copytree(tree / "scenarios", copy_loop(tmp_path / "loop") / "scenarios").parent
    shutil.copy(tree / "constants.yaml", loop)
    several = ["--scenario", "rail,2050,dear", "--at-once", "3", "-q", "--no-compile"]
    assert main(["run", str(loop), *several]) == 0
    assert events[:2] == ["2050 starts", "dear starts"] and events.index("rail starts") > events.index("2050 ends")
    events.clear()
    assert main(["run", str(tree), *several]) == 0  # it takes steps from it
    assert events.index("rail starts") > events.index("2050 ends")
    events.clear()
    assert main(["run", str(tree), *several, "--checkpoint", "all"]) == 0  # nothing to take from one another
    assert events[:3] == ["2050 starts", "dear starts", "rail starts"]


@pytest.mark.slow  # three comparisons, and the runs of `made` when it comes first in its process
def test_compare_puts_each_run_beside_the_nearest_one_that_is_there(ran, capsys):
    def beside(names: str) -> str:
        code, (out, err) = main(["compare", names, str(ran)]), capsys.readouterr()
        return out.splitlines()[0] if code == 0 else err

    assert beside("rail") == "rail beside 2050"
    assert beside("2050,rail") == "2050 beside base; rail beside 2050"
    delete(ran / "runs" / "2050")
    assert beside("rail") == "rail beside base"
    delete(ran / "runs" / "base")
    assert "there is no base run at" in (said := beside("rail"))
    assert all(str(ran / "runs" / name) in said for name in ("toll", "2050", "base"))


def test_compare_names_the_file_of_a_scenario_that_was_edited_between_two_of_its_runs(ran, capsys):
    (ran / "runs" / "2050" / "config" / "scenarios" / "2050.yaml").write_text("constants: {walk_limit: 1}\n")
    assert main(["compare", "rail", str(ran)]) == 0
    assert "the project was edited between the two runs: scenarios/2050.yaml" in capsys.readouterr().out
