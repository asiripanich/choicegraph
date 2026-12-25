"""Checkpoints written as a run goes: choicegraph run --checkpoint, and resuming from any of them."""

import json
import os

import pytest

import choicegraph
from choicegraph.cli import main
from choicegraph.core.project import Project
from choicegraph.core.saved.checkpoints import checkpoints_of, find
from choicegraph.core.settings.save import Checkpoint, parse_checkpoints
from choicegraph.errors import SpecError
from citydata import add_step, assert_same, copy_city, dies_after


def folders(root):
    return sorted(p for p in (root / "state" / "checkpoints").iterdir() if p.is_dir())


def find_all(run):
    return [folder for folder, _ in checkpoints_of(run)]


def meta(folder):
    return json.loads((folder / "checkpoint.json").read_text())


def test_a_run_with_checkpoints_equals_one_without(city, tmp_path):
    plain = choicegraph.open(city, options={"households": 40})
    plain.simulate()
    kept = choicegraph.open(city, options={"households": 40})
    kept.log._stream_to(tmp_path / "run" / "state" / "log")
    kept.checkpoint_to(tmp_path / "run" / "state" / "checkpoints", "all")
    kept.simulate()
    assert_same(kept, plain)
    made = folders(tmp_path / "run")
    # three steps, and no checkpoint after the last step of the run
    assert [meta(f)["step"] for f in made] == ["make_tours", "tour_mode"]


def test_a_checkpoint_writes_only_the_tables_its_step_changed(tmp_path):
    two = copy_city(tmp_path / "two", "travel", "landuse")  # accessibility is not the last step of the run
    cg = choicegraph.open(two, options={"households": 40})
    cg.log._stream_to(tmp_path / "run" / "state" / "log")
    cg.checkpoint_to(tmp_path / "run" / "state" / "checkpoints", ["make_tours", "tour_mode", "accessibility"])
    cg.run_package("travel")
    first, second, third = folders(tmp_path / "run")
    assert "entity/tours" in meta(first)["wrote"] and "entity/persons" in meta(first)["wrote"]
    # tour_mode only logs choices, and accessibility only adds a measure: nothing else is written again
    assert meta(second)["wrote"] == [] and "entity/households" in meta(second)["linked"]
    assert meta(third)["wrote"] == ["measure/travel.logsum"]
    same = lambda a, b, name: (a / "world" / name).stat().st_ino == (b / "world" / name).stat().st_ino
    assert same(first, second, "entity/households.parquet") and same(first, third, "entity/tours.parquet")
    # the log's partitions are links too: the first step's choices are one file in every later folder
    choices = list((first / "log" / "choices").rglob("part.parquet"))
    assert all((third / "log" / p.relative_to(first / "log")).stat().st_ino == p.stat().st_ino for p in choices)


FARES = """

def fares(step, table):
    import os

    file = step.outputs / "fares.txt"
    file.write_text(f"fare table {table}")
    os.utime(file, (1.7e9, 1.7e9))  # a copy of a file of the project keeps the time of that file


def one(step):
    fares(step, 1)


def two(step):
    fares(step, 2)


def two_again(step):
    fares(step, 2)
"""


def test_an_output_written_again_with_its_size_and_time_is_not_the_checkpoints_before(tmp_path):
    steps = "".join(f"  - {{python: steps.{s}, reads: [zones], writes: []}}\n" for s in ("one", "two", "two_again"))
    city = add_step(copy_city(tmp_path / "city"), steps, FARES)
    choicegraph.open(city, options={"households": 20}).checkpoint_to(tmp_path / "ck").simulate()
    names = ["002_travel_one", "003_travel_two", "004_travel_two_again"]
    one, two, again = [tmp_path / "ck" / name / "outputs" / "travel" / "fares.txt" for name in names]
    assert [f.read_text() for f in (one, two, again)] == ["fare table 1", "fare table 2", "fare table 2"]
    assert two.stat().st_ino == again.stat().st_ino != one.stat().st_ino  # the same bytes are a link


@pytest.mark.parametrize("step", ["make_tours", "tour_mode"])
def test_resuming_from_any_checkpoint_equals_the_unbroken_run(city, tmp_path, step):
    whole = choicegraph.open(city, options={"households": 40})
    whole.simulate()
    cg = choicegraph.open(city, options={"households": 40})
    cg.log._stream_to(tmp_path / "run" / "state" / "log")
    cg.checkpoint_to(tmp_path / "run" / "state" / "checkpoints", "all")
    cg.simulate()
    ck = find(tmp_path / "run", step)
    resumed = choicegraph.resume(ck, into=tmp_path / "rest").finish()
    assert_same(resumed, whole)
    assert (tmp_path / "run" / "state" / "checkpoints").exists() and len(
        folders(tmp_path / "run")
    ) == 2  # all still there


