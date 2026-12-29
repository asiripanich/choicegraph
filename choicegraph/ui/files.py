"""Reading and writing the project's files for the app without touching what an edit does not mean to change.

The edits work on plain text: lines that end in a line feed, no byte-order mark. A file saved on Windows or by Excel
can have both, so `read` keeps them, `plain` gives the text to edit, and `as_was` puts the file's own line ends and
mark back on the edited text: an edit of one line changes one line of the file.

`put_back` takes one of the app's edits out of a file that may have been edited by hand (or by an agent) since: the
lines the edit changed go back, every other line stays as it is now. When the same lines were changed since, it is
None, and nothing is undone. `carried` puts what changed in a file since onto another text of it, but for the lines
where the two texts already differ.
"""

from __future__ import annotations

import difflib
import os
import re
import secrets
from collections.abc import Collection, Iterator
from pathlib import Path

from ..errors import SpecError
from ..machine.files import insist

MARK = "\ufeff"  # what Excel writes in front of "CSV UTF-8"
# the folders of a project that hold no settings, and the files elsewhere in it that are settings
SKIP = frozenset(
    {"runs", "inputs", "compare-activitysim", ".git", "__pycache__", ".choicegraph", ".venv", "node_modules"}
)
WATCHED = frozenset({".yaml", ".yml", ".csv", ".py"})


def settings_files(folder: Path, leave: Collection[Path] = ()) -> Iterator[Path]:
    """The settings files of the project in a folder, folder by folder. leave: folders with its data or its runs, where they are not
    those that they usually are."""
    leave = {path.resolve() for path in leave}
    for dirpath, dirnames, filenames in os.walk(folder):
        here = Path(dirpath)
        dirnames[:] = sorted(
            d for d in dirnames if d not in SKIP and not d.startswith(".") and (here / d).resolve() not in leave
        )
        yield from (here / name for name in sorted(filenames) if Path(name).suffix in WATCHED)


def read(path: Path) -> str:
    """The file's text, with its line ends and byte-order mark. Windows refuses to read it in the instant in which `write`
    puts a new one in its place."""
    return insist(path.read_bytes, path.parent).decode("utf-8")


def may_write(path: Path) -> None:
    """Refuse a file that is locked: a new file can take its place all the same, but someone made it read only so that
    it stays."""
    if path.exists() and not os.access(path, os.W_OK):
        raise SpecError(f"{path.name} is read only; make it writable to change it here")


def write(path: Path, text: str) -> None:
    """Write the file whole or not at all: a new file beside it takes its place once it is on the disk, so a full disk
    or a stop halfway leaves the old one. It keeps the file's mode, and a link still leads to the same file. A read-only
    file is refused."""
    path = path.resolve()
    may_write(path)
    new = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with new.open("xb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            new.chmod(path.stat().st_mode & 0o7777)
        insist(lambda: os.replace(new, path), path.parent)
    except BaseException:
        new.unlink(missing_ok=True)
        raise


def plain(text: str) -> str:
    """The text to edit: no byte-order mark, each line ended by a line feed alone."""
    return text.removeprefix(MARK).replace("\r\n", "\n")


def header_at(lines: list[str]) -> int:
    """Which line of a CSV is its header, from 0: the first that is neither blank nor a comment, as a run reads it.
    The number of lines when there is none."""
    return next((n for n, s in enumerate(lines) if s.strip() and not s.lstrip().startswith("#")), len(lines))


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


def ended_as(text: str, now: str) -> str:
    """The text with its lines ended as those of `now` are, where they are all alike: Excel on Windows, and some editors, end
    every line of a file anew as they save it, which changes none of them."""
    windows = now.count("\r\n")
    if windows not in (0, now.count("\n")):
        return text
    text = text.replace("\r\n", "\n")
    return text.replace("\n", "\r\n") if windows else text


def put_back(before: str, after: str, now: str, apart: bool) -> str | None:
    """`now` with the edit that made `after` out of `before` taken back, or None when the lines it changed were
    changed since. apart: a change since must leave a line between it and the edit's lines (YAML, where a line can
    belong to the one above it); rows of a CSV stand alone."""
    if now == after:
        return before
    base = _lines(after)
    ours, since = _hunks(base, _lines(before)), _hunks(base, _lines(now))
    if any(_touch(a, b, apart) for a in ours for b in since):
        return None
    return _with_hunks(base, [*ours, *since])


def carried(other: str, after: str, now: str, apart: bool) -> tuple[str, str]:
    """`other`, and `after`, each with what changed from `after` to `now`, but for the changes that touch lines where
    the two differ. A line that goes in one place and comes in another has moved: both are carried, or neither."""
    base = _lines(after)
    ours, since = _hunks(base, _lines(other)), _hunks(base, _lines(now))
    if not ours:
        return now, now
    clear = [b for b in since if not any(_touch(a, b, apart) for a in ours)]
    alone = [b for b in since if b not in clear]
    for b in alone:  # which grows
        halves = [c for c in clear if _moves(base, b, c) or _moves(base, c, b)]
        clear = [c for c in clear if c not in halves]
        alone += halves
    return _with_hunks(base, [*ours, *clear]), _with_hunks(base, clear)


Hunk = tuple[int, int, list[str]]  # the lines from the first number to before the second become these


def _hunks(base: list[str], to: list[str]) -> list[Hunk]:
    ops = difflib.SequenceMatcher(a=base, b=to, autojunk=False).get_opcodes()
    return [(i1, i2, to[j1:j2]) for tag, i1, i2, j1, j2 in ops if tag != "equal"]


def _touch(a: Hunk, b: Hunk, apart: bool) -> bool:
    if apart:
        return a[0] <= b[1] and b[0] <= a[1]
    return a[0] < b[1] and b[0] < a[1] or a[0] == a[1] == b[0] == b[1]


def _moves(base: list[str], a: Hunk, b: Hunk) -> bool:
    """Whether a line that `base` has once goes in the one hunk and comes in the other."""
    return any(s.strip() and s in b[2] and base.count(s) == 1 for s in base[a[0] : a[1]])


def _with_hunks(base: list[str], hunks: list[Hunk]) -> str:
    out: list[str] = []
    at = 0
    for i1, i2, new in sorted(hunks, key=lambda c: (c[0], c[1])):
        out += [*base[at:i1], *new]
        at = i2
    out += base[at:]
    end = "\r\n" if any(s.endswith("\r\n") for s in out) else "\n"
    return "".join(s if s.endswith("\n") or k == len(out) - 1 else s + end for k, s in enumerate(out))
