"""A scenario saved as a project of its own (ui/scenario_as_project.py): what the new folder has, where it reads its input files, the
command and what the app asks."""

import json
from pathlib import Path

import pytest

from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.core.settings import extends
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import ChoicegraphError
from choicegraph.ui import scenario_as_project
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.scenario_as_project import save
from citydata import child_of, copy_city
from scenarios_city import below, chosen, contents, grown

MORE = {
    "scenarios/dearer.yaml": "constants: {fares: {train: 9}}\n",
    "studies/tolls.yaml": "scenarios: [2050, toll]\nruns: 4\nvary: {constants: {walk_limit: {sd: 10%}}}\n",
    "studies/dear.yaml": "scenarios: [dearer]\nruns: 4\nvary: {constants: {fares: {train: {sd: 10%}}}}\n",
    "calibrations/modes/calibration.yaml": "targets: {}\n",
    "local.yaml": "cores: 2\nruns_dir: /tmp/elsewhere\noptions: {firms: 100}\n",
    "runs/base/run.json": "{}",
}
# files that a project reads: who names each is in its name
INPUTS = ("land_use.csv", "land_use_2050.csv", "land_use_dearer.csv", "roads.omx", "roads_2050.omx", "notes.txt")


def write(root: Path, texts: dict[str, str]) -> Path:
    for name, text in texts.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


@pytest.fixture()
def city(tmp_path):
    """2050, a toll in it and rail on top of that; dearer trains today; two studies, a calibration, a run and a local.yaml."""
    return write(grown(copy_city(tmp_path / "city")), MORE)


@pytest.fixture()
def region(tmp_path):
    """A project that reads files, others in 2050 and in dearer; nobody reads the notes."""
    root = copy_city(tmp_path / "region")
    said = (
        (root / "project.yaml")
        .read_text()
        .replace("data: data.py:build", "inputs: {zones: land_use.csv}\nskims: roads.omx")
    )
    texts = {
        "project.yaml": said,
        "scenarios/2050.yaml": "inputs: {zones: land_use_2050.csv}\nskims: roads_2050.omx\n",
        "scenarios/toll.yaml": "extends: 2050\noptions: {firms: 100}\n",
        "scenarios/dearer.yaml": "inputs: {zones: land_use_dearer.csv}\n",
    }
    return write(root, texts | {f"inputs/{name}": name for name in INPUTS})