def test_keeping_the_latest_leaves_one_folder_that_still_resumes(city, tmp_path):
    whole = choicegraph.open(city, options={"households": 40})
    whole.simulate()
    cg = choicegraph.open(city, options={"households": 40})
    cg.log._stream_to(tmp_path / "run" / "state" / "log")
    cg.checkpoint_to(tmp_path / "run" / "state" / "checkpoints", "all", keep="latest")
    cg.simulate()
    (only,) = folders(tmp_path / "run")
    assert meta(only)["step"] == "tour_mode"
    assert_same(choicegraph.resume(only, into=tmp_path / "rest").finish(), whole)


def test_the_checkpoints_of_a_run_replace_those_of_the_run_before_it(city, tmp_path):
    root = tmp_path / "ck"
    choicegraph.open(city, options={"households": 30}).checkpoint_to(root).simulate()
    assert [f.name for f in sorted(root.iterdir())] == ["001_travel_make_tours", "002_travel_tour_mode"]
    choicegraph.open(city, options={"households": 20}).checkpoint_to(root, ["tour_mode"]).simulate()
    (only,) = root.iterdir()
    resumed = choicegraph.resume(only)
    assert only.name == "001_travel_tour_mode" and resumed.options["households"] == 20
    with pytest.raises(SpecError, match="ck holds the checkpoint that this run carries on from"):
        resumed.checkpoint_to(root)


def test_a_checkpoint_that_was_half_deleted_does_not_stop_the_next_run(city, tmp_path, monkeypatch):
    root, steps = tmp_path / "ck", ["001_travel_make_tours", "002_travel_tour_mode"]
    with monkeypatch.context() as killed:
        killed.setattr(os, "unlink", dies_after("run.json"))
        with pytest.raises(KeyboardInterrupt):  # the first goes when the second is there
            choicegraph.open(city, options={"households": 30}).checkpoint_to(root, keep="latest").simulate()
    assert [f.name for f in sorted(root.iterdir())] == steps
    choicegraph.open(city, options={"households": 20}).checkpoint_to(root).simulate()
    assert [choicegraph.resume(root / name).options["households"] for name in steps] == [20, 20]


def test_checkpoints_asked_for_twice_in_a_run_are_all_of_that_run(city, tmp_path):
    root = tmp_path / "ck"
    choicegraph.open(city, options={"households": 30}).checkpoint_to(root).simulate()
    cg = choicegraph.open(city, options={"households": 20}).checkpoint_to(root, "make_tours")
    cg.run_until("tour_mode").checkpoint_to(root, "tour_mode").finish()
    first, second = sorted(root.iterdir())
    assert (first.name, second.name) == ("001_travel_make_tours", "002_travel_tour_mode")
    assert choicegraph.resume(first).options["households"] == choicegraph.resume(second).options["households"] == 20
    assert "entity/persons" in meta(second)["linked"]


def test_a_run_in_the_folder_of_another_leaves_the_checkpoints_of_its_own(city, tmp_path):
    """`run --from` would carry on the run that is gone, also when that one was never saved."""
    run = tmp_path / "run"
    args = ["--option", "households=30", "--checkpoint", "all", "--out", str(run), "-q", "--no-compile"]
    assert main(["run", str(city), *args]) == 0 and len(folders(run)) == 2
    cg = choicegraph.open(city, options={"households": 40}, run_dir=run)
    cg.checkpoint_to(run / "state" / "checkpoints").run_until("accessibility")  # and the session ends here
    cg = choicegraph.open(city, options={"households": 20}, run_dir=run)
    cg.checkpoint_to(run / "state" / "checkpoints", "accessibility")  # the last step: none is made
    cg.simulate()
    cg.save()
    assert not find_all(run)
    again = choicegraph.open(city, options={"households": 20}, run_dir=run)
    again.checkpoint_to(run / "state" / "checkpoints").run_until("accessibility").checkpoint_to(run, "none").finish()
    for _ in range(2):
        again.save()
        assert [resumed.options["households"] for resumed in map(choicegraph.resume, find_all(run))] == [20, 20]


def test_only_the_steps_named_are_checkpointed(city, tmp_path):
    cg = choicegraph.open(city, options={"households": 30})
    cg.log._stream_to(tmp_path / "run" / "state" / "log")
    cg.checkpoint_to(tmp_path / "run" / "state" / "checkpoints", ["tour_mode", "accessibility"])
    cg.simulate()
    assert [meta(f)["step"] for f in folders(tmp_path / "run")] == [
        "tour_mode"
    ]  # not accessibility: it is the last step of the run


