"""A checkpoint (run_until(..., save=folder)) can be resumed: the run on from it equals one that never stopped."""

import json
import os
import shutil
import warnings

import polars as pl
import pytest

import choicegraph
from choicegraph.core.project import Project
from choicegraph.core.status import status
from choicegraph.errors import SpecError
from citydata import assert_same


def test_a_resumed_run_equals_one_that_never_stopped(city, tmp_path):
    whole = choicegraph.open(city, options={"households": 60})
    whole.simulate()
    first = choicegraph.open(city, options={"households": 60})
    first.run_until("tour_mode", save=tmp_path / "ck")
    resumed = choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest").finish()
    assert resumed._upto is None
    assert_same(resumed, whole)


def test_a_resumed_run_keeps_what_the_command_set_for_the_run(city, tmp_path):
    """--option save.reasons=none and kernels=require are no options of the project's, whose own say otherwise."""
    given = {"households": 40, "save.reasons": "none", "kernels": "require", "skip_failed_households": "none"}
    project = city / "project.yaml"
    project.write_text(project.read_text() + "skip_failed_households: 3\n")
    choicegraph.open(city, options=given).run_until("tour_mode", save=tmp_path / "ck")
    resumed = choicegraph.resume(tmp_path / "ck").finish()
    assert resumed.log.count() > 0 and resumed.log.reasons.height == 0
    assert resumed._kernels_required and not resumed._skip.limit.on
    resumed.save(tmp_path / "whole")
    sources = json.loads((tmp_path / "whole" / "run.json").read_text())["option_sources"]
    assert sources == {"households": "--option", "firms": "project.yaml"}


@pytest.mark.parametrize("given, kept", [({}, False), ({"save.state": True}, True)])
def test_a_resumed_run_keeps_its_tables_when_project_yaml_or_the_command_says_so(city, tmp_path, given, kept):
    project = city / "project.yaml"
    project.write_text(project.read_text().replace("save:\n", "save:\n  state: false\n"))
    options = {"households": 30, **given}
    whole = choicegraph.open(city, options=options)
    whole.simulate()
    whole.save(tmp_path / "whole")
    choicegraph.open(city, options=options).run_until("tour_mode", save=tmp_path / "ck")  # which has them, or is none
    choicegraph.resume(tmp_path / "ck").finish().save(tmp_path / "rest")
    assert files_of(tmp_path / "rest") == files_of(tmp_path / "whole")
    assert (tmp_path / "rest" / "state" / "world").exists() == kept


def test_the_checkpoint_is_left_as_it_was_and_can_be_resumed_again(city, tmp_path):
    choicegraph.open(city, options={"households": 40}).run_until("tour_mode", save=tmp_path / "ck")
    before = sorted(
        (p.relative_to(tmp_path / "ck"), p.stat().st_size) for p in (tmp_path / "ck").rglob("*") if p.is_file()
    )
    one = choicegraph.resume(tmp_path / "ck", into=tmp_path / "a").finish()
    two = choicegraph.resume(tmp_path / "ck", into=tmp_path / "b").finish()
    after = sorted(
        (p.relative_to(tmp_path / "ck"), p.stat().st_size) for p in (tmp_path / "ck").rglob("*") if p.is_file()
    )
    assert before == after
    assert_same(one, two)


def test_a_log_that_shares_the_checkpoints_files_leaves_them_as_they_were(city, tmp_path):
    """A block of the steps after a loop reads the choices the pass logged, in links to the files of its save."""
    ck = tmp_path / "ck"
    choicegraph.open(city, options={"households": 40}).run_until("tour_mode", save=ck)
    before = {p: p.read_bytes() for p in ck.rglob("*") if p.is_file()}
    rest = Project._resume(ck, tmp_path / "rest", keep_log=True).finish()
    assert {p: p.read_bytes() for p in ck.rglob("*") if p.is_file()} == before
    assert_same(rest, choicegraph.resume(ck).finish())


