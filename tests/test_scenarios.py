"""Scenarios: scenarios/<name>.yaml, the project run with a few things changed (core.settings.scenarios)."""

import json
import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import yaml

import choicegraph
from choicegraph.cli import main
from choicegraph.core import side_by_side
from choicegraph.core.lint.graph import describe
from choicegraph.core.saved.warm import WarmStart
from choicegraph.core.settings.extends import config_rows
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.status import status
from choicegraph.errors import SpecError
from choicegraph.machine.files import discard, insist
from choicegraph.skimstore import SkimStore, SkimStoreWriter, store_digest
from citydata import Ended, copy_city, copy_loop

OPT = ["--option", "households=30", "-q", "--no-compile"]


@pytest.fixture()
def city(tmp_path):
    """The test city with c.walk_limit in its mode spec and one scenario that makes walking rare."""
    proj = copy_city(tmp_path / "city")
    spec = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    assert "od.dist <= 3" in spec.read_text()
    spec.write_text(spec.read_text().replace("od.dist <= 3", "od.dist <= c.walk_limit"))
    (proj / "constants.yaml").write_text("walk_limit: 3\nfares: {train: 1.0, bus: 0.8}\n")
    write(proj, "short_walks", {"description": "nobody walks past half a kilometre", "constants": {"walk_limit": 0.5}})
    return proj


def write(proj: Path, name: str, body: dict, csv: str | None = None) -> Path:
    folder = proj / "scenarios"
    folder.mkdir(exist_ok=True)
    if csv is not None:
        (folder / f"{name}.csv").write_text(csv)
    (folder / f"{name}.yaml").write_text(yaml.safe_dump(body))
    return folder / f"{name}.yaml"


def walk_share(cg) -> float:
    cg.run_until("tour_mode")
    probs = cg.model("tour_mode").probabilities()
    return probs.filter(pl.col("alternative") == "walk")["prob"].sum()


# ------------------------------------------------------------------ what a scenario changes
def test_a_scenario_changes_a_constant_and_keeps_the_seed(city):
    base = ProjectDecl.load(city)
    scen = ProjectDecl.load(city, scenario="short_walks")
    assert scen.constants.values["walk_limit"] == 0.5 and base.constants.values["walk_limit"] == 3
    assert scen.seed == base.seed and scen.run == base.run
    assert walk_share(choicegraph.open(city, scenario="short_walks", options={"households": 60})) < walk_share(
        choicegraph.open(city, options={"households": 60})
    )


def test_a_table_constant_may_give_only_the_keys_it_changes(city):
    write(city, "cheap_bus", {"constants": {"fares": {"bus": 0.5}}})
    assert ProjectDecl.load(city, scenario="cheap_bus").constants.values["fares"] == {"train": 1.0, "bus": 0.5}
    write(city, "bad", {"constants": {"fares": {"tram": 0.5}}})
    with pytest.raises(SpecError, match="constants.fares: no key 'tram'"):
        ProjectDecl.load(city, scenario="bad")


def test_coefficient_rows_change_the_model_as_with_coefficients_does(city):
    write(city, "dear", {"coefficients": {"tour_mode": "dear.csv"}}, "name,index,value\nb_cost,,-0.7\n")
    cg = choicegraph.open(city, options={"households": 60})
    cg.run_until("tour_mode")
    expected = cg.model("tour_mode").with_coefficients({"b_cost": -0.7}).probabilities()
    scen = choicegraph.open(city, scenario="dear", options={"households": 60})
    scen.run_until("tour_mode")
    got = scen.model("tour_mode").probabilities()
    assert got.sort("key", "alternative").equals(expected.sort("key", "alternative"))


def test_options_go_over_project_yaml_and_local_yaml_and_option_goes_over_them(city):
    (city / "local.yaml").write_text("options: {firms: 1500}\n")
    write(city, "busy", {"options": {"firms": 2500}})
    decl = ProjectDecl.load(city, scenario="busy")
    assert decl.options["firms"] == 2500 and decl.option_sources["firms"] == "scenarios/busy.yaml"
    rows = {k: (v, s) for k, v, s in config_rows(decl, {"firms": 9})}
    assert rows["options.firms"] == ("9", "--option")
    assert rows["constants.walk_limit"][1] == "constants.yaml"


