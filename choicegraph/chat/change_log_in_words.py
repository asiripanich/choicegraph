"""The change log of the project (ui/change_log_page.py) as a text for a language model: what changed, when, and the value before.

What goes to the AI is what it reads of the settings anyway: names and values. Who made a change stays here, as the log holds people's own
names: an entry says "person 1", and only where several people worked on the project. The lines of the files, and with them comments and
Python code, stay here too. The app shows all of it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from ..ui import change_log_page

if TYPE_CHECKING:
    from ..ui.project_view import Workspace

MOST = 30  # changes in an answer
LONGEST = 120  # letters of a value
# words of a question that no change has in its name
SAID_TOO = {"the", "a", "of", "in", "model", "models", "setting", "settings", "value", "constant", "coefficient", "parameter"}  # fmt: skip


def told(ws: "Workspace", about: str = "", days: int = 0) -> str:
    """about: what the changes are of, in a person's words; empty: of everything. days: how far back; 0: all of it."""
    page = change_log_page.shown(ws, {"q": "", "n": "100000"})
    rows, people = page["rows"], page["people"]
    if not rows:
        return "The project has no change log yet, as nothing was changed since it began."
    now = datetime.now().astimezone()
    wanted = words_of(about)
    fits = _fitting(rows, [wanted]) if wanted else [(row, row["changes"]) for row in rows]
    some = not fits and len(wanted) > 1
    if some:
        fits = _fitting(rows, [[w] for w in wanted])
    since = now - timedelta(days=days) if days > 0 else None
    late = [(row, its) for row, its in fits if since is None or _when(row) >= since]

    began = _when(rows[-1])
    head = (
        f"The change log of this project, newest first. It begins {_said(began)}, and now it is {_said(now)}. What was changed before "
        "it began is not known."
    )
    of = f" that fits {about.strip()!r}" if wanted else ""
    out = [head, ""]
    if some and fits:
        out.append("No change has all of these words. Those that have one of them:")
    if late:
        out += _lines(late, people)
    elif fits:
        out += [f"Nothing{of} changed in the last {days} days. The last that did:", *_lines(fits[:1], people)]
    else:
        out.append(f"No change{of} is in the log. Ask again with another word, or with about empty for all changes.")
    out += [
        "",
        "Names of people are not told here, to protect privacy. The app's page change_log shows who, and goes back to earlier settings, "
        "which the person presses.",
    ]
    return "\n".join(out)


def words_of(about: str) -> list[str]:
    """The words of a question that can be in the name of a change."""
    words = re.findall(r"[^\W_]+", about.casefold())
    return [w for w in words if w not in SAID_TOO] or words


def _lines(found: Sequence[tuple[Mapping, Sequence[Mapping]]], people: Sequence[str]) -> list[str]:
    out, left, entries = [], MOST, 0
    for row, its in found:
        if not left:
            break
        entries += 1
        by = f", person {people.index(row['by']) + 1}" if len(people) > 1 else ""
        says = _nobody(row["says"], people)
        note = f", noted: {_short(_nobody(row['note'], people))}" if row["note"] else ""
        out.append(f"- {_said(_when(row))}, {row['title'] or row['how']}{by}{f': {says}' if says else ''}{note}")
        out += [f"  - {_change(c)}" for c in its[:left]]
        if more := len(its[left:]) + row["more"]:
            out.append(f"  - and {more} more changes in this entry")
        left = max(0, left - len(its))
    if entries < len(found):
        out.append(f"- and {len(found) - entries} older entries. Ask with a word in about, or fewer days")
    return out


def _change(c: Mapping) -> str:
    what = " ".join(filter(None, (f"{c['of']}, {c['name']}", c["at"])))
    if not (c["was"] or c["now"] or any(c["none"])):
        return what
    sides = [none if side is None else _short(side) for side, none in zip((c["was"], c["now"]), c["none"])]
    return f"{what}: from {sides[0]} to {sides[1]}"


def _fitting(rows: Sequence[Mapping], ways: Sequence[Sequence[str]]) -> list[tuple[Mapping, list[Mapping]]]:
    """The entries with the words of one of the ways, each with its changes that have them."""
    out = []
    for row in rows:
        its = [c for c in row["changes"] if any(_has(w, f"{c['of']} {c['name']} {c['at']}") for w in ways)]
        if its or any(_has(w, f"{row['title']} {row['note']}") for w in ways):
            out.append((row, its))
    return out


def _has(wanted: Sequence[str], text: str) -> bool:
    """Whether each word begins one of the text, such as cost in b_cost and in costPerMile."""
    have = re.findall(r"[^\W_]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text).casefold())
    return all(any(h.startswith(w) or len(h) > 3 and w.startswith(h) for h in have) for w in wanted)


def _nobody(text: str, people: Sequence[str]) -> str:
    """The text without the names of those who changed something."""
    for name in sorted(people, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", f"person {people.index(name) + 1}", text, flags=re.IGNORECASE)
    return text


def _when(row: Mapping) -> datetime:
    """On the clock of this computer."""
    return datetime.fromisoformat(row["at"].replace("Z", "+00:00")).astimezone()


def _said(at: datetime) -> str:
    return f"{at:%A} {at.day} {at:%B %Y, %H:%M}"


def _short(text: str) -> str:
    return text if len(text) <= LONGEST else f"{text[:LONGEST]}…"