def test_a_checkpoint_saved_after_an_edit_holds_what_its_steps_read_before_it(city, tmp_path):
    cg = choicegraph.open(city, options={"households": 40}).run_until("accessibility")
    spec = city / "packages" / "travel" / "models" / "tour_mode.yaml"
    text = spec.read_text()
    spec.write_text(text + "\n# edited\n")
    cg.save(tmp_path / "ck")
    with pytest.raises(SpecError, match="tour_mode.yaml changed, read by travel.tour_mode"):
        choicegraph.resume(tmp_path / "ck")
    spec.write_text(text)
    done = choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest").finish()
    done.save(tmp_path / "rest")
    assert status(tmp_path / "rest", city).stale == []  # the steps before the checkpoint and those after it


def test_a_resume_can_be_saved_as_a_finished_run(city, tmp_path):
    choicegraph.open(city, options={"households": 40}).run_until("tour_mode", save=tmp_path / "ck")
    done = choicegraph.resume(tmp_path / "ck", into=tmp_path / "done").finish()
    done.save(tmp_path / "done")
    back = choicegraph.load(tmp_path / "done")
    assert back._upto is None and (tmp_path / "done" / "outputs" / "travel" / "summaries").exists()
    assert not (tmp_path / "ck" / "outputs" / "travel" / "summaries").exists()  # a checkpoint holds no summaries
    assert back.log.count() == done.log.count() > 0


def test_a_finished_run_is_not_a_checkpoint(city, tmp_path):
    cg = choicegraph.open(city, options={"households": 30})
    cg.simulate()
    cg.save(tmp_path / "done")
    with pytest.raises(SpecError, match="finished run"):
        choicegraph.resume(tmp_path / "done")


def test_a_run_saved_without_its_state_can_be_read_but_not_resumed(city, tmp_path):
    cg = choicegraph.open(city, options={"households": 30})
    cg.simulate()
    cg.save(tmp_path / "done")
    meta = json.loads((tmp_path / "done" / "run.json").read_text())
    del meta["state"]
    (tmp_path / "done" / "run.json").write_text(json.dumps(meta))
    assert choicegraph.load(tmp_path / "done").log.count() == cg.log.count() > 0
    with pytest.raises(SpecError, match="finished run"):
        choicegraph.resume(tmp_path / "done")


def test_a_checkpoint_before_a_loop_resumes_and_a_stop_inside_one_cannot(loop, tmp_path):
    choicegraph.open(loop, options={"households": 40}).run_until("make_tours", save=tmp_path / "ck")
    resumed = choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest").finish()
    whole = choicegraph.open(loop, options={"households": 40})
    whole.simulate()
    assert_same(resumed, whole)
    assert resumed.log.loops.height == whole.log.loops.height > 0  # the loop ran again, as the whole run's did
    inside = choicegraph.open(loop, options={"households": 40})
    inside.run_until("tour_mode")  # the loop runs to its end, and the project stops inside it
    with pytest.raises(SpecError, match="inside a loop"):
        inside.finish()


STEPS = """

def toll(step):
    n = step.table("zones").height
    with step.write_skims() as w:
        for period in ("AM", "IP"):
            w.add("car_time", period, np.full((n, n), 9.0))
    (step.outputs / "toll.txt").write_text("9.0")


def count_tours(step):
    with open(step.outputs / "toll.txt", "a") as f:
        f.write(f" for {step.table('tours').height} tours")


def count_cars(step):
    (step.outputs / "cars.txt").write_text(str(step.matrices("demand").total()))
"""
BEFORE = """steps:
  - {stage: before, python: steps.toll, reads: [zones], writes: [skims.car_time]}
"""
AFTER = """
  - {stage: after, python: steps.count_tours, reads: [tours], writes: []}
  - {python: steps.count_cars, reads: [od_matrices.demand], writes: []}
"""
NOW = ["started", "ended", "seconds", "peak_gb", "memory_gb", "memory_with_files_gb"]  # differ from run to run


def loop_between_steps(loop):
    """The loop's project with a step before it that writes skims, and two after it, one of which reads its matrices."""
    travel = loop / "packages" / "travel"
    package, steps, project = travel / "package.yaml", travel / "steps.py", loop / "project.yaml"
    package.write_text(package.read_text().replace("steps:\n", BEFORE, 1).rstrip() + AFTER)
    steps.write_text(steps.read_text() + STEPS)
    text = project.read_text().replace("run:\n", "run:\n  - travel.before\n").rstrip() + "\n  - travel.after\n"
    project.write_text(text.replace("demand_change: 0.05", "demand_change: 0.001"))
    return loop


