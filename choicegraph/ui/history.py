"""What a project changes in the models it runs, one change at a time, and taking changes back.

A file of the project that stands in for a starter's file is compared with the starter's; any other with what it held
before the app wrote it. `steps:` of project.yaml is compared entry by entry with the project it extends. Each change
says which steps read the file, so the page can count them for each step, revert one model or all of them, and undo a
single one. `here` is false for a change the app did not make since it started: a revert asks before it takes those.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from .._yaml import load_yaml
from ..spec import SpecError, named_file
from .changes import Difference, changes_between, same, without
from .edits import Change, EditError
from .files import as_was, plain, read
from .step_edits import flow, set_step_change

if TYPE_CHECKING:
    from .workspace import Workspace, _Loaded

PROJECT = "project.yaml"
PACKAGE = "package.yaml"  # a package's list of its steps
ORDER = ""  # where a change of that list is listed: under no step, as "Run order"


@dataclass
class Item:
    """One change, as the page lists it."""

    id: str
    steps: list[str]  # the steps it changes, the one it is listed under first
    kind: str  # number, text, row, term, entry, setting or place
    name: str
    at: str  # which alternative, purpose or type a number is for
    was: str | None
    now: str | None
    file: str
    here: bool  # made in the app since it started
    cell: tuple[str, ...] = ()  # a number's coefficient, row index and column
    path: Path = field(repr=False, default=Path())
    of: str = field(repr=False, default="")  # its id among the changes of its file


def files_of(ws: "Workspace", loaded: "_Loaded") -> dict[Path, list[str]]:
    """The files that hold each step's model and settings -> the steps they belong to, the one named like the file
    first. A spec that a step reads for its logsums belongs to it only when it is no other step's own."""
    out: dict[Path, list[str]] = {}
    logsums: dict[Path, list[str]] = {}
    for sid, (package, index) in loaded.ids.items():
        pkg = loaded.declarations.packages[package]
        step = pkg.steps[index]
        found = [Path(step.file)] if step.folder and step.file and Path(step.file).name != PACKAGE else []
        if loaded.kind(step) == "model":
            spec, folders = Path(step.target), tuple(pkg.roots)
            raw = _raw(spec)
            theirs = raw.pop("logsums", None)
            found += _specs(spec, raw, folders)
            for name in _named(theirs):
                file = named_file(spec, name, folders)
                for path in _specs(file, _raw(file), folders):
                    logsums.setdefault(path.resolve(), []).append(sid)
        for path in dict.fromkeys(p.resolve() for p in found):
            out.setdefault(path, []).append(sid)
    for path, steps in logsums.items():
        out.setdefault(path, list(dict.fromkeys(steps)))
    for pkg in loaded.declarations.packages.values():
        listed = next((r / PACKAGE for r in pkg.roots if (r / PACKAGE).exists()), None)
        if listed is not None:
            out[listed.resolve()] = [ORDER]
    for path, steps in out.items():
        steps.sort(key=lambda sid: not path.stem.startswith(sid.partition(":")[2].rpartition(".")[2]))
    return out


def _raw(spec: Path) -> dict:
    try:
        raw = load_yaml(plain(read(spec)))
    except (yaml.YAMLError, OSError, ValueError):
        return {}
    return dict(raw) if isinstance(raw, dict) else {}


def _specs(spec: Path, raw: dict, folders: tuple[Path, ...]) -> Iterator[Path]:
    """A spec, the ones it reads, and their tables of coefficients and shares."""
    if not spec.exists():
        return
    yield spec
    for name in _named(raw):
        found = named_file(spec, name, folders)
        if name.endswith(".csv") and found.exists():
            yield found
        elif name.endswith(".yaml") and found.exists():
            yield found
            inner = (named_file(found, n, folders) for n in _named(_raw(found)) if n.endswith(".csv"))
            yield from (p for p in inner if p.exists())


def _named(raw: Any) -> Iterator[str]:
    """The files a spec names, wherever in it."""
    if isinstance(raw, dict):
        for value in raw.values():
            yield from _named(value)
    elif isinstance(raw, str) and raw.endswith((".yaml", ".csv")) and " " not in raw:
        yield raw


def starter_of(ws: "Workspace", pkg: Any, path: Path) -> Path | None:
    """The starter's file that the project's own copy at `path` stands in for."""
    try:
        rel = pkg.relative(path)
    except SpecError:
        return None
    below = (r / rel for r in pkg.roots if not ws.owned(r))
    return next((p for p in below if p.exists()), None)


