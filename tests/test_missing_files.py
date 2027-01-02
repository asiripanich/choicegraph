"""What a run needs and does not find on this machine: check says it and passes, a run and the app say it before any
step, with the command that brings it (core.check.missing_files, `fetch:` of project.yaml)."""

import json
import sys

import polars as pl
import pytest

from choicegraph.cli import main
from choicegraph.core.check import missing_files
from choicegraph.core.check.graph import describe
from choicegraph.core.start_run import NotRun, RunRequest, execute
from choicegraph.errors import SpecError
from choicegraph.extend import ExtensionStep, Library
from choicegraph.extensions import activitysim
from choicegraph.ui.project_view import Workspace
from projects import write_project

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [area]}
  households: {key: household_id, attrs: [income]}
"""
CODE = "def nothing(step):\n    pass\n"
PLAIN = "  - {python: steps.nothing, stage: %s, reads: [zones.area], writes: [log]}\n"
FETCH = """
fetch:
  the survey:
    files: [zones, households]
    command: >
      {python} {here}/tools/../get.py {inputs}/new
      "https://example.org/{a,b}.csv"
"""


def project(root, extra="", steps=PLAIN % "first"):
    """A project with two tables in files, neither of which is there, and no data.py."""
    write_project(root, "", ENTITIES, steps, code=CODE)
    (root / "project.yaml").write_text(
        f"run: [travel]\ninputs:\n  zones: {{file: zones}}\n  households: {{file: households.csv}}\n{extra}",
        encoding="utf-8",
    )
    return root


def bring(root):
    (root / "inputs").mkdir(exist_ok=True)
    pl.DataFrame({"zone_id": [1], "area": [2.0]}).write_csv(root / "inputs" / "zones.csv")
    pl.DataFrame({"household_id": [1], "income": [2.0]}).write_csv(root / "inputs" / "households.csv")


def lacks(root, **asked):
    g = describe(root, **asked)
    assert not g.problems
    return g.to_get


@pytest.fixture
def needy(monkeypatch):
    """A step of an extension that needs a Python package nobody has."""
    library = Library("no_such_module_", "NoSuch", "nosuch>=1", mac_first="brew install such")
    step = ExtensionStep(lambda s: None, lambda w, f, at: w, lambda o: [], lambda o: [], libraries=(library,))
    monkeypatch.setitem(activitysim.STEPS, "needy", step)
    return library


def test_files_are_named_with_the_one_command_that_brings_them(tmp_path):
    (one,) = lacks(project(tmp_path / "my project", FETCH))
    assert one.text == "missing: inputs/zones and inputs/households.csv"
    assert one.how == "To bring the survey, run"
    root = (tmp_path / "my project").resolve().as_posix()  # whole paths, quoted for the space; the other braces stay
    assert one.command.endswith(f"""'{root}/get.py' '{root}/inputs/new' "https://example.org/{{a,b}}.csv\"""")


def test_with_no_command_the_files_are_named_with_both_their_endings(tmp_path):
    (one,) = lacks(project(tmp_path))
    assert str(one) == "missing: inputs/zones.parquet or .csv and inputs/households.csv"
    bring(tmp_path)
    assert lacks(tmp_path) == []
    (one,) = lacks(tmp_path, options={"sample": "some.csv"})
    assert str(one) == "missing: inputs/some.csv"


def test_a_project_keeps_the_commands_of_the_one_it_extends(tmp_path):
    parent = project(tmp_path / "parent", FETCH)
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../parent\n", encoding="utf-8")
    (one,) = lacks(child)
    assert f"{parent.resolve().as_posix()}/get.py" in one.command  # where the command was written
    assert f"{child.resolve().as_posix()}/inputs/new" in one.command  # and where this project's files go
    (child / "project.yaml").write_text(
        "extends: ../parent\ninputs: {zones: {file: ../../parent/inputs/zones}, households: {file: more}}\n",
        encoding="utf-8",
    )
    theirs, own = lacks(child)  # one file is read where the parent has it, the other is this project's own
    assert theirs.text == f"missing: {parent / 'inputs' / 'zones'}" and "get.py" in theirs.command
    assert str(own) == "missing: inputs/more.parquet or .csv"
    (child / "project.yaml").write_text("extends: ../parent\nfetch: {the survey: null}\n", encoding="utf-8")
    assert [t.command for t in lacks(child)] == [""]


def test_a_command_with_no_files_is_refused(tmp_path):
    with pytest.raises(SpecError, match="fetch"):
        describe(project(tmp_path, "fetch: {the survey: {command: get it}}\n"))