def files_of(run):
    """What each file of a saved run says, but for its checkpoints and what differs between two runs that are the same:
    times, memory and, as a store's manifest has its time in it, the digests of the skims."""
    said = {}
    for path in (p for p in run.rglob("*") if p.is_file() and "checkpoints" not in p.parts):
        name = path.relative_to(run).as_posix()
        if path.suffix == ".parquet":
            said[name] = pl.read_parquet(path).drop("version", "version_digest", strict=False).to_dicts()
        elif name == "steps.csv":
            said[name] = pl.read_csv(path).drop(NOW, strict=False).to_dicts()
        elif name == "run.json":
            meta = json.loads(path.read_text())
            said[name] = {k: v for k, v in meta.items() if k not in (*NOW, "name")}
            said[name]["state"]["skim_versions"] = [v["folder"] for v in meta["state"]["skim_versions"]]
        else:
            said[name] = None if path.name == "manifest.json" else path.read_bytes()
    return said


def test_a_run_carried_on_from_any_checkpoint_has_the_files_of_one_that_never_stopped(loop, tmp_path):
    whole = choicegraph.open(loop_between_steps(loop), run_dir=tmp_path / "run", options={"households": 60})
    whole.checkpoint_to(tmp_path / "ck")
    whole.simulate()
    whole.save()
    assert whole.world.skim_catalog.versions()[0].iteration > 1  # the toll's skims are gone from the run
    want = files_of(tmp_path / "run")
    assert {"outputs/travel/toll.txt", "outputs/travel/cars.txt", "state/skims/iter_03/skims.bin"} < want.keys()
    made = sorted(p.name for p in (tmp_path / "ck").iterdir())
    assert made == ["001_travel_toll", "002_travel_make_tours", "003_travel_count_tours"]
    for ck in made:
        choicegraph.resume(tmp_path / "ck" / ck).finish().save(tmp_path / ck)
        got = files_of(tmp_path / ck)
        assert got.keys() == want.keys()
        assert [name for name in want if got[name] != want[name]] == []
    assert (tmp_path / "ck" / made[1] / "outputs/travel/toll.txt").read_text() == "9.0"  # the checkpoint's own copy


@pytest.mark.parametrize("work", ["", "work"])
def test_a_run_saved_to_a_folder_with_its_own_files_in_leaves_nothing_of_an_earlier_save(loop, tmp_path, work):
    """run_dir is the folder itself, or one inside it: the folder is written over, not set aside with this run's files."""
    folder = tmp_path / "run"
    choicegraph.open(loop_between_steps(loop), options={"households": 40}).run_until("count_tours", save=folder)
    (folder / "outputs" / "skipped_households.parquet").write_bytes(b"of an earlier run that skipped some")
    (folder / "state" / "skims" / "iter_09").mkdir(parents=True)  # of one with a longer loop
    (folder / "state" / "skims" / "iter_09" / "manifest.json").touch()
    cg = choicegraph.open(loop, options={"households": 40}, run_dir=folder / work)
    cg.simulate()
    cg.save(folder)
    cg.save(tmp_path / "elsewhere")
    want, got = files_of(tmp_path / "elsewhere"), files_of(folder)
    assert "outputs/travel/toll.txt" in want and "state/skims/iter_03/skims.bin" in want
    assert {name: said for name, said in got.items() if not name.startswith("work/")} == want
    assert choicegraph.load(folder).log.count() == cg.log.count() > 0


def test_a_folder_that_holds_more_than_a_run_is_not_written_over(city, tmp_path):
    """Though the run's own files are in it: runs/, which has other runs, or the project's folder."""
    cg = choicegraph.open(city, options={"households": 30}, run_dir=city / "runs" / "work")
    cg.simulate()
    (city / "runs" / "log").mkdir(parents=True)
    was = {f: f.read_bytes() for f in city.rglob("*") if f.is_file()}
    for folder in (city, city / "runs"):
        with pytest.raises(SpecError, match="already holds files that are not a saved run"):
            cg.save(folder)
    assert {f: f.read_bytes() for f in city.rglob("*") if f.is_file()} == was and (city / "runs" / "log").is_dir()
    cg.run_dir = city / "none" / "work"  # no step wrote a file there
    assert choicegraph.load(cg.save(city / "none")).log.count() == cg.log.count() > 0


