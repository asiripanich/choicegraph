"""A checkpoint (run_until(..., save=folder)) can be resumed: the run on from it equals one that never stopped."""

import json
import os
import re
import shutil
import socket
import warnings
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

import choicegraph
import sequence_project
import shadow_project
from choicegraph.core.project import Project
from choicegraph.core.saved import runs, seeds
from choicegraph.core.status import status
from choicegraph.core.world.log import ChoiceLog
from choicegraph.errors import SpecError
from citydata import assert_same
from projects import write_project

ONE_RUN = [m for m in runs.MARKERS if m != runs.STUDY]  # a study's folder has a note of its own (tests/test_study.py)


def test_a_resumed_run_equals_one_that_never_stopped(city, tmp_path):
    whole = choicegraph.open(city, options={"households": 60})
    whole.simulate()
    first = choicegraph.open(city, options={"households": 60})
    first.run_until("tour_mode", save=tmp_path / "ck")
    resumed = choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest").finish()
    assert resumed._upto is None
    assert_same(resumed, whole)


def test_a_checkpoint_of_0_2_0_goes_on_with_its_chains(tmp_path):
    """It has the last choice of each chain, but not who made it."""
    project = sequence_project.make(tmp_path)
    whole = choicegraph.open(project)
    whole.simulate()
    choicegraph.open(project).run_until("other_schedule", save=tmp_path / "ck")
    (chain,) = tmp_path.glob("ck/state/chains/*.parquet")
    pl.read_parquet(chain).drop("chooser").write_parquet(chain)
    resumed = choicegraph.resume(tmp_path / "ck").finish()
    assert_same(resumed, whole)
    resumed.save(tmp_path / "done")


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
    (step.outputs / "toll.txt").write_text("9.0", encoding="utf-8")


def count_tours(step):
    with open(step.outputs / "toll.txt", "a", encoding="utf-8") as f:
        f.write(f" for {step.table('tours').height} tours")


def count_cars(step):
    (step.outputs / "cars.txt").write_text(str(step.matrices("demand").total()), encoding="utf-8")
"""
BEFORE = """steps:
  - {stage: before, python: steps.toll, reads: [zones], writes: [skims.car_time]}
"""
AFTER = """
  - {stage: after, python: steps.count_tours, reads: [tours], writes: []}
  - {python: steps.count_cars, reads: [od_matrices.demand], writes: []}