def held(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


# ------------------------------------------------------------------ the settings
def test_the_new_project_chooses_as_the_scenario_did_and_the_old_one_stays(city, tmp_path):
    before, was = contents(city), chosen(city, "2050", "toll", "rail")
    out = save(city, "2050", mine := tmp_path / "mine")
    assert (out.along, out.behind) == (["rail", "toll"], ["dearer"]) and contents(city) == before
    assert below(mine) == {"toll": "", "rail": "toll"}
    assert chosen(mine, "toll", "rail") == {"": was["2050"], "toll": was["toll"], "rail": was["rail"]}
    assert "scenarios: [toll]" in (mine / "studies" / "tolls.yaml").read_text() and out.studies == ["dear"]
    assert out.observed == ["the calibration modes"]  # the counts are of today
    assert not (mine / "studies" / "dear.yaml").exists() and list((mine / "runs").iterdir()) == []
    assert (
        mine / "local.yaml"
    ).read_text() == "cores: 2\n"  # 2050 says how many firms there are, and it reads no input file
    assert "description: the city in 2050\n" in (mine / "project.yaml").read_text()
    assert "began as the scenario 2050 of city" in (mine / "README.md").read_text() and not describe(mine).problems


@pytest.mark.slow
def test_a_scenario_further_down_has_what_each_on_the_way_changes(city, tmp_path):
    was = chosen(city, "toll", "rail")
    out = save(city, "toll", mine := tmp_path / "mine")
    assert (out.path, out.along, out.behind) == (("2050", "toll"), ["rail"], ["2050", "dearer"])
    assert below(mine) == {"rail": ""} and chosen(mine, "rail") == {"": was["toll"], "rail": was["rail"]}
    out = save(city, "toll", alone := tmp_path / "alone", along=False)
    assert below(alone) == {} and out.behind == ["2050", "dearer", "rail"]
    assert chosen(alone) == {"": was["toll"]} and not (alone / "scenarios" / "toll.csv").exists()


def test_one_of_a_project_that_extends_another_is_one_project_with_the_files_of_both(city, tmp_path):
    child = write(child_of(city, tmp_path / "child", seed=7), {"scenarios/cheap.yaml": "extends: toll\n"})
    was = chosen(child, "toll", "cheap")
    out = save(child, "toll", mine := tmp_path / "mine")
    assert set(out.along) == {"rail", "cheap"} and len(extends.resolve(mine).chain) == 1
    assert chosen(mine, "cheap") == {"": was["toll"], "cheap": was["cheap"]} and ProjectDecl.load(mine).seed == 7


def test_one_of_a_project_that_extends_a_starter_still_does(tmp_path):
    root = tmp_path / "bay"
    assert main(["new", str(root), "--extends", "mtc"]) == 0
    write(
        root,
        {"scenarios/2050.yaml": "constants: {costPerMile: 25}\ncoefficients: {auto_ownership: {'coef_*[*]': 1}}\n"},
    )
    save(root, "2050", mine := tmp_path / "bay_2050")
    there, now = (ProjectDecl.load(folder, scenario=name) for folder, name in ((root, "2050"), (mine, None)))
    assert (now.constants.values, now.chain[1:]) == (there.constants.values, there.chain[1:])
    assert "extends: activitysim/mtc" in (mine / "project.yaml").read_text() and "packages/README.md" not in held(mine)
    assert "It extends activitysim/mtc" in (mine / "README.md").read_text()


# ------------------------------------------------------------------ the input files
def test_the_input_files_stay_where_they_are(region, tmp_path):
    out = save(region, "2050", mine := tmp_path / "mine")
    assert out.inputs == region / "inputs" and held(mine / "inputs") == {"README.md"}
    assert (
        mine / "local.yaml"
    ).read_text() == f"inputs_dir: {(region / 'inputs').as_posix()}  # that of region: both read it\n"
    decl = ProjectDecl.load(mine)
    assert (decl.inputs["zones"].file, decl.skims) == (
        "land_use_2050.csv",
        ProjectDecl.load(region, scenario="2050").skims,
    )


def test_the_input_files_are_copied_but_those_of_the_scenarios_left_behind(region, tmp_path):
    out = save(region, "2050", mine := tmp_path / "mine", inputs=True)
    assert held(mine / "inputs") == {"README.md", "land_use_2050.csv", "roads_2050.omx"}
    assert not (mine / "local.yaml").exists() and out.copied is not None and out.copied.elsewhere == []
    # a function of the project's own may read any file: all go, but what only the others name
    (region / "data.py").write_text("def build(inputs_dir):\n    return {}\n")
    said = region / "project.yaml"
    said.write_text(said.read_text().replace("inputs:", "data: data.py:build\ninputs:"))
    save(region, "2050", all_ := tmp_path / "all", inputs=True)
    assert held(all_ / "inputs") == {"README.md", "land_use_2050.csv", "roads_2050.omx", "notes.txt"}


def test_a_store_of_skims_is_copied_where_no_file_makes_it_again(region, tmp_path):
    for store in ("roads_2050", "old"):
        write(region / "inputs" / store, {"manifest.json": "{}", "skims.bin": "1", "transposed/skims.bin": "2"})
    save(region, "2050", mine := tmp_path / "mine", inputs=True)
    assert held(mine / "inputs") == {"README.md", "land_use_2050.csv", "roads_2050.omx"}
    file = region / "scenarios" / "2050.yaml"
    file.write_text(file.read_text().replace("roads_2050.omx", "old"))
    save(region, "2050", again := tmp_path / "again", inputs=True)
    assert held(again / "inputs") == {"README.md", "land_use_2050.csv", "old/manifest.json", "old/skims.bin"}


def test_nothing_is_left_where_it_can_not_be_saved(region, tmp_path, monkeypatch):
    monkeypatch.setattr(
        scenario_as_project, "_furnish", lambda root, out: (_ for _ in ()).throw(OSError(28, "No space left"))
    )
    with pytest.raises(ChoicegraphError, match="mine can't be written: No space left"):
        save(region, "2050", tmp_path / "mine", inputs=True)
    assert not (tmp_path / "mine").exists()
    (tmp_path / "empty").mkdir()
    with pytest.raises(ChoicegraphError):
        save(region, "2050", tmp_path / "empty")
    assert list((tmp_path / "empty").iterdir()) == []


# ------------------------------------------------------------------ the command
def test_the_command_says_what_it_made(region, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(region)
    assert main(["new", "../region_2050", "--from", ".", "--scenario", "2050"]) == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "the project, as 2050 is in region" in out and "by both projects (local.yaml)" in out
    assert "not in it the scenario dearer, the runs" in out
    assert main(["new", "../sent", "--from", ".", "--scenario", "2050", "--alone", "--with-inputs"]) == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "2 copied into it, 1 kB" in out and "not in it the scenarios dearer, toll, the runs" in out


@pytest.mark.parametrize(
    ("args", "why"),
    [
        (["--from", "mtc", "--alone"], "--alone goes with --from PROJECT --scenario NAME"),
        (["--with-inputs"], "--with-inputs goes with --from PROJECT --scenario NAME"),
        (["--scenario", "2050"], "--from . --scenario 2050"),
        (["--from", "region", "--scenario", "2055"], "2055"),
        (["--from", "region", "--scenario", "region/scenarios/2050.yaml"], "is a file: name a scenario of the project"),
    ],
)
def test_what_can_not_be_is_refused(region, tmp_path, monkeypatch, capsys, args, why):
    monkeypatch.chdir(tmp_path)
    assert main(["new", "mine", *args]) == 2
    assert why in capsys.readouterr().err and not (tmp_path / "mine").exists()
    assert main(["new", "region", "--from", "region", "--scenario", "2050"]) == 2


def test_the_question_says_why_a_scenario_can_not_be_saved(region):
    said = (region / "project.yaml").read_text(encoding="utf-8")
    (region / "project.yaml").write_text("coefficients: {tour_mode: ../far.csv}\n" + said, encoding="utf-8")
    (region.parent / "far.csv").write_text("name,value\nb_cost,-0.5\n")
    status, text = Answers(Workspace(region)).to_question("scenarios/own", {"name": "2050"})
    why = "project.yaml:1: far.csv is not in the project's folder: copy it there first"
    assert (status, json.loads(text)) == (409, {"error": why})


# ------------------------------------------------------------------ in the app
def test_what_the_app_asks_and_makes(region, tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path.parent)  # folders are shown from there
    place, answers = Path("~") / tmp_path.name, Answers(Workspace(region))

    def ask(route: str, **query: str) -> dict:
        status, text = answers.to_question(route, query)
        return json.loads(text) if status == 200 else pytest.fail(text)

    asked = ask("scenarios/own", name="2050")
    assert asked == {"as": "region_2050", "place": str(place), "along": ["toll"], "reads": True}
    size = sum(len(name) for name in ("land_use_2050.csv", "roads_2050.omx"))
    assert ask("scenarios/own/files", name="2050", along="no") == {"files": 2, "bytes": size, "elsewhere": []}
    for name, why in (("", "give the new project a name"), ("../out", "is a path: give a name"), ("region", "region")):
        status, text = answers.to_order("own", {"name": "2050", "as": name, "along": True, "inputs": False})
        assert status == 409 and why in text
    status, text = answers.to_order("own", {"name": "2050", "as": "region_2050", "along": False, "inputs": True})
    made = tmp_path / "region_2050"
    assert (status, json.loads(text)) == (200, {"as": made.name, "folder": str(made), "shown": str(place / made.name)})
    assert below(made) == {} and "inputs/roads_2050.omx" in held(made)
    assert ask("scenarios/own", name="2050")["as"] == "region_2050_2"
