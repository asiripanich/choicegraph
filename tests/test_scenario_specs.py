"""`specs:` of a scenario: its own copy of some models' specs (core.settings.scenario_specs)."""

import json
import shutil

import pytest
import yaml

import choicegraph
from choicegraph.cli import main
from choicegraph.core import extra_runs
from choicegraph.core.check.graph import describe
from choicegraph.core.saved import runs
from choicegraph.core.saved.compare_two_runs import edited_between
from choicegraph.core.saved.results import Results
from choicegraph.core.settings import studies
from choicegraph.core.settings.coefficient_rows import cells
from choicegraph.core.settings.extends import config_rows
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.settings.scenario_parts import Parts
from choicegraph.core.settings.study_draws import Changes
from choicegraph.core.status import status
from choicegraph.errors import SpecError
from choicegraph.spec_files import named_file
from citydata import copy_city

SPEC, CSV = "travel/models/tour_mode.yaml", "travel/models/tour_mode.csv"
TERM, ROW = "  - p.b_one_car[alt] * (hh.cars == 1)\n", "b_one_car,,,-0.4,,,,,,,\n"


@pytest.fixture()
def city(tmp_path):
    """The test city, which changes two numbers of its mode choice, and the scenario `fewer`, whose mode choice has one of
    them no longer."""
    proj = copy_city(tmp_path / "city")
    with (proj / "project.yaml").open("a") as f:
        f.write('\ncoefficients:\n  tour_mode: {"b_one_car[drive_alone]": -0.6, b_cost: -0.5}\n')
    bring(proj, "fewer")
    return proj


def bring(proj, name, body=None, edits=((TERM, ""),), rows=((ROW, ""),)):
    """A scenario with its own mode choice: the project's files with these texts in place of others."""
    folder = proj / "scenarios" / name / "travel/models"
    folder.mkdir(parents=True)
    for file, changes in ((SPEC, edits), (CSV, rows)):
        text = (proj / "packages" / file).read_text()
        for old, new in changes:
            assert old in text
            text = text.replace(old, new)
        (folder / file.rpartition("/")[2]).write_text(text)
    say(proj, name, {"specs": name, **(body or {})})


def say(proj, name, body):
    (proj / "scenarios").mkdir(exist_ok=True)
    (proj / "scenarios" / f"{name}.yaml").write_text(yaml.safe_dump(body, sort_keys=False))


def numbers(proj, scenario=None) -> dict[str, float]:
    travel = ProjectDecl.load(proj, scenario=scenario).load_package("travel")
    return {c.shown: c.value for c in cells(travel, "tour_mode")}


def test_a_model_reads_the_scenarios_spec_and_its_coefficients_whole(city):
    own, its = numbers(city), numbers(city, "fewer")
    assert own["b_one_car[drive_alone]"] == -0.6 and own["b_cost"] == -0.5
    assert its["b_cost"] == -0.35  # the CSV beside the spec, and not what project.yaml changes of the other one
    assert own.keys() - its.keys() == {"b_one_car[drive_alone]"}
    cg = choicegraph.open(city, scenario="fewer", options={"households": 60})
    cg.run_until("tour_mode")
    want = cg.model("tour_mode").probabilities()
    whole = choicegraph.open(city, options={"households": 60})
    whole.run_until("tour_mode")
    got = whole.model("tour_mode").with_coefficients({"b_one_car[drive_alone]": 0, "b_cost": -0.35}).probabilities()
    assert got.sort("key", "alternative").equals(want.sort("key", "alternative"))


def test_check_checks_the_model_it_brings_and_says_what_no_longer_counts(city):
    g = describe(city, scenario="fewer")
    assert g.problems == []
    assert [n.partition("project.yaml")[2] for n in g.notes if "(specs:)" in n] == [
        ":13: coefficients.tour_mode: does not go over the coefficients that the scenario brings for tour_mode (specs:), "
        "which are read as they are"
    ]
    spec = city / "scenarios/fewer" / SPEC
    spec.write_text(spec.read_text().replace("p.b_pass *", "p.b_pas *"))
    assert any("b_pas" in p for p in describe(city, scenario="fewer").problems)
    assert describe(city).problems == []


def test_a_scenario_over_it_changes_its_numbers_and_may_bring_another(city):
    say(city, "dear", {"extends": "fewer", "coefficients": {"tour_mode": {"b_cost": -0.7}}})
    assert numbers(city, "dear") == {**numbers(city, "fewer"), "b_cost": -0.7}
    bring(city, "again", {"extends": "dear"}, rows=((ROW, ""), ("b_pass,,0.8", "b_pass,,0.9")))
    assert numbers(city, "again") == {**numbers(city, "fewer"), "b_pass": 0.9}  # its own CSV is whole too
    rows = {k: (v, by) for k, v, by in config_rows(ProjectDecl.load(city, scenario="again"))}
    assert rows[f"specs.{SPEC}"] == (f"again/{SPEC}", "scenarios/again.yaml")


def test_a_spec_alone_keeps_the_projects_coefficients(city):
    bring(city, "no_nest", edits=(("  pt: pt\n", ""),))
    (city / "scenarios/no_nest" / CSV).unlink()
    assert numbers(city, "no_nest") == numbers(city)
    assert describe(city, scenario="no_nest").problems == []