def test_what_no_run_wrote_stays_in_the_folder_a_run_is_saved_to(city, tmp_path):
    """Also in folders with the names that a checkpoint has at its top."""
    results = tmp_path / "results"
    for name in ("log/notes.txt", "world/map.shp", "shadow_prices/x.csv", "notes.txt"):
        (results / name).parent.mkdir(parents=True, exist_ok=True)
        (results / name).write_text("mine")
    was = {f: f.read_bytes() for f in results.rglob("*") if f.is_file()}
    cg = choicegraph.open(city, options={"households": 30}, run_dir=results)
    cg.simulate()
    cg.save()
    cg.save()  # over the first save
    assert {f: f.read_bytes() for f in was} == was
    assert choicegraph.load(results).log.count() == cg.log.count() > 0
    cg.run_dir = tmp_path / "other"
    (cg.run_dir / "config").mkdir(parents=True)  # the user's: a run keeps its own files there
    with pytest.raises(SpecError, match="already holds files that are not a saved run"):
        cg.save()


def test_the_outputs_of_a_run_may_be_a_link_to_another_disk(city, tmp_path):
    run, disk = tmp_path / "run", tmp_path / "disk"
    for folder in (run, disk / "travel"):
        folder.mkdir(parents=True)
    (run / "outputs").symlink_to(disk)
    cg = choicegraph.open(city, options={"households": 30}, run_dir=run)
    cg.simulate()
    (run / "outputs" / "travel" / "toll.txt").write_text("a step's")
    cg.save()
    cg.save()  # over the first save
    assert (run / "outputs").is_symlink() and (disk / "travel" / "toll.txt").exists()
    assert not (tmp_path / "run.before").exists() and choicegraph.load(run).log.count() == cg.log.count()


def test_a_folder_that_another_process_writes_a_run_to_is_not_written_over(city, tmp_path):
    cg = choicegraph.open(city, options={"households": 30}, run_dir=tmp_path / "run")
    cg.simulate()
    (tmp_path / "run").mkdir(exist_ok=True)
    (tmp_path / "run" / "run.json").write_text(json.dumps({"status": "running", "pid": os.getppid()}))
    with pytest.raises(SpecError, match="written by a run that is still going"):
        cg.save()


def test_a_run_carried_on_in_the_folder_of_its_checkpoint_keeps_that_one(city, tmp_path):
    run = tmp_path / "run"
    cg = choicegraph.open(city, options={"households": 30}, run_dir=run)
    cg.checkpoint_to(run / "state" / "checkpoints").simulate()
    cg.save()
    first, _ = sorted((run / "state" / "checkpoints").iterdir())
    for _ in range(2):  # and once more, from the same checkpoint
        choicegraph.resume(first, into=run).finish().save()
        assert list((run / "state" / "checkpoints").iterdir()) == [first]
        assert_same(choicegraph.load(run), cg)


def test_a_run_read_back_and_saved_where_it_is_stays_as_it_was(loop, tmp_path):
    run = tmp_path / "run"
    cg = choicegraph.open(loop_between_steps(loop), options={"households": 40})
    cg.name = "study"
    cg.checkpoint_to(run / "state" / "checkpoints").simulate()
    cg.save(run)
    was, said = files_of(run), json.loads((run / "run.json").read_text())
    kept = [p.name for p in (run / "state" / "checkpoints").iterdir()]
    back = choicegraph.load(run)
    back.save()
    assert files_of(run) == was and "config/project.yaml" in was
    assert json.loads((run / "run.json").read_text()) == said  # its name, times and memory too
    back.save(tmp_path / "copy")
    back.save()
    assert files_of(run) == files_of(tmp_path / "copy") == was
    assert json.loads((tmp_path / "copy" / "run.json").read_text()) == said
    assert [p.name for p in (run / "state" / "checkpoints").iterdir()] == kept != []