"""
NOW = ["started", "ended", "seconds", "peak_gb", "memory_gb", "memory_with_files_gb", "key"]  # differ from run to run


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


def test_a_run_has_its_folder_to_itself(loop, tmp_path):
    """What an earlier run left in run_dir is set aside when this one opens, until this one is saved."""
    run, before = tmp_path / "run", tmp_path / "run.before"
    earlier = choicegraph.open(loop_between_steps(loop), options={"households": 40}, run_dir=run)
    earlier.simulate()
    earlier.save()
    pl.DataFrame({"household_id": [1]}).write_parquet(run / "outputs" / "skipped_households.parquet")  # it skipped one
    (run / "compare").mkdir()
    was = files_of(run)
    cg = choicegraph.open(loop, options={"households": 30}, run_dir=run)
    assert json.loads((run / "run.json").read_text())["status"] == "running" and files_of(before) == was
    cg.run_until("tour_mode")
    choicegraph.open(loop, options={"households": 30}, run_dir=run)  # the session begins again
    assert files_of(before) == was  # the last run that finished, not the one given up
    cg = choicegraph.open(loop, options={"households": 30}, run_dir=run)
    cg.run_until("count_tours")
    cg.save()  # a checkpoint, then the run
    cg.finish()
    for _ in range(2):
        cg.save()
        assert not before.exists()
        cg.save(tmp_path / "elsewhere")
        want = files_of(tmp_path / "elsewhere")
        assert files_of(run) == want and "outputs/travel/toll.txt" in want and "state/skims/iter_03/skims.bin" in want
        assert sorted(f.name for f in run.iterdir()) == sorted(f.name for f in (tmp_path / "elsewhere").iterdir())
        assert choicegraph.load(run).log.count() == cg.log.count() > 0


def test_a_folder_with_files_that_are_no_run_is_refused(city, tmp_path):
    """As it is by the command: when the run opens, not when it is saved."""
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine" / "notes.txt").write_text("mine")
    for folder in (city, tmp_path / "mine"):
        with pytest.raises(SpecError, match="already holds files that are not a saved run"):
            choicegraph.open(city, run_dir=folder)
    cg = choicegraph.open(city, options={"households": 30}, run_dir=tmp_path / "study" / "run")
    with pytest.raises(SpecError, match="which this run writes to: save it there, or outside"):
        cg.run_until("make_tours", save=tmp_path / "study")
    assert (tmp_path / "mine" / "notes.txt").read_text() == "mine"


@pytest.mark.parametrize("marker", ONE_RUN)
@pytest.mark.parametrize(
    "pid, host",
    [(os.getppid, socket.gethostname), (os.getpid, lambda: "another"), (lambda: 2**22 + 12, lambda: "another")],
)
def test_a_folder_that_another_process_writes_a_run_to_is_refused(city, tmp_path, pid, host, marker):
    """Also one with this process's id, as in two containers that share a folder both may be process 1, and one of another
    machine whose number no process has here."""
    (tmp_path / "run").mkdir()
    (tmp_path / "run" / marker).write_text(
        json.dumps({"status": "running", "pid": pid(), "host": host(), "key": "another", "seeds": [1]})
    )
    with pytest.raises(SpecError, match="written by a run that is still going.* If no run is going there, remove"):
        choicegraph.open(city, run_dir=tmp_path / "run")


@pytest.mark.parametrize("marker", ONE_RUN)
def test_a_container_that_starts_again_replaces_the_run_it_was_killed_in(city, tmp_path, marker):
    """Its script is process 1 both times, so its own dead run has the id of a process that goes."""
    run = tmp_path / "run"
    if marker == seeds.FILE:
        seeds.Record(run, city, "run", None, [0])
    else:
        runs.Record.start(run, city, "run", 0)
    said = json.loads((run / marker).read_text())
    before = {**said, "key": "of the container before", "written": "2026-01-01T00:00:00+00:00"}
    (run / marker).write_text(json.dumps(before))
    choicegraph.open(city, run_dir=run)
    assert runs.read(run)["key"] != "of the container before"
    # one that wrote it after this container began goes in another, which has the same name
    later = {**before, "written": (datetime.now(UTC) + timedelta(minutes=1)).isoformat()}
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / marker).write_text(json.dumps(later))
    with pytest.raises(SpecError, match="written by a run that is still going"):
        choicegraph.open(city, run_dir=tmp_path / "other")


def test_a_resumed_run_keeps_the_shadow_prices_of_its_checkpoint(tmp_path):
    """The folder of the checkpoint may be written again, by another run, before the resumed one is saved."""
    proj = shadow_project.make(tmp_path, "method: expected")
    steps = proj / "packages" / "work" / "steps.py"
    steps.write_text("def last(step):\n    step.table('persons')\n")
    package = proj / "packages" / "work" / "package.yaml"
    package.write_text(package.read_text().rstrip() + "\n  - {python: steps.last, reads: [persons], writes: []}\n")
    choicegraph.open(proj).run_until("last", save=tmp_path / "ck")
    (prices,) = (tmp_path / "ck" / "shadow_prices").iterdir()
    was, resumed = prices.read_bytes(), choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest")
    prices.write_bytes(b"another run's")
    resumed.finish()
    resumed.save()
    assert (tmp_path / "rest" / "state" / "shadow_prices" / prices.name).read_bytes() == was


def test_a_run_whose_folder_another_took_is_over(loop, tmp_path):
    """Two projects of one session that were given one run_dir: the folder never holds the files of both."""
    run, options = tmp_path / "run", {"households": 30}
    one = choicegraph.open(loop_between_steps(loop), options={"households": 20}, run_dir=run)
    one.checkpoint_to(run / "state" / "checkpoints").run_until("count_tours")
    two = choicegraph.open(loop, options=options, run_dir=run)
    two.simulate()
    for on in (one.finish, one.save, lambda: one.save(tmp_path / "copy"), lambda: one.model("tour_mode")):
        with pytest.raises(
            SpecError, match="no longer holds this run.* it is in .*run.before until the new run is saved"
        ):
            on()
    two.save()
    with pytest.raises(SpecError, match="removed, since this project was opened or loaded there. Load the folder"):
        one.save()
    alone = choicegraph.open(loop, options=options)
    alone.simulate()
    assert files_of(run) == files_of(alone.save(tmp_path / "alone"))
    assert not (run / "state" / "checkpoints").exists() and not (tmp_path / "copy").exists()
    two.save()  # which holds the folder still


def test_a_run_that_was_set_aside_goes_on_when_it_is_renamed_back(loop, tmp_path):
    """As the message says: a project that ran for hours is not lost when another opens in its folder."""
    run = tmp_path / "run"
    one = choicegraph.open(loop_between_steps(loop), options={"households": 30}, run_dir=run)
    one.simulate()
    want = files_of(one.save(tmp_path / "copy"))
    two = choicegraph.open(loop, options={"households": 20}, run_dir=run)
    two.simulate()
    with pytest.raises(
        SpecError,
        match=f"to go on with it, stop the new run, remove {re.escape(str(run))} and rename run.before to run",
    ):
        one.save(tmp_path / "again")
    runs.clear(run)
    (tmp_path / "run.before").rename(run)
    assert files_of(one.save(tmp_path / "again")) == files_of(one.save()) == want
    with pytest.raises(SpecError, match="no longer holds this run"):
        two.save()


def test_a_loaded_run_does_not_read_the_choices_of_another(city, tmp_path):
    run = tmp_path / "run"
    choicegraph.open(city, options={"households": 30}, run_dir=run).run_until("accessibility").save()
    old = choicegraph.load(run)
    made, tours = old.log.count(), old.view("tours").height
    new = choicegraph.open(city, options={"households": 40}, run_dir=run)

    def refused(project):
        reads = (project.log.count, lambda: project.explain("tour_mode"), lambda: project.log.view("tour_mode"))
        for use in (*reads, lambda: project.model("tour_mode"), lambda: project.save(tmp_path / "copy")):
            with pytest.raises(SpecError, match="no longer holds this run"):
                use()

    refused(old)
    aside = choicegraph.load(tmp_path / "run.before")  # where the message says it is
    assert aside.log.count() == made == old.view("tours").height == tours > 0
    new.run_until("accessibility").save()
    refused(old)
    refused(aside)
    stopped = choicegraph.load(run)
    new.finish().save()  # the same run, further on
    refused(stopped)
    assert choicegraph.load(run).log.count() == new.log.count() > 0 and not (tmp_path / "copy").exists()


def test_a_checkpoint_carried_on_in_a_folder_says_so_before_it_is_read(city, tmp_path, monkeypatch):
    """The session may be stopped then: a later run may replace what it left."""
    choicegraph.open(city, options={"households": 30}).run_until("tour_mode", save=tmp_path / "ck")
    said, carry_on = [], ChoiceLog._carry_on
    monkeypatch.setattr(
        ChoiceLog, "_carry_on", lambda *a, **k: said.append(runs.read(tmp_path / "rest")["status"]) or carry_on(*a, **k)
    )
    choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest")
    assert said == ["running"]


def test_a_run_is_not_carried_on_in_the_folder_that_holds_its_checkpoint(city, tmp_path):
    run = tmp_path / "run"
    cg = choicegraph.open(city, options={"households": 30}, run_dir=run)
    cg.checkpoint_to(run / "state" / "checkpoints").simulate()
    cg.save()
    first, _ = sorted((run / "state" / "checkpoints").iterdir())
    for into in (run, first):
        with pytest.raises(SpecError, match="which this run carries on from, so it cannot replace it"):
            choicegraph.resume(first, into=into)
    choicegraph.resume(first, into=tmp_path / "rest").finish().save()
    assert_same(choicegraph.load(tmp_path / "rest"), cg)


def without_key(run):
    """run.json but for its key, which is new at every save."""
    return {k: v for k, v in json.loads((run / "run.json").read_text()).items() if k != "key"}


def test_a_run_read_back_and_saved_where_it_is_stays_as_it_was(loop, tmp_path):
    run = tmp_path / "run"
    cg = choicegraph.open(loop_between_steps(loop), options={"households": 40}, run_dir=run)
    cg.name = "study"
    cg.checkpoint_to(run / "state" / "checkpoints").simulate()
    cg.save()
    was, said = files_of(run), without_key(run)
    kept = [p.name for p in (run / "state" / "checkpoints").iterdir()]
    back = choicegraph.load(run)
    back.save()
    assert files_of(run) == was and "config/project.yaml" in was
    assert without_key(run) == said  # its name, times and memory too
    back.save(tmp_path / "copy")
    back.save()
    assert files_of(run) == files_of(tmp_path / "copy") == was
    assert without_key(tmp_path / "copy") == said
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
    with pytest.raises(SpecError, match="inside a loop.*before the loop"):
        choicegraph.resume(tmp_path / "ck", into=tmp_path / "rest")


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


def test_files_with_the_line_ends_of_windows_are_unchanged(city, tmp_path):
    """git writes them so in a copy of the project on Windows, where a checkpoint of another machine goes on."""
    ck = checkpoint(city, tmp_path, "accessibility")
    for file in [*(city / "packages").rglob("*.yaml"), *(city / "packages").rglob("*.csv")]:
        file.write_bytes(file.read_bytes().replace(b"\n", b"\r\n"))
    choicegraph.resume(ck, into=tmp_path / "rest")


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


CARS = """
entities:
  households: {key: household_id, attrs: {income: , luck: {type: float, draw: {normal: luck}}}}
  cars: {key: car_id, attrs: [price]}
