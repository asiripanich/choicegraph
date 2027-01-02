"""What happened in the project since the AI asked last: it stands in front of the next answer of any tool, and is told once.

The person and the AI work on one project at the same time, and the AI hears of it only when it asks. So each answer begins with what it
has missed: the settings that the person changed, runs that began or ended, what became of an edit that it proposed, and the runs that
are out of date by now. What the AI did itself is left out, and so are people's names.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.editing import change_log
from ..core.saved import runs
from ..errors import ChoicegraphError
from ..ui import change_log_page, proposed_edits, scenario_runs
from ..ui.run_queue import _meta
from . import proposal_in_words
from .change_log_in_words import _change, _nobody

if TYPE_CHECKING:
    from ..ui.project_view import Workspace

HEAD = "SINCE YOU LAST ASKED (the person sees all this already: say of it only what matters for your answer)"
MOST = 8  # changes, or runs, that are told one by one
LOOKS_AT = 6  # runs that are looked at, the newest: each takes about a second
WAITS = 1.0  # seconds that an answer waits to hear which runs are out of date
ENDS = {"finished": "finished", "failed": "failed", "stopped": "was stopped"}


class Since:
    """What one AI assistant has not heard of yet. Its first answer only begins the count."""

    def __init__(
        self, ws: "Workspace", proposal: Callable[[], Mapping[str, Any]], own: Callable[[], Iterable[str]]
    ) -> None:
        """proposal: the edit that the chat proposed last, and how it stands; own: the runs that the chat started."""
        self._ws, self._proposal, self._own = ws, proposal, own
        self._lock = threading.Lock()
        self._began = False
        self._entries: set[str] = set()  # of the change log, those that the chat heard of
        self._runs: dict[str, tuple[str, str]] = {}  # each run: its status, and when it started
        self._waits = False  # whether an edit that the chat proposed waits for the person
        self._told: set[str] = set()  # the runs that it was told are out of date
        self._ask_dates = False  # whether settings changed, and which runs that put out of date was not told yet
        self.dates = Dates(ws)

    def proposed(self) -> None:
        self._waits = True

    def news(self, answer: str) -> str:
        """What to say before this answer; "" for nothing."""
        with self._lock:
            entries, there = self._unseen(), self._there()
            was, self._runs = self._runs, there
            if not self._began:
                self._began = True
                return ""
            its = [*self._changes(entries), *self._decided(answer)]
            self._ask_dates = self._ask_dates or bool(its)
            out = [*its, *self._of_runs(was, there, answer), *self._out_of_date()]
        return "\n".join([HEAD, *(f"- {line}" for line in out)]) if out else ""

    def heard(self, runs_: Iterable[str]) -> None:
        """The chat was told that these runs are out of date."""
        self._told.update(runs_)

    # ---------------------------------------------------------------- settings
    def _unseen(self) -> set[str]:
        """The entries of the change log that are new. A log that did not begin yet is not begun by a question."""
        log = change_log.of(self._ws.root)
        if log.last():
            change_log.notice(self._ws.root)
        now = {e.id for e in log.entries()}
        new, self._entries = now - self._entries, now
        return new

    def _changes(self, new: set[str]) -> list[str]:
        """What the person changed, each setting once: from what it was to what it is now."""
        if not new:
            return []
        page = change_log_page.shown(self._ws, {"n": "100000"})
        said = {e.id: e.said for e in change_log.of(self._ws.root).entries()}
        found: dict[tuple, dict] = {}
        more, titles = 0, []
        for row in reversed(page["rows"]):  # the oldest first
            if row["id"] not in new or said[row["id"]]["how"] in (change_log.CHAT, change_log.BEGAN):
                continue
            more += row["more"]
            if row["title"] and not row["changes"]:
                titles.append(_nobody(f"{row['title']}: {row['says']}".removesuffix(": "), page["people"]))
            for c in row["changes"]:
                key = (c["of"], c["name"], c["at"])
                first = found.pop(key, c)
                found[key] = {**c, "was": first["was"], "none": [first["none"][0], c["none"][1]]}
        its = [c for c in found.values() if c["was"] != c["now"] or not c["was"]]
        out = [*titles, *(f"The person changed {_change(c)}" for c in its[:MOST])]
        if more := more + len(its[MOST:]):
            out.append(f"{more} more changes, which change_log tells")
        return out

    def _decided(self, answer: str) -> list[str]:
        """What became of the edit that the chat proposed."""
        if not self._waits:
            return []
        now = self._proposal()
        if not now or now["state"] == proposed_edits.OPEN:
            return []
        self._waits = False
        said = proposal_in_words.head(now)
        return [] if said in answer else [said]

    # ---------------------------------------------------------------- runs
    def _there(self) -> dict[str, tuple[str, str]]:
        out = {}
        with suppress(OSError):
            for folder in runs.run_folder(self._ws.root, None).parent.iterdir():
                if meta := _meta(folder):
                    out[folder.name] = (str(runs.status(meta)), str(meta.get("started") or ""))
        return out

    def _of_runs(self, was: Mapping[str, tuple], now: Mapping[str, tuple], answer: str) -> list[str]:
        own, out = set(self._own()), []
        for name, (status, started) in now.items():
            before = was.get(name, ("", ""))
            began = name not in was or before[1] != started and before[0] != "running"
            if before[0] == status and not began:
                continue
            self._told.discard(name)
            if name in answer:  # which tells it
                continue
            whose = "" if name in own else ", which the person started,"
            if status == "running" and began and name not in own:
                out.append(f"The person started the run {name}. It goes now")
            elif status in ENDS and (began or before[0] == "running"):
                out.append(f"The run {name}{whose} {ENDS[status]}")
        out += [f"The run {name} was deleted" for name in was if name not in now]
        more = len(out) - MOST
        return [*out[:MOST], f"{more} more runs began or ended"] if more > 0 else out

    def _out_of_date(self) -> list[str]:
        """The runs that the changes put out of date, once that is known: at this answer or at a later one."""
        if not self._ask_dates:
            return []
        names = self.finished()
        its = self.dates.of(names, WAITS)
        self._ask_dates = len(its) < len(names)
        new = [name for name, why in its.items() if why and name not in self._told]
        self._told = (self._told | set(new)) - {name for name, why in its.items() if why == ""}
        return [f"Out of date now, as they ran before these changes: {', '.join(new)}"] if new else []

    def finished(self) -> list[str]:
        """The newest runs that finished."""
        its = [(started, name) for name, (status, started) in self._runs.items() if status == "finished"]
        return [name for _, name in sorted(its, reverse=True)[:LOOKS_AT]]


class Dates:
    """Which runs are out of date. It takes about a second for each, so it is found out beside the answers."""

    def __init__(self, ws: "Workspace") -> None:
        self._ws, self._lock = ws, threading.Lock()
        self._found: dict[str, tuple[tuple, str | None]] = {}  # a run: what it was found out of, and what changed since
        self._thread: threading.Thread | None = None

    def of(self, names: Sequence[str], waits: float) -> dict[str, str | None]:
        """Each run -> what changed since, "" for nothing, None where nobody can say; only those that are known after the wait."""
        until = time.monotonic() + waits
        while True:
            now = self._ws.signature()
            of = {name: (now, *self._made(name)) for name in names}
            with self._lock:
                known = {n: self._found[n][1] for n in names if n in self._found and self._found[n][0] == of[n]}
                left = {n: key for n, key in of.items() if n not in known}
                if left and (self._thread is None or not self._thread.is_alive()):
                    self._thread = threading.Thread(target=self._look, args=(left,), daemon=True)
                    self._thread.start()
                thread = self._thread
            if not left or thread is None or time.monotonic() >= until:
                return known
            thread.join(min(0.1, max(0.0, until - time.monotonic())))

    def _made(self, name: str) -> tuple:
        folder = Path(runs.run_folder(self._ws.root, name))
        return tuple(p.stat().st_mtime_ns for m in runs.MARKERS if (p := folder / m).is_file())

    def _look(self, left: Mapping[str, tuple]) -> None:
        for name, key in left.items():
            try:
                why = scenario_runs.of_run(self._ws, name)
            except (ChoicegraphError, OSError, KeyError, ValueError):  # it is being edited, or deleted
                why = None
            with self._lock:
                self._found[name] = (key, why)