def test_a_run_that_saves_checkpoints_keeps_the_config_it_started_with(city, tmp_path, monkeypatch):
    package = city / "packages" / "travel" / "package.yaml"
    was, saved = package.read_text(), Project._save_stopped

    def edited_meanwhile(*args):
        saved(*args)
        package.write_text(was + "# edited\n")

    monkeypatch.setattr(Project, "_save_stopped", edited_meanwhile)
    args = ["run", str(city), "--option", "households=30", "-q", "--out", str(tmp_path / "run")]
    assert main([*args, "--checkpoint", "make_tours"]) == 0
    assert (tmp_path / "run" / "config" / "packages" / "travel" / "package.yaml").read_text() == was


def test_no_checkpoint_inside_a_loop(loop, tmp_path):
    cg = choicegraph.open(loop, options={"households": 40})
    cg.log._stream_to(tmp_path / "run" / "state" / "log")
    cg.checkpoint_to(tmp_path / "run" / "state" / "checkpoints", "all")
    cg.simulate()
    assert [meta(f)["step"] for f in folders(tmp_path / "run")] == ["make_tours"]  # the loop ends the run


def test_the_command_writes_checkpoints_and_resumes_after_a_step(city, tmp_path, capsys):
    opt = ["--option", "households=40", "-q"]
    assert main(["run", str(city), "--out", str(tmp_path / "run"), "--checkpoint", "all", *opt]) == 0
    assert len(folders(tmp_path / "run")) == 2
    done = ["--from", str(tmp_path / "run"), "--resume-after", "travel.tour_mode"]
    assert main(["run", *done, "--out", str(tmp_path / "what_if"), "-q"]) == 0
    assert "resuming city from" in capsys.readouterr().out
    whole = choicegraph.load(tmp_path / "run")
    resumed = choicegraph.load(tmp_path / "what_if")
    assert resumed.log.count() == whole.log.count() > 0
    assert main(["run", "--from", str(tmp_path / "run"), "--out", str(tmp_path / "latest"), "-q"]) == 0  # the latest
    assert main(["run", str(city), "--checkpoint", "all", "--no-save", *opt]) == 2
    assert "--no-save keeps nothing, so it cannot go with --checkpoint" in capsys.readouterr().err


def test_the_command_keeps_the_latest_checkpoint_only(city, tmp_path):
    args = ["run", str(city), "--option", "households=30", "-q", "--out", str(tmp_path / "run")]
    assert main([*args, "--checkpoint", "make_tours,travel.tour_mode", "--checkpoint-keep", "latest"]) == 0
    assert [meta(f)["step"] for f in folders(tmp_path / "run")] == ["tour_mode"]


def test_project_yaml_sets_the_checkpoints_and_a_bad_one_is_refused(city, tmp_path):
    assert parse_checkpoints("all", "x") == Checkpoint("all", "all")
    assert parse_checkpoints(["a", "b"], "x") == Checkpoint(("a", "b"), "all")
    assert parse_checkpoints({"steps": "all", "keep": "latest"}, "x") == Checkpoint("all", "latest")
    assert parse_checkpoints("a,b", "x").steps == ("a", "b") and not parse_checkpoints(None, "x").on
    for bad in (3, {"steps": "all", "keep": "some"}, {"every": 1}, []):
        with pytest.raises(SpecError, match="save: checkpoints:"):
            parse_checkpoints(bad, "project.yaml: save: checkpoints:")
    yaml = city / "project.yaml"
    yaml.write_text(yaml.read_text().replace("save:\n", "save:\n  checkpoints: {steps: [tour_mode], keep: latest}\n"))
    assert choicegraph.open(city, options={"households": 20}).decl.save.checkpoints == Checkpoint(
        ("tour_mode",), "latest"
    )


def test_a_run_folder_without_that_checkpoint_says_what_it_has(city, tmp_path):
    cg = choicegraph.open(city, options={"households": 20})
    cg.log._stream_to(tmp_path / "run" / "state" / "log")
    cg.checkpoint_to(tmp_path / "run" / "state" / "checkpoints", ["tour_mode"])
    cg.run_package("travel")
    with pytest.raises(SpecError, match=r"no checkpoint after 'accessibility'; it has tour_mode"):
        find(tmp_path / "run", "accessibility")
    with pytest.raises(SpecError, match="has no checkpoints"):
        find(tmp_path)