def _bases(ws: "Workspace", loaded: "_Loaded") -> dict[Path, tuple[str, list[str], bool]]:
    """The files that may hold changes -> (what to compare them with, their steps, whether that is a starter's)."""
    out = {}
    for path, steps in loaded.files(ws).items():
        if not ws.owned(path):
            continue
        starter = None  # a package.yaml of the project's own is the package itself, not a changed copy of a starter's
        if steps[0] != ORDER:
            starter = starter_of(ws, loaded.declarations.packages[steps[0].partition(":")[0]], path)
        base = read(starter) if starter is not None else ws.session.original(path)
        if base is not None:
            out[path] = (plain(base), steps, starter is not None)
    return out


def needless(ws: "Workspace", paths: Iterable[Path]) -> list[Change]:
    """The changes that take away those of these copies that are the same as the starter's file."""
    loaded = ws.state().loaded
    bases = _bases(ws, loaded) if loaded is not None else {}
    out = []
    for path in {p.resolve() for p in paths} & bases.keys():
        base, _, starter = bases[path]
        text = read(path)
        if starter and same(base, plain(text), path.suffix):
            out.append(Change(path, text, None))
    return out


def changes(ws: "Workspace") -> list[Item]:
    loaded = ws.state().loaded
    if loaded is None:
        return []
    out: list[Item] = []
    for path, (base, steps, _) in _bases(ws, loaded).items():
        original = ws.session.original(path)
        now = plain(read(path))
        try:
            found = changes_between(base, now, path.suffix)
            old = changes_between(base, plain(original) if original is not None else now, path.suffix)
        except (yaml.YAMLError, SpecError, ValueError, IndexError):  # being edited by hand
            continue
        before = {c.id for c in old}
        shown, shares = ws._shown(path), "\nprobabilities:" in now
        for c in found:
            out.append(
                Item(
                    id=_id(shown, c.id), steps=steps, kind=c.kind,
                    name=_plain(c, shares) if steps[0] != ORDER else " in ".join(["steps", *c.at[1:]]), at=_place(loaded, c.kind, c.at, path.stem),
                    was=c.was, now=c.now, file=shown, here=c.id not in before, path=path, of=c.id,
                    cell=(c.name, *c.at) if c.kind in ("number", "row") else (),
                )
            )  # fmt: skip
    out += _step_items(ws, loaded)
    order = {sid: k for k, sid in enumerate(loaded.ids)}
    return sorted(out, key=lambda i: order.get(i.steps[0], len(order)))


def _plain(c: Difference, shares: bool) -> str:
    """An entry of a spec, named as the page names it."""
    if c.kind != "entry":
        return c.name
    top, *rest = c.at
    if c.at[:2] == ("prepare", "derived"):
        return f"{'match by' if shares else 'prepared column'} {'.'.join(rest[1:])}"
    if top in ("attributes", "availability") and rest:
        return f"{'attribute' if top == 'attributes' else 'availability of'} {'.'.join(rest)}"
    return c.name


def _id(*words: str) -> str:
    return hashlib.sha1("\0".join(words).encode()).hexdigest()[:12]


def _place(loaded: "_Loaded", kind: str, at: tuple[str, ...], model: str) -> str:
    """Which number of a coefficient's row it is, in words."""
    if kind not in ("number", "text", "row"):
        return ""
    index, column = (*at, "", "")[:2]
    keys = [loaded.words.name(k.strip()) for k in index.split("/") if k.strip() and k.strip() != "*"]
    return ", ".join([*keys, *([] if column in ("", "value") else [loaded.words.name(column, model)])])


def listing(ws: "Workspace") -> dict:
    """The changes as the page shows them: a group for each step, in the order of the run."""
    groups: dict[str, dict] = {}
    items = changes(ws)
    for i in items:
        sid = i.steps[0]
        group = groups.setdefault(
            sid, {"step": sid, "name": sid.partition(":")[2] or "Run order", "files": [], "items": []}
        )
        if i.file not in group["files"]:
            group["files"].append(i.file)
        said = asdict(i)
        del said["path"], said["of"]
        group["items"].append(said)
    counts: dict[str, int] = {}
    for i in items:
        for sid in i.steps:
            counts[sid] = counts.get(sid, 0) + 1
    return {
        "groups": list(groups.values()),
        "counts": counts,
        "total": len(items),
        "back": bool(ws.session.reverted) and not items,
        "can_bring_back": bool(ws.session.reverted),
    }