def test_config_names_the_scenario_as_the_source_of_what_it_changes(city, capsys):
    assert main(["config", str(city), "--scenario", "short_walks"]) == 0
    out = capsys.readouterr().out
    assert "with scenarios/short_walks.yaml" in out
    assert any("constants.walk_limit" in line and "scenarios/short_walks.yaml" in line for line in out.splitlines())


def test_a_child_project_runs_its_parents_scenarios(city, tmp_path):
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text(yaml.safe_dump({"extends": str(city)}))
    assert ProjectDecl.load(child, scenario="short_walks").constants.values["walk_limit"] == 0.5


# ------------------------------------------------------------------ what a scenario may not change
@pytest.mark.parametrize(
    "body, problem",
    [
        ({"seed": 7}, "seed: cannot change in a scenario: a scenario runs with its base's seed"),
        ({"run": ["travel"]}, "run: cannot change in a scenario.*extends:"),
        ({"method": "monte_carlo"}, "method: cannot change"),
        ({"constant": {"walk_limit": 1}}, "no key 'constant'; did you mean 'constants'"),
        ({"constants": {"walk_limt": 1}}, "no constant 'walk_limt'; did you mean c.walk_limit"),
        ({"coefficients": {"tour_mode": "none.csv"}}, "no file none.csv"),
        ({"coefficients": {"tour_mode": "../project.yaml"}}, "keep ../project.yaml in scenarios/"),
    ],
)
def test_a_scenario_that_changes_structure_or_names_nothing_real_is_refused(city, body, problem):
    write(city, "wrong", body)
    with pytest.raises(SpecError, match=problem):
        ProjectDecl.load(city, scenario="wrong")


def test_an_unknown_scenario_names_the_closest(city):
    with pytest.raises(SpecError, match="no scenarios/short_walk.yaml; closest: short_walks"):
        ProjectDecl.load(city, scenario="short_walk")
    shutil.rmtree(city / "scenarios")
    with pytest.raises(SpecError, match="write the file"):
        ProjectDecl.load(city, scenario="short_walks")


@pytest.mark.parametrize("body", [{"sample": 10}, {"options": {"sample": 10}}])
def test_a_scenario_keeps_the_base_household_sample(city, body):
    write(city, "few", body)
    with pytest.raises(SpecError, match="sample: "):
        ProjectDecl.load(city, scenario="few")


def test_lint_checks_the_coefficient_rows_a_scenario_changes(city, capsys):
    write(city, "typo", {"coefficients": {"tour_mode": "typo.csv"}}, "name,index,value\nb_cots,,-0.7\n")
    g = describe(city, scenario="typo")
    assert any(
        p.startswith("scenarios/typo.yaml:") and "coefficients.tour_mode" in p and "b_cost" in p for p in g.problems
    )
    write(city, "other", {"coefficients": {"tour_mod": "other.csv"}}, "name,index,value\nb_cost,,-0.7\n")
    assert any(
        "the project has no model tour_mod; closest: tour_mode" in p for p in describe(city, scenario="other").problems
    )
    assert main(["lint", str(city), "--scenario", "typo"]) == 1
    assert "b_cots" in capsys.readouterr().out


def test_lint_says_which_scenarios_it_did_not_check(city, capsys):
    write(city, "typo", {"constants": {"walk_limt": 1}})
    line = "scenarios short_walks, typo are not checked (--scenario NAME checks one)"
    assert main(["lint", str(city)]) == 0
    told = capsys.readouterr().out
    assert line in told and "no problems" in told
    assert main(["lint", str(city), "--scenario", "short_walks"]) == 0
    assert "not checked" not in capsys.readouterr().out
    (city / "scenarios" / "typo.yaml").unlink()
    assert main(["lint", str(city)]) == 0
    assert "scenario short_walks is not checked" in capsys.readouterr().out


