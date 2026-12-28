"""What differs in the settings files of the project (settings.py), one key at a time, and taking it back.

    project.yaml, local.yaml, a scenario    next to what the file held before the app wrote it
    entities.yaml                           the same for what each column holds (tables.py)
    constants.yaml                          next to the constants of the projects that this one extends, and a constant
                                            that they do not have next to what it was before the app
    a scenario that the app made or took away    one change, and so is any file of `WHOLE`
    a CSV that one of `WHOLE` reads         one change, "changed"; it goes with its file when that one is new or taken away

`steps:`, `run:` and `coefficients:` of project.yaml are compared in history.py, loops.py and numbers.py. A list is one
thing, but for the keys of its items while there are as many of them. The comment beside a value is a change of its own
only where the value is as it was. A key goes back as its lines stood before the app, comments and all, when they still
say the same, and else by its value.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from ..core.settings import reactions
from ..core.tables import constants
from . import tables
from .changes import _entries, _entry_without, _Unlike
from .edits import EditError
from .files import as_was, plain, read
from .settings import GONE, REPLACED, STANDARD, changed, held, is_whole, kind_of, value_at, with_key, without_key
from .step_edits import _comments, flow

if TYPE_CHECKING:
    from .workspace import Workspace, _Loaded

PROJECT = "project.yaml"
ELSEWHERE = ("steps", "run", "coefficients")  # of project.yaml
WHOLE = ("scenario", "study", "calibration", "estimation")  # the kinds of file that are one change when they are new
ONE_VALUE = (("save", "reasons"), ("save", "checkpoints"))  # of project.yaml: one setting, also written as a mapping
FOLDERS = {"calibrations": "calibration.yaml", "estimations": "estimation.yaml"}  # with a folder for each of them

# a key of project.yaml -> the page of the Project tab that has it
PAGES = {
    **dict.fromkeys(("name", "extends"), "files"),
    **dict.fromkeys(("method", "seed", "sample", "skip_failed_households", "options"), "run"),
    "save": "keep",
    **dict.fromkeys(("inputs", "fetch", "skims", "map", "data"), "data"),
}
KINDS = {
    "local": "machine",
    "constants": "constants",
    "entities": "tables",
    "segments": "segments",
    "reactions": "reactions",
}  # of file -> the same


@dataclass(frozen=True)
class Changed:
    """One key that says something else, or a whole file."""

    path: Path
    at: tuple  # the key's path in the file; () for a file that the app made or took away
    was: Any  # what it is compared with; GONE: nothing
    now: Any
    held: Any  # what it was when the app started
    here: bool  # the app has made it since
    older: bool  # it differed already, or was changed by hand
    note: bool = False  # it is the comment beside the value
    file: Path | None = None  # of a CSV: the settings file that reads it


def group_of(rel: str, at: tuple) -> str:
    """The page of the app that a key of a settings file is on, as the list of changes files it."""
    kind, parts = kind_of(rel), rel.split("/")
    if kind in WHOLE:
        return f"page:{parts[0]}/{parts[1].removesuffix('.yaml')}"
    return f"page:{PAGES.get(str(at[0]), 'files') if kind == 'project' and at else KINDS.get(kind, 'files')}"


def files(ws: "Workspace", loaded: "_Loaded") -> list[Path]:
    """The settings files that can hold changes: those that the app wrote, and constants.yaml over a parent's. Those that
    a step reads are compared with a starter's in history.py."""
    of_steps, out = loaded.files(ws), []
    tables_ = [ws.root / "packages" / name / tables.FILE for name in loaded.declarations.packages]
    for path in (ws.root / constants.FILE, *tables_, *ws.session.files):
        kind = kind_of(path.relative_to(ws.root).as_posix()) if path.is_relative_to(ws.root) else ""
        extended = kind in ("constants", "entities") and len(loaded.decl.chain) > 1 and path.is_file()
        if kind and path not in of_steps and path not in out and (extended or path in ws.session.files):
            out.append(path)
    return out


def beside(ws: "Workspace", file: Path) -> list[Path]:
    """The CSVs that the app wrote and that this file reads: those of its folder, or those that a scenario names."""
    session, its = ws.session, FOLDERS.get(file.parent.parent.name) == file.name
    if its:
        return [p for p in session.files if p.suffix == ".csv" and p.is_relative_to(file.parent)]
    text = "\n".join(t for t in (read(file) if file.exists() else None, session.original(file)) if t)
    named = [p for p in session.files if p.suffix == ".csv" and p.parent == file.parent]
    return [p for p in named if re.search(rf"(?<![\w.-]){re.escape(p.name)}(?![\w-])", text)]


