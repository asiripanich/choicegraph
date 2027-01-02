"""The first page of the app (ui/first_page.py): the projects of this computer, a new project and an import; and a server that has
several projects open (ui/server.py)."""

import json
import shutil
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import pytest

from activitysim_configs import FREE_SPEC, make_configs
from choicegraph import SpecError
from choicegraph.ui import server
from choicegraph.ui.first_page import KEPT, Recent, recent_file
from choicegraph.ui.project_view import Workspace
from choicegraph.ui.server import App
from citydata import copy_city


class Page:
    """What a page of the app asks. project: the one it is about, None for the one that the command named."""

    def __init__(self, app: App, project: str | None = None) -> None:
        self.app, self.project = app, project

    def __call__(self, path: str, body: dict | None = None) -> dict:
        status, text = self.said(f"/api/{path}", body)
        assert status == 200, text
        return json.loads(text)

    def refused(self, path: str, body: dict | None = None) -> str:
        status, text = self.said(f"/api/{path}", body)
        assert status == 409, text
        return json.loads(text)["error"]

    def said(self, path: str, body: dict | None = None) -> tuple[int, str]:
        head = {"X-Token": self.app.token, "Content-Type": "application/json"}
        if self.project is not None:
            head["X-Project"] = quote(self.project, safe="")
        data = None if body is None else json.dumps(body).encode()
        ask = urllib.request.Request(f"http://127.0.0.1:{self.app.port}{path}", data, head)
        try:
            with urllib.request.urlopen(ask) as answer:
                return answer.status, answer.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()

    def at(self, address: str) -> "Page":
        """The page that an address opens."""
        assert 'src="/static/app.js"' in self.said(address)[1]
        return Page(self.app, parse_qs(urlparse(address).query)["project"][0])


@pytest.fixture(autouse=True)
def own_list(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))


@pytest.fixture
def work(tmp_path):
    (tmp_path / "work").mkdir()
    return tmp_path / "work"


@pytest.fixture
def brought(monkeypatch):
    """The projects whose data the app began to bring, in place of the downloads."""
    asked = []
    monkeypatch.setattr(App, "bring", lambda self, folder: asked.append(folder))
    return asked


@pytest.fixture
def first(work, brought):
    app = App(work, 0, token="t0ken")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    yield Page(app)
    app.shutdown()
    app.server_close()


def test_without_a_project_the_app_shows_its_first_page(first, work):
    assert 'src="/static/start.js"' in first.said("/?token=t0ken")[1]
    start = first("start")
    assert Path(start["here"]).expanduser() == work
    assert start["recent"] == []
    mtc, sandag, brisbane, *others = start["starters"]
    assert (mtc["ref"], mtc["name"], mtc["group"], mtc["mb"]) == ("activitysim/mtc", "Bay Area (MTC)", "Starters", 8)
    assert (sandag["ref"], sandag["mb"], brisbane["ref"], brisbane["example"]) == (
        "activitysim/sandag",
        0,
        "brisbane",
        True,
    )
    assert {"bay-area-roads", "arc", "mwcog", "psrc", "semcog", "mtc-extended"} <= {one["ref"] for one in others}
    status, text = first.said("/api/project")
    assert status == 404 and "not open" in text


def test_a_project_opens_beside_another_and_goes_on_the_list(first, work):
    copy_city(work / "one"), copy_city(work / "two")
    (work / "two/project.yaml").write_text(
        (work / "two/project.yaml").read_text().replace("name: city", "name: second")
    )
    one = first.at(first("start/open", {"folder": "one"})["address"])
    two = first.at(first("start/open", {"folder": str(work / "two")})["address"])
    assert Path(one("project")["root"]) == work / "one"
    assert Path(two("project")["root"]) == work / "two"
    assert [p["name"] for p in first("start")["recent"]] == ["second", "city"]
    first("start/open", {"folder": "one"})  # the last one opened comes first, once
    assert [Path(p["path"]).name for p in first("start")["recent"]] == ["one", "two"]

    assert [p["name"] for p in first("start/forget", {"folder": str(work / "one")})["recent"]] == ["second"]
    assert (work / "one/project.yaml").is_file()
    shutil.rmtree(work / "two")  # one that is gone is not listed
    assert first("start")["recent"] == []
    assert "no project.yaml" in first.refused("start/open", {"folder": "two"})


def test_the_page_of_a_project_leads_to_the_first_page(work):
    app = App(Workspace(copy_city(work / "one")), 0, token="t0ken")
    threading.Thread(target=app.serve_forever, daemon=True).start()
    try:
        page = Page(app)
        assert 'src="/static/app.js"' in page.said("/?token=t0ken")[1]
        assert 'src="/static/start.js"' in page.said("/?token=t0ken&start=1")[1]
        assert Path(page("start")["here"]).expanduser() == work  # a new project goes beside this one
        assert 'src="/static/start.js"' in page.said("/?token=t0ken&project=elsewhere")[1]
    finally:
        app.shutdown()
        app.server_close()


