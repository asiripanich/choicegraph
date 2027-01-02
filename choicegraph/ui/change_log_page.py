"""The Change log page of the Project tab: who changed which setting, when, and going back (core/editing/change_log.py, go_back.py).

    shown(ws, query)   the entries, the newest first: {q: a part of a name, who: one person, on: a step or a page as the
                       list of changes groups them, n: the most entries}
    would(ws, body)    what going back to an entry gives: {id, dry: true}. `whole` has what changes for the whole project, and `one`
                       for what this entry changed alone; `head` is the last entry that this was worked out from
    back(ws, body)     go back: {id, one: true for that entry's changes alone, head}. Answers with the entry that it is

Going back is an edit like any other: refused when the project would not load with it, and one more entry of the log.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

import yaml

from .._yaml import load_yaml
from ..core.editing import change_log, go_back, new_defaults
from ..core.editing.change_log import Entry
from ..core.editing.spec_edits import EditError
from ..core.editing.step_edits import flow
from ..core.packages.run_order import label_in, name_in_list
from ..core.settings import coefficient_rows
from .change_history import GROUPS, _page_of
from .connect_to_ai import is_claude
from .settings import GONE, kind_of, schema_at, value_at
from .settings_changed import group_of, parents, said, said_of_none
from .settings_pages import METHODS

if TYPE_CHECKING:
    from .project_view import Workspace

MOST = 200  # entries that the page is given at once
LONGEST = 300  # letters of a value
HOW = {change_log.APP: "in the app", change_log.CHAT: "by an AI chat"}


def _how(e: change_log.Entry) -> str:
    if (by := e.said.get("assistant")) is None:
        return HOW.get(e.how, e.how)
    called = (
        "Claude" if is_claude(by) else by
    )  # an edit that it proposed, and that the person saved (proposed_edits.py)
    return f"proposed by an AI chat{f' ({called})' if called else ''}, saved in the app"


def shown(ws: "Workspace", query: Mapping[str, str]) -> dict:
    change_log.notice(ws.root)
    log = change_log.of(ws.root)
    entries = log.entries()[::-1]
    last, by_id = log.last(), {e.id: e for e in entries}
    wanted, who = query.get("q", ""), query.get("who", "")
    most = int(query.get("n") or MOST)
    rows: list[dict] = []
    words, on = Words(ws), _names_on(ws, query.get("on", ""))
    undone = {e.said["unmark"] for e in entries if "unmark" in e.said}
    minutes = Counter(e.at[:16] for e in entries)
    exact = {e.id for e in entries if minutes[e.at[:16]] > 1}  # the seconds tell them apart
    for e in entries:
        if who and e.by != who:
            continue
        row = _row(words, e, by_id)
        if row["to"]:
            row["to"]["exact"] = e.said["back"] in exact
        if on is not None:
            row["changes"] = [c for c, raw in zip(row["changes"], e.changes) if c["of"] in on or raw["of"] in on]
            if not row["changes"]:
                continue
        if wanted:
            row["changes"] = [c for c in row["changes"] if _fits(wanted, c)]
            if not row["changes"] and not _has(wanted, f"{row['title']} {e.note}"):
                continue
        if len(rows) == most:
            return {"rows": rows, "older": True, "people": _people(entries), "total": len(entries)}
        row["exact"] = e.id in exact
        row["undone"] = e.id in undone
        row["counts"] = ws.base is not None and ws.base.mark == e and e.how == new_defaults.NEW
        row["back"] = not (e.id in last and go_back.is_point(e)) and bool(e.after or go_back.is_point(e))
        row["back"] = row["back"] and (bool(e.files) or go_back.is_point(e))
        rows.append(row)
    return {"rows": rows, "older": False, "people": _people(entries), "total": len(entries)}


def fitting(ws: "Workspace", words: "Words", named: Iterable[Mapping], query: Mapping[str, str]) -> list[dict]:
    """Changes in the words of the app: those that fit `q` and `on`."""
    wanted, on = query.get("q", ""), _names_on(ws, query.get("on", ""))
    said = ((c, words.change(c)) for c in named)
    return [new for raw, new in said if (on is None or raw["of"] in on or new["of"] in on) and _fits(wanted, new)]


def _fits(wanted: str, change: Mapping[str, Any]) -> bool:
    return _has(wanted, " ".join(str(change[k] or "") for k in ("of", "name", "at", "was", "now")))


def _has(wanted: str, text: str) -> bool:
    """Whether a text has every word, also of a name that is written with _."""
    text = text.lower()
    return all(word in text for word in wanted.lower().split())


def would(ws: "Workspace", body: Mapping[str, Any]) -> dict:
    change_log.notice(ws.root)
    log, entry = _asked(ws, body)
    now = log.now()
    point = go_back.is_point(entry)
    ways = {"whole": go_back.whole(log, entry, now), **({} if point else {"one": go_back.one(log, entry, now)})}
    out: dict[str, Any] = {"id": entry.id, "point": point, "head": _head(log)}
    words = Words(ws)
    for way, found in ways.items():
        named = [] if found.state is None else log.named(now, found.state)
        out[way] = {
            "changes": [words.change(c) for c in named[: change_log.NAMED]], "more": max(0, len(named) - change_log.NAMED),
            "why": found.why, "stays": found.stays, "same": found.state == now,
        }  # fmt: skip
    if not point and ways["one"].state == ways["whole"].state:  # one question, and not two with the same answer
        del out["one"]
    return out


def back(ws: "Workspace", body: Mapping[str, Any]) -> dict:
    with ws._at_once():
        log, entry = _asked(ws, body)
        alone = bool(body.get("one"))
        with change_log.written(
            ws.root, change_log.WENT_BACK, about={"back": entry.id, **({"one": True} if alone else {})}
        ):
            if body.get("head") != _head(log):
                raise EditError(
                    "the settings were changed since you were asked, so nothing went back. Look at the list again"
                )
            now = log.now()
            found = (go_back.one if alone else go_back.whole)(log, entry, now)
            if found.state is None:
                raise EditError(f"nothing went back: {found.why}")
            edit = go_back.changes(ws.root, now, found.state)
            if edit:
                ws._write_if_it_loads(edit, ws.session.write)
        return {"changes": ws.changes(), "entry": _head(log) if edit else None}


def _asked(ws: "Workspace", body: Mapping[str, Any]) -> tuple[change_log.ChangeLog, Entry]:
    log = change_log.of(ws.root)
    entry = next((e for e in log.entries() if e.id == body.get("id")), None)
    if entry is None:
        raise EditError("the log has no such entry any more")
    return log, entry


def _names_on(ws: "Workspace", group: str) -> set[str] | None:
    """What the log calls a step, or a page of the Project tab; None for the whole project."""
    if not group:
        return None
    page = _page_of(group)
    if page in GROUPS:
        return {GROUPS[page][0].format(group.removeprefix(page))}
    loaded = ws.state().loaded
    files = {} if loaded is None else loaded.files(ws)
    return {label_in(group), name_in_list(group), *(path.stem for path, steps in files.items() if group in steps)}


def _head(log: change_log.ChangeLog) -> str:
    return " ".join(log.last())


def _people(entries: Iterable[Entry]) -> list[str]:
    return sorted({e.by for e in entries}, key=str.lower)


def _row(words: "Words", e: Entry, by_id: Mapping[str, Entry]) -> dict:
    """An entry as the page shows it. title: of a moment, which has no value before and after."""
    to = by_id.get(e.said.get("back", ""))
    title = says = ""
    if e.how == change_log.BEGAN:
        title, says = "The log begins", "the settings as they were then"
    elif e.how == change_log.JOINED:
        title = "Brought together"
        says = f"the work of {' and '.join(dict.fromkeys(by_id[a].by for a in e.after if a in by_id)) or 'two people'}"
    elif e.how == new_defaults.NEW:
        title, says = "New defaults", "the list of changes starts again from here"
    elif e.how == new_defaults.UNDONE:
        title, says = "New defaults taken back", "what they took is in the list of changes again"
    changes = [words.change(c) for c in e.changes]
    if not changes and not title:
        changes = [_plain(rel) for rel in e.files]
    return {
        "id": e.id, "at": e.at, "by": e.by, "how": _how(e), "note": e.note, "point": go_back.is_point(e),
        "title": title, "says": says, "changes": changes, "more": e.more,
        "to": None if to is None else {"at": to.at, "point": go_back.is_point(to), "one": bool(e.said.get("one"))},
    }  # fmt: skip


class Words:
    """What the app calls the settings that the log names, and what held where the project said nothing."""

    def __init__(self, ws: "Workspace") -> None:
        self._ws = ws
        self._loaded = ws.state().loaded
        self._cells: dict[str, list[coefficient_rows.Cell]] = {}

    def change(self, c: Mapping[str, Any]) -> dict:
        """none: what is said of a side that is not there."""
        of, name, was, now = str(c["of"]), str(c["name"]), c["was"], c["now"]
        none = ["not there", "taken out"]
        rel = f"{of}.yaml"
        kind, path = kind_of(rel), tuple(name.split("."))
        if kind and name != "file":
            if path[0] == "steps" and len(path) > 1:
                of = label_in(path[1]) or path[1]
                if len(path) == 2 and "null" in (was, now):
                    name, none = "the step", ["in the run", "in the run"]
                    was, now = ("taken out" if side == "null" else side for side in (was, now))
                else:
                    more, was, now = _inside(was, now)
                    name = ".".join([k for k in (*path[2:], *more) if k != "with"]) or "the step"
                    if name != "the step":
                        first = self._of_step(path[1], (*path[2:], *more))
                        was, now = (first if side is None else side for side in (was, now))
                        none = ["as the model has it"] * 2
                        was, now = ("off" if side == "null" else side for side in (was, now))
            else:
                group = group_of(rel, path)
                page = _page_of(group)
                of = GROUPS[page][0].format(group.removeprefix(page)) if page in GROUPS else of
                name = str(schema_at(kind, path).get("title") or name)
                was, now = (self._said(kind, path, side) for side in (was, now))
                if (said := said_of_none(kind, path, self._ws.root / rel)) != "not there":
                    none = [said, said]
        elif None in (was, now) and (starters := self._starters(of, name)):
            was, now = (starters if side is None else side for side in (was, now))
        sides = [None if side is None else _short(str(side)) for side in (was, now)]
        return {"of": of, "name": name, "at": c.get("at", ""), "was": sides[0], "now": sides[1], "none": none}

    def _said(self, kind: str, path: tuple, side: str | None) -> str | None:
        """A value as the list of changes says it: of a key that is not there, the one that holds without it."""
        if self._loaded is None:
            return side
        try:
            value = load_yaml(side) if side is not None else GONE
            if value is GONE and kind == "constants":
                value = value_at(parents(self._loaded), path)
            text = said(self._loaded, kind, path, value)
            return METHODS.get(text or "", text) if path == ("method",) else text
        except Exception:  # a log can hold what this version does not know
            return side

    def _of_step(self, step: str, at: tuple[str, ...]) -> str | None:
        """What a step has without the project's own entry for it."""
        if self._loaded is None or not at:
            return None
        try:
            sid = next(iter(self._ws._full_names(self._loaded, {step: None})))
            if at[0] == "with":
                value = value_at(self._ws.starter_settings(self._loaded, sid)[0], at[1:])
            else:
                value = value_at(self._ws.starter_key(self._loaded, sid, at[0]), at[1:])
        except Exception:  # the step is not in the run any more
            return None
        return None if value is GONE or value is None else flow(value)

    def _starters(self, model: str, name: str) -> str | None:
        """The value of a coefficient without `coefficients:` of the project."""
        if self._loaded is None:
            return None
        try:
            if model not in self._cells:
                whose = (
                    p for p in self._loaded.declarations.packages.values() if any(s.label == model for s in p.models)
                )
                self._cells[model] = [c for p in whose for c in coefficient_rows.cells(p, model, {})]
            found = {c.value for c in coefficient_rows.fitting(self._cells[model], name, model, model)}
        except Exception:  # no such model, or no such coefficient, by now
            return None
        return f"{found.pop():g}" if len(found) == 1 else None


def _inside(was: str | None, now: str | None) -> tuple[list[str], str | None, str | None]:
    """Of a mapping with one key that is new or gone: the key, and what it holds."""
    keys: list[str] = []
    if (was is None) == (now is None):
        return keys, was, now
    text = str(now if was is None else was)
    try:
        held = load_yaml(text)
    except yaml.YAMLError:
        return keys, was, now
    while isinstance(held, dict) and len(held) == 1:
        ((key, held),) = held.items()
        keys.append(str(key))
    text = flow(held) if keys else text
    return keys, None if was is None else text, None if now is None else text


def _plain(rel: str) -> dict:
    return {"of": rel, "name": "a comment or the layout", "at": "", "was": "", "now": "", "none": ["", ""]}


def _short(text: str) -> str:
    return text if len(text) <= LONGEST else f"{text[:LONGEST]}…"