# ---------------------------------------------------------------------- steps: of project.yaml
def _step_items(ws: "Workspace", loaded: "_Loaded") -> list[Item]:
    """Settings changed, steps moved and steps taken out in `steps:` of the project's own project.yaml."""
    own = ws._own_changes(loaded)
    original = ws.session.original(ws.root / PROJECT)
    if original is not None:
        raw = (load_yaml(plain(original)) or {}).get("steps") or {}
        old = ws._full_names(loaded, raw)
    else:
        old = own
    extends = len(loaded.decl.chain) > 1
    out: list[Item] = []
    for full, entry in own.items():
        before = old.get(full, {})
        if full not in old:
            before = {}
        sid = full.replace(".", ":", 1)
        mine = dict(_entry_parts(ws, loaded, sid, entry))
        theirs = dict(_entry_parts(ws, loaded, sid, before)) if full in old else {}
        for key, (kind, name, was, now) in mine.items():
            here = key not in theirs or theirs[key][3] != now
            if here or extends:
                item = _id(PROJECT, full, key, str(now))
                out.append(Item(item, [sid], kind, name, "", was, now, PROJECT, here, (), ws.root / PROJECT, key))
    return out


def _entry_parts(ws: "Workspace", loaded: "_Loaded", sid: str, entry: Any) -> Iterator[tuple[str, tuple]]:
    """(key, (kind, name, was, now)) of each thing a step's entry says; a step the project adds is not a change."""
    from ..core.step_changes import PLACES

    if entry is None:
        yield "", ("place", "in the run", "runs", "taken out")
        return
    if not isinstance(entry, dict) or "use" in entry:
        return
    for word in PLACES:
        if word in entry:
            yield word, ("place", "place in the run", "the starter's", f"{word.replace('_', ' ')} {entry[word]}")
    base, prices = ws.starter_settings(loaded, sid)
    starts: list[tuple[str, dict]] = [("with", base), ("shadow_pricing", prices)]
    for word, start in starts:
        if word not in entry:
            continue
        if not isinstance(entry[word], dict):
            yield word, ("setting", word, flow(start) if start else None, None)
            continue
        for path, value in _leaves(entry[word]):
            was: Any = start
            for k in path:
                was = was.get(k) if isinstance(was, dict) else None
            name = ".".join(path if word == "with" else (word, *path))
            now = None if value is None else flow(value)
            yield "\0".join((word, *path)), ("setting", name, None if was is None else flow(was), now)


def _leaves(value: dict, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Any]]:
    for k, v in value.items():
        if isinstance(v, dict) and v:
            yield from _leaves(v, (*path, str(k)))
        else:
            yield (*path, str(k)), v


def _dropped(entry: Any, old: Any, keys: Iterable[str]) -> Any:
    """A step's entry with some of its parts as they were before the app (none, in a project that extends another)."""
    if entry is None:
        return old
    out: Any = entry
    for key in keys:
        path = tuple(key.split("\0"))
        was: Any = old
        for k in path:
            was = was.get(k) if isinstance(was, dict) else None
        out = _without_path(out, path, was)
    return out or None


def _without_path(entry: dict, path: tuple[str, ...], was: Any) -> dict:
    out = dict(entry)
    key = next((k for k in out if str(k) == path[0]), path[0])
    if len(path) > 1 and isinstance(out.get(key), dict):
        below = _without_path(out[key], path[1:], was)
        if below:
            out[key] = below
        else:
            del out[key]
    elif was is None:
        out.pop(key, None)
    else:
        out[key] = was
    return out


# ---------------------------------------------------------------------- taking back
def take_back(ws: "Workspace", ids: Iterable[str]) -> int:
    """Put the changes of these ids back as they were; how many there were. Nothing is written when one cannot be."""
    wanted = set(ids)
    items = [i for i in changes(ws) if i.id in wanted]
    if not items:
        raise EditError("the change is not there any more; the list has been read again")
    loaded = ws.state().loaded
    assert loaded is not None
    bases = _bases(ws, loaded)
    made: list[Change] = []
    for path in dict.fromkeys(i.path for i in items):
        mine = [i for i in items if i.path == path]
        text = read(path)
        if path == ws.root / PROJECT:
            made.append(Change(path, text, as_was(text, _project_without(ws, loaded, plain(text), mine))))
            continue
        base, _, starter = bases[path]
        left = without(base, plain(text), path.suffix, [i.of for i in mine])
        gone = starter and same(base, left, path.suffix)
        made.append(Change(path, text, None if gone else as_was(text, left)))
    ws.session.revert(made)
    return len(items)


def _project_without(ws: "Workspace", loaded: "_Loaded", text: str, items: list[Item]) -> str:
    own = ws._own_changes(loaded)
    original = ws.session.original(ws.root / PROJECT)
    old: dict = {}
    if original is not None and len(loaded.decl.chain) < 2:
        old = ws._full_names(loaded, (load_yaml(plain(original)) or {}).get("steps") or {})
    for sid in dict.fromkeys(i.steps[0] for i in items):
        full = sid.replace(":", ".", 1)
        entry = _dropped(own[full], old.get(full), [i.of for i in items if i.steps[0] == sid])
        text = set_step_change(text, ws._key(loaded, full), entry)
    return text