def _tables(ws: "Workspace") -> Iterator[Changed]:
    """The CSVs that differ of the files of `WHOLE` that stay. Those of one that is new or taken away are part of it."""
    for name in (*FOLDERS, "scenarios"):
        files = (ws.root / name).glob(f"*/{FOLDERS[name]}" if name in FOLDERS else "*.yaml")
        for file in sorted(files):
            for path in () if ws.session.made(file) else beside(ws, file):
                now, then, mine = (
                    read(path) if path.exists() else None,
                    ws.session.original(path),
                    ws.session.mine(path),
                )
                made = ws.session.made(path)
                if now == (None if made else then):
                    continue
                was, is_now = GONE if made else "as it was", GONE if now is None else "new" if made else "changed"
                here = now is None or mine == now
                yield Changed(path, (), was, is_now, was, here, not here, file=file)


def changes_of(ws: "Workspace", loaded: "_Loaded") -> Iterator[Changed]:
    for path in files(ws, loaded):
        yield from _of_file(ws, loaded, path)
    yield from _tables(ws)


def _of_file(ws: "Workspace", loaded: "_Loaded", path: Path) -> Iterator[Changed]:
    kind, session = kind_of(path.relative_to(ws.root).as_posix()), ws.session
    if not path.exists():
        if session.taken(path) and not session.made(path):
            yield Changed(path, (), "there", GONE, "there", True, False)
        return
    text, original, mine = plain(read(path)), session.original(path), session.mine(path)
    if session.made(path) and kind in WHOLE:
        apps = mine is None or plain(mine) == text
        yield Changed(path, (), GONE, "new", GONE, apps, not apps)
        return
    texts = [text if t is None else plain(t) for t in (None, original, mine)]
    try:
        now, then, apps_ = map(held, texts)
    except EditError:  # being edited by hand
        return
    notes = [_notes(t) for t in texts]
    if kind == "project":
        now, then, apps_ = (_with_whole(loaded, x) for x in (now, then, apps_))
        now, then, apps_ = ({k: v for k, v in x.items() if k not in ELSEWHERE} for x in (now, then, apps_))
    base = then
    if kind == "constants":
        below = parents(loaded)
        base = {**below, **{k: v for k, v in then.items() if k not in below}}
        now, then, apps_ = (over(below, x) for x in (now, then, apps_))
    one = ONE_VALUE if kind == "project" else _whole_tests(loaded, base, now) if kind == "reactions" else ()
    found = differences(base, now, one=one) if kind != "entities" else iter(())
    if kind == "entities":
        base, (now, then, apps_) = tables.sides(loaded, path, [now, then, apps_])
        found = tables.differences(base, now)
        then, apps_ = {"entities": then}, {"entities": apps_}
    others = []
    for at, was, is_now in found:
        others.append(at)
        began = value_at(then, at)
        here = value_at(apps_, at) == is_now and is_now != began
        older = not here or began != was
        yield Changed(path, at, was, is_now, began, here, older)
    if kind == "entities":  # the comments of a file that says only what is new are no changes of their own
        return
    now_said, was_said, apps_said = notes
    for at, note in now_said.items():
        if note == was_said.get(at, note) or kind == "project" and at[0] in ELSEWHERE:
            continue
        if not any(at == other[: len(at)] for other in others):
            here = apps_said.get(at) == note
            yield Changed(path, at, was_said[at], note, was_said[at], here, not here, note=True)


def _whole_tests(loaded: "_Loaded", *sides: dict) -> list[tuple]:
    """The tests, and the results of a test, that are one change when they are new or taken out: those of the project's own."""
    below = _tests_below(loaded)
    tests = [(name,) for name in {n for side in sides for n in side} - below.keys()]
    return tests + [
        (name, "reacts", one)
        for side in sides
        for name, test in side.items()
        for one in (test or {}).get("reacts") or {}
        if value_at(below, (name, "reacts", one)) is GONE
        and all(value_at(x, (name, "reacts", one)) is GONE for x in sides if x is not side)
    ]


def _tests_below(loaded: "_Loaded") -> dict[str, Any]:
    """The tests of reactions.yaml of the projects that this one extends."""
    return dict(reactions.merged(loaded.decl.chain[1:])[0])


def _with_whole(loaded: "_Loaded", own: dict) -> dict:
    """What project.yaml says, with the parent's mapping where it has none of its own: one that it writes holds all of
    the parent's keys too (settings.set_key), and they are no changes."""
    theirs = loaded.below()
    return {**own, **{k: theirs[k] for k in REPLACED if k not in own and isinstance(theirs.get(k), dict)}}


def _notes(text: str) -> dict[tuple, str]:
    """The comment beside each key of a file, "" for none."""
    said = _comments(text)
    return {at: said.get(e.first, (0, ""))[1].lstrip("#").strip() for at, e in _entries(text).entries.items()}