@pytest.mark.parametrize("own", [False, True])
def test_a_checkpoint_replaces_the_one_in_its_folder(city, tmp_path, own):
    for before in ("tour_mode", "make_tours"):
        run_dir = tmp_path / "ck" if own else None
        choicegraph.open(city, options={"households": 30}, run_dir=run_dir).run_until(before, save=tmp_path / "ck")
    assert "tours" not in choicegraph.load(tmp_path / "ck").world._rows  # those of the first are gone
    with pytest.raises(SpecError, match="which this run carries on from, so it cannot replace it"):
        choicegraph.resume(tmp_path / "ck").run_until("tour_mode", save=tmp_path / "ck")


def test_a_checkpoint_taken_inside_a_loop_is_refused_at_the_resume(loop, tmp_path):
    choicegraph.open(loop, options={"households": 40}).run_until("tour_mode", save=tmp_path / "ck")
    with (
        pytest.warns(UserWarning, match="skim version"),
        pytest.raises(SpecError, match="inside a loop.*before the loop"),
    ):
        choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest")  # the loop's last version went back with the tables


def checkpoint(city, tmp_path, before):
    choicegraph.open(city, options={"households": 40}).run_until(before, save=tmp_path / "ck")
    return tmp_path / "ck"


def test_a_changed_file_a_saved_step_read_is_refused_naming_the_file_and_the_step(city, tmp_path):
    ck = checkpoint(city, tmp_path, "accessibility")  # make_tours and tour_mode ran
    coefficients = city / "packages" / "travel" / "models" / "tour_mode.csv"
    coefficients.write_text(coefficients.read_text() + "\n")
    with pytest.raises(SpecError) as err:
        choicegraph.resume(ck, into=tmp_path / "rest")
    text = str(err.value)
    assert "tour_mode.csv changed, read by travel.tour_mode" in text and "Run from an earlier checkpoint" in text


def test_a_changed_python_module_is_refused_too(city, tmp_path):
    ck = checkpoint(city, tmp_path, "tour_mode")  # make_tours ran
    steps = city / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text() + "\n# edited\n")
    with pytest.raises(SpecError, match=r"steps.py changed, read by travel.make_tours"):
        choicegraph.resume(ck, into=tmp_path / "rest")


def test_a_projects_own_copy_or_changed_rows_of_a_parents_file_are_refused(city, tmp_path):
    """The parent's file is as it was, but the step reads the project's copy of it, or it with changed rows."""
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../city\n")
    ck = checkpoint(child, tmp_path, "accessibility")  # make_tours and tour_mode ran
    parents = city / "packages" / "travel" / "models" / "tour_mode.csv"
    copy = child / "packages" / "travel" / "models" / "tour_mode.csv"
    copy.parent.mkdir(parents=True)
    shutil.copy(parents, copy)
    choicegraph.resume(ck, into=tmp_path / "same")  # a copy that says the same is no change
    copy.write_text(copy.read_text().replace("b_cost,,-0.35", "b_cost,,-0.55"))
    with pytest.raises(SpecError, match=r"packages/travel/models/tour_mode.csv changed, read by travel.tour_mode"):
        choicegraph.resume(ck, into=tmp_path / "edited")
    copy.unlink()
    (child / "rows.csv").write_text("name,index,value\nb_cost,,-0.55\n")
    (child / "project.yaml").write_text("extends: ../city\ncoefficients: {tour_mode: rows.csv}\n")
    with pytest.raises(SpecError, match=r"tour_mode.csv changed, read by travel.tour_mode"):
        choicegraph.resume(ck, into=tmp_path / "rows")


def test_a_changed_setting_is_refused_and_not_passed_over(city, tmp_path):
    """A resumed run keeps the checkpoint's seed and options, so an edit to one would do nothing."""
    ck = checkpoint(city, tmp_path, "accessibility")  # make_tours and tour_mode ran
    project = city / "project.yaml"
    was = project.read_text()
    project.write_text(was.replace("seed: 42", "seed: 7\nmethod: monte_carlo"))
    with pytest.raises(SpecError, match="for the whole run: method eet, now monte_carlo\n.*seed 42, now 7"):
        choicegraph.resume(ck, into=tmp_path / "rest")
    project.write_text(was + "steps: {tour_mode: {as: mode_2}}\n")
    with pytest.raises(SpecError, match=r"steps: tour_mode \(its settings\) changed, read by travel.tour_mode"):
        choicegraph.resume(ck, into=tmp_path / "rest")
    project.write_text(was)
    choicegraph.resume(ck, into=tmp_path / "rest").finish().save(tmp_path / "whole")
    project.write_text(was.replace("seed: 42", "seed: 7"))
    assert "seed 42, now 7" in status(tmp_path / "whole", city).stale[0].reason  # the run keeps what was compared