# ------------------------------------------------------------------ a scenario's run
def test_run_scenario_saves_to_runs_name_and_reads_back_with_its_changes(city):
    write(city, "dear", {"coefficients": {"tour_mode": "dear.csv"}}, "name,index,value\nb_cost,,-0.7\n")
    assert main(["run", str(city), "--scenario", "dear", *OPT]) == 0
    folder = city / "runs" / "dear"
    meta = json.loads((folder / "run.json").read_text())
    assert meta["scenario"] == "dear" and meta["seed"] == 42
    assert (folder / "config" / "scenarios" / "dear.yaml").exists() and (
        folder / "config" / "scenarios" / "dear.csv"
    ).exists()
    assert choicegraph.load(folder).decl.scenario.name == "dear"
    assert status(folder).stale == []
    (city / "scenarios" / "dear.csv").write_text("name,index,value\nb_cost,,-0.9\n")
    assert [s.step for s in status(folder).stale][:1] == ["tour_mode"]  # the scenario's rows are what it read
    assert main(["list", str(city)]) == 0


# ------------------------------------------------------------------ a scenario file given by its path
def study_file(folder: Path) -> str:
    """studies/made/dear_007.yaml and its CSV under `folder`, as a path from there."""
    made = folder / "studies" / "made"
    made.mkdir(parents=True)
    (made / "dear_007.yaml").write_text("coefficients: {tour_mode: rows/dear_007.csv}\nconstants: {walk_limit: 2}\n")
    (made / "rows").mkdir()
    (made / "rows" / "dear_007.csv").write_text("name,index,value\nb_cost,,-0.7\n")
    return "studies/made/dear_007.yaml"


def test_a_scenario_file_outside_the_project_runs_and_reads_back(city, tmp_path, monkeypatch, capsys):
    folder = tmp_path / "mine, or yours"  # a path may hold the comma that parts two scenarios
    monkeypatch.chdir(folder.parent)
    given = f"{folder.name}/{study_file(folder)}"
    file = tmp_path / given
    assert main(["config", str(city), "--scenario", given]) == 0
    assert f"with {given}" in (out := capsys.readouterr().out) and "scenarios/" not in out
    assert main(["run", str(city), *OPT]) == main(["run", str(city), "--scenario", given, *OPT]) == 0
    folder = city / "runs" / "dear_007"
    meta = json.loads((folder / "run.json").read_text())
    assert (meta["scenario"], meta["scenario_file"]) == ("dear_007", str(file))
    kept = folder / "config" / "scenarios"
    assert (kept / "dear_007.yaml").is_file() and (kept / "rows" / "dear_007.csv").is_file()
    back = choicegraph.load(folder)
    assert back.decl.constants.values["walk_limit"] == 2 and back.model("tour_mode").probabilities().height
    assert main(["compare", "dear_007", str(city)]) == 0 and "edited between" not in capsys.readouterr().out
    monkeypatch.chdir(city)  # its path was from the folder of the command
    assert not status(folder).stale
    file.write_text(file.read_text().replace("2", "1"))
    assert status(folder).stale[0].reason == "constant changed: c.walk_limit"
    file.unlink()
    assert not status(folder).stale  # the run's own copy stands in for a file that is gone


def test_a_scenario_file_in_the_project_moves_with_it_and_carries_on_from_a_checkpoint(city, tmp_path, monkeypatch):
    monkeypatch.chdir(city)
    given = study_file(city)
    choicegraph.run(city, scenario=Path(given), name="x", quiet=True, compile=False, options={"households": 30})
    assert json.loads((city / "runs" / "x" / "run.json").read_text())["scenario_file"] == given
    opened = choicegraph.open(city, scenario=given, options={"households": 30})
    opened.run_until("tour_mode", save=city / "runs" / "part")
    monkeypatch.chdir(tmp_path)
    assert not opened.graph.problems  # made now, from another folder
    moved = city.rename(tmp_path / "moved")
    assert not status(moved / "runs" / "x").stale
    assert main(["run", "--from", str(moved / "runs" / "part"), "--name", "rest", "-q"]) == 0
    whole, rest = (choicegraph.load(moved / "runs" / n) for n in ("x", "rest"))
    assert whole.log.frame.drop("run").equals(rest.log.frame.drop("run"))
    assert json.loads((moved / "runs" / "rest" / "run.json").read_text())["scenario_file"] == given


