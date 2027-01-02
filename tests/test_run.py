"""`choicegraph.run` and `choicegraph run` are one way to start a run (core.start_run.execute)."""

import json

import pytest
from polars.testing import assert_frame_equal

import choicegraph
from blockdata import city_project
from choicegraph.cli import main
from choicegraph.core.start_run import NotRun, RunRequest
from choicegraph.errors import SpecError
from citydata import copy_city


def _choices(run):
    return run.log.view("tour_mode").sort("key")


def test_python_and_the_command_make_the_same_run(tmp_path, capsys):
    city = copy_city(tmp_path / "city")
    done = choicegraph.run(city, name="python", compile=False, options={"households": 60})
    said = capsys.readouterr().out
    assert main(["run", str(city), "--name", "command", "--option", "households=60", "--no-compile"]) == 0
    assert done.status == "finished" and done.folder == city / "runs" / "python" and done.seconds > 0
    assert f"saved the world and the choice log, with steps.csv, to {done.folder}" in said
    meta = json.loads((done.folder / "run.json").read_text())
    assert (meta["name"], meta["status"]) == ("python", "finished")
    assert (done.folder / "run.log").exists()
    assert_frame_equal(_choices(done.load()), _choices(choicegraph.load(city / "runs" / "command")))


def test_a_run_from_python_raises_what_stopped_it(tmp_path, capsys):
    city = copy_city(tmp_path / "city")
    with pytest.raises(NotRun, match="option 'household'") as refused:
        choicegraph.run(city, options={"household": 60})
    assert len(refused.value.problems) == 1 and not (city / "runs").exists()
    steps = city / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text() + "\n\ndef accessibility(step):\n    {}['zone']\n")
    with pytest.raises(KeyError, match="zone"):
        choicegraph.run(city, compile=False, options={"households": 60})
    assert "FAILED in step" in capsys.readouterr().err
    assert json.loads((city / "runs" / "base" / "run.json").read_text())["status"] == "failed"


def test_what_cannot_go_together_is_refused_before_anything_is_read():
    for request, why in [
        (RunRequest(), "give the project to run"),
        (RunRequest("p", resume_from="r"), "give the project to run"),
        (RunRequest(resume_from="r", name="n", options={"a": 1}), "--option cannot go with --from"),
        (RunRequest(resume_from="r"), "so name it"),
        (RunRequest("p", save=False, name="n"), "cannot go with --name"),
        (RunRequest("p", resume_after="s"), "--resume-after chooses a checkpoint"),
        (RunRequest("p", until="s", checkpoint="all"), "--until saves one checkpoint"),
    ]:
        with pytest.raises(NotRun, match=why):
            request.check()


@pytest.mark.slow
def test_a_run_from_python_goes_in_blocks_when_asked(tmp_path, capsys):
    project = city_project(tmp_path)
    whole = choicegraph.run(project, name="whole", compile=False, quiet=True)
    split = choicegraph.run(project, name="split", workers=2, compile=False, quiet=True)
    assert "in 2 blocks, 2 at once" in capsys.readouterr().out
    assert_frame_equal(_choices(split.load()), _choices(whole.load()), check_column_order=False)


def test_a_run_that_was_not_saved_has_nothing_to_load():
    with pytest.raises(SpecError, match="not saved"):
        choicegraph.RunResult("finished").load()