def test_a_file_only_later_steps_read_may_change(city, tmp_path):
    ck = checkpoint(city, tmp_path, "tour_mode")  # tour_mode has not run: its coefficients are free to change
    coefficients = city / "packages" / "travel" / "models" / "tour_mode.csv"
    coefficients.write_text(coefficients.read_text().replace("b_cost,,-0.35", "b_cost,,-0.55"))
    resumed = choicegraph.resume(ck, into=tmp_path / "rest").finish()
    assert resumed.log.count() > 0  # carried on with the edited coefficients


def test_steps_that_changed_before_the_checkpoint_are_refused(city, tmp_path):
    ck = checkpoint(city, tmp_path, "accessibility")
    package = city / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text().replace("models/tour_mode.yaml", "models/tour_mode_again.yaml"))
    shutil.copy(package.parent / "models" / "tour_mode.yaml", package.parent / "models" / "tour_mode_again.yaml")
    with pytest.raises(
        SpecError,
        match=r"steps before the checkpoint changed: step 2 was travel.tour_mode and is travel.tour_mode_again",
    ):
        choicegraph.resume(ck, into=tmp_path / "rest")


def test_skim_versions_that_are_gone_are_a_warning_on_a_resume(city, tmp_path):
    import json

    ck = checkpoint(city, tmp_path, "tour_mode")
    meta = json.loads((ck / "run.json").read_text())
    meta["state"]["skim_versions"] = [{"iteration": 1, "folder": str(tmp_path / "gone"), "digest": "x"}]
    (ck / "run.json").write_text(json.dumps(meta))
    with pytest.warns(UserWarning, match="skim version 1 is gone"):
        choicegraph.resume(ck, into=tmp_path / "rest")


def run_cli(*args):
    from choicegraph.cli import main

    return main(["run", *map(str, args)])


def test_the_command_stops_before_a_step_and_carries_on_from_the_checkpoint(city, tmp_path, capsys):
    opt = ["--option", "households=40", "-q"]
    assert run_cli(city, "--until", "tour_mode", "--out", tmp_path / "ck", *opt) == 0
    assert "stopped before tour_mode; checkpoint saved" in capsys.readouterr().out
    assert run_cli("--from", tmp_path / "ck", "--out", tmp_path / "done", "-q") == 0
    assert "resuming city" in capsys.readouterr().out
    assert run_cli(city, "--out", tmp_path / "whole", *opt) == 0
    capsys.readouterr()
    for name in ("travel_mode_share", "tour_modes"):
        a, b = (
            tmp_path / "done" / "outputs" / "travel" / "summaries",
            tmp_path / "whole" / "outputs" / "travel" / "summaries",
        )
        if (a / f"{name}.csv").exists():
            assert (a / f"{name}.csv").read_text() == (b / f"{name}.csv").read_text()
    done, whole = choicegraph.load(tmp_path / "done"), choicegraph.load(tmp_path / "whole")
    assert done.log.count() == whole.log.count() > 0
    assert sorted(p.name for p in (tmp_path / "done" / "outputs" / "travel" / "summaries").iterdir()) == sorted(
        p.name for p in (tmp_path / "whole" / "outputs" / "travel" / "summaries").iterdir()
    )