def test_the_folders_say_which_hold_a_project_or_configs(first, work):
    copy_city(work / "city"), make_configs(work / "configs"), (work / ".git").mkdir()
    (work / "a file.txt").write_text("")
    here = first("start/folder?path=.")
    assert [(f["name"], f["project"], f["configs"]) for f in here["folders"]] == [
        ("city", True, False),
        ("configs", False, True),
    ]
    assert Path(here["up"]) == work.parent and not here["project"] and here["more"] == 0
    assert first(f"start/folder?path={quote(str(work / 'city'))}")["project"]
    assert "there is no folder" in first.refused("start/folder?path=nowhere")


def test_a_new_project_from_a_starter(first, work, brought):
    made = {"name": "mine", "folder": str(work), "source": "activitysim/mtc", "extend": True}
    first.at(first("start/new", made)["address"])
    assert brought == [work / "mine"]
    assert "extends: activitysim/mtc" in (work / "mine/project.yaml").read_text(encoding="utf-8")
    assert not (work / "mine/packages").exists()
    assert "already exists" in first.refused("start/new", made)


def test_a_new_project_from_ones_own_and_one_with_every_file(first, work, brought):
    copy_city(work / "city")
    made = {"name": "mine", "folder": str(work), "source": "city", "extend": True}
    mine = first.at(first("start/new", made)["address"])
    assert mine("project")["extends"] == ["../city"] and brought == []  # no command of its own is run unasked
    first("start/new", {**made, "name": "whole", "source": "activitysim/mtc", "extend": False})
    assert (work / "whole/packages").is_dir()

    assert "give the project a name" in first.refused("start/new", {**made, "name": " "})
    assert "is a path" in first.refused("start/new", {**made, "name": "a/b"})
    assert "pick what" in first.refused("start/new", {**made, "name": "n", "source": ""})
    assert "no project folder" in first.refused("start/new", {**made, "name": "n", "source": "nowhere"})
    assert sorted(p.name for p in work.iterdir()) == ["city", "mine", "whole"]


def test_a_new_project_from_an_example_is_copied_whole_and_brings_its_data(first, work, brought):
    made = {"name": "city", "folder": str(work), "source": "brisbane", "extend": True}  # an example is not extended
    first.at(first("start/new", made)["address"])
    assert (work / "city/packages").is_dir()
    assert brought == [work / "city"]


def test_an_import_says_what_came_over_and_what_is_left(first, work):
    make_configs(work / "configs")
    asked = {"name": "small", "folder": ".", "configs": ["configs", ""]}
    made = first("start/import", asked)
    assert made["steps"] and made["converted"] == made["rows"] - 1
    [left] = made["left"]
    assert (left["model"], left["says"]) == ("free_parking", "util_bad")
    assert "rank" in left["expression"] and left["why"] and made["unfinished"]
    assert Path(first.at(made["address"])("project")["root"]) == work / "small"

    (work / "configs/free_parking.csv").write_text(FREE_SPEC.rpartition("util_bad")[0])
    clean = first("start/import", {**asked, "name": "clean"})
    assert not clean["left"] and not clean["models"] and not clean["unfinished"]

    assert "nothing to import" in first.refused("start/import", {**asked, "name": "n", "configs": ["clean"]})
    assert "settings.yaml" in first.refused("start/import", {**asked, "name": "n", "configs": []})
    assert "already exists" in first.refused("start/import", asked)


def test_the_list_keeps_the_last_ones_and_survives_a_broken_file(tmp_path):
    recent = Recent()
    assert recent.file == recent_file() == tmp_path / "config/choicegraph/recent.json"
    for k in range(KEPT + 3):
        recent.add(tmp_path / str(k))
    assert [Path(one["path"]).name for one in recent.all()] == [str(k) for k in range(KEPT + 2, 2, -1)]
    for broken in ("{", "[1]", '{"path": 1}'):
        recent.file.write_text(broken)
        assert recent.all() == []
    recent.add(tmp_path)
    assert len(recent.all()) == 1
    (tmp_path / "taken").write_text("")
    Recent(tmp_path / "taken" / "recent.json").add(tmp_path)  # it can't be written: no harm


def test_the_command_opens_the_first_page_where_there_is_no_project(work, monkeypatch, capsys):
    from choicegraph.cli import main

    monkeypatch.setattr(App, "serve_forever", lambda self: None)
    monkeypatch.chdir(work)
    assert main(["ui", "--no-open"]) == 0
    assert "holds no project" in capsys.readouterr().out
    assert main(["ui", "--no-open", "--flow", "other"]) == 2
    assert main(["ui", "--no-open", "nowhere"]) == 2
    copy_city(work / "city")
    assert main(["ui", "--no-open", "city"]) == 0
    assert [Path(one["path"]).name for one in Recent().all()] == ["city"]
    assert "holds no project" not in capsys.readouterr().out
    with pytest.raises(SpecError):
        server.serve(work / "nowhere", open_browser=False)


@pytest.mark.skipif(sys.platform != "win32", reason="where Windows keeps the settings of programs")
def test_the_list_on_windows(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert recent_file() == tmp_path / "choicegraph" / "recent.json"
