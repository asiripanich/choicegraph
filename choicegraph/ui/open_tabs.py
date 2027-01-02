"""Which page of the app the person looks at, and taking them to another: for an AI chat on this computer (chat/open_page.py).

Each tab says which page it shows as it gets there, and again every second while it can be seen, which is when it hears where to go.
Nothing of this is written down.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

SEEN = 5.0  # seconds after which a tab that could be seen, and says no more, is gone
HIDDEN = 180.0  # the same of one behind another window: browsers let such a tab speak once a minute
ASKS = 1800.0  # seconds after its last question that a chat counts as one that asks
GOES_IN = 5.0  # seconds that a tab has to go where it is sent


@dataclass
class _Tab:
    place: str  # the address after #
    at: str  # the screen, as placeOf (help.js) names it
    shown: bool
    writes: bool  # something is being written there that is not saved yet
    used: float  # when it was last in front
    heard: float
    this: dict  # what the person clicked and what the pointer rests on, as static/chat-this.js says it


@dataclass
class _Order:
    """place: where the tab goes, or, where that is empty, point: the names of what it puts rings around, with a semicolon between them, and a
    note. zoom: the place that the map on the page goes to, or all, in or out. press: a button that only changes what is shown (chat-view.js).
    With none of them, the note stands in a corner of the app, under the question that it is about, with a figure (chat/note_figure.py) or none."""

    number: int
    tab: str
    place: str
    point: str
    note: str
    question: str
    zoom: str
    press: str
    figure: dict | None
    name: str = ""  # of what the ring is around, or of where the map is
    why: str | None = None  # "" once it is done, else why not; None: no word of it yet


class OpenTabs:
    """The open tabs of one project."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._tabs: dict[str, _Tab] = {}
        self._order: _Order | None = None
        self._orders = 0
        self._asked: float | None = None  # when a chat last asked for the page
        self._news = threading.Condition()

    def here(self, said: Mapping[str, Any]) -> dict:
        """What a tab says: {tab, place, at, shown, writes, this, away: seconds since it was in front; closed: true as it closes;
        did: the number of an order, and why: "" where it is done, else why it is not, name: what the ring is around}. `go`: an order, with its number;
        `asks`: whether a chat asks now, so that the page marks what it knows."""
        name, now = str(said.get("tab") or ""), self._clock()
        with self._news:
            order = self._order
            if order is not None and order.tab == name and said.get("did") == order.number:
                order.why, order.name = str(said.get("why") or ""), str(said.get("name") or "")
                self._news.notify_all()
            if said.get("closed"):
                self._tabs.pop(name, None)
                return {"go": None}
            self._tabs[name] = _Tab(
                place=str(said.get("place") or ""),
                at=str(said.get("at") or ""),
                shown=bool(said.get("shown")),
                writes=bool(said.get("writes")),
                used=now - float(said.get("away") or 0),
                heard=now,
                this=this if isinstance(this := said.get("this"), dict) else {},
            )
            sent = order is not None and order.tab == name and order.why is None
            asks = self._asked is not None and now - self._asked < ASKS
            if not sent or order is None:
                return {"go": None, "asks": asks}
            return {
                "asks": asks,
                "go": {
                    "number": order.number,
                    "place": order.place,
                    "point": order.point,
                    "note": order.note,
                    "question": order.question,
                    "zoom": order.zoom,
                    "press": order.press,
                    "figure": order.figure,
                },
            }

    def front(self) -> dict:
        """The tab that the person looks at, or looked at last; `open` is false where there is none."""
        with self._news:
            found = self._front()
            if found is None:
                return {"open": False}
            tab, self._asked = self._tabs[found], self._clock()
            since = self._asked - tab.heard
            this = {k: {**v, "ago": v.get("ago", 0) + since} for k, v in tab.this.items() if isinstance(v, dict)}
            return {
                "open": True,
                "place": tab.place,
                "at": tab.at,
                "shown": tab.shown,
                "writes": tab.writes,
                "this": this,
                "away": self._clock() - tab.used,
            }

    def go(
        self,
        place: str = "",
        point: str = "",
        note: str = "",
        question: str = "",
        zoom: str = "",
        press: str = "",
        figure: dict | None = None,
    ) -> dict:
        """Take the tab in front to this place, have it point at something on its page or show a note, and wait until it has. `why`: "" once it is
        done; none (no tab can be seen), writes (something is not saved there), missing (the page has nothing of that name), loading (it is there, and not drawn yet), no map or several (as
        map-places.js says them), edits (as chat-view.js does) or silent."""
        with self._news:
            found = self._front()
            if found is None or not self._tabs[found].shown:
                return {"why": "none"}
            self._orders += 1
            order = self._order = _Order(
                self._orders, found, place.removeprefix("#"), point, note, question, zoom, press, figure
            )
            self._news.wait_for(lambda: order.why is not None or self._order is not order, GOES_IN)
            if self._order is order:
                self._order = None  # a tab that comes too late stays where it is
            return {"why": "silent" if order.why is None else order.why, "name": order.name}

    def _front(self) -> str | None:
        now = self._clock()
        self._tabs = {n: t for n, t in self._tabs.items() if now - t.heard < (SEEN if t.shown else HIDDEN)}
        return max(self._tabs, key=lambda n: (self._tabs[n].shown, self._tabs[n].used), default=None)