def parents(loaded: "_Loaded") -> dict[str, Any]:
    """The constants of the projects that this one extends."""
    return dict(constants.load(loaded.decl.chain[1:]).values)


def over(below: dict, own: dict) -> dict:
    """The constants of a project over those of its parents: of a table, only the keys that it gives are others."""
    out = dict(below)
    for name, value in own.items():
        theirs = below.get(name)
        both = isinstance(value, dict) and isinstance(theirs, dict)
        out[name] = {**theirs, **{str(k): v for k, v in value.items()}} if both else value  # type: ignore[dict-item]
    return out


def differences(was: Any, now: Any, at: tuple = (), one: Sequence[tuple] = ()) -> Iterator[tuple[tuple, Any, Any]]:
    """(path, what it was, what it is) of each key that differs; GONE where one of them has none. A mapping with
    nothing in it says nothing, and one at a path of `one` is a value."""
    was, now = (GONE if v == {} and isinstance(v, dict) else v for v in (was, now))
    sides = [v for v in (was, now) if v is not GONE]
    if sides and at not in one and all(isinstance(v, dict) for v in sides):
        for key in dict.fromkeys(str(k) for v in sides for k in v):
            yield from differences(value_at(was, (key,)), value_at(now, (key,)), (*at, key), one)
    elif len(sides) == 2 and _alike(was, now):
        for k, (a, b) in enumerate(zip(was, now)):
            yield from differences(a, b, (*at, k), one)
    elif was is not now and was != now:
        yield at, was, now


def _alike(a: Any, b: Any) -> bool:
    """Whether two lists hold as many mappings each, and nothing else."""
    lists = isinstance(a, list) and isinstance(b, list) and len(a) == len(b)
    return lists and all(isinstance(x, dict) and x for x in (*a, *b))


def said(loaded: "_Loaded", kind: str, at: tuple, value: object) -> str | None:
    """A value as the list of changes says it. For a key that the file does not have: what holds without it, from the
    projects that this one extends or the standard value, and None where no value does."""
    if value is GONE and kind == "project" and not is_whole(loaded.below(), at):
        value = value_at(loaded.below(), at)
    if kind == "entities":
        return tables.said(value)
    if value is GONE and kind == "reactions":
        value = value_at(_tests_below(loaded), at)
        return "as the starter has it" if isinstance(value, dict) else None if value is GONE else flow(value)
    if value is None and kind == "reactions":
        return "left out"
    if isinstance(value, dict) and kind == "reactions":
        return str(value.get("description") or value.get("summary") or "new")
    if value is GONE and at:
        value = value_at(STANDARD.get(kind, {}), at)
    if value is GONE:
        return None
    return value if isinstance(value, str) and value.strip() else flow(value)


def said_of_none(kind: str, at: tuple) -> str:
    """What the list of changes says of a key that is not there."""
    if kind == "scenario" and at:
        return "as the project has it"
    if kind == "reactions":
        return "not there" if len(at) in (1, 3) else "not set"
    if kind == "local" and at[:1] and at[0] in ("sample", "options"):
        return "as the project says"
    named = kind in ("constants", "entities") or kind == "project" and at[:1] and PAGES.get(str(at[0])) == "data"
    return "not there" if not at or named or str(at[0]) == "options" else "the standard value"


def take_back(ws: "Workspace", loaded: "_Loaded", path: Path, text: str, keys: Iterable[tuple], made_here: bool) -> str:
    """The file's text with these keys as they were before the app; a constant as the projects below have it, unless
    made_here."""
    kind, original = kind_of(path.relative_to(ws.root).as_posix()), ws.session.original(path)
    then = plain(text if original is None else original)
    if kind == "entities":
        return tables.take_back(loaded, path, text, held(then), keys, made_here)
    below = parents(loaded) if kind == "constants" and not made_here else {}
    now, was = plain(text), held(then)
    whole = _with_whole(loaded, was) if kind == "project" else was
    for at in keys:
        to = GONE if value_at(below, at) is not GONE else value_at(whole, at)
        now = _with_as_then(then, now, at, to)
    for key in whole.keys() - was.keys():  # it says no more than the parent's
        if held(now).get(key) == whole[key]:
            now = without_key(now, (key,))
    return as_was(text, now)


def _with_as_then(then: str, now: str, at: tuple, to: object) -> str:
    """The text with the key at the path set to a value: as it is written in `then`, if that says the same."""
    if to is GONE:
        return without_key(now, at)
    try:
        out = _entry_without(then, now, tuple(map(str, at)))
        if held(out) == changed(held(now), at, to):
            return out
    except (yaml.YAMLError, LookupError, ValueError, _Unlike, EditError):
        pass
    return with_key(now, at, to)
