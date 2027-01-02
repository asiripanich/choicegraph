"""What the list of changes counts from, by the change log (change_log.py): the settings as they were when the log began, or the new
defaults that someone made of them since.

    counted(log)                    the base: the settings that hold no change, and the entry that made them so, if one did
    make(log, then, name)           the settings `then` are the defaults from now on: one more entry, a mark
    take_back(log, entry)           that mark counts no longer, which is an entry too

A mark of all that had changed needs no more than its place in the log. One that took only some of the changes keeps in `mark` the
lines by which its base differs from the base before it. The base is made of the marks in their order. After Git brought two
people's logs together each of their marks may build on the same one, and then the lines of both go in. A scenario that was made the project is
a mark as well: what the project was before is a scenario since.

Nothing but the log is written here: new defaults change no value.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .change_log import PROMOTED, ChangeLog, Entry, State, Text, _differs, _reads, _with
from .files import carried

NEW, UNDONE = "new defaults", "new defaults taken back"
OF_NAMED = 200  # letters of a name


@dataclass(frozen=True)
class Base:
    files: State
    began: Entry  # where the log begins
    mark: Entry | None = None  # None: the settings are those of the start


def counted(log: ChangeLog) -> Base | None:
    """None where there is no log yet, or a part of it is missing."""
    heads = log.last()
    entries = {e.id: e for e in log.entries()}  # asked second: another thread may log a change between the two
    if not heads:
        return None
    began = entries[heads[0]]
    while began.after:
        began = entries[began.after[0]]
    start = log.state(began.id)
    if start is None:
        return None
    undone = {e.said["unmark"] for e in entries.values() if "unmark" in e.said}
    files, mark = start, None
    made: dict[str | None, State] = {None: start}  # by mark, what each had for its base
    last: str | None = None
    for e in entries.values():
        if e.id in undone or not ("mark" in e.said or e.how == PROMOTED):
            continue
        said = e.said.get("mark", {"on": last})
        before = made.get(said.get("on"), files)
        after = _with(before, said["files"]) if "files" in said else log.state(e.id)
        if after is None:
            continue
        files = after if before is files else _joined(files, before, after)
        made[e.id], last, mark = files if before is files else after, e.id, e
    return Base(files, began, mark)


def make(log: ChangeLog, then: State, name: str = "") -> Entry | None:
    """Make these settings the defaults: all that the files hold, or that with some changes as they were. None: there is no log."""
    with log.holding():
        head, base = log.look(), counted(log)
        if head is None or base is None:
            return None
        said: dict[str, Any] = {"on": base.mark.id if base.mark else None}
        if then != log.state(head):
            rels = sorted(r for r in {**base.files, **then} if base.files.get(r) != then.get(r))
            said["files"] = {r: _differs(base.files.get(r), then.get(r)) for r in rels}
        return log.add(NEW, name[:OF_NAMED], {"mark": said}, log.named(base.files, then))


def take_back(log: ChangeLog, entry: Entry) -> Entry | None:
    with log.holding():
        log.look()
        return log.add(UNDONE, "", {"unmark": entry.id})


def first_held(log: ChangeLog, rel: str) -> Text | None:
    """What a file held when it came into the project last."""
    for e in reversed(log.entries()):
        if rel in e.files and e.after and rel not in (log.state(e.after[0]) or {}):
            return (log.state(e.id) or {}).get(rel)
    return None


def first_that_reads(log: ChangeLog, base: Base, rel: str) -> Text | None:
    """What a file first held that reads, from the base on: a log can begin while somebody is in the middle of a file."""
    entries = log.entries()
    for e in entries[entries.index(base.mark or base.began) :]:
        text = (log.state(e.id) or {}).get(rel)
        if isinstance(text, list) and _reads(rel, text):
            return text
    return None


def _joined(files: State, before: State, after: State) -> State:
    """`files` with what changed from `before` to `after`, where it is clear of what they differ in."""
    out = dict(files)
    for rel in {**before, **after}:
        was, now, mine = before.get(rel), after.get(rel), files.get(rel)
        if was == now:
            continue
        if isinstance(was, list) and isinstance(now, list) and isinstance(mine, list) and mine != was:
            ours, before_, after_ = ("\n".join(side) for side in (mine, was, now))
            out[rel] = carried(ours, before_, after_, apart=not rel.endswith(".csv"))[0].split("\n")
        elif now is None:
            out.pop(rel, None)
        else:
            out[rel] = now
    return out
