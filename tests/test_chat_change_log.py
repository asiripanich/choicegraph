"""The change log as the AI chat reads it: what changed and the value before, and never who or where on this computer."""

import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from choicegraph.chat import app_pages
from choicegraph.chat.answers import Chat
from choicegraph.core.editing import change_log
from citydata import copy_city
from logdata import CSV_OF_CITY


@pytest.fixture
def chat(tmp_path, monkeypatch):
    """A city with a change by each of two people, the first of 40 days ago."""
    city = copy_city(tmp_path / "city")
    file = city / CSV_OF_CITY
    log = change_log.of(city)
    times = iter(datetime.now(timezone.utc) - timedelta(days=days) for days in (41, 40, 1))
    monkeypatch.setattr(change_log, "_now", lambda: f"{next(times):%Y-%m-%dT%H:%M:%SZ}")
    monkeypatch.setattr(change_log, "who", lambda root: "Ana Lee")
    log.look()
    file.write_text(re.sub(r"(?m)^b_cost,.*$", "b_cost,,-0.5", file.read_text()))
    log.look(change_log.APP, "Ana Lee asked for it, see /home/ana/work/notes.txt")
    monkeypatch.setattr(change_log, "who", lambda root: "Ben")
    file.write_text(re.sub(r"(?m)^b_cost,.*$", "b_cost,,-0.6", file.read_text()))
    log.look(change_log.BY_HAND)
    return Chat(city)


def test_the_chat_reads_what_changed_and_the_value_before_and_no_name(chat):
    told = chat.clean(chat.change_log("the cost coefficient"))
    assert "b_cost: from -0.35 to -0.5" in told and "b_cost: from -0.5 to -0.6" in told
    assert told.index("-0.6") < told.index("-0.35"), "the newest first"
    assert "by hand, person 2" in told and "noted: person 1 asked for it, see notes.txt" in told
    assert not re.search("Ana|Ben|/home", told)
    assert "b_cost" in chat.change_log("mode choice") and "one of them" in chat.change_log("mode choice")
    assert "No change that fits" in chat.change_log("zebra")
    before = {p: p.read_bytes() for p in (chat.workspace.root / "history").iterdir() if p.is_file()}
    week = chat.change_log("cost", 7)
    assert "-0.6" in week and "-0.35" not in week
    assert before == {p: p.read_bytes() for p in (chat.workspace.root / "history").iterdir() if p.is_file()}


def test_what_changed_longer_ago_than_was_asked_is_told_as_the_last_change(chat):
    file = next((chat.workspace.root / "history").glob("*ben.jsonl"))
    line = json.loads(file.read_text())
    file.write_text(json.dumps(line | {"at": line["at"].replace(line["at"][:4], "2020")}) + "\n")
    told = chat.change_log("cost", 7)
    assert "in the last 7 days. The last that did:" in told and "from -0.5 to -0.6" in told


def test_the_page_opens_on_the_changes_that_were_asked_for(chat):
    assert app_pages.find(chat.dashboard, "change_log", "the cost coefficient")[0] == "#project/log/cost"
