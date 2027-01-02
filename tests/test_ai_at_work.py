"""What the AI does now, in one word for the mascot: ui/ai_at_work.py and chat/at_work.py."""

import threading

import pytest

from choicegraph.chat.at_work import Teller, outcome, told
from choicegraph.errors import SpecError
from choicegraph.ui.ai_at_work import AtWork


def works(run: dict | None = None) -> tuple[AtWork, list[float], dict]:
    now, its = [0.0], run if run is not None else {"started": False}
    return AtWork(lambda: its, lambda: now[0]), now, its


def test_there_is_no_word_before_an_ai_has_asked_for_something():
    at, _, _ = works({"running": True, "name": "base"})
    assert at.now(False) == ""


def test_a_quick_look_is_seen_as_reading_then_it_thinks_then_rests():
    at, now, _ = works()
    at.say("reads")
    at.say("thinks")
    words = []
    for now[0] in (0.0, 1.9, 2.1, 13.9, 14.1):
        words.append(at.now(False))
    assert words == ["reads", "reads", "thinks", "thinks", "rest"]


@pytest.mark.parametrize("ended, word", [("finished", "done"), ("failed", "failed"), ("stopped", "rest")])
def test_a_run_is_told_as_long_as_it_goes_and_its_end_for_a_moment(ended, word):
    at, now, run = works({"running": True, "name": "half_fares"})
    at.say("thinks")
    now[0] = 3600.0
    assert at.now(False) == "runs"
    run.update(running=False, status=ended)
    now[0] += 3
    assert at.now(False) == word
    now[0] += 9
    assert at.now(False) == "rest"


def test_a_run_that_ended_before_the_ai_came_is_no_news():
    at, _, _ = works({"running": False, "name": "base", "status": "failed"})
    at.say("thinks")
    assert at.now(False) == "thinks"


def test_it_waits_until_what_stood_in_the_way_is_saved():
    at, _, _ = works()
    at.wait_for_save()
    assert at.now(True) == "waits"
    assert at.now(False) == "rest"
    assert at.now(True) == "rest"


def test_only_known_words_are_taken():
    at, _, _ = works()
    with pytest.raises(SpecError, match="reads"):
        at.say("<b>")


def changes(*clear: bool | None) -> dict:
    return {"parts": [{"kind": "changes", "rows": [{"x": 1.0, "clear": c} for c in clear]}]}


def test_what_came_out_is_clear_where_one_change_is_more_than_chance():
    assert outcome(changes(False, True)) == "clear"
    assert outcome(changes(False, None)) == "chance"
    assert outcome(changes(None)) == outcome(None) == outcome({"parts": [{"kind": "tiles", "rows": [{}]}]}) == ""


def test_a_tool_says_that_it_reads_and_what_came_out_also_when_it_fails():
    said: list[tuple] = []

    def coefficients() -> str:
        raise SpecError("no model")

    with pytest.raises(SpecError):
        told(coefficients, lambda word, **more: said.append((word, *more.values())))()
    assert said == [("reads", "coefficients"), ("thinks",)]

    def point_at() -> str:
        return "ring"

    assert told(point_at, print) is point_at  # the page shows that by itself


def test_no_answer_waits_for_the_app():
    asked, go, said = threading.Event(), threading.Event(), []

    def ask(order: dict) -> None:
        word = order["does"]
        asked.set()
        go.wait(5)
        said.append(word)
        if word == "thinks":
            done.set()

    done = threading.Event()
    teller = Teller(ask)
    teller.say("reads")
    teller.say("thinks")
    assert asked.wait(5) and not said
    go.set()
    assert done.wait(5) and said == ["reads", "thinks"]


def test_the_end_of_a_short_run_comes_from_the_chat_and_is_told_once():
    at, now, _ = works()
    at.say("reads")
    at.say("done")
    at.say("thinks")
    words = []
    for now[0] in (0.0, 2.5, 11.0, 15.0):
        words.append(at.now(False))
    at.say("done")  # the same one, asked for again
    assert [*words, at.now(False)] == ["reads", "done", "thinks", "rest", "rest"]


def test_the_chart_that_a_tool_made_says_what_came_out():
    said: list[str] = []
    charts = [changes(True)]

    def results() -> str:
        charts.append(changes(False))
        return ""

    told(results, lambda word, **more: said.append(word), lambda: charts[-1])()
    told(without_a_chart, lambda word, **more: said.append(word), lambda: charts[-1])()
    assert said == ["reads", "chance", "reads", "thinks"]


def without_a_chart() -> str:
    """One that makes no chart."""
    return ""


def test_it_goes_some_minutes_after_the_last_question_but_not_while_a_run_goes():
    at, now, run = works({"running": True, "name": "base"})
    at.say("thinks")
    for now[0] in range(0, 3600, 60):
        assert at.now(False) in ("thinks", "runs")
    run.update(running=False, status="stopped")
    now[0] += 170
    assert at.now(False) == "rest"
    now[0] += 20
    assert at.now(False) == ""


def test_a_tool_is_named_once_it_takes_longer_than_a_moment():
    at, now, _ = works()
    at.say("reads", "who_gains")
    assert at.tool() == ""
    now[0] = 1.5
    assert at.tool() == "who_gains"
    at.say("thinks")
    assert at.tool() == ""


def test_an_estimation_is_named_until_it_ends():
    at, now, _ = works()
    at.say("runs", "estimate")
    at.say("thinks")  # the tool has answered, and the estimation goes on
    assert at.tool() == "estimate"
    at.say("reads", "results")
    now[0] = 5.0
    assert at.tool() == "results"
    at.say("thinks")
    at.say("runs", "estimate")
    at.say("done")
    assert at.tool() == ""
