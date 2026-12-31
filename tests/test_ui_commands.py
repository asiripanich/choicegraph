"""The Run form of `choicegraph ui` as commands (ui.commands): what a person would type, how many runs that makes, which saved runs
make way, and what the form refuses."""

import json
import shutil

import pytest
import yaml

from choicegraph.core.saved import runs
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.errors import SpecError
from choicegraph.ui import commands
from choicegraph.ui.commands import asked, free_name
from citydata import copy_city

COST = {"tour_mode": {"b_cost": {"sd": "20%"}}}
STUDY = {"description": "How far could it be off?", "runs": 2, "vary": {"coefficients": COST}}


@pytest.fixture(scope="module")
def kept(tmp_path_factory):
    root = copy_city(tmp_path_factory.mktemp("commands") / "city")
    (root / "scenarios").mkdir()
    (root / "scenarios" / "dearer.yaml").write_text(
        "description: driving costs more\ncoefficients: {tour_mode: {b_cost: -0.9}}\n"
    )
    (root / "scenarios" / "fewer.yaml").write_text("description: fewer households\noptions: {households: 80}\n")
    (root / "studies").mkdir()
    (root / "studies" / "how_sure.yaml").write_text(yaml.safe_dump(STUDY))
    return root


@pytest.fixture
def city(kept, tmp_path):
    return shutil.copytree(kept, tmp_path / "city")


def plan(root, *things, **boxes):
    return commands.plan(root, {"things": list(things), **boxes} if things else boxes)


def finished(root, name, **more):
    folder = runs.run_folder(root, name)
    folder.mkdir(parents=True)
    (folder / "run.json").write_text(json.dumps({"status": "finished", **more}))
    return folder


def test_each_thing_that_is_ticked_is_the_command_that_a_person_would_type(city):
    everything = ["study/how_sure", "scenario/fewer", "base", "scenario/dearer"]
    got = plan(city, *everything, sample="10 %", seed="7", seeds="3", at_once="2", memory="8", cores="4")
    assert got["commands"] == [
        "choicegraph run . --sample 10% --seed 7 --seeds 3 --memory 8 --at-once 2 --cores 4",
        "choicegraph run . --scenario fewer,dearer --sample 10% --seed 7 --seeds 3 --memory 8 --at-once 2 --cores 4",
        "choicegraph study how_sure --sample 10% --memory 8 --at-once 2 --cores 4",  # it has the project's seed
    ]
    assert got["saves"] == {
        "base": "base",
        "scenario/fewer": "fewer",
        "scenario/dearer": "dearer",
        "study/how_sure": "how_sure",
    }
    assert got["runs"] == 3 + 2 * 3 + 3  # and the study's own run of the project as it is
    assert asked(city, {})[0].argv == ("run", str(city))  # nothing said: the project as it is
    assert asked(city, {"things": everything})[-1].argv == ("study", "how_sure", str(city))


def test_one_alone_takes_a_name_and_several_have_their_own(city):
    assert plan(city)["commands"] == ["choicegraph run ."] and plan(city)["free"] == "base"
    assert plan(city, name="wide")["commands"] == ["choicegraph run . --name wide"]
    for name in ("base", "run-2", "dearer"):
        finished(city, name)
    assert free_name(city) == "run-3" and free_name(city, "dearer") == "dearer-2" and free_name(city, "x") == "x"
    assert plan(city)["saves"] == {"base": "run-3"} and plan(city)["way"] == []
    assert plan(city, "scenario/dearer")["commands"] == ["choicegraph run . --scenario dearer --name dearer-2"]
    # by its own name again, it says what that replaces
    assert plan(city, "base", name="base")["way"] == ["base"]
    assert plan(city, "base", "scenario/dearer", "scenario/fewer", name="x") | {"free": ""} == {
        "commands": ["choicegraph run .", "choicegraph run . --scenario dearer,fewer"],
        "runs": 3,
        "saves": {"base": "base", "scenario/dearer": "dearer", "scenario/fewer": "fewer"},
        "way": ["base", "dearer"],
        "free": "",
        "no_base": False,
        "lone": {},
        "studies": {},
    }


def test_scenarios_alone_ask_for_the_run_that_they_are_read_against(city):
    assert plan(city, "scenario/dearer")["no_base"] and not plan(city, "scenario/dearer", "base")["no_base"]
    folder = finished(city, "base")
    assert not plan(city, "scenario/dearer")["no_base"]
    (folder / "run.json").write_text(json.dumps({"status": "failed"}))
    assert plan(city, "scenario/dearer")["no_base"]
    assert not plan(city, "study/how_sure")["no_base"]  # it makes that run itself