def test_skims_are_asked_for_only_when_a_step_reads_them(tmp_path):
    project(tmp_path, "skims: skims.omx\n")
    bring(tmp_path)
    assert lacks(tmp_path) == []
    steps = "  - {python: steps.nothing, stage: first, reads: [zones.area], writes: [log], skims: [od.DIST]}\n"
    project(tmp_path, "skims: skims.omx\n", steps)
    (one,) = lacks(tmp_path)
    assert one.text == "missing: inputs/skims.omx"
    project(tmp_path, "skims: made\n", steps)
    assert [t.text for t in lacks(tmp_path)] == ["missing: inputs/made"]


def test_check_passes_and_a_run_stops_before_it_makes_a_folder(tmp_path, capsys):
    project(tmp_path, FETCH)
    assert main(["check", str(tmp_path)]) == 0
    said = capsys.readouterr().out
    assert "not on this machine yet, and a run needs it:" in said and "To bring the survey, run:" in said
    assert "no problems" in said
    with pytest.raises(NotRun, match="so nothing was run:\n  - missing: inputs/zones and inputs/households.csv"):
        execute(RunRequest(tmp_path, compile=False))
    assert not (tmp_path / "runs").exists()
    (tmp_path / "packages/travel/steps.py").write_text("", encoding="utf-8")
    with pytest.raises(NotRun, match="check found problems") as stopped:
        execute(RunRequest(tmp_path, compile=False))
    assert "To bring the survey, run" in stopped.value.problems[-1]


def test_a_run_from_a_checkpoint_needs_no_input_file(tmp_path):
    project(tmp_path, steps=PLAIN % "first" + PLAIN.replace("nothing", "more") % "second")
    (tmp_path / "packages/travel/steps.py").write_text(CODE + CODE.replace("nothing", "more"), encoding="utf-8")
    bring(tmp_path)
    execute(RunRequest(tmp_path, compile=False, name="part", until="nothing"))
    for file in ("zones.csv", "households.csv"):
        (tmp_path / "inputs" / file).unlink()
    rest = RunRequest(compile=False, resume_from=tmp_path / "runs/part", name="rest")
    assert execute(rest).status == "finished"


def test_a_package_that_is_not_installed_is_named_with_the_steps_that_need_it(tmp_path, needy, monkeypatch):
    project(tmp_path, steps=PLAIN % "first" + "  - {use: activitysim.needy}\n")
    bring(tmp_path)
    (one,) = lacks(tmp_path)
    assert one.text == "NoSuch is not installed, and travel.needy needs it"
    assert one.command.endswith('"nosuch>=1"') and ("pip install" in one.command)
    with monkeypatch.context() as on_a_mac:
        on_a_mac.setattr(sys, "platform", "darwin")
        assert lacks(tmp_path)[0].command.startswith("brew install such && ")
    with pytest.raises(NotRun, match="NoSuch is not installed"):
        execute(RunRequest(tmp_path, compile=False))
    done = execute(RunRequest(tmp_path, compile=False, until="nothing"))  # which stops before the step that needs it
    assert done.status == "checkpoint"
    monkeypatch.setitem(sys.modules, needy.module, missing_files)
    assert lacks(tmp_path) == []


def test_a_clone_is_told_to_sync_the_extra(monkeypatch, tmp_path):
    clone = missing_files.Path(missing_files.__file__).resolve().parents[3]
    aequilibrae = Library("aequilibrae", "AequilibraE", "choicegraph[aequilibrae]")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "prefix", str(clone / ".venv"))
    assert missing_files._install(aequilibrae).endswith("--extra aequilibrae")
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    assert missing_files._install(aequilibrae).endswith('"choicegraph[aequilibrae]"')


def test_the_app_shows_it_and_sees_when_the_files_arrive(tmp_path):
    ws = Workspace(project(tmp_path, FETCH))
    first = ws.project()
    assert [t["how"] for t in first["to_get"]] == ["To bring the survey, run"] and first["problems"] == []
    assert json.dumps(first)
    assert ws.signature() == first["signature"] == ws.project()["signature"]
    bring(tmp_path)
    (tmp_path / "inputs" / "zones.csv").write_text("zone_id\n1\n", encoding="utf-8")
    assert ws.signature() != first["signature"]  # so the page reads the project again
    now = ws.project()
    assert now["to_get"] == [] and now["signature"] == ws.signature()
    assert "zones.csv has no 'area'" in now["problems"][0]["text"]  # what check could not read before
