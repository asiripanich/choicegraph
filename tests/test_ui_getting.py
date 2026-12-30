"""The project's own command that brings missing files, started from the app (ui/getting.py)."""

import json
import time

import pytest

from choicegraph.ui.answers import Answers
from choicegraph.ui.workspace import Workspace
from projects import write_project

GET = """\
import pathlib, sys, time
inputs = pathlib.Path(sys.argv[1])
inputs.mkdir(exist_ok=True)
said = pathlib.Path(__file__).with_name("how.txt")
how = said.read_text(encoding="utf-8") if said.exists() else ""
print("asking for the zones")
if how != "nothing":
    (inputs / "zones.csv").write_text("zone_id,area\\n1,2.5\\n", encoding="utf-8")
if how == "slow":
    time.sleep(60)
sys.exit("the site is down" if how == "broken" else 0)
"""


@pytest.fixture
def app(tmp_path):
    """A project whose zones are not there, with the command that writes them; how.txt says how that goes."""
    root = tmp_path / "my project"  # the space has to reach the shell
    step = "  - {python: steps.nothing, reads: [zones.area], writes: [log]}\n"
    entities = "entities:\n  zones: {key: zone_id, attrs: [area]}\n"
    write_project(root, "", entities, step, code="def nothing(step):\n    pass\n")
    (root / "get.py").write_text(GET, encoding="utf-8")
    (root / "project.yaml").write_text(
        "run: [travel]\ninputs: {zones: {file: zones}}\n"
        "fetch: {the zones: {files: [zones], command: '{python} {here}/get.py {inputs}'}}\n",
        encoding="utf-8",
    )
    return Answers(Workspace(root))


def ask(app, route="get", **query):
    return json.loads(app.to_question(route, query)[1])


def send(app, route="get", **body):
    return json.loads(app.to_order(route, body)[1])


def begin(app):
    (one,) = ask(app, "project")["to_get"]
    assert one["get"] == {"name": "the zones", "whose": "project.yaml"}
    return send(app, name=one["get"]["name"], command=one["command"])


def until(app, done):
    for _ in range(300):
        if done(now := ask(app)):
            return now
        time.sleep(0.05)
    raise AssertionError(now)


def ended(app):
    return until(app, lambda now: now["status"] != "running")


def how(app, word):
    (app.workspace.root / "how.txt").write_text(word, encoding="utf-8")


def test_it_brings_the_files_and_the_project_lacks_nothing(app):
    before = ask(app, "project")["signature"]
    assert ask(app) == {"status": "none"} and begin(app)["status"] == "running"
    now = ended(app)
    assert (now["status"], now["name"], now["lacking"], now["left"]) == ("finished", "the zones", [], [])
    assert now["size"] > 10 and now["lines"] == ["asking for the zones"]
    project = ask(app, "project")
    assert project["to_get"] == [] and project["signature"] != before
    assert send(app, close=True) == {"status": "none"}


def test_only_the_command_that_was_shown_is_run(app):
    (one,) = ask(app, "project")["to_get"]
    for name, command in (("the zones", "echo hello"), ("another", one["command"]), ("the zones", None)):
        assert "look at it again" in send(app, name=name, command=command)["error"]
    assert ask(app) == {"status": "none"}


def test_a_file_is_still_lacking_until_its_command_has_ended_and_a_stopped_one_is_taken_away(app):
    how(app, "slow")
    begin(app)
    until(app, lambda now: now["size"])
    assert ask(app, "project")["to_get"]  # it is there, and may not be whole
    assert "brings the zones is still going" in send(app, "run", things=["base"])["error"]
    assert "still going" in send(app, close=True)["error"]
    send(app, stop=True)
    now = ended(app)
    assert (now["status"], now["left"]) == ("stopped", ["inputs/zones.csv"])
    assert ask(app, "project")["to_get"] == []
    assert send(app, close=True, remove=True) == {"status": "none"}
    assert ask(app, "project")["to_get"]


def test_one_that_breaks_and_one_that_brings_nothing_say_so(app):
    how(app, "broken")
    begin(app)
    now = ended(app)
    assert now["status"] == "failed" and now["lines"][-1] == "the site is down" and now["left"]
    send(app, close=True, remove=True)
    how(app, "nothing")
    begin(app)
    now = ended(app)
    assert (now["status"], now["lacking"], now["size"]) == ("finished", ["zones"], 0)
    assert ask(app, "project")["to_get"]


def test_a_file_that_only_an_extending_project_reads_is_not_said_to_be_lacking(app, tmp_path):
    parent = app.workspace.root
    yaml = (parent / "project.yaml").read_text(encoding="utf-8")
    (parent / "project.yaml").write_text(yaml.replace("files: [zones]", "files: [zones, areas]"), encoding="utf-8")
    child = tmp_path / "survey"
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../my project\ninputs: {zones: {file: areas}}\n", encoding="utf-8")
    begin(app)
    assert (ended(app)["lacking"], ask(app, "project")["to_get"]) == ([], [])
    other = Answers(Workspace(child))  # it does read it, and the command does not bring it
    (one,) = ask(other, "project")["to_get"]
    send(other, name=one["get"]["name"], command=one["command"])
    assert ended(other)["lacking"] == ["areas"]