@pytest.mark.parametrize(
    "given, problem",
    [
        ("studies/made/dear_7.yaml", "--scenario studies/made/dear_7.yaml: there is no such file; closest: dear_007"),
        ("short_walks.yaml", "no such file; the project's own scenarios/short_walks.yaml is --scenario short_walks"),
        ("studies/made/dear 7.yml", "or give the path of a scenario file, which ends in .yaml"),
        ("studies/made/.yaml.yaml", "a scenario is called as its file is"),
        ("studies/made/out.yaml", "studies/made/out.yaml: coefficients.tour_mode: keep ../a.csv in studies/made/"),
        ("studies/made/odd.yaml", "studies/made/odd.yaml: no key 'constant'"),
        ("studies/made/base.yaml", "would be saved to runs/base, which is the project's own run: give it a --name"),
        (
            "short_walks,studies/made/dear_007.yaml",
            "a list names files of scenarios/; run a scenario given by its path",
        ),
    ],
)
def test_a_wrong_path_says_so_and_names_the_file_as_given(city, tmp_path, monkeypatch, capsys, given, problem):
    monkeypatch.chdir(tmp_path)
    made = (tmp_path / study_file(tmp_path)).parent
    (made / ".yaml.yaml").write_text("constants: {walk_limit: 2}\n")
    (made / "out.yaml").write_text("coefficients: {tour_mode: ../a.csv}\n")
    (made / "odd.yaml").write_text("constant: {walk_limit: 2}\n")
    (made / "base.yaml").write_text("constants: {walk_limit: 2}\n")
    assert main(["run", str(city), "--scenario", given, *OPT]) == 2
    assert problem in capsys.readouterr().err and not (city / "runs").exists()


