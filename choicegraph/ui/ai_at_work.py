"""What the AI assistant beside the app does now, in one word that Gumbel, the mascot, acts out (static/gumbel.js).

An AI chat on this computer says when it looks something up and what came out (chat/at_work.py); how a run goes the app knows by itself.
Until an AI has asked for something, and some minutes after the last time, there is no word, and no mascot. Nothing of this is written down.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

from ..errors import SpecError

# The words that a chat may say, and for how many seconds each holds when nothing comes after it. An answer that takes long is still read for
LASTS = {"reads": 120.0, "thinks": 12.0, "clear": 8.0, "chance": 8.0, "runs": 30.0}
ENDS = ("done", "failed")  # a chat may say these too, of a run that was over before the app looked
SAME = 60.0  # seconds in which the chat and the app speak of the same end
WAITS = 60.0  # seconds that it waits for the person to save what stood in the way
ENDED = 8.0  # seconds that the end of a run is told
AT_LEAST = 2.0  # seconds that it reads, so that a quick look is seen too
LEAVES = 180.0  # seconds without a question or a run, after which the mascot goes
LOOKS = 2.0  # seconds between two looks at the runs
MOMENT = 1.0  # seconds that a tool takes before it is named


class AtWork:
    """Of one project."""

    def __init__(self, run: Callable[[], Mapping[str, Any]], clock: Callable[[], float] = time.monotonic) -> None:
        """run: how the run goes that the app was asked for or follows (run_queue.Runner.status)."""
        self._run, self._clock, self._lock = run, clock, threading.Lock()
        self._told: list[tuple[float, str]] = []  # from when, and what: the last two at most
        self._tool, self._since = "", 0.0  # what the AI has asked for and waits for, and since when
        self._fits = ("", 0.0)  # the tool whose work goes on once it has answered, and when a chat last said so
        self._waits = self._looked = float("-inf")
        self._heard = float("-inf")  # when an AI last asked for something, or a run went
        self._goes, self._end = "", ("", float("-inf"))  # the run that goes; how the last one ended, and when

    def say(self, word: str, tool: str = "") -> dict:
        """tool: the one that reads, or whose work goes."""
        if word not in LASTS and word not in ENDS:
            raise SpecError(f"what the AI does is one of {', '.join((*LASTS, *ENDS))}, not {word!r}")
        with self._lock:
            now = self._heard = self._clock()
            self._tool, self._since = tool if word == "reads" else "", now
            if word == "runs" or word in ENDS:
                self._fits = (tool, now)
            if word in ENDS:
                if now - self._end[1] > SAME or self._end[0] != word:
                    self._end = (word, now + (AT_LEAST if self._told[-1:] and self._told[-1][1] == "reads" else 0))
                return {}
            last = self._told[-1:] if word != "reads" else []
            start = max([now, *(at + AT_LEAST for at, was in last if was == "reads")])
            self._told = [*last, (start, word)]
        return {}

    def tool(self) -> str:
        """The tool that the AI still waits for after a moment, or whose work goes; "" for none."""
        with self._lock:
            now, (fits, said) = self._clock(), self._fits
            waits = self._tool if MOMENT <= now - self._since < LASTS["reads"] else ""
            return waits or (fits if now - said < LASTS["runs"] else "")

    def wait_for_save(self) -> None:
        """Something on the page is not saved yet, so the AI could not take the person elsewhere."""
        with self._lock:
            self._waits = self._heard = self._clock()

    def now(self, writes: bool) -> str:
        """The word, "" before any AI has asked. writes: whether something on the page is still not saved."""
        with self._lock:
            now = self._clock()
            if self._heard == float("-inf"):
                return ""
            if now - self._looked >= LOOKS:
                self._looked = now
                self._look(now)
            if self._goes:
                self._heard = now
            if now - self._heard > LEAVES:
                return ""
            at, word = next((t for t in reversed(self._told) if t[0] <= now), (now, ""))
            told = word if word and now < at + LASTS[word] else ""
            if not writes:
                self._waits = float("-inf")
            ended, when = self._end
            if now < self._waits + WAITS:
                return "waits"
            if told in ("clear", "chance", "reads"):
                return told
            if ended and when <= now < when + ENDED:
                return ended
            return "runs" if self._goes else told or "rest"

    def _look(self, now: float) -> None:
        run = self._run()
        if run.get("running") or run.get("going"):
            self._goes = str(run.get("name") or "run")
        elif self._goes:
            self._goes = ""
            ended = {"finished": "done", "failed": "failed"}.get(
                str(run.get("status")), ""
            )  # one that was stopped is no news
            self._end = (ended, now)
