"""Tells the open app what the AI does, for its mascot to act out (ui/ai_at_work.py): in a thread of its own, so that no answer waits for it."""

from __future__ import annotations

import functools
import queue
import threading
from collections.abc import Callable, Mapping
from contextlib import suppress
from typing import Any, ParamSpec, TypeVar

from ..errors import ChoicegraphError

P = ParamSpec("P")
R = TypeVar("R")
OWN = (
    "run_status",
    "stop_run",
    "open_app",
    "point_at",
    "zoom_map",
    "switch_view",
    "note_in_app",
)  # the app shows by itself what these do


class Teller:
    """ask: sends one order to the app that has the project open."""

    def __init__(self, ask: Callable[[dict[str, object]], object]) -> None:
        self._ask = ask
        self._words: queue.SimpleQueue[dict[str, object]] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def say(self, word: str, **more: object) -> None:
        """more: the tool that reads, or the runs that the chat started."""
        self._words.put({"does": word, **more})
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._tell, name="choicegraph-at-work", daemon=True)
                self._thread.start()

    def _tell(self) -> None:
        while True:
            word = self._words.get()
            with suppress(ChoicegraphError):  # the app ends now, or none is open
                self._ask(word)


def outcome(chart: Mapping[str, Any] | None) -> str:
    """What a chart of choicegraph says of its changes: one of them is more than chance, all could be chance, or it has none with a range."""
    rows = [r for p in (chart or {}).get("parts", ()) if p.get("kind") == "changes" for r in p.get("rows", ())]
    ranged = [bool(r["clear"]) for r in rows if r.get("clear") is not None]
    return ("clear" if any(ranged) else "chance") if ranged else ""


def told(
    fn: Callable[P, R], say: Callable[..., None], chart: Callable[[], Mapping[str, Any] | None] = lambda: None
) -> Callable[P, R]:
    """The tool, which says as it begins that the AI reads, and as it ends what came out. chart: the last one that choicegraph made."""
    if fn.__name__ in OWN:
        return fn

    @functools.wraps(fn)
    def answered(*args: P.args, **given: P.kwargs) -> R:
        say("reads", tool=fn.__name__)
        before, word = chart(), "thinks"
        try:
            answer = fn(*args, **given)
            word = (outcome(chart()) if chart() is not before else "") or word
            return answer
        finally:
            say(word)

    return answered