def test_the_seeds_of_a_scenario_file_are_named_after_it(city, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    given, ran = study_file(tmp_path), []
    monkeypatch.setattr(side_by_side, "start", lambda argv, console: ran.append(argv) or Ended(0))
    assert main(["run", str(city), "--scenario", given, "--seeds", "1", "--at-once", "1", "-q"]) == 0
    assert ran[0][ran[0].index("--scenario") + 1] == given
    assert Path(ran[0][-1]).parts[-3:] == ("runs", "dear_007", "seed_42")
    assert json.loads((city / "runs" / "dear_007" / "seeds.json").read_text())["scenario"] == "dear_007"


@pytest.mark.slow
def test_a_scenario_runs_in_blocks_as_in_one_piece(tmp_path, monkeypatch):
    loop = copy_loop(tmp_path / "loop")
    write(loop, "dear", {"coefficients": {"tour_mode": "dear.csv"}}, "name,index,value\nb_cost,,-0.7\n")
    monkeypatch.chdir(loop.parent)
    assert main(["run", str(loop), "--scenario", "dear", *OPT]) == 0
    by_path = ["--scenario", "loop/scenarios/dear.yaml"]
    assert main(["run", str(loop), *by_path, "--workers", "2", "--name", "w", *OPT]) == 0
    assert main(["run", str(loop), *OPT]) == 0
    one, two, base = (choicegraph.load(loop / "runs" / n).log.frame for n in ("dear", "w", "base"))
    assert json.loads((loop / "runs" / "w" / "run.json").read_text())["scenario"] == "dear"
    one, two, base = (f.drop("run").sort("model", "key") for f in (one, two, base))
    assert one.equals(two)  # the same choices in blocks: the scenario reached every process
    assert not one.equals(base)


# ------------------------------------------------------------------ where a scenario's loop starts, and several at once
@pytest.fixture()
def loop(tmp_path):
    """The loop city with a scenario that makes driving dearer and one that makes it cheaper."""
    proj = copy_loop(tmp_path / "loop")
    write(proj, "dear", {"coefficients": {"tour_mode": "dear.csv"}}, "name,index,value\nb_cost,,-0.7\n")
    write(proj, "cheap", {"coefficients": {"tour_mode": "cheap.csv"}}, "name,index,value\nb_cost,,-0.2\n")
    return proj


def passes(folder: Path) -> int:
    return choicegraph.load(folder).log.loops.height


def test_a_scenario_loop_starts_from_the_base_run_final_road_times(loop, capsys):
    runs = loop / "runs"
    assert main(["run", str(loop), "--scenario", "dear", *OPT]) == 0
    assert "starts from the project's skims: there is no base run at runs/base" in capsys.readouterr().out
    assert main(["run", str(loop), *OPT]) == 0
    assert main(["run", str(loop), "--scenario", "dear", "--cold", "--name", "cold", *OPT]) == 0
    assert "starts from the project's skims (--cold)" in capsys.readouterr().out
    assert main(["run", str(loop), "--scenario", "dear", *OPT]) == 0
    assert "starts from the final road times of runs/base (its skim version 3)" in capsys.readouterr().out
    meta = json.loads((runs / "dear" / "run.json").read_text())
    assert meta["warm_start"] == {"base": "runs/base", "iteration": 3, "digest": meta["warm_start"]["digest"]}
    assert json.loads((runs / "cold" / "run.json").read_text())["warm_start"] is None
    assert passes(runs / "dear") < passes(runs / "cold") == passes(runs / "base")
    discard(runs / "base" / "state" / "skims")  # the base's road times went: the run says so and stops
    assert main(["run", str(loop), "--scenario", "dear", *OPT]) == 1
    assert "run the base again, or this run with --cold" in capsys.readouterr().err


def test_a_scenario_takes_the_road_times_of_its_base_and_not_what_a_step_kept_beside_them(tmp_path):
    base, zones = tmp_path / "base", np.array([1, 2, 3])
    with SkimStoreWriter(base, zones) as w:
        w.add("time", "AM", np.arange(9.0).reshape(3, 3))
    SkimStore(base).transposed("time", "AM")
    (base / "lines.npz").write_bytes(b"of a step")
    copy = WarmStart("runs/base", 1, store_digest(base), folder=base).copy_to(tmp_path / "scenario" / "iter_01")
    kept = f"transposed/{store_digest(base)}"
    files = ["manifest.json", "skims.bin", "transposed", kept, f"{kept}/time__AM.npy", "zones.npy"]
    assert sorted(f.relative_to(copy).as_posix() for f in copy.rglob("*")) == files
    assert np.array_equal(SkimStore(copy).matrix("time", "AM"), SkimStore(base).matrix("time", "AM"))


def test_a_scenario_carried_on_from_a_checkpoint_starts_its_loop_where_its_run_did(loop, capsys):
    runs, first = loop / "runs", "state/checkpoints/001_travel_make_tours"
    scenario = ["run", str(loop), "--scenario", "dear", "--checkpoint", "make_tours", *OPT]
    assert main(["run", str(loop), *OPT]) == 0
    assert main([*scenario, "--name", "warm"]) == main([*scenario, "--name", "cold", "--cold"]) == 0
    capsys.readouterr()
    choicegraph.resume(runs / "warm" / first).finish().save(runs / "warm2")
    assert main(["run", "--from", str(runs / "cold" / first), "--name", "cold2", "-q"]) == 0
    assert "starts from the project's skims (as the run it carries on from did)" in capsys.readouterr().out
    started = {n: json.loads((runs / n / "run.json").read_text())["warm_start"] for n in ("warm", "warm2", "cold2")}
    assert started["warm"] == started["warm2"] and started["cold2"] is None
    assert passes(runs / "warm2") == passes(runs / "warm") < passes(runs / "cold") == passes(runs / "cold2")


def test_a_scenario_starts_cold_when_the_base_ran_otherwise(loop, capsys):
    assert main(["run", str(loop), *OPT]) == 0
    assert main(["run", str(loop), "--scenario", "dear", "--no-save", "--option", "households=20", "-q"]) == 0
    assert "runs/base ran with households=30, this run with households=20" in capsys.readouterr().out
    assert main(["run", str(loop), "--scenario", "dear", "--name", "base", *OPT]) == 0
    assert "this run is saved over the base run, runs/base" in capsys.readouterr().out


def test_runs_that_keep_their_results_only_start_from_a_base_that_has_its_road_times(loop, capsys):
    lean = [*OPT, "--option", "save.state=false"]
    assert main(["run", str(loop), *lean]) == 0
    assert main(["run", str(loop), "--scenario", "dear", *lean]) == 0
    said = capsys.readouterr().out
    assert "runs/base was run with save: {state: false}, so it kept no road times; run it again with --option" in said
    assert main(["run", str(loop), *OPT]) == 0
    for _ in range(2):  # the first takes away what it was lent, and the base has it still
        assert main(["run", str(loop), "--scenario", "dear", *lean]) == 0
        assert "starts from the final road times of runs/base (its skim version 3)" in capsys.readouterr().out
        assert not (loop / "runs" / "dear" / "state").exists()


def test_base_gives_the_run_that_a_scenario_starts_from(loop, capsys):
    """By its folder or its name, one run or several seeds; compare and a run that carries on use the same one."""
    runs = loop / "runs"
    at, dear = runs / "study" / "run_0", ["run", str(loop), "--scenario", "dear", *OPT]
    record = lambda name: json.loads((runs / name / "run.json").read_text())
    said = "starts from the final road times of runs/study/run_0 (its skim version 3)"
    assert main(["run", str(loop), "--out", str(at), *OPT]) == 0
    assert main([*dear, "--base", str(at), "--checkpoint", "make_tours"]) == 0
    assert said in capsys.readouterr().out
    assert record("dear")["warm_start"]["base"] == record("dear")["base_run"] == "runs/study/run_0"
    assert passes(runs / "dear") < passes(at)
    checkpoint = runs / "dear" / "state" / "checkpoints" / "001_travel_make_tours"
    assert main(["run", "--from", str(checkpoint), "--name", "rest", "-q"]) == 0
    assert said in capsys.readouterr().out and record("rest")["base_run"] == "runs/study/run_0"
    assert main(["compare", str(runs / "rest")]) == 0
    assert "rest beside run_0" in capsys.readouterr().out
    (runs / "many").mkdir()
    insist(lambda: at.rename(runs / "many" / "seed_42"), at)  # the runs above may still have its skims open
    (runs / "many" / "seeds.json").write_text('{"status": "finished", "seeds": [42]}')
    for options, start in [
        ({"households": 30}, "starts from the final road times of runs/many/seed_42 "),
        ({"households": 20}, "skims: runs/many/seed_42 ran with households=30, this run with households=20"),
    ]:
        choicegraph.run(loop, scenario="dear", base="many", options=options, compile=False, quiet=True)
        assert start in capsys.readouterr().out and record("dear")["base_run"] == "runs/many"


def test_a_base_that_cannot_be_used_is_refused_before_anything_runs(loop, capsys, monkeypatch):
    monkeypatch.setattr(side_by_side, "start", lambda argv, console: pytest.fail("a run started"))
    ours = loop / "runs" / "dear" / "run.json"
    ours.parent.mkdir(parents=True)
    ours.write_text('{"status": "finished"}')
    dear = ["--scenario", "dear"]
    for args, why in [
        (["--base", "dear"], "--base gives the run that a scenario starts from, so it goes with --scenario"),
        ([*dear, "--base", "dear", "--cold"], "--cold starts from none, so give one of them"),
        ([*dear, "--base", "bass"], "--base bass: bass is no folder, and"),
        ([*dear, "--base", str(loop)], "is a project, not a saved run"),
        (["--scenario", "dear,cheap", "--base", "bass"], "has no run named bass (runs: dear)"),
    ]:
        assert main(["run", str(loop), *args, *OPT]) == 2
        assert why in capsys.readouterr().err
    assert main(["run", "--from", str(ours.parent), "--name", "x", "--base", "dear"]) == 2
    assert "--base cannot go with --from" in capsys.readouterr().err
    assert ours.read_text() == '{"status": "finished"}' and len(list(ours.parent.parent.iterdir())) == 1


def test_several_scenarios_run_each_in_a_process(loop, capsys, monkeypatch):

    ran: list[list[str]] = []
    done = lambda argv, console: ran.append(argv) or Ended(3 if "dear" in argv else 0)
    monkeypatch.setattr(side_by_side, "start", done)
    one = ["--at-once", "1"]
    assert main(["run", str(loop), "--scenario", "dear,cheap", "-q", "--no-compile", *one]) == 1  # one of them failed
    assert ran == [["run", str(loop), "-q", "--no-compile", "--scenario", n] for n in ("dear", "cheap")]
    out = capsys.readouterr().out
    assert "dear: failed (exit code 3)" in out and "cheap: finished" in out and str(loop / "runs" / "cheap") in out
    ran.clear()
    assert main(["run", str(loop), "--scenario=dear,nope"]) == 2  # a misspelt name stops them all
    assert "has no scenarios/nope.yaml" in capsys.readouterr().err and ran == []
    assert main(["run", str(loop), "--scenario", "dear,cheap", "--name", "x"]) == 2
    assert "--name cannot go with several scenarios" in capsys.readouterr().err
    assert main(["run", str(loop), "--scenario", "dear,dear"]) == 2 and ran == []


def test_no_run_is_set_aside_when_one_of_several_or_a_flag_is_refused(loop, capsys, monkeypatch):
    monkeypatch.setattr(side_by_side, "start", lambda argv, console: pytest.fail("a run started"))
    runs, several = loop / "runs", ["run", str(loop), "--scenario", "dear,cheap", "--seeds", "2", "-q", "--no-compile"]
    for name in ("dear", "cheap"):
        (runs / name).mkdir(parents=True)
    (runs / "dear" / "run.json").write_text('{"status": "finished"}')
    (runs / "cheap" / "notes.txt").write_text("no run")
    assert main(several) == 2
    assert "cheap already holds files that are not a saved run" in capsys.readouterr().err
    assert sorted(p.name for p in runs.iterdir()) == ["cheap", "dear"] and (runs / "dear" / "run.json").exists()
    (runs / "cheap" / "notes.txt").rename(runs / "cheap" / "run.json")
    assert main([*several, "--memory", "lots"]) == 2
    assert "--memory: memory: is GB of memory" in capsys.readouterr().err
    assert sorted(p.name for p in runs.iterdir()) == ["cheap", "dear"]


def test_runs_set_aside_go_back_when_the_new_ones_cannot_start(loop, capsys, monkeypatch):
    def full(argv, console):
        raise OSError("no more processes")

    monkeypatch.setattr(side_by_side, "start", full)
    before = loop / "runs" / "base" / "run.json"
    before.parent.mkdir(parents=True)
    before.write_text('{"status": "finished"}')
    with pytest.raises(OSError, match="no more processes"):
        main(["run", str(loop), "--seeds", "2", "-q", "--no-compile"])
    assert "no step ran, so" in capsys.readouterr().out
    assert [p.name for p in (loop / "runs").iterdir()] == ["base"] and before.exists()


def test_runs_set_aside_stay_so_while_one_of_the_new_ones_is_still_going(loop, monkeypatch):
    """The second cannot start: how the first ends is waited for, and the old seeds are not mixed with it."""
    base, started = loop / "runs" / "base", []

    class Going:
        def __init__(self, argv):
            if started:
                raise OSError("no more processes")
            started.append(Path(argv[argv.index("--out") + 1]))

        def poll(self):
            return None

        def wait(self):
            started[0].mkdir()
            (started[0] / "run.json").write_text('{"status": "finished", "name": "new"}')

    monkeypatch.setattr(side_by_side, "start", lambda argv, console: Going(argv))
    for seed in (42, 43):
        (base / f"seed_{seed}").mkdir(parents=True)
        (base / f"seed_{seed}" / "run.json").write_text('{"status": "finished", "name": "old"}')
    (base / "seeds.json").write_text('{"status": "finished", "seeds": [42, 43]}')
    with pytest.raises(OSError, match="no more processes"):
        main(["run", str(loop), "--seeds", "2", "--at-once", "2", "-q", "--no-compile"])
    names = {p.parent: json.loads(p.read_text())["name"] for p in (loop / "runs").rglob("run.json")}
    kept = loop / "runs" / "base.before"
    assert names == {started[0]: "new", kept / "seed_42": "old", kept / "seed_43": "old"}
    assert json.loads((base / "seeds.json").read_text())["status"] == "stopped"


@pytest.mark.slow
def test_several_scenarios_and_a_warm_start_in_blocks(loop):
    assert main(["run", str(loop), *OPT]) == 0
    assert main(["run", str(loop), "--scenario", "dear,cheap", *OPT]) == 0  # each in a process of its own
    assert main(["run", str(loop), "--scenario", "dear", "--workers", "2", "--name", "w", *OPT]) == 0
    runs = loop / "runs"
    assert json.loads((runs / "w" / "run.json").read_text())["warm_start"]["base"] == "runs/base"
    one, two = (choicegraph.load(runs / n).log.frame.drop("run").sort("model", "key") for n in ("dear", "w"))
    assert one.equals(two)  # warm in blocks as in one piece
    assert passes(runs / "w") == passes(runs / "dear") < passes(runs / "base")
    assert json.loads((runs / "cheap" / "run.json").read_text())["scenario"] == "cheap"
