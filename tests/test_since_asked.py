"""What an AI assistant hears of the project that happened since it asked last (chat/since_asked.py)."""

import json
import re

import pytest

from choicegraph.chat.answers import Chat
from choicegraph.core.editing import change_log
from citydata import copy_city
from logdata import CSV_OF_CITY


def made(city, name, **meta):
    folder = city / "runs" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run.json").write_text(json.dumps({"status": "finished", "started": "2027-01-02T10:00:00", **meta}))


@pytest.fixture
def city(tmp_path, monkeypatch):
    city = copy_city(tmp_path / "city")
    monkeypatch.setattr(change_log, "who", lambda root: "Ana Lee")
    change_log.of(city).look()
    return city


def changes(city, value, how=change_log.APP):
    file = city / CSV_OF_CITY
    with change_log.written(city, how):
        file.write_text(re.sub(r"(?m)^b_cost,.*$", f"b_cost,,{value}", file.read_text()))


def test_the_person_s_changes_are_told_once_each_setting_from_what_it_was(city):
    chat = Chat(city)
    changes(city, -0.4)
    assert chat.since.news("") == "", "the first answer only begins the count"
    changes(city, -0.5)
    changes(city, -0.6)
    told = chat.since.news("")
    assert told.count("b_cost") == 1 and "from -0.4 to -0.6" in told and "Ana" not in told
    assert chat.since.news("") == ""
    changes(city, -0.7)
    changes(city, -0.6)
    assert chat.since.news("") == "", "what was put back is no news"
    changes(city, -0.8, change_log.CHAT)
    assert chat.since.news("") == "", "what the chat did itself is none either"


def test_a_question_does_not_begin_the_log(tmp_path):
    city = copy_city(tmp_path / "city")
    before = {p for p in city.rglob("*")}
    chat = Chat(city)
    assert chat.since.news("") == chat.since.news("") == ""
    assert {p for p in city.rglob("*")} == before


def test_runs_that_began_ended_or_went_are_told(city):
    chat = Chat(city)
    made(city, "old")
    chat.since.news("")
    made(city, "night", status="running")
    made(city, "asked", status="running")
    (city / "runs/old/run.json").unlink()
    told = chat.since.news("asked: running, 3 of 9 steps")
    assert "The person started the run night. It goes now" in told and "The run old was deleted" in told
    assert "asked" not in told, "the answer itself tells of it"
    made(city, "night", status="failed")
    made(city, "asked")
    chat.since._own = lambda: {"asked"}
    told = chat.since.news("")
    assert "The run night, which the person started, failed" in told and "The run asked finished" in told
    assert chat.since.news("") == ""


def test_what_became_of_a_proposal_is_told_when_it_is_decided(city, monkeypatch):
    chat = Chat(city)
    its = {"number": 1, "model": "mode_choice", "edits": [{}], "state": "open", "scenario": ""}
    monkeypatch.setattr(chat.since, "_proposal", lambda: its)
    chat.since.news("")
    its["state"] = "discarded"
    assert chat.since.news("") == "", "the chat proposed none"
    its["state"] = "open"
    chat.since.proposed()
    assert chat.since.news("") == ""
    its["state"] = "discarded"
    assert "The person discarded 1 change of mode_choice" in chat.since.news("")
    assert chat.since.news("") == ""


def test_the_runs_that_a_change_put_out_of_date_are_told_once_it_is_known(city, monkeypatch):
    from choicegraph.chat import since_asked

    made(city, "base")
    chat, why = Chat(city), {"base": ""}
    monkeypatch.setattr(since_asked.scenario_runs, "of_run", lambda ws, name: why[name])
    chat.since.news("")
    assert chat.out_of_date() == []
    why["base"] = "coefficients changed: mode.csv"
    changes(city, -0.5)
    told = chat.since.news("")
    assert "Out of date now, as they ran before these changes: base" in told
    assert "base (coefficients changed: mode.csv)" in chat.out_of_date("base")[0]
    changes(city, -0.6)
    assert "Out of date" not in chat.since.news(""), "it was told"
    made(city, "base", started="2027-01-02T11:00:00")
    why["base"] = ""
    assert "The run base, which the person started, finished" in chat.since.news("")
    assert chat.out_of_date("base") == []


def test_two_runs_differ_by_more_than_the_scenario_only_where_the_one_beside_is_old(city, monkeypatch):
    from choicegraph.chat import since_asked

    for name in ("base", "late"):
        made(city, name)
    chat, why = Chat(city), {"base": "coefficients changed: " + "x" * 500, "late": ""}
    monkeypatch.setattr(since_asked.scenario_runs, "of_run", lambda ws, name: why[name])
    said = chat.out_of_date("late", "base")[0]
    assert "differ by more than the scenario" in said and len(said) < 500
    assert "differ" not in chat.out_of_date("base", "late")[0], "the scenario itself was changed"
