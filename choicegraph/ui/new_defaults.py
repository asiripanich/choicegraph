"""Changes that become the project's new defaults, from which its list of changes starts again (core/editing/new_defaults.py).

    POST defaults {items, name}    these changes of the list, or all of them without items. dry: true only says which others go with
                                   them, as one without the other is a problem
    POST defaults {undo: id}       they are changes again
    GET defaults/start             everything that is otherwise than where the log begins, to look at

No value changes by it, and no run gets out of date.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING, Any

from ..core.editing import change_log, new_defaults
from ..core.editing.change_log import State
from ..core.editing.files import plain
from ..core.editing.spec_edits import Change, EditError
from . import change_history, change_log_page
from .change_history import Item

if TYPE_CHECKING:
    from .project_view import Workspace

MOST = 1000  # changes since the start that are shown
NO_LOG = "the project's change log can't be written, so nothing can become a default"


def said(ws: "Workspace") -> dict | None:
    """What the list of changes counts from. starter: the project that this one extends, while it is that one."""
    base = ws.base
    if base is None:
        return None
    loaded, mark = ws.state().loaded, base.mark
    starter = loaded.decl.chain[1].label if loaded is not None and ws.from_starter(loaded) else None
    return {
        "mark": mark.id if mark else None,
        "at": (mark or base.began).at,
        "began": base.began.at,
        "name": mark.note if mark else "",
        "promoted": mark is not None and mark.how == change_log.PROMOTED,
        "starter": starter or "",
    }


def start(ws: "Workspace", query: Mapping[str, str]) -> dict:
    """Everything that is otherwise than where the log begins. q, on: as of the log's own page."""
    base, words = ws.base, change_log_page.Words(ws)
    if base is None:
        return {"at": None, "changes": [], "more": 0}
    log = change_log.of(ws.root)
    named = log.named(log.state(base.began.id) or {}, log.now())
    found = change_log_page.fitting(ws, words, named, query)
    return {"at": base.began.at, "changes": found[:MOST], "more": max(0, len(found) - MOST)}


def do(ws: "Workspace", body: Mapping[str, Any]) -> dict:
    log = change_log.of(ws.root)
    ws.state()  # with its problems, before the lock
    with log.holding(), ws._at_once():  # no look at the files while they are tried
        if body.get("undo"):
            entry = next((e for e in log.entries() if e.id == body["undo"]), None)
            if entry is None or ws.base is None or ws.base.mark != entry:
                raise EditError("other defaults were made since, so these can't be taken back any more")
            made = new_defaults.take_back(log, entry)
            if made is None:
                raise EditError(NO_LOG)
            return _after(ws, made)
        log.look()
        found = change_history.changes(ws)
        wanted = None if body.get("items") is None else set(body["items"])
        took = [i for i in found if wanted is None or i.id in wanted]
        if not took or wanted is not None and len(took) < len(wanted):
            raise EditError("the list of changes is another one now; it has been read again")
        also, stay = _with_what_they_need(ws, found, took)
        if body.get("dry"):
            return {"also": [i.id for i in also]}
        if [i.id for i in also] != list(body.get("also") or []):
            raise EditError("these changes need others now; look at the list again")
        made = new_defaults.make(log, _state_with(ws, log.now(), stay), " ".join(str(body.get("name") or "").split()))
        if made is None:
            raise EditError(NO_LOG)
        for path in {i.path for i in [*took, *also]} - {i.path for i in found if i.id in stay}:
            if path.name == "local.yaml":  # of this computer, and so in no log
                ws.session.files.pop(path, None)
        return _after(ws, made)


def _after(ws: "Workspace", made: change_log.Entry) -> dict:
    ws.session.reverted = []
    ws._reread()
    return {"changes": ws.changes(), "made": made.id}


def _back(ws: "Workspace", stay: Collection[str]) -> list[Change]:
    return change_history.take_back(ws, stay) if stay else []


def _state_with(ws: "Workspace", now: State, stay: Collection[str]) -> State:
    """The settings with the changes that stay in the list as they were."""
    out = dict(now)
    for c in _back(ws, stay):
        rel = c.path.relative_to(ws.root).as_posix()
        if c.after is None:
            out.pop(rel, None)
        elif rel in now or c.path.name != "local.yaml":
            out[rel] = plain(c.after).split("\n")
    return out


def _with_what_they_need(ws: "Workspace", found: list[Item], took: list[Item]) -> tuple[list[Item], list[str]]:
    """(the other changes that go with those that are taken, the ids of those that stay): the defaults have to load."""
    ids = {i.id for i in took}
    groups, files = {s for i in took for s in i.steps}, {i.path for i in took}
    ways: list[list[Item]] = [
        [],
        [i for i in found if groups & set(i.steps)],
        [i for i in found if groups & set(i.steps) or i.path in files],
    ]
    for more in ways:
        also = [i for i in more if i.id not in ids]
        stay = [i for i in found if i.id not in ids and i not in also]
        if all(i.kind == "number" for i in stay) or _loads(ws, [i.id for i in stay]):
            return also, [i.id for i in stay]
    return [i for i in found if i.id not in ids], []


class _Tried(Exception):
    pass


def _loads(ws: "Workspace", stay: list[str]) -> bool:
    """Whether the project loads, with no new problem, without the changes that stay: they are taken back, and made again at once."""

    had = set(loaded.graph.problems) if (loaded := ws.state().loaded) is not None else set()

    def tried() -> None:
        found = ws._read(ws._files_signature()).loaded
        raise _Tried if found is not None and set(found.graph.problems) <= had else EditError("it has problems then")

    try:
        ws._write_if_it_loads(_back(ws, stay), ws.session.write, also=tried)
    except _Tried:
        return True
    except EditError:
        return False
    return True