def test_a_scenario_that_starts_from_another_is_read_against_that_ones_run(city):
    (city / "scenarios" / "2050.yaml").write_text("constants: {}\n")
    (city / "scenarios" / "2050_toll.yaml").write_text("extends: 2050\ncoefficients: {tour_mode: {b_cost: -0.9}}\n")
    (city / "scenarios" / "a_ferry.yaml").write_text("extends: 2050_toll\n")
    things = ["scenario/a_ferry", "scenario/2050_toll"]
    got = plan(city, *things)
    assert got["no_base"] and got["lone"] == {"2050_toll": "2050"}  # what it starts from was not run and is not ticked
    assert got["commands"] == ["choicegraph run . --scenario 2050_toll,a_ferry"]  # that one goes first
    (one,) = asked(city, {"things": things})
    assert one.bases == {"2050_toll": ["base"], "a_ferry": ["2050_toll"]}
    finished(city, "2050")
    got = plan(city, *things)
    assert not got["no_base"] and not got["lone"]
    finished(city, "base")
    (one,) = asked(city, {"things": things})
    assert one.bases == {"2050_toll": ["2050", "base"], "a_ferry": ["2050_toll", "2050", "base"]}
    assert plan(city, "scenario/a_ferry")["lone"] == {"a_ferry": "2050_toll"}
    finished(city, "other")
    picked = {"things": ["scenario/a_ferry"], "start": "other"}  # the run that all start from is what they stand beside
    assert asked(city, picked)[0].bases == {"a_ferry": ["other"]} and not commands.plan(city, picked)["lone"]
    for start, bases in (("other", {"2050_toll": ["other"], "a_ferry": ["other"]}), (commands.COLD, one.bases)):
        assert asked(city, {"things": things, "start": start})[0].bases == bases
    below = {thing["id"] for thing in commands.things(ProjectDecl.load(city)) if thing.get("below")}
    assert below == set(things)


def test_places_to_carry_on_from_leave_the_memory_and_the_blocks_to_themselves(city):
    got = plan(city, "base", "scenario/dearer", checkpoint="all", cores="2")
    assert got["commands"][0] == "choicegraph run . --cores 2 --checkpoint all"
    for more in ({"memory": "8"}, {"workers": "2"}):
        with pytest.raises(SpecError, match="goes in one piece, so leave Memory and Blocks at once empty"):
            plan(city, checkpoint="all", **more)


@pytest.mark.parametrize(
    ("boxes", "said"),
    [
        ({"things": []}, "Tick what to run"),
        ({"things": ["scenario/dear"]}, "no scenarios/dear.yaml; closest: dearer"),
        ({"things": ["scenario/--out"]}, "'scenario/--out' is nothing that can be run"),
        ({"things": ["other/x"]}, "'other/x' is nothing that can be run"),
        ({"things": ["study/how"]}, "no studies/how.yaml"),
        ({"name": "../x"}, "'../x' is not a run name"),
        ({"name": "-x"}, "'-x' is not a run name"),
        ({"flow": "night"}, "night"),
        ({"sample": "many"}, "Households: a number, a share such as 10%, ids such as [12, 15], or all, not 'many'"),
        ({"sample": "--out"}, "Households: "),
        ({"seed": "-1"}, "Random seed: a whole number, 0 or more, not '-1'"),
        ({"seeds": "0"}, "Runs with other seeds: a whole number, 1 or more, not '0'"),
        ({"memory": "--out /etc"}, "Memory: GB such as 8, or a share such as 80%, not '--out/etc'"),
        ({"workers": "2 --no-save"}, "Blocks at once: a whole number, 1 or more, or auto, not '2 --no-save'"),
        ({"cores": "all"}, "Processor cores: a whole number, 1 or more, not 'all'"),
        ({"at_once": "1.5"}, "Runs at once: a whole number, 1 or more, not '1.5'"),
    ],
)
def test_a_box_that_holds_something_else_is_refused_by_its_name(kept, boxes, said):
    with pytest.raises(SpecError) as refused:
        asked(kept, boxes)
    assert said in str(refused.value)


