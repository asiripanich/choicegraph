"""The tab of the app that the person looks at, and orders to it from an AI chat on the same computer."""

import threading

from choicegraph.ui import open_tabs
from choicegraph.ui.open_tabs import OpenTabs


def says(tabs: OpenTabs, tab: str, place: str = "run", shown: bool = True, **more: object) -> dict:
    return tabs.here({"tab": tab, "place": place, "at": "run", "shown": shown, "writes": False, **more})


def test_the_tab_in_front_is_the_one_that_was_used_last_and_can_be_seen():
    now = [0.0]
    tabs = OpenTabs(lambda: now[0])
    assert tabs.front() == {"open": False}
    says(tabs, "old", "scenarios", away=60)
    says(tabs, "new", "results")
    assert tabs.front()["place"] == "results"
    says(tabs, "new", "results", shown=False)
    assert tabs.front()["place"] == "scenarios", "one that can be seen goes before one behind a window"
    now[0] = open_tabs.SEEN + 1
    assert (tabs.front()["place"], tabs.front()["shown"]) == ("results", False), (
        "a silent tab is gone, a hidden one not"
    )
    tabs.here({"tab": "new", "closed": True})
    assert tabs.front() == {"open": False}


def test_an_order_waits_for_the_tab_and_one_that_comes_too_late_is_not_followed(monkeypatch):
    tabs = OpenTabs()
    assert tabs.go("#run") == {"why": "none"}
    says(tabs, "a")
    answers = []
    for why in ("", "writes"):
        asks = threading.Thread(target=lambda: answers.append(tabs.go("#scenarios")))
        asks.start()
        while not (order := says(tabs, "a")["go"]):
            pass
        assert order["place"] == "scenarios"
        says(tabs, "a", did=order["number"], why=why)
        asks.join()
    assert [answer["why"] for answer in answers] == ["", "writes"]
    monkeypatch.setattr(open_tabs, "GOES_IN", 0.01)
    assert tabs.go(point="Nests")["why"] == "silent"
    assert says(tabs, "a")["go"] is None
