"""The Files page of the Project tab: every file of the project, and in how many lines each differs.

    listing(ws)        ->  {"name", "extends", "folder", "error", "files": [{"file", "says", "lines", "changed", "against", "why"}]}
    text_of(ws, file)  ->  the same of one file, and "text", "rows": [[number, text, "" | "new" | "old"]]

A line differs from the starter's file where the project has its own copy of one, and else from what the file held before
the app wrote it. A line that went is an `old` row, with no number, above the new one that took its place. `why` says why a
file is only read here. The page writes a text with the op `set_text` (settings.py), and it works too while the project does
not load, as a file with a mistake in it can be mended there.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ..core.editing.files import _hunks, plain, read
from ..core.editing.spec_edits import EditError
from ..core.packages.run_order import package_of
from ..errors import SpecError
from . import change_history, open_folder
from .settings import TEXTS, held, kind_of

if TYPE_CHECKING:
    from .project_view import Workspace

PROJECT = "project.yaml"
LARGEST = 2_000_000  # bytes of a file that a page of the browser still shows and edits with ease

# what a file is, in a few words: by the kind of settings file that it is, else by its folder or its suffix
SAYS = {
    "project": "the project's settings",
    "local": "this computer only",
    "constants": "numbers read by name",
    "segments": "groups of people",
    "scenario": "a scenario",
    "study": "a study",
    "calibration": "a calibration",
    "estimation": "an estimation",
    "validation": "data to compare the base run with",
    "package": "a package and its steps",
    "entities": "tables and columns",
    "parameters": "coefficients to adjust",
    "summaries": "summaries of a run",
}


@dataclass(frozen=True)
class _Seen:
    """A file as it is now, and what it is compared with; None for one that is not there, or was not."""

    file: str
    now: str | None
    base: str | None
    against: str  # whose the file is that it is compared with, "" for itself before the app
    why: str  # why it is only read here


def listing(ws: "Workspace") -> dict:
    """The files of the project, those of its folder first and then folder by folder."""
    state, bases = ws.state(), _bases(ws)
    seen = [_seen(ws, path, bases) for path in _paths(ws)]
    decl = state.loaded.decl if state.loaded is not None else None
    return {
        "name": _name(ws),
        "extends": [layer.label for layer in decl.chain[1:]] if decl is not None else [],
        "folder": open_folder.said(ws.root),
        "error": state.error,
        "files": [_entry(s) for s in sorted(seen, key=lambda s: ("/" in s.file, os.path.split(s.file)))],
    }


def text_of(ws: "Workspace", file: str) -> dict:
    """One file, line by line."""
    path = next((p for p in _paths(ws) if p.relative_to(ws.root).as_posix() == file), None)
    if path is None:
        raise SpecError(f"the project has no file {file}")
    s = _seen(ws, path, _bases(ws))
    return {**_entry(s), "text": s.now, "rows": _rows(s)}


def _paths(ws: "Workspace") -> list[Path]:
    """The files that make the project, without its data and its runs, and those that the app took away."""
    there, session = [p for p in ws._watched() if p.is_relative_to(ws.root)], ws.session
    taken = [p for p in session.files if session.taken(p) and not session.made(p)]
    return list(dict.fromkeys([*there, *taken]))


def _bases(ws: "Workspace") -> dict[Path, tuple[str, str]]:
    """The project's own copies of a starter's files -> the starter's text, and whose it is."""
    loaded = ws.state().loaded
    if loaded is None:
        return {}
    out = {}
    for path, (base, steps, starter) in change_history._bases(ws, loaded).items():
        if starter:
            pkg = loaded.declarations.packages[package_of(steps[0])]
            out[path] = (base, (ws._overrides(pkg, path) or "").partition(": ")[0] or "the starter")
    return out


def _seen(ws: "Workspace", path: Path, bases: dict[Path, tuple[str, str]]) -> _Seen:
    file, why = path.relative_to(ws.root).as_posix(), ""
    try:
        if path.exists() and path.stat().st_size > LARGEST:
            return _Seen(file, None, None, "", "It is too large to show here.")
        now = plain(read(path)) if path.exists() else None
    except (OSError, ValueError):
        return _Seen(file, None, None, "", "It is no text in UTF-8.")
    if now is None:
        why = "The app took it away. Undo in the list of changes brings it back."
    elif path.suffix not in TEXTS:
        why = "Code is written in an editor. This page shows it."
    if path in bases:
        return _Seen(file, now, *bases[path], why)
    then = None if ws.session.made(path) else ws.session.original(path)
    base = plain(then) if then is not None else None if ws.session.made(path) else now
    return _Seen(file, now, base, "", why)


def _entry(s: _Seen) -> dict:
    return {
        "file": s.file,
        "says": _says(s.file),
        "lines": None if s.now is None else len(_lines(s.now)),
        "changed": sum(max(b - a, len(new)) for a, b, new in _differing(s)),
        "against": s.against,
        "new": s.base is None and s.now is not None,
        "why": s.why,
    }


def _says(file: str) -> str:
    kind, path = kind_of(file), Path(file)
    if kind in SAYS:
        return SAYS[kind]
    if path.suffix == ".py":
        return "Python"
    if path.suffix == ".csv":
        return "a table"
    return "a step" if "models" in path.parts else "settings"


def _lines(text: str) -> list[str]:
    return text.removesuffix("\n").split("\n") if text else []


def _differing(s: _Seen) -> list[tuple[int, int, list[str]]]:
    """(from, to, the lines in their place) of what differs, over the lines that both have at the start and the end."""
    if s.now == s.base:
        return []
    was, now = (_lines(t or "") for t in (s.base, s.now))
    first = 0
    while first < min(len(was), len(now)) and was[first] == now[first]:
        first += 1
    last = 0
    while last < min(len(was), len(now)) - first and was[-1 - last] == now[-1 - last]:
        last += 1
    found = _hunks(was[first : len(was) - last], now[first : len(now) - last])
    return [(a + first, b + first, new) for a, b, new in found]


def _rows(s: _Seen) -> list[list]:
    was = _lines(s.base or "")
    out: list[list] = []
    at, n = 0, 0  # in what it was; the lines of the file so far
    for a, b, new in [*_differing(s), (len(was), len(was), [])]:
        for mark, lines in (("", was[at:a]), ("old", was[a:b]), ("new", new)):
            for text in lines:
                n += mark != "old"
                out.append([None if mark == "old" else n, text, mark])
        at = b
    return out


def _name(ws: "Workspace") -> str:
    """What project.yaml calls the project; its folder when it says nothing, or does not read."""
    try:
        return str(held(plain(read(ws.root / PROJECT))).get("name") or ws.root.name)
    except (EditError, OSError, ValueError):
        return ws.root.name
