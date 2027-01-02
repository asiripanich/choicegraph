"""Going back by the change log (change_log.py): what the settings files would hold, for one entry or for the whole project.

    whole(log, entry)   every settings file as it was before the entry; at a point (the start of the log, a mark, where
                        Git brought two people's work together) as it was then
    one(log, entry)     only what the entry changed, as it was before it; what was changed since stays

One entry goes back line by line. Where its lines were changed again since, they become what they were before the entry all
the same, but only when nothing else changes by it: two numbers can stand in one line of a CSV. Else `Back.why` says what
stands in the way. A file of which the log has only a fingerprint stays as it is, which `Back.stays` says.

Nothing is written here. Whoever writes it does so inside `change_log.written`, so that going back is one more entry.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .change_log import BEGAN, JOINED, ChangeLog, Entry, State
from .file_changes import changes_between
from .files import Hunk, as_was, hunks, lines_of, put_back, read, with_hunks
from .spec_edits import Change

NOT_WHOLE = "a part of the log that it takes is not here"


@dataclass
class Back:
    """What going back gives. why: what stands in its way, and then there is no state."""

    state: State | None
    why: str = ""
    stays: list[str] = field(default_factory=list)  # the files too large to go back


def is_point(entry: Entry) -> bool:
    """Whether the entry is a moment to go back to, and not a change to go back before."""
    return entry.how in (BEGAN, JOINED) or "mark" in entry.said


def whole(log: ChangeLog, entry: Entry, now: State) -> Back:
    then = log.state(entry.id if is_point(entry) else entry.after[0])
    if then is None:
        return Back(None, NOT_WHOLE)
    out, stays = dict(then), []
    for rel in {**then, **now}:
        if then.get(rel) != now.get(rel) and any(isinstance(side.get(rel), str) for side in (then, now)):
            stays.append(rel)  # nor is one deleted that nothing could bring back
            out.pop(rel, None)
            if rel in now:
                out[rel] = now[rel]
    return Back(out, stays=sorted(stays))


def one(log: ChangeLog, entry: Entry, now: State) -> Back:
    before, after = log.state(entry.after[0]) if entry.after else None, log.state(entry.id)
    if before is None or after is None:
        return Back(None, NOT_WHOLE)
    out = dict(now)
    for rel in entry.files:
        was, then, is_now = before.get(rel), after.get(rel), now.get(rel)
        if is_now == was:
            continue
        if any(isinstance(side, str) for side in (was, then, is_now)):
            return Back(None, f"{rel} is over a megabyte, so the log only says that it changed")
        if is_now == then:
            if was is None:
                out.pop(rel, None)
            else:
                out[rel] = was
        elif was is None or then is None or is_now is None:
            what = "changed" if is_now is not None else "deleted"
            return Back(None, f"{rel} was {what} since")
        else:
            found = _lines_back("\n".join(was), "\n".join(then), "\n".join(is_now), Path(rel).suffix)
            if isinstance(found, _No):
                return Back(None, f"{found.why} in {rel}")
            out[rel] = found.split("\n")
    return Back(out)


def changes(root: Path, now: State, then: State) -> list[Change]:
    """The edit that makes the files of a project what they were."""
    out = []
    for rel in sorted({**now, **then}):
        text = then.get(rel)
        if now.get(rel) != text and not isinstance(text, str):
            path = root / rel
            had = read(path) if path.is_file() else None
            said = None if text is None else "\n".join(text)
            out.append(Change(path, had, said if said is None or had is None else as_was(had, said)))
    return out


@dataclass
class _No:
    why: str


def _lines_back(before: str, after: str, now: str, suffix: str) -> str | _No:
    """`now` with what changed from `before` to `after` as it was before."""
    clear = put_back(before, after, now, apart=suffix != ".csv")
    if clear is not None:
        return clear
    same_lines = _No("The lines beside it were changed again since, so go back on that first. They are")
    base = lines_of(after)
    ours, since = _apart(hunks(base, lines_of(before))), _apart(hunks(base, lines_of(now)))
    stay = []
    for b in since:
        if any(a[0] <= b[0] and b[1] <= a[1] and a[0] < a[1] and b[0] < b[1] for a in ours):
            continue  # it changed again what the entry had changed
        if any(a[0] < b[1] and b[0] < a[1] or a[0] == b[0] and a[1] == b[1] for a in ours):
            return same_lines
        stay.append(b)
    found = with_hunks(base, [*ours, *stay])
    try:
        meant = {(c.kind, c.name, c.at) for c in changes_between(after, before, suffix)}
        does = changes_between(now, found, suffix)
    except Exception:  # it does not read, or is code: then nothing says what else would change
        return same_lines
    others = [c.name for c in does if (c.kind, c.name, c.at) not in meant]
    if others:
        return _No(f"{others[0]} was changed since, and stands in the same lines")
    return found if does else same_lines


def _apart(those: list[Hunk]) -> list[Hunk]:
    """The hunks, with one that puts as many lines in the place of others as one for each line."""
    return [
        one
        for i, j, new in those
        for one in ([(i + k, i + k + 1, [line]) for k, line in enumerate(new)] if j - i == len(new) else [(i, j, new)])
    ]