@pytest.mark.parametrize(
    "file, text, problem",
    [
        ("travel/package.yaml", "a: 1", "package.yaml: cannot change in a scenario: a scenario runs its base's steps"),
        ("travel/models/summaries.yaml", "a: 1", "summaries.yaml: cannot change"),
        ("travel/steps.py", "", "steps.py: holds specs"),
        ("tour_mode.yaml", "a: 1", "is laid out as packages/ is: fewer/<package>/models/tour_mode.yaml"),
        (
            "travel/models/tour_mod.yaml",
            "model: a",
            "stands for no file of the package travel.*closest: models/tour_mode",
        ),
        ("travels/models/tour_mode.yaml", "model: a", "has no package travels; closest: travel"),
    ],
)
def test_what_it_may_not_hold(city, file, text, problem):
    path = city / "scenarios/fewer" / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    with pytest.raises(SpecError, match=rf"scenarios/fewer.yaml:1: specs: fewer/.*{problem}"):
        ProjectDecl.load(city, scenario="fewer").declarations()


def test_the_steps_stay_the_projects(city):
    spec = city / "scenarios/fewer" / SPEC
    spec.write_text(spec.read_text() + "chunk_mb: 12\ndescription: other words are fine\n")
    with pytest.raises(SpecError, match="tour_mode.yaml: chunk_mb: is a setting of the step.*without it"):
        ProjectDecl.load(city, scenario="fewer").load_package("travel")


@pytest.mark.parametrize(
    "given, problem", [("none", "there is no folder none"), ("../packages", "keep ../packages in")]
)
def test_the_folder_is_beside_the_file(city, given, problem):
    say(city, "wrong", {"specs": given})
    with pytest.raises(SpecError, match=f"scenarios/wrong.yaml:1: specs: {problem}"):
        ProjectDecl.load(city, scenario="wrong")


def test_a_saved_run_keeps_them_and_reads_them_again(city, monkeypatch):
    opts = ["--option", "households=30", "--packages", "travel", "-q", "--no-compile"]
    assert main(["run", str(city), *opts]) == 0
    assert main(["run", str(city), "--scenario", "fewer", *opts]) == 0
    folder = city / "runs/fewer"
    kept = folder / runs.CONFIG / "scenarios/fewer"
    assert (kept / SPEC).read_text() == (city / "scenarios/fewer" / SPEC).read_text()
    assert TERM in (folder / runs.CONFIG / "packages" / SPEC).read_text()  # the project's stays the project's
    state = json.loads((folder / "run.json").read_text())["state"]
    assert sorted(state["changed"]) == sorted([CSV, SPEC])
    assert edited_between(Results.of(city / "runs/base", "a test"), Results.of(folder, "a test")) == []
    assert not status(folder).stale
    again = numbers(folder / runs.CONFIG, "fewer")
    assert again == numbers(city, "fewer")
    text = (city / "scenarios/fewer" / CSV).read_text()
    (city / "scenarios/fewer" / CSV).write_text(text.replace("b_cost,,-0.35", "b_cost,,-0.36"))
    assert [(s.step, s.reason) for s in status(folder).stale if s.own] == [
        ("tour_mode", "coefficients changed: tour_mode.csv")
    ]


def test_the_runs_of_a_study_and_of_a_part_have_them_too(city, tmp_path):
    say(city, "both", {"specs": "fewer", "options": {"firms": 1500}})
    decl = ProjectDecl.load(city, scenario="both")
    parts = Parts.of(decl.scenario, ProjectDecl.load(city))
    assert [p.name for p in parts.parts] == ["specs", "firms"] and parts.wrong == ""
    texts = parts.files("p1", ["specs"])
    assert set(texts) == {"p1.yaml", f"p1/{SPEC}", f"p1/{CSV}"} and "firms" not in texts["p1.yaml"]
    assert set(parts.files("p2", ["firms"])) == {"p2.yaml"}
    extra_runs._Run("p1", texts, False, "").write(tmp_path / "made")
    assert numbers(city, tmp_path / "made/p1.yaml") == numbers(city, "fewer")
    one, other = (extra_runs._run(extra_runs.Asked(n, parts.files(n, ["specs"])), decl).digest for n in ("p1", "p3"))
    assert one == other

    (city / "studies").mkdir(exist_ok=True)
    (city / "studies/s.yaml").write_text(
        "runs: 2\nscenarios: [both]\nvary:\n  coefficients:\n    tour_mode: {b_cost: {sd: 10%}}\n"
    )
    study = studies.read(decl.chain, "s")
    files, _ = Changes.of(study, decl, None).files(None, "d1", "a draw")
    assert f"d1/{SPEC}" in files and yaml.safe_load(files["d1.yaml"])["specs"] == "d1"


def test_a_table_outside_the_package_is_found_as_the_projects_spec_finds_it(city):
    shutil.rmtree(city / "scenarios")
    spec = city / "packages" / SPEC
    shutil.move(city / "packages" / CSV, city / "tour_mode.csv")
    spec.write_text(spec.read_text().replace("coefficients: tour_mode.csv", "coefficients: ../../../tour_mode.csv"))
    folder = city / "scenarios/fewer/travel/models"
    folder.mkdir(parents=True)
    (folder / "tour_mode.yaml").write_text(spec.read_text())
    say(city, "fewer", {"specs": "fewer"})
    roots = (city / "scenarios/fewer/travel", city / "packages/travel")
    assert named_file(folder / "tour_mode.yaml", "../../../tour_mode.csv", roots) == (city / "tour_mode.csv").resolve()