"""
CAR = """
model: car
unit: households
alternatives_from: cars
files: {cars: cars.csv}
coefficients: car.csv
utilities: [p.b_price * alt.price * (chooser.luck > 0) / chooser.income]
"""
FIRST = 'model: first\nunit: households\nalternatives: [a, b]\ncoefficients: first.csv\nutilities: ["p.asc[alt]"]\n'


@pytest.fixture
def cars(tmp_path):
    """A project whose second step chooses a row of a file beside its spec, and a checkpoint before that step."""
    models = {
        "first.yaml": FIRST,
        "first.csv": "name,index,value,a,b\nasc,,,0,0.5\n",
        "car.yaml": CAR,
        "car.csv": "name,index,value\nb_price,,-1\n",
        "cars.csv": "price\n10\n20\n30\n",
    }
    steps = "  - {model: models/first.yaml, as: first}\n  - {model: models/car.yaml, as: car}\n"
    root = write_project(tmp_path / "cars", "", CARS, steps, models)
    (root / "project.yaml").write_text("run: [travel]\nseed: 3\ninputs: {households: households}\n")
    (root / "inputs").mkdir()
    people = pl.DataFrame({"household_id": range(1, 201), "income": 9.0, "size": [1, 2] * 100})
    people.write_csv(root / "inputs" / "households.csv")
    choicegraph.open(root).run_until("car", save=tmp_path / "ck")
    return root


def test_a_python_step_that_reads_such_a_table_is_stale_too(cars, tmp_path):
    """It names the table under reads:, and not the file."""
    travel = cars / "packages" / "travel"
    look = "def look(households, cars):\n    return households.select('household_id', low=cars['price'].min())\n"
    (travel / "steps.py").write_text(look)
    edit(travel / "entities.yaml", "{income: ,", "{income: , low: ,")
    step = "  - {python: steps.look, reads: [households, cars], writes: [households.low]}\n"
    edit(travel / "package.yaml", "steps:\n", f"steps:\n{step}")
    choicegraph.open(cars).run_until("car", save=tmp_path / "ck")
    choicegraph.resume(tmp_path / "ck").finish().save(tmp_path / "whole")
    assert status(tmp_path / "whole", cars).stale == []
    edit(travel / "models" / "cars.csv", "10\n", "5\n")
    found = {s.step: s.reason for s in status(tmp_path / "whole", cars).stale}
    assert found == {"look": "coefficients changed: cars.csv", "car": "coefficients changed: cars.csv"}
    with pytest.raises(SpecError, match=r"models/cars.csv changed, read by travel.look\n"):
        choicegraph.resume(tmp_path / "ck")


def edit(file, old, new):
    text = file.read_text()
    assert old in text
    file.write_text(text.replace(old, new))


@pytest.mark.parametrize("rows", ["price\n10\n20\n3\n", "price\n10\n20\n30\n5\n", "price\n10\n"])
def test_a_table_that_only_later_steps_read_from_a_file_beside_the_spec_may_change(cars, tmp_path, rows):
    """files: of a spec is read as a run starts, so the checkpoint has the table as the file was."""
    before = choicegraph.resume(tmp_path / "ck").finish().view("households")
    (cars / "packages" / "travel" / "models" / "cars.csv").write_text(rows)
    whole = choicegraph.open(cars)
    whole.simulate()
    resumed = choicegraph.resume(tmp_path / "ck").finish()
    assert_same(resumed, whole)
    assert not resumed.view("households").equals(before)


def test_a_random_draw_that_is_declared_otherwise_is_refused(cars, tmp_path):
    """The checkpoint has the draws made as the run started."""
    edit(cars / "packages" / "travel" / "entities.yaml", "{normal: luck}", "{uniform: luck}")
    with pytest.raises(SpecError, match="the draw: of households.luck changed. A run reads its tables as it starts"):
        choicegraph.resume(tmp_path / "ck")


def test_a_column_of_the_inputs_that_the_checkpoint_did_not_take_in_is_refused(cars, tmp_path):
    travel = cars / "packages" / "travel"
    edit(travel / "entities.yaml", "{income: ,", "{income: , size: , other: ,")
    choicegraph.resume(tmp_path / "ck").finish()  # which no step reads
    edit(travel / "models" / "car.yaml", "/ chooser.income", "/ chooser.size")
    with pytest.raises(SpecError, match="it has no households.size, new in the project, which car reads. A run reads"):
        choicegraph.resume(tmp_path / "ck")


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
    assert run_cli("--from", tmp_path / "ck", "--seed", "0", "--no-save") == 2  # 0 is a seed as any other
    assert "--seed cannot go with --from" in capsys.readouterr().err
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
    runs.clear(loop / "runs" / "base")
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
    assert {"households", "persons", "tours", "zones"} <= set(state["declared"])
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


def test_a_stop_inside_a_loop_does_not_offer_a_run_that_cannot_be(loop, tmp_path, capsys):
    opt = ["--option", "households=40", "-q", "--no-compile"]
    assert run_cli(loop, "--until", "tour_mode", "--out", tmp_path / "ck", *opt) == 0
    said = capsys.readouterr().out
    assert "no run can carry on from there, only from a checkpoint before the loop" in said and "--from" not in said


def test_a_step_to_resume_after_needs_a_run_with_checkpoints(city, tmp_path, capsys):
    opt = ["--option", "households=30", "-q", "--no-compile"]
    assert run_cli(city, "--out", tmp_path / "whole", *opt) == 0
    capsys.readouterr()
    assert run_cli("--from", tmp_path / "whole", "--resume-after", "tour_mode", "--no-save") == 2
    said = capsys.readouterr().err
    assert "has no checkpoints, so there is none after 'tour_mode'" in said and "is a checkpoint itself" not in said
