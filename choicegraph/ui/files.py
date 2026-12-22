"""Reading and writing the project's files for the app without touching what an edit does not mean to change.

The edits work on plain text: lines that end in a line feed, no byte-order mark. A file saved on Windows or by Excel
can have both, so `read` keeps them, `plain` gives the text to edit, and `as_was` puts the file's own line ends and
mark back on the edited text: an edit of one line changes one line of the file.

`put_back` takes one of the app's edits out of a file that may have been edited by hand (or by an agent) since: the
lines the edit changed go back, every other line stays as it is now. When the same lines were changed since, it is
None, and nothing is undone.
"""

from __future__ import annotations

import difflib
import re
from pathlib import Path

MARK = "\ufeff"  # what Excel writes in front of "CSV UTF-8"


def read(path: Path) -> str:
    """The file's text, with its line ends and byte-order mark."""
    return path.read_bytes().decode("utf-8")


def write(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


def plain(text: str) -> str:
    """The text to edit: no byte-order mark, each line ended by a line feed alone."""
    return text.removeprefix(MARK).replace("\r\n", "\n")


def _lines(text: str) -> list[str]:
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def as_was(original: str, edited: str) -> str:
    """The edited plain text as the file `original` is written: its mark, each line it already had as it stood, and
    a new line ended as most of its lines are."""
    mark = MARK if original.startswith(MARK) else ""
    if "\r\n" not in original:
        return mark + edited
    had = _lines(original.removeprefix(MARK))
    now = _lines(edited)
    windows = original.count("\r\n") * 2 > original.count("\n")
    out = []
    matcher = difflib.SequenceMatcher(a=[plain(s) for s in had], b=now, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            out += had[i1:i2]
        else:
            out += [s.replace("\n", "\r\n") if windows else s for s in now[j1:j2]]
    return mark + "".join(out)


def put_back(before: str, after: str, now: str, apart: bool) -> str | None:
    """`now` with the edit that made `after` out of `before` taken back, or None when the lines it changed were
    changed since. apart: a change since must leave a line between it and the edit's lines (YAML, where a line can
    belong to the one above it); rows of a CSV stand alone."""
    if now == after:
        return before
    base, theirs = _lines(after), _lines(now)

    def changed(to: list[str]) -> list[tuple[int, int, list[str]]]:
        ops = difflib.SequenceMatcher(a=base, b=to, autojunk=False).get_opcodes()
        return [(i1, i2, to[j1:j2]) for tag, i1, i2, j1, j2 in ops if tag != "equal"]

    ours, since = changed(_lines(before)), changed(theirs)
    for a1, a2, _ in ours:
        for b1, b2, _ in since:
            if apart and a1 <= b2 and b1 <= a2:
                return None
            if not apart and (a1 < b2 and b1 < a2 or a1 == a2 == b1 == b2):
                return None
    out: list[str] = []
    at = 0
    for i1, i2, new in sorted([*ours, *since], key=lambda c: (c[0], c[1])):
        out += [*base[at:i1], *new]
        at = i2
    out += base[at:]
    end = "\r\n" if any(s.endswith("\r\n") for s in out) else "\n"
    return "".join(s if s.endswith("\n") or k == len(out) - 1 else s + end for k, s in enumerate(out))
