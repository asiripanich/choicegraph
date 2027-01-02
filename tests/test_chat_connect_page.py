"""The page Connect to AI: the entry in the settings of the Claude desktop app, and the address that the app serves an assistant at."""

import asyncio
import json
import socket

import pytest

from choicegraph.chat import claude_desktop, connect, serve_address, who_asked
from choicegraph.errors import SpecError
from choicegraph.ui import server, settings_pages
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
    its.assistants.stop()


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
    assert str(answers.assistants.ws.root) in after["entry"][name]["args"]
    do(answers, "connect")
    assert len(held(claude)["mcpServers"]) == 2
    assert do(answers, "disconnect")["claude"]["state"] == "" and held(claude) == OTHER


def test_the_steps_are_ticked_by_what_the_claude_desktop_app_does_after_connect(answers, claude):
    its = who_asked.Notes(answers.assistants.ws.root, who_asked.COMMAND)
    its.heard("claude-ai", "results")
    do(answers, "connect")
    added = who_asked.folder(answers.assistants.ws.root) / "claude.json"
    assert answers.assistants.shown()["claude"]["state"] == "added"  # what was asked before is of an older entry
    who_asked.write(added, {"added": 1.0})
    who_asked.Notes(answers.assistants.ws.root, who_asked.COMMAND).heard("claude-code", "results")
    assert answers.assistants.shown()["claude"]["state"] == "added" or answers.assistants.shown()["claude"]["last"]
    its = who_asked.Notes(answers.assistants.ws.root, who_asked.COMMAND)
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


def test_an_assistant_asks_at_the_address_until_it_is_stopped(answers):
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


def test_a_port_that_is_taken_is_said_and_not_moved(answers):
    port, _ = serve_address.address(answers.assistants.ws.root)
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", port))
        taken.listen()
        with pytest.raises(SpecError, match=str(port)):
            do(answers, "serve")
    assert serve_address.address(answers.assistants.ws.root)[0] == port


def test_the_app_started_with_mcp_serves_the_address_and_stops_it_with_itself(answers, capsys, monkeypatch):
    opened = []
    monkeypatch.setattr(server.webbrowser, "open", opened.append)

    def serve_forever(app, *_):
        port = serve_address.address(answers.assistants.ws.root)[0]
        socket.create_connection(("127.0.0.1", port), 2).close()
        raise KeyboardInterrupt

    monkeypatch.setattr(server.App, "serve_forever", serve_forever)
    server.serve(answers.assistants.ws.root, mcp=True)
    port, key = serve_address.address(answers.assistants.ws.root)
    assert serve_address.url(port, key) in capsys.readouterr().out
    assert opened[0].endswith("#project/ai")
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), 1)


def test_mcp_is_refused_where_there_is_no_project(tmp_path):
    with pytest.raises(SpecError, match="--mcp"):
        server.serve(tmp_path, mcp=True)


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