def test_the_command_of_a_calibration_saves_to_its_name(tmp_path):
    (it,) = asked(tmp_path, {"calibration": "modes", "sample": "10%", "passes": "3"})
    assert it.argv == ("calibrate", "modes", str(tmp_path), "--sample", "10%", "--passes", "3")
    assert it.typed == "choicegraph calibrate modes --sample 10% --passes 3"
    assert it.makes == {"modes": "calibration/modes"} and it.way == ()
    finished(tmp_path, "b")
    (it,) = asked(tmp_path, {"calibration": "modes", "name": "b"})
    assert it.typed == "choicegraph calibrate modes --name b" and it.way == ("b",)
    (it,) = asked(tmp_path, {"calibration": "modes", "resume": True, "sample": "9"})  # it keeps the households it had
    assert it.typed == "choicegraph calibrate modes --resume"
    for bad in ({"passes": "0"}, {"passes": "many"}, {"calibration": "--accept"}, {"sample": "--accept"}):
        with pytest.raises(SpecError):
            asked(tmp_path, {"calibration": "modes", **bad})


def test_what_few_runs_need_goes_to_the_commands_that_take_it(city):
    many = {"start": "other", "mode": "fractional", "options": {"households": "50", "firms": " "}}
    with pytest.raises(SpecError, match="runs/other is no run that finished"):
        plan(city, "scenario/dearer", **many)
    finished(city, "other")
    got = plan(city, "base", "scenario/dearer", "study/how_sure", **many)
    assert got["commands"] == [
        "choicegraph run . --mode fractional --option households=50",  # it starts from nothing
        "choicegraph run . --scenario dearer --base other --mode fractional --option households=50",
        "choicegraph study how_sure --option households=50",
    ]
    assert not got["no_base"]
    (it,) = asked(city, {"things": ["scenario/dearer"], "start": commands.COLD, "options": {"households": "a b"}})
    assert it.typed == "choicegraph run . --scenario dearer --cold --option 'households=a b'"
    assert it.argv[-2:] == ("--option", "households=a b") and it.bases == {"dearer": ["base"]}
    (it,) = asked(city, {"calibration": "modes", "cores": "2", "options": {"households": "50"}})
    assert it.typed == "choicegraph calibrate modes --cores 2 --option households=50"
    for bad, said in (
        ({"options": {"houses": "5"}}, "houses: the project has no such option; it has households, firms"),
        ({"options": {"firms": "5\n--out x"}}, "firms: one value"),
        ({"mode": "both"}, "Choices: micro or fractional"),
    ):
        with pytest.raises(SpecError, match=said):
            asked(city, bad)


def test_a_browser_tab_makes_one_run_at_a_time(city):
    these = {"things": ["base", "scenario/dearer", "scenario/fewer"], "sample": "50"}
    assert [c.typed for c in asked(city, these, several=False)] == [
        "choicegraph run . --sample 50",
        "choicegraph run . --scenario dearer --sample 50",
        "choicegraph run . --scenario fewer --sample 50",
    ]
    seeded = asked(city, {**these, "seeds": "3"}, several=False)  # each with its seeds, one scenario at a time
    assert [c.count for c in seeded] == [3, 3, 3] and seeded[0].typed == "choicegraph run . --sample 50 --seeds 3"
    for more in ({"cores": "2"}, {"at_once": "2"}, {"things": ["study/how_sure"]}):
        with pytest.raises(SpecError, match="the app, online, has one process"):
            asked(city, {**these, **more}, several=False)


def test_the_form_lists_what_can_be_ticked_and_what_an_empty_box_means(city):
    (city / "scenarios" / "broken.yaml").write_text("descripton: a slip\n")
    decl = ProjectDecl.load(city)
    base, broken, dearer, fewer, study = commands.things(decl)
    assert base == {"id": "base", "name": "", "says": "", "wrong": "", "draws": None}
    assert broken["id"] == "scenario/broken" and "did you mean 'description'" in broken["wrong"]
    assert (dearer["says"], dearer["wrong"], dearer["draws"]) == ("driving costs more", "", None)
    assert (study["id"], study["says"], study["draws"]) == ("study/how_sure", "How far could it be off?", 2)
    held = commands.holds(decl)
    assert held["base"] == "base" and held["options"].items() >= {"households": "3000", "firms": "2000"}.items()
    assert (held["sample"], held["seed"], held["memory"], held["checkpoint"]) == ("all", "42", "automatic", False)
    (city / "local.yaml").write_text("memory: 12GB\ncores: 2\nsample: 10%\n")
    held = commands.holds(ProjectDecl.load(city))
    assert (held["sample"], held["memory"], held["cores"]) == ("10%", "12 GB", "2")
