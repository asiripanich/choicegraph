"""The page Connect to AI: the entry in the settings of the Claude desktop app, and the address that the app serves an assistant at."""

import asyncio
import json
import re
import socket
import threading
import time

import pytest

from choicegraph.chat import claude_desktop, connect, open_projects, serve_address, who_asked
from choicegraph.errors import SpecError
from choicegraph.ui import connect_to_ai, open_apps, server, settings_pages
from choicegraph.ui.answers import Answers
from choicegraph.ui.project_view import Workspace
from citydata import copy_city

OTHER = {"theme": "dark", "mcpServers": {"weather": {"command": "weather", "env": {"KEY": "hush"}}}}


@pytest.fixture
def claude(tmp_path, monkeypatch):
    """The folder of an installed Claude desktop app, whose settings hold another entry. Ours are kept in tmp_path, too."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    folder = tmp_path / "Claude"
    folder.mkdir()
    (folder / claude_desktop.FILE).write_text(json.dumps(OTHER), encoding="utf-8")
    monkeypatch.setattr(claude_desktop, "folder", lambda: folder)
    return folder


@pytest.fixture
def answers(tmp_path, claude):
    pytest.importorskip("mcp")
    its = Answers(Workspace(copy_city(tmp_path / "my city")))
    yield its
    connect_to_ai.ADDRESS.stop()


def do(answers, what: str) -> dict:
    return answers.assistants.do({"do": what})


def held(folder) -> dict:
    return json.loads((folder / claude_desktop.FILE).read_text(encoding="utf-8"))


def test_connect_adds_one_entry_and_disconnect_takes_it_out(answers, claude):
    before = answers.assistants.shown()
    assert before["claude"]["there"] and before["claude"]["state"] == ""
    assert "hush" not in json.dumps(before)
    after = do(answers, "connect")["claude"]
    (name,) = after["entry"]
    assert after["state"] == "added"
    assert held(claude) == {**OTHER, "mcpServers": {**OTHER["mcpServers"], name: after["entry"][name]}}
    assert after["entry"][name]["args"][-1] == "mcp"  # of no project: it is for every open one
    do(answers, "connect")
    assert len(held(claude)["mcpServers"]) == 2
    assert do(answers, "disconnect")["claude"]["state"] == "" and held(claude) == OTHER


def test_the_steps_are_ticked_by_what_the_claude_desktop_app_does_after_connect(answers, claude):
    its = who_asked.Notes(who_asked.COMMAND)
    its.heard("claude-ai", "results")
    do(answers, "connect")
    added = who_asked.folder() / "claude.json"
    assert answers.assistants.shown()["claude"]["state"] == "added"  # what was asked before is of an older entry
    who_asked.write(added, {"added": 1.0})
    who_asked.Notes(who_asked.COMMAND).heard("claude-code", "results")
    assert answers.assistants.shown()["claude"]["state"] == "added" or answers.assistants.shown()["claude"]["last"]
    its = who_asked.Notes(who_asked.COMMAND)
    its.heard("claude-ai", "")
    assert answers.assistants.shown()["claude"]["state"] == "started"
    its.heard("claude-ai", "results")
    now = answers.assistants.shown()["claude"]
    assert now["state"] == "asked" and now["last"] > 1


def test_an_entry_of_a_choicegraph_that_is_gone_is_renewed(answers, claude):
    (name,) = do(answers, "connect")["claude"]["entry"]
    wrote = held(claude)
    wrote["mcpServers"][name]["command"] = str(claude / "gone" / "choicegraph")
    (claude / claude_desktop.FILE).write_text(json.dumps(wrote), encoding="utf-8")
    now = answers.assistants.shown()["claude"]
    assert now["gone"] and now["state"] == ""
    assert do(answers, "connect")["claude"]["state"] == "added"
    assert len(held(claude)["mcpServers"]) == 2


def test_settings_that_are_no_json_are_left_as_they_are(answers, claude):
    (claude / claude_desktop.FILE).write_text('{"mcpServers": ', encoding="utf-8")
    assert answers.assistants.shown()["claude"]["wrong"]
    with pytest.raises(SpecError):
        do(answers, "connect")
    assert (claude / claude_desktop.FILE).read_text(encoding="utf-8") == '{"mcpServers": '


def test_without_the_claude_desktop_app_connect_says_so(answers, claude, monkeypatch):
    monkeypatch.setattr(claude_desktop, "folder", lambda: claude / "none")
    assert not answers.assistants.shown()["claude"]["there"]
    with pytest.raises(SpecError, match="Open it once"):
        do(answers, "connect")
    assert not (claude / "none").exists()


async def _asks(url: str) -> str:
    from mcp import Client

    async with Client(url) as client:
        return (await client.call_tool("about_project", {})).content[0].text


def test_an_assistant_asks_at_the_address_until_it_is_stopped(apps):
    answers = apps["west"]
    looks_at(answers, 1.0)
    url = do(answers, "serve")["other"]["url"]
    assert url.startswith("http://127.0.0.1:") and do(answers, "serve")["other"]["url"] == url
    assert connect.name_of(answers.assistants.ws.root) in asyncio.run(_asks(url))
    assert answers.assistants.shown()["other"]["last"] and answers.assistants.connected()
    import httpx2 as httpx

    with httpx.Client(trust_env=False) as web:
        assert web.post(url[:-3] + "abc", json={}).status_code == 404
        assert web.post(url, json={}, headers={"Host": "evil.example"}).status_code in (403, 421)
        assert web.post(url, json={}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert do(answers, "stop")["other"]["url"] == ""
    assert do(answers, "serve")["other"]["url"] == url  # the same each time, so that it is given once
    assert do(answers, "new_address")["other"]["url"] != url
    do(answers, "stop")


def test_a_port_that_is_taken_is_said_and_not_moved(answers):
    port, _ = serve_address.address()
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", port))
        taken.listen()
        with pytest.raises(SpecError, match=str(port)):
            do(answers, "serve")
    assert serve_address.address()[0] == port


def test_the_app_started_with_mcp_serves_the_address_and_stops_it_with_itself(answers, capsys, monkeypatch):
    opened = []
    monkeypatch.setattr(server.webbrowser, "open", opened.append)

    def serve_forever(app, *_):
        port = serve_address.address()[0]
        socket.create_connection(("127.0.0.1", port), 2).close()
        raise KeyboardInterrupt

    monkeypatch.setattr(server.App, "serve_forever", serve_forever)
    server.serve(answers.assistants.ws.root, mcp=True)
    port, key = serve_address.address()
    assert serve_address.url(port, key) in capsys.readouterr().out
    assert opened[0].endswith("#project/ai")
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), 1)


def test_connect_takes_the_place_of_the_entries_of_one_project_each(answers, claude):
    one = {"command": "/opt/bin/choicegraph", "args": ["mcp", "/models/a", "--name", "a"]}
    (claude / claude_desktop.FILE).write_text(
        json.dumps({"mcpServers": {"choicegraph": one, "old": one, "mcp": {"command": "x", "args": ["mcp"]}}})
    )
    assert answers.assistants.shown()["claude"]["older"] == 2
    do(answers, "connect")
    now = held(claude)["mcpServers"]
    assert sorted(now) == ["choicegraph", "mcp"] and now["choicegraph"]["args"][-1] == "mcp"


@pytest.fixture
def apps(tmp_path, claude):
    """Two apps, as `choicegraph ui` starts them: one has the projects north and south open, the other one west."""
    pytest.importorskip("mcp")
    roots = {}
    for name in ("north", "south", "west"):
        root = roots[name] = copy_city(tmp_path / name)
        said = (root / "project.yaml").read_text(encoding="utf-8")
        (root / "project.yaml").write_text(re.sub(r"(?m)^name:.*$", f"name: {name}", said), encoding="utf-8")
    its = [server.App(Workspace(roots["north"])), server.App(Workspace(roots["west"]))]
    with open_apps.noted(its[0]), open_apps.noted(its[1]):
        its[0].open_project(roots["south"])
        for app in its:
            threading.Thread(target=app.serve_forever, daemon=True).start()
        yield {name: app.open[str(roots[name])] for app in its for name in roots if str(roots[name]) in app.open}
        for app in its:
            app.shutdown()
    for app in its:
        app.server_close()


def looks_at(answers, away: float) -> None:
    answers.tabs.here({"tab": "t", "place": "models", "at": "models", "shown": True, "writes": False, "away": away})


def test_one_connection_reaches_every_open_project(apps):
    """The project is the one that the AI names, else the one that the person looked at last; to write or run, it has to be named."""
    from mcp import Client

    from choicegraph.chat.server import build

    projects = open_projects.OpenProjects()
    assert sorted(p.name for p in projects.open()) == ["north", "south", "west"]

    async def asks() -> None:
        async with Client(build(projects)) as client:

            async def said(tool: str, **given) -> str:
                return (await client.call_tool(tool, given)).content[0].text

            tools = {t.name: t.input_schema["properties"] for t in (await client.list_tools()).tools}
            assert not [name for name, its in tools.items() if "project" not in its]
            assert "looks at none" in await said("about_project")
            looks_at(apps["south"], 9.0)
            looks_at(apps["west"], 3.0)
            assert (await said("about_project")).startswith("Project west\n")
            looks_at(apps["south"], 1.0)
            told = await said("about_project")
            assert told.startswith("Project south\n") and "Open now: " in told
            assert (await said("about_project", project="North")).startswith("Project north\n")
            assert "no open project is 'east'" in await said("about_project", project="east")
            assert "Say which" in await said("run_scenario", scenario="none")
            assert "Project north\n" in await said("run_scenario", scenario="none", project="north")

    asyncio.run(asks())
    projects.close()


def test_where_no_project_is_open_the_ai_hears_how_to_open_one(claude):
    pytest.importorskip("mcp")
    with pytest.raises(SpecError, match="No project is open"), open_projects.OpenProjects().of("", False):
        pass


def test_another_app_takes_the_address_over_and_a_person_ends_it_everywhere(answers, monkeypatch):
    monkeypatch.setattr(serve_address, "LOOKS", 0.05)
    one, two = serve_address.Serving(), serve_address.Serving()
    try:
        assert one.url == two.url == serve_address.served()
        one.close()
        _until(lambda: serve_address.served() == two.url)
        serve_address.turn_off()
        _until(lambda: two.over and not serve_address.served())
    finally:
        one.close()
        two.close()


def _until(true, secs: float = 10.0) -> None:
    ends = time.monotonic() + secs
    while not true():
        assert time.monotonic() < ends
        time.sleep(0.02)


def test_without_the_mcp_package_the_page_says_what_to_install(answers, monkeypatch):
    monkeypatch.setattr(connect, "missing_sdk", lambda: "pip install 'choicegraph[mcp]'")
    assert "choicegraph[mcp]" in answers.assistants.shown()["missing"]


def test_the_page_shares_the_surveys_of_the_project_by_name(answers):
    ws = answers.assistants.ws

    def rows() -> list[dict]:
        return settings_pages.page(ws, "ai")["groups"][0]["rows"]

    assert len(rows()) == 1  # no survey, no row of them
    survey = ws.root.parent / "my_survey"
    survey.mkdir()
    (survey / "project.yaml").write_text(f"extends: ../{ws.root.name}\n", encoding="utf-8")
    assert rows()[1]["control"]["choices"] == ["my_survey"] and not rows()[1]["warn"]
    with (ws.root / "project.yaml").open("a", encoding="utf-8") as project:
        project.write("ai_chat: {share_surveys: [gone]}\n")
    assert "No survey is called gone" in rows()[1]["warn"]