def test_the_command_says_what_cannot_go_together(city, tmp_path, capsys):
    assert run_cli(city, "--until", "tour_mode", "--no-save") == 2
    assert "--no-save keeps nothing, so it cannot go with --until" in capsys.readouterr().err
    assert run_cli("--from", tmp_path / "nowhere") == 2
    assert "--from starts a new run" in capsys.readouterr().err
    assert run_cli(city, "--from", tmp_path) == 2
    assert "not both" in capsys.readouterr().err
    assert run_cli("--from", tmp_path / "nowhere", "--no-save") == 2
    assert "has no checkpoints" in capsys.readouterr().err
    choicegraph.open(city, options={"households": 30}).run_until("tour_mode", save=tmp_path / "ck")
    assert run_cli("--from", tmp_path / "ck", "--mode", "fractional", "--no-save") == 2
    out = capsys.readouterr().err
    assert "--mode cannot go with --from" in out
    coefficients = city / "packages" / "travel" / "models" / "tour_mode.csv"
    choicegraph.open(city, options={"households": 30}).run_until("accessibility", save=tmp_path / "ck2")
    coefficients.write_text(coefficients.read_text().replace("b_cost,,-0.35", "b_cost,,-0.55"))
    assert run_cli("--from", tmp_path / "ck2", "-q", "--no-save") == 1
    assert "tour_mode.csv changed, read by travel.tour_mode" in capsys.readouterr().err


def test_a_scenario_carried_on_says_when_the_base_run_it_started_from_is_gone(loop, tmp_path, capsys):
    """Its loop starts elsewhere then; a loop that is over at the checkpoint keeps the record of where it started."""
    folder, options = loop_between_steps(loop) / "scenarios", ["--option", "households=30", "-q", "--no-compile"]
    folder.mkdir()
    (folder / "dear.yaml").write_text("coefficients: {tour_mode: dear.csv}\n")
    (folder / "dear.csv").write_text("name,index,value\nb_cost,,-0.7\n")
    assert run_cli(loop, *options) == 0
    assert run_cli(loop, "--scenario", "dear", "--checkpoint", "make_tours,count_tours", *options) == 0
    before, after = sorted((loop / "runs" / "dear" / "state" / "checkpoints").iterdir())
    started = json.loads((after / "run.json").read_text())["warm_start"]
    shutil.rmtree(loop / "runs" / "base")
    capsys.readouterr()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert run_cli("--from", after, "--out", tmp_path / "rest", "-q") == 0
        assert run_cli("--from", before, "--cold", "--no-save", "-q") == 0  # as it was asked to
    (said,) = [line for line in capsys.readouterr().out.splitlines() if line.startswith("loop:")]
    assert said == "loop: starts from the project's skims (--cold)"
    assert json.loads((tmp_path / "rest" / "run.json").read_text())["warm_start"] == started
    assert choicegraph.load(tmp_path / "rest").warm.record()["warm_start"] == started is not None
    with pytest.warns(UserWarning, match="was run again since or cannot be read.*\n.*no base run at runs/base"):
        assert choicegraph.resume(before).warm.times is None


def test_a_finished_run_records_the_files_every_step_read(city, tmp_path):
    import json

    project = choicegraph.open(city, options={"households": 30})
    project.simulate()
    project.save(tmp_path / "run")
    state = json.loads((tmp_path / "run" / "run.json").read_text())["state"]
    steps = [s.label for p in project.declarations.packages.values() for s in p.steps]
    assert {k.split(".", 1)[1] for k in state["reads"]} == set(steps)
    assert any(files for files in state["reads"].values())
    assert any(name.endswith("entities.yaml") for name in state["declared"])
    plan = project.plan
    ids = [f"{p}.{project.declarations.packages[p].steps[i].label}" for p, i in plan.steps]
    assert state["plan"] == {"steps": ids, "stages": list(plan.stages), "loops": {}}


def test_the_settings_file_of_a_matrices_step_is_one_of_its_files(loop):
    travel = loop / "packages" / "travel"
    package = (travel / "package.yaml").read_text()
    start, end = package.index("  - od_matrices:"), package.index("  - python: steps.assign")
    settings = [line[4:] for line in package[start:end].splitlines()]
    (travel / "models" / "demand.yaml").write_text("\n".join(settings).replace("supply.yaml", "../supply.yaml") + "\n")
    (travel / "package.yaml").write_text(package[:start] + "  - demand\n" + package[end:])
    project = choicegraph.open(loop, options={"households": 10})
    (step,) = [s for s in project.declarations.packages["travel"].steps if s.label == "od_matrices.demand"]
    assert [f.name for f in step.files(project._models)] == ["demand.yaml"]
