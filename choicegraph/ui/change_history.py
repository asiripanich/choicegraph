"""What a project changes in the models it runs, one change at a time, and taking changes back.

A file of the project that stands in for a starter's file is compared with the starter's; any other with what it held
before the app wrote it. `steps:` of project.yaml is compared entry by entry with the project it extends, and a step that
it adds with what it said before the app wrote it. The numbers that `coefficients:` gives are compared one by one
(model_numbers.py), and so are the keys of the other settings files (settings_changed.py), which are listed under the page of
the app that has them. Each change says which steps read the file, so the page can count them
for each step, revert one model or all of them, and undo a single one. `here` says that the app made the change since it
started, `older` that some of it was there before, or was made by hand on a line the app had changed: a revert asks before
it takes those, and can leave them. A number changed before the app started and again since is both, and then goes back to
what it was when the app started.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable, Iterator
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from .._yaml import load_yaml, parsed, with_names
from ..core.editing.file_changes import (
    Difference,
    as_it_stood,
    changes_between,
    moved,
    moved_since,
    origins,
    reordered,
    same,
    step_names,
    where_it_stood,
    without,
)
from ..core.editing.files import as_was, plain, read
from ..core.editing.spec_edits import Change, EditError
from ..core.editing.step_edits import TAKE_OUT, _steps_as_block, flow, label_of, set_step_change
from ..core.packages.run_order import label_in, name_in_list, package_of
from ..core.packages.step_changes import KINDS, PLACES, PRICES, afresh, merge
from ..errors import SpecError
from ..schema import STEP_SETTINGS
from ..spec_files import named_file
from . import arrange, loop_settings, model_numbers, settings_changed, tables
from .project_coefficients import Number, starter_of
from .settings import GONE, kind_of, schema_at

if TYPE_CHECKING:
    from .project_view import Workspace, _Loaded

PROJECT = "project.yaml"
PACKAGE = "package.yaml"  # a package's list of its steps
ORDER = ""  # where a change of that list is listed: under no step, as "Run order"
PLACE = "place"  # the key of a step's place in the run, whichever word steps: says it with
OF_RUN = ("loop", "run")  # the kinds of change of run:, beside those of steps:
OF_SETTINGS = ("key", "note", "file")  # and those of the other settings files
NOTHING = object()  # where an entry says nothing; null takes a setting of the starter's out
OUT = ("place", "in the run", "runs", "taken out")  # what is said of a step taken out (_entry_parts)

# what is no step's and no loop's is listed under a page of the app -> what the list calls it, {} the rest of the name, and
# what kind of thing it is. The first of these are listed before the steps, a scenario and those below it after them
GROUPS = {
    "page:data": ("Input tables", "page"),
    "page:skims": ("Skims", "page"),
    "page:maps": ("Map layers", "page"),
    "page:constants": ("Constants and options", "page"),
    "page:tables": ("Tables and columns", "page"),
    "page:simulation": ("Choice simulation", "page"),
    "page:size": ("Run size and speed", "page"),
    "page:keep": ("Saved outputs", "page"),
    "page:ai": ("Connect to AI", "page"),
    "page:segments": ("Segments", "page"),
    "page:files": ("Settings files", "page"),
    "page:scenarios/": ("Scenario {}", "scenario"),
    "page:studies/": ("Study {}", "study"),
    "page:calibrations/": ("Calibration {}", "calibration"),
    "page:estimations/": ("Estimation {}", "estimation"),
    "page:validation/": ("Validation", "validation"),
}


@dataclass
class Item:
    """One change, as the page lists it."""

    id: str
    steps: list[str]  # the steps it changes, the one it is listed under first; or a page of the app (GROUPS)
    # number, text, row, term, entry, setting, place, step, loop or run; of a settings file key, note or file, a whole one
    kind: str
    name: str
    at: str  # which alternative, purpose or type a number is for
    was: str | None
    now: str | None
    file: str
    here: bool  # made in the app since it started
    older: bool  # some of it was there before, or made by hand
    held: str | None = None  # what it was when the app started, for one that is both
    held_changed: bool = False  # it is a step taken out, which ran then with changes of its own
    table: str = ""  # the coefficients CSV that a number is of, as the page names it
    # its cells there: the coefficient, the row's index, the column (None: the whole row), and what each was
    cells: list[tuple[str, str, str | None, str]] = field(default_factory=list)
    key: list | None = None  # the path in its file, of a setting that the app shows as a row
    group: str = ""  # the page of the app that it is listed under
    nothing: str = ""  # what is said where was, now or held is None
    added: bool = False  # it is a key that its file, or the starter's, did not have before
    path: Path = field(repr=False, default=Path())
    of: str = field(repr=False, default="")  # its id among the changes of its file
    since: list[str] = field(repr=False, default_factory=list)  # the ids among those the app made since it started
    numbers: tuple[Number, ...] = field(repr=False, default=())  # those that coefficients: gives by it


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
        steps.sort(key=lambda sid: not path.stem.startswith(name_in_list(sid)))
    return out


def _raw(spec: Path) -> dict:
    """What a spec holds, parsed once for as long as its text stays the same: each edit asks for every spec's."""
    try:
        raw = parsed(spec, plain(read(spec)))
    except (SpecError, OSError, ValueError):
        return {}
    return dict(with_names(raw, spec)) if isinstance(raw, dict) else {}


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


def _bases(ws: "Workspace", loaded: "_Loaded") -> dict[Path, tuple[str, list[str], bool]]:
    """The files that may hold changes -> (what to compare them with, their steps, whether that is a starter's)."""
    out = {}
    starters = ws.from_starter(loaded)
    for path, steps in loaded.files(ws).items():
        if not ws.owned(path):
            continue
        starter = None  # a package.yaml of the project's own is the package itself, not a changed copy of a starter's
        if steps[0] != ORDER:
            starter = starter_of(ws, loaded.declarations.packages[package_of(steps[0])], path)
        if starter is not None and not starters and path in ws.session.files and not ws.session.made(path):
            starter = None  # the project's own defaults have a copy of their own
        elif starter is not None and not starters and path not in ws.session.files:
            continue  # it is as it is in them
        base = read(starter) if starter is not None else ws.session.original(path)
        if base is not None:
            out[path] = (plain(base), steps, starter is not None)
    for path in () if starters else ws.session.files:  # a copy that the project's own defaults have, and that is gone
        below = None if path.exists() else _below(ws, loaded, path)
        if below is not None and not ws.session.made(path) and below.resolve() in loaded.files(ws):
            out[path] = (plain(ws.session.original(path) or ""), loaded.files(ws)[below.resolve()], False)
    return out


def _below(ws: "Workspace", loaded: "_Loaded", path: Path) -> Path | None:
    """The starter's file that is read where the project has none of its own at this path."""
    rel = path.relative_to(ws.root).parts
    package = loaded.declarations.packages.get(rel[1]) if rel[0] == "packages" and len(rel) > 2 else None
    return None if package is None else starter_of(ws, package, path)


def _stands(ws: "Workspace", loaded: "_Loaded", path: Path) -> str:
    """What is read for a file of the project: its own text, or the starter's."""
    below = None if path.exists() else _below(ws, loaded, path)
    return read(below or path)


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
    for path, (base, steps, starter) in _bases(ws, loaded).items():
        now, original = plain(_stands(ws, loaded, path)), _plain(ws.session.original(path))
        original = now if original is None else original  # the app has not written it: every change is older
        mine = _plain(ws.session.mine(path)) or now if path.exists() else now
        try:
            found = changes_between(base, now, path.suffix, original)
            when = origins(found, base, original, now, path.suffix)
            made = {c.id for c in found if mine == now}
            made |= {c.id for c in changes_between(base, mine, path.suffix, original) if mine != now}
        except (yaml.YAMLError, SpecError, ValueError, LookupError):  # being edited by hand
            continue
        shown, shares = ws._shown(path), "\nprobabilities:" in now
        if path.suffix == ".csv" and not starter and found:
            was = model_numbers.blanked(ws, loaded, path)
            found = [replace(c, was=was(c)) for c in found]
        for c in found:
            part, older, held = when[c.id]
            here = bool(part) and c.id in made
            name = _name(c, shares)
            of = [_step_of(loaded, path.parent.name, name)] if c.kind == "setting" else steps
            out.append(
                Item(
                    id=_id(shown, c.id), steps=of, kind=c.kind, name=name, at=_place(loaded, c.kind, c.at, path.stem),
                    was=c.was, now=c.now, file=shown, here=here, older=older or not here, path=path, of=c.id,
                    held=held if here and older else None, since=[p.id for p in part] if here else [],
                    table=shown if path.suffix == ".csv" else "", cells=_cells(c),
                    key=list(c.at) if c.kind == "entry" else None, added=c.kind == "entry" and c.was is None,
                    nothing=c.nothing,
                )
            )  # fmt: skip
    if (
        loaded._numbers is None
    ):  # the same until the project is read again, which an edit of an estimation doesn't ask for
        loaded._numbers = _number_items(ws, loaded)
    out += loaded._numbers
    out += _step_items(ws, loaded)
    out += _loop_items(ws, loaded)
    out += _run_items(ws, loaded)
    out += _setting_items(ws, loaded)
    order: dict[str, float] = {sid: k for k, sid in enumerate(loaded.ids)}
    order.update(
        {f"{loop_settings.GROUP}{lp.name}": lp.first - 0.5 for lp in loaded.graph.plan.loops}
    )  # above its steps
    for k, page in enumerate(GROUPS):
        order[page] = len(loaded.ids) + 1 + k if page.endswith("/") else k - len(GROUPS)
    return sorted(out, key=lambda i: order.get(_page_of(i.steps[0]), len(loaded.ids)))


def _cells(c: Difference) -> list[tuple[str, str, str | None, str]]:
    """The cells of the page's table that a change of a CSV is of: one, or a whole row."""
    index, column = (*c.at, "", "")[:2]
    if c.kind == "number":
        return [(c.name, index, column, c.was or "")]
    return [(c.name, index, None, "")] if c.kind == "row" and c.was is None else []


def _number_items(ws: "Workspace", loaded: "_Loaded") -> list[Item]:
    """What `coefficients:` of project.yaml, and the CSVs of changed rows that it names, change (model_numbers.py)."""
    out = []
    for c in model_numbers.changed(ws, loaded):
        name, file, table = c.numbers[0].name, ws._shown(c.file), ws._shown(c.csv)
        at = _place(loaded, "number", (c.index, c.column), c.csv.stem)
        at = ", ".join(filter(None, [at, f"{len(c.cells)} numbers" if len(c.cells) > 1 else ""]))
        out.append(
            Item(
                _id(file, table, name, c.index, c.column, str(c.now)), loaded.files(ws)[c.csv.resolve()],
                "row" if c.was is None or c.now is None else "number", name, at, c.was, c.now, file, c.here, c.older,
                c.held, table=table, cells=c.cells, path=c.file, numbers=c.numbers,
            )
        )  # fmt: skip
    return out


def _loop_items(ws: "Workspace", loaded: "_Loaded") -> list[Item]:
    """The limits of the loops of run: that differ (loop_settings.py)."""
    several = len(loaded.decl.flows) > 1
    out = []
    for c in loop_settings.changed(ws, loaded):
        was, now = loop_settings.said(c.was, c.key), loop_settings.said(c.now, c.key)
        of = "\0".join((c.flow, c.loop, c.key))
        out.append(
            Item(
                _id(PROJECT, "loop", of, now), [f"{loop_settings.GROUP}{c.loop}"], "loop", loop_settings.NAMES[c.key],
                f"in {c.flow}" if several else "", was, now, PROJECT, c.here, c.older,
                loop_settings.said(c.held, c.key) if c.here and c.older else None, path=ws.root / PROJECT, of=of,
            )
        )  # fmt: skip
    return out


def _run_items(ws: "Workspace", loaded: "_Loaded") -> list[Item]:
    """The flows of run: that run in another order, or in other loops (arrange.py)."""
    several = len(loaded.decl.flows) > 1
    return [
        Item(
            _id(PROJECT, "run", c.flow, str(c.now)), [arrange.GROUP], "run", "order of the run",
            f"in {c.flow}" if several or c.now is None else "", c.was, c.now, PROJECT, c.here, c.older,
            c.held if c.here and c.older else None, path=ws.root / PROJECT, of=c.flow,
        )
        for c in arrange.changed(ws, loaded)
    ]  # fmt: skip


def _setting_items(ws: "Workspace", loaded: "_Loaded") -> list[Item]:
    """The keys of the settings files that say something else, and the files that the app made or took away
    (settings_changed.py)."""
    out = []
    for c in settings_changed.changes_of(ws, loaded):
        rel, of = c.path.relative_to(ws.root).as_posix(), "\0".join(map(str, c.at))
        kind, group = kind_of(rel), settings_changed.group_of((c.file or c.path).relative_to(ws.root).as_posix(), c.at)
        what = "note" if c.note else "key" if c.at else "file"
        sides = [c.was, c.now, c.held]
        was, now, held = sides if c.note else (settings_changed.said(loaded, kind, c.at, side) for side in sides)
        key = ".".join(map(str, c.at)) or rel
        title = schema_at(kind, c.at).get("title") if c.at else None  # as its page calls it
        where = key if title else ""
        if kind == "entities" and c.at:
            title, where = tables.name_of(c.at)
        out.append(
            Item(
                _id(rel, what, of, str(now)), [group], what, title or key,
                ", ".join(filter(None, [where, "the note beside it" if c.note else ""])),
                was, now, rel, c.here, c.older,
                held if c.here and c.older else None, key=list(c.at) or None, group=group,
                nothing=settings_changed.said_of_none(kind, c.at, c.path), added=c.was is settings_changed.GONE,
                path=c.path, of=of,
            )
        )  # fmt: skip
    return out


def _plain(text: str | None) -> str | None:
    return None if text is None else plain(text)


def _name(c: Difference, shares: bool) -> str:
    """An entry of a spec, named as the page names it."""
    if c.kind != "entry":
        return c.name
    top, *rest = c.at
    if c.at[:2] == ("prepare", "derived"):
        return f"{'match by' if shares else 'prepared column'} {'.'.join(rest[1:])}"
    if top in ("attributes", "availability") and rest:
        return f"{'attribute' if top == 'attributes' else 'availability of'} {'.'.join(rest)}"
    if top == "nests" and rest:
        return "what is in no nest" if rest == ["root"] else f"nest {rest[0]}"
    if top == "sets" and rest:
        return f"group {rest[0]}"
    return c.name


def _step_of(loaded: "_Loaded", package: str, name: str) -> str:
    """The step that a package.yaml lists by this name (label_of)."""
    its = (sid for sid in loaded.ids if package_of(sid) == package)
    return next((sid for sid in its if name_in_list(sid) == name), f"{package}.{name}")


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
        name, kind = _group(sid)
        group = groups.setdefault(sid, {"step": sid, "name": name, "kind": kind, "files": [], "items": []})
        if i.file not in group["files"]:
            group["files"].append(i.file)
        said = asdict(i)
        del said["path"], said["of"], said["numbers"]
        if i.kind == "setting" and i.key and i.key[-1] == PRICES:  # a step without shadow prices has them off
            said["nothing"] = "off"
        group["items"].append(said)
    from . import new_defaults

    counts: dict[str, int] = {}
    for i in items:
        for sid in i.steps:
            counts[sid] = counts.get(sid, 0) + 1
    return {
        "groups": list(groups.values()),
        "counts": counts,
        "total": len(items),
        "base": new_defaults.said(ws),
        "back": bool(ws.session.reverted) and not items,
        "can_bring_back": bool(ws.session.reverted),
    }


def _page_of(group: str) -> str:
    """The page of GROUPS that a group is, or is one of: page:scenarios/ of page:scenarios/dearer."""
    return next((page for page in GROUPS if group == page or page.endswith("/") and group.startswith(page)), group)


def _group(sid: str) -> tuple[str, str]:
    """What the list of changes calls a group, and what kind of thing it is: a step by its label, a loop, a page of the
    app, the order of the run, or that of a package.yaml."""
    if sid == arrange.GROUP:
        return "Order of the run", "order"
    page = _page_of(sid)
    if page in GROUPS:
        name, kind = GROUPS[page]
        return name.format(sid.removeprefix(page)), kind
    if sid.startswith(loop_settings.GROUP):
        return f"Loop {sid.removeprefix(loop_settings.GROUP)}", "loop"
    return (label_in(sid), "model") if label_in(sid) else ("Run order", "order")


# ---------------------------------------------------------------------- steps: of project.yaml
def _step_items(ws: "Workspace", loaded: "_Loaded") -> list[Item]:
    """Settings changed, steps moved and steps taken out in `steps:` of the project's own project.yaml."""
    path = ws.root / PROJECT
    extends, original = ws.from_starter(loaded), ws.session.original(path)
    text = read(path)
    old = _parts(ws, loaded, original if original is not None else text)
    apps = ws.session.mine(path) or text
    now_ = _parts(ws, loaded, text, old, apps)
    mine = now_ if apps == text else _parts(ws, loaded, apps, old)
    entries = entries_of(ws, loaded, original if original is not None else text)
    _, sent = moved_since(*(list(e) for e in (entries, *(entries_of(ws, loaded, t) for t in (apps, text)))))
    out: list[Item] = []
    for sid, said in now_.items():
        theirs = old.get(sid, {})
        starter = extends and not _adds(ws, loaded, sid, theirs)  # there is a starter's to compare with
        for key, (kind, name, was, now, *beside) in said.items():  # beside: of a place that is another by order alone
            changed = key not in theirs or theirs[key][3] != now or bool(beside)
            here = changed and mine.get(sid, {}).get(key, ("", "", "", object()))[3] == now
            if beside:  # what it runs beside is another once that step moves
                here, now = here and sid in sent, f"{now}, {beside[0]}"
            before = [
                k for k in theirs if _nested(key, k)
            ]  # not that the step was out of the run: it has been put back
            older = not here or starter and bool(before)
            if not (changed or starter):
                continue
            held = None
            if here and older:
                whole = dict(_entry_parts(ws, loaded, sid, entries[sid], {key}))
                held = whole[key][3] if key in whole else None
            elif not starter and key in theirs:
                was = theirs[key][3]
            out.append(
                Item(
                    _id(PROJECT, sid, key, str(now)), [sid], kind, name, "", was, now, PROJECT, here, older,
                    held, held_changed=here and older and not key, path=path, of=key, since=[key] if here else [], key=_row_at(sid, key), added=was is None,
                )
            )  # fmt: skip
    for sid, theirs in old.items():
        if extends and not _adds(ws, loaded, sid, theirs):  # what it says no more is no change next to a starter
            continue
        for key, (kind, name, was, now) in theirs.items():
            if any(_nested(k, key) or _nested(key, k) for k in now_.get(sid, {})):
                continue
            here = key not in mine.get(sid, {})
            out.append(
                Item(
                    _id(PROJECT, sid, key, "gone"), [sid], kind, name, "", now, was, PROJECT, here, not here,
                    path=path, of=key, since=[key] if here else [], key=_row_at(sid, key),
                )
            )  # fmt: skip
    return out


def _row_at(sid: str, key: str) -> list | None:
    """The path in project.yaml of what a step's entry says; None for the whole entry and for a place."""
    return None if key in ("", PLACE) else ["steps", sid, *key.split("\0")]


def entries_of(ws: "Workspace", loaded: "_Loaded", text: str) -> dict[str, Any]:
    """steps: of a text of the project's project.yaml, each step by its full name."""
    raw = load_yaml(plain(text)) or {}
    return ws._full_names(loaded, raw.get("steps") or {} if isinstance(raw, dict) else {})


def moved_beside(name: str, *texts: str) -> set[str]:
    """Which entries of steps: stand elsewhere among the others but this one, given the project.yaml as it was, as the
    app alone would have it, and now."""
    then, mine, now = ([n for n in step_names(t) if n != name] for t in texts)
    return moved_since(then, mine, now)[0]


Parts = dict[str, dict[str, tuple]]  # a step -> the key of each thing its entry says -> (kind, name, was, now)


def _parts(ws: "Workspace", loaded: "_Loaded", text: str, other: Parts | None = None, mine: str | None = None) -> Parts:
    """What steps: says in a text of project.yaml. other: what it says in another, to compare with: a mapping that
    stands where the other has one value is one thing here too, a step that only the other adds is taken out here, and
    one that only this adds is a change if the app adds it. A place that both say in the same words is another one when the order of the
    entries, in which they apply, makes the run another: what the step runs beside now is then said after `now`.
    mine: the text as the app alone would have it, when it is not this one."""
    entries = entries_of(ws, loaded, text)
    if other is None:
        return {sid: dict(_entry_parts(ws, loaded, sid, entry)) for sid, entry in entries.items()}
    out: Parts = {sid: {"": OUT} for sid, p in other.items() if _adds(ws, loaded, sid, p) and sid not in entries}
    apps = entries if mine is None else entries_of(ws, loaded, mine)
    for sid, entry in entries.items():
        theirs = other.get(sid, {})
        said = dict(_entry_parts(ws, loaded, sid, entry, theirs.keys()))
        if _adds(ws, loaded, sid, theirs) or not _adds(ws, loaded, sid, said):
            out[sid] = said
        elif sid in apps and PLACE in said:  # the app added it
            out[sid] = {**said, PLACE: ("step", "the step", None, said[PLACE][3])}
        else:
            out[sid] = {}
    for sid, beside in _moved_by_order(ws, loaded, entries, out, other, list(apps)).items():
        out[sid][PLACE] = (*out[sid][PLACE], beside)
    return out


def _moved_by_order(
    ws: "Workspace", loaded: "_Loaded", entries: dict[str, Any], parts: Parts, other: Parts, mine: list[str]
) -> dict[str, str]:
    """The steps that run elsewhere because their entry stands elsewhere among those that say the same place as in the
    other text -> the step that each runs beside now, in words."""
    out = {}
    held = [sid for sid, p in parts.items() if PLACE in p and p[PLACE] == other.get(sid, {}).get(PLACE)]
    late = [sid for sid in moved_since(list(other), mine, list(entries))[0] if sid in held]
    turn = iter([sid for sid in other if sid in held])
    before = {sid: entries[sid] for sid in (next(turn) if sid in held else sid for sid in entries)}
    for package in {package_of(sid) for sid in late}:
        run = ws._arranged(loaded, package, entries)
        if run is None or run == ws._arranged(loaded, package, before):
            continue
        labels = [label for label, _ in run]
        for sid in (sid for sid in late if sid.startswith(f"{package}.")):
            k = labels.index(label_in(sid))
            if "before" in entries[sid]:
                out[sid] = f"after {labels[k - 1]}" if k else "first"
            else:
                out[sid] = f"before {labels[k + 1]}" if k + 1 < len(labels) else "last"
    return out


def _adds(ws: "Workspace", loaded: "_Loaded", sid: str, parts: dict[str, tuple]) -> bool:
    """Whether a step's entry with these parts is what puts the step in the run, if only by its place."""
    return bool(parts) and "" not in parts and not ws.lists(loaded, sid)


def _nested(a: str, b: str) -> bool:
    """Whether one key of a step's entry (`with\0n`; "" for the whole) is the other, or holds it (a holds b)."""
    x, y = (tuple(k.split("\0")) if k else () for k in (a, b))
    return x == y[: len(x)]


def _entry_parts(
    ws: "Workspace", loaded: "_Loaded", sid: str, entry: Any, whole: Collection[str] = ()
) -> Iterator[tuple[str, tuple]]:
    """(key, (kind, name, was, now)) of each thing a step's entry says, with which step it is for one that it adds.
    whole: the keys to give as one thing when what they hold is a mapping."""
    if entry is None:
        yield "", OUT
        return
    if not isinstance(entry, dict):
        return
    for word in KINDS:
        if word in entry:
            yield word, ("setting", word, None, flow(entry[word]))
    placed = ", ".join(f"{word.replace('_', ' ')} {entry[word]}" for word in PLACES if word in entry)
    if placed:
        yield PLACE, ("place", "place in the run", "the starter's", placed)
    for word in STEP_SETTINGS:
        if word in entry and word != "with" and word not in KINDS:
            first, value = ws.starter_key(loaded, sid, word), entry[word]
            gone = value is None and word != "chunk_mb"  # for which null says no limit
            yield word, ("setting", word, None if first is GONE else flow(first), None if gone else flow(value))
    base, prices = ws.starter_settings(loaded, sid)
    starts: list[tuple[str, dict]] = [("with", base), ("shadow_pricing", prices)]
    for word, start in starts:
        if word not in entry:
            continue
        if not isinstance(entry[word], dict) or word in whole:
            held = (
                merge({} if word == PRICES and afresh(entry[word]) else start, entry[word])
                if isinstance(entry[word], dict)
                else None
            )
            yield word, ("setting", word, flow(start) if start else None, flow(held) if held else None)
            continue
        other = word == PRICES and afresh(entry[word]) and not _same_method(entry[word], start)
        for path, value in _leaves(entry[word], whole, (word,)):
            was: Any = {"method": start.get("method")} if other else start  # settings are of one method
            for k in path[1:]:
                was = was.get(k) if isinstance(was, dict) else None
            name = ".".join(path[1:] if word == "with" else path)
            if isinstance(value, dict):
                value = merge(was if isinstance(was, dict) else {}, value)
            if (
                word == PRICES
                and afresh(entry[word])
                and path[1:] != ("method",)
                and value is not None
                and value == was
            ):
                continue  # said again, as another method would not have it from below
            now = None if value is None else flow(value)
            yield "\0".join(path), ("setting", name, None if was is None else flow(was), now)


def _leaves(value: dict, whole: Collection[str], path: tuple[str, ...]) -> Iterator[tuple[tuple[str, ...], Any]]:
    for k, v in value.items():
        if isinstance(v, dict) and v and "\0".join((*path, str(k))) not in whole:
            yield from _leaves(v, whole, (*path, str(k)))
        else:
            yield (*path, str(k)), v


def _same_method(one: dict, other: dict) -> bool:
    """Whether two `shadow_pricing:` find prices the same way; a block that names no method goes by expected demand."""
    return str(one.get("method") or "expected") == str(other.get("method") or "expected")


def _prices_dropped(out: Any, old: Any, prices: dict, keys: Collection[str]) -> Any:
    """out, a step's entry without `keys`, for shadow prices whose `method:` takes nothing from below (`prices`): with
    the method goes each setting that it said again, and a setting alone goes back to what it is below."""
    held, before = (e.get(PRICES) if isinstance(e, dict) else None for e in (out, old))
    gone = [k.split("\0")[1] for k in keys if k.startswith(f"{PRICES}\0")]
    if not isinstance(held, dict) or not gone:
        return out
    had = before if isinstance(before, dict) else {}
    if "method" in gone:
        held = {k: v for k, v in held.items() if k in had or k not in prices or v != prices[k]}
    elif afresh(held) and _same_method(held, prices):
        held = {**held, **{k: prices[k] for k in gone if k in prices and k not in held}}
    return {k: held if k == PRICES else v for k, v in out.items() if k != PRICES or held} or None


def _dropped(entry: Any, old: Any, keys: Collection[str]) -> Any:
    """A step's entry with some of its parts as they were before the app (none, in a project that extends another)."""
    if entry is None or "" in keys:
        return old
    out: Any = entry
    for key in keys:
        if key == PLACE:
            out = {k: v for k, v in out.items() if k not in PLACES}
            out = {**{k: v for k, v in (old or {}).items() if k in PLACES}, **out}
            continue
        path = tuple(key.split("\0"))
        was: Any = old
        for k in path:
            was = was.get(k, NOTHING) if isinstance(was, dict) else NOTHING
        out = _without_path(out, path, was)
    return out or None


def _without_path(entry: dict, path: tuple[str, ...], was: Any) -> dict:
    out = dict(entry)
    key = next((k for k in out if str(k) == path[0]), path[0])
    held = out.get(key, {} if was is not NOTHING else None)
    if len(path) > 1 and isinstance(held, dict):
        below = _without_path(held, path[1:], was)
        if below:
            out[key] = below
        else:
            del out[key]
    elif was is NOTHING:
        out.pop(key, None)
    else:
        out[key] = was
    return out


# ---------------------------------------------------------------------- taking back
def take_back(
    ws: "Workspace", ids: Iterable[str] | None, step: str | None = None, made_here: bool = False
) -> list[Change]:
    """The changes of the files that put the changes of these ids back as they were (None: every one, or those of a
    step, and with them what the app wrote that is in no list, such as the order of the terms); refused when one cannot
    be. made_here: only what the app changed since it started, so a number changed before that too goes back to what it
    was then."""
    loaded, found = ws.state().loaded, changes(ws)
    made_here = made_here or loaded is not None and len(loaded.decl.chain) > 1 and not ws.from_starter(loaded)
    wanted = None if ids is None else set(ids)
    items = [i for i in found if (i.id in wanted if wanted is not None else step is None or step in i.steps)]
    items = [i for i in items if i.here or not made_here]
    if loaded is None or not items:
        raise EditError("the change is not there any more; the list has been read again")
    bases = _bases(ws, loaded)
    every = wanted is None and step is None
    others: list[Path] = []  # with changes in no list; not those that someone else wrote in beside the app's lines
    settings = settings_changed.files(ws, loaded)
    if wanted is None:
        its = [path for path, (_, steps, _) in bases.items() if step is None or step in steps]
        if every:  # project.yaml is of every step: what one step's revert leaves there is not of that step
            its += dict.fromkeys([ws.root / PROJECT, *(path for path in settings if path.exists())])
        others = [path for path in its if path.exists() and ws.session.mine(path) == read(path)]
    made: list[Change] = []
    for path in dict.fromkeys([*(i.path for i in items if not i.numbers), *others]):
        mine = [i for i in items if i.path == path and not i.numbers]
        there = [i for i in found if i.path == path and not i.numbers]
        if any(i.kind == "file" for i in mine):
            for whole_file in (path, *settings_changed.beside(ws, path)):  # the app made it, took it away or wrote it
                there_now = read(whole_file) if whole_file.exists() else None
                then_ = None if ws.session.made(whole_file) else ws.session.original(whole_file)
                made.append(Change(whole_file, there_now, then_))
            continue
        if not path.exists() and path in settings:
            left = settings_changed.take_back(ws, loaded, path, "", _keys(mine), made_here)
            made.append(Change(path, None, ws.session.original(path) if all(i in mine for i in there) else left))
            continue
        if not path.exists():  # a copy comes back, but for the changes that stay
            now, base = plain(_stands(ws, loaded, path)), bases[path][0]
            made.append(Change(path, None, without(base, now, path.suffix, [i.of for i in mine])))
            continue
        text, original = read(path), ws.session.original(path)
        # with everything the app changed goes the file as it was before, byte for byte, unless someone else changed
        # it on or beside the same lines, or something is back as the starter has it: that is in no list, and stays
        whole = original is not None and ws.session.mine(path) == text and all(i in mine for i in there if i.here)
        if whole and path == ws.root / PROJECT and not every:  # nor is a move of another step, listed or not, of these
            then, now_ = (list(entries_of(ws, loaded, t)) for t in (original or "", text))
            whole = moved(then, now_) <= {i.steps[0] for i in mine}
        if whole and wanted is not None and path.suffix == ".yaml":  # a term that was moved stays where it is
            whole = not reordered(plain(original or ""), plain(text))
        if made_here:
            as_it_was = whole and _all_since(ws, loaded, path, mine)
        else:
            as_it_was = whole and not any(i.older for i in mine)
            as_it_was = as_it_was and _held_only(ws, loaded, path, bases, [i for i in there if i not in mine])
        if original is not None and as_it_was:
            left = original
        elif path == ws.root / PROJECT:
            of_steps = [i for i in mine if i.kind not in OF_RUN and i.kind not in OF_SETTINGS]
            body = _project_without(ws, loaded, plain(text), of_steps, made_here, every)
            limits = [i for i in mine if i.kind == "loop"]
            body = arrange.take_back(ws, loaded, body, [i.of for i in mine if i.kind == "run"], made_here)
            left = as_was(text, loop_settings.take_back(ws, loaded, body, limits, made_here) if limits else body)
            left = settings_changed.take_back(ws, loaded, path, left, _keys(mine), made_here)
        elif path in settings:
            left = settings_changed.take_back(ws, loaded, path, text, _keys(mine), made_here)
        else:
            base, now, suffix = bases[path][0], plain(text), path.suffix
            before = plain(original) if original is not None else now
            if made_here:
                left = as_was(text, without(before, now, suffix, {k for i in mine for k in i.since}))
            elif original is not None and whole and len(mine) == len(there):
                # what is older goes from the file as it was
                older = [c.id for c in changes_between(base, before, suffix)]
                left = as_was(original, without(base, before, suffix, older))
            else:
                left = as_was(text, without(base, now, suffix, [i.of for i in mine], before))
        starter = path in bases and bases[path][2]
        gone = starter and same(bases[path][0], plain(left), path.suffix)
        gone = gone or path in settings and ws.session.made(path) and not left.strip()
        if gone or left != text:
            made.append(Change(path, text, None if gone else left))
    if wanted is None:
        out = [path for path, steps in ws.session.steps_of.items() if path not in bases and (every or step in steps)]
        made += [c for path in out for c in _out_of_the_run(ws, loaded, path)]
    made = _with_its_files(ws, loaded, made)
    some = [n for i in items for n in i.numbers]
    return model_numbers.take_back(ws, loaded, made, some, step, every, made_here)


def _with_its_files(ws: "Workspace", loaded: "_Loaded", made: list[Change]) -> list[Change]:
    """These changes, and of a step that the app added and that they take out, the files that the app made for it: not one
    that someone else wrote in, or that another step reads."""
    left: dict[str, set[str]] = {}  # a package -> the steps that its list, or steps:, still names
    for c in made:
        if c.path == ws.root / PROJECT:
            before, after = (set(entries_of(ws, loaded, t or "")) for t in (c.before, c.after))
            left[PROJECT] = before - after
        elif c.path.name == PACKAGE:
            before, after = ({f"{c.path.parent.name}.{x}" for x in _names(t)} for t in (c.before, c.after))
            left[str(c.path)] = before - after
    gone = {sid for names in left.values() for sid in names}
    files = [
        path
        for path, sid in ws.session.made_for.items()
        if sid in gone and path.exists() and ws.session.mine(path) == read(path)
        if set(loaded.files(ws).get(path.resolve(), [sid])) <= gone
    ]
    return [c for c in made if c.path not in files] + [Change(path, read(path), None) for path in files]


def _names(text: str | None) -> list[str]:
    """The steps that a package.yaml lists by name, in every stage."""
    steps = (load_yaml(plain(text or "")) or {}).get("steps") or []
    listed = [x for items in steps.values() for x in items] if isinstance(steps, dict) else steps
    return [label_of(x) for x in listed]


def _keys(items: list[Item]) -> list[tuple]:
    return [tuple(i.key) for i in items if i.kind in OF_SETTINGS and i.key is not None]


def _out_of_the_run(ws: "Workspace", loaded: "_Loaded", path: Path) -> list[Change]:
    """What puts back the file of a step that was taken out, whose changes are in no list: as it was before the app wrote
    it, and not when someone else changed it on or beside the same lines."""
    original = ws.session.original(path)
    if original is None or not path.exists() or ws.session.mine(path) != read(path):
        return []
    package = loaded.declarations.packages.get(package_of(ws.session.steps_of[path][0]))
    starter = None if package is None else starter_of(ws, package, path)
    gone = starter is not None and same(plain(read(starter)), plain(original), path.suffix)
    return [Change(path, read(path), None if gone else original)] if gone or original != read(path) else []


def _all_since(ws: "Workspace", loaded: "_Loaded", path: Path, items: list[Item]) -> bool:
    """Whether these are all that the file says otherwise than before the app changed it."""
    then, now = ws.session.original(path) or "", read(path)
    if path not in _bases(ws, loaded) and path != ws.root / PROJECT:
        return True  # a settings file, whose changes are all in the list
    if path != ws.root / PROJECT:
        since = {k for i in items for k in i.since}
        return {c.id for c in changes_between(plain(then), plain(now), path.suffix)} <= since
    old = _parts(ws, loaded, then)
    new = _parts(ws, loaded, now, old)
    return all(
        any(i.steps[0] == sid and _nested(i.of, key) for i in items)
        for sid in old.keys() | new.keys()
        for key in old.get(sid, {}).keys() | new.get(sid, {}).keys()
        if old.get(sid, {}).get(key) != new.get(sid, {}).get(key)
    )


def _held_only(ws: "Workspace", loaded: "_Loaded", path: Path, bases: dict, stay: list[Item]) -> bool:
    """Whether these changes are all that the file had, before the app changed it, from what it is compared with."""
    then = ws.session.original(path) or ""
    if path not in bases and path != ws.root / PROJECT:
        return True  # a settings file: what stays of it was there before the app
    if path != ws.root / PROJECT:
        return {c.id for c in changes_between(bases[path][0], plain(then), path.suffix)} == {i.of for i in stay}
    if not ws.from_starter(loaded):  # compared with what it was then
        return True
    parts = {sid: p for sid, p in _parts(ws, loaded, then).items() if not _adds(ws, loaded, sid, p)}
    had = {(sid, key, said[3]) for sid, p in parts.items() for key, said in p.items()}
    return had == {(i.steps[0], i.of, i.now) for i in stay if i.kind not in OF_RUN and i.kind not in OF_SETTINGS}


def _project_without(
    ws: "Workspace", loaded: "_Loaded", text: str, items: list[Item], made_here: bool, every: bool
) -> str:
    """every: with these go all changes, and so does an order of the entries that no change says."""
    own, path = ws._own_changes(loaded), ws.root / PROJECT
    original = _steps_as_block(plain(ws.session.original(path) or ""))  # as an edit writes steps:
    apps = plain(ws.session.mine(path) or "") == text  # nobody else wrote beside the app's lines
    old = entries_of(ws, loaded, original)
    named = dict(zip(old, (load_yaml(original) or {}).get("steps") or {}))
    starter = ws.from_starter(loaded) and not made_here
    mine = plain(ws.session.mine(path) or text)
    for sid in dict.fromkeys(i.steps[0] for i in items):
        there = sid in old and (not starter or old[sid] is not None and not ws.lists(loaded, sid))
        was = old[sid] if there else None
        keys = [i.of for i in items if i.steps[0] == sid]
        entry = _prices_dropped(_dropped(own.get(sid, {}), was, keys), was, ws.starter_settings(loaded, sid)[1], keys)
        name = named[sid] if there and sid not in own else ws._key(loaded, sid)
        put = set_step_change(text, name, TAKE_OUT if there and entry is None and was is None else entry)
        if there and entry == was and (apps or sid not in own):  # steps: moves and adds in the order it writes them
            # back to its place among the others, unless it is one of those that kept their order: another has moved then
            goes = sid not in own or PLACE in keys or "" in keys and sid in moved(list(old), list(own))
            put = as_it_stood(original, text, ("steps", name), put, moved_beside(name, original, mine, text), back=goes)
        elif there and PLACE in keys and entry is not None:
            put = where_it_stood(original, put, ("steps", name), moved_beside(name, original, mine, put))
        text = put
    if every and apps:
        for name in step_names(original):
            if name in moved_since(*(step_names(t) for t in (original, mine, text)))[0]:
                text = where_it_stood(original, text, ("steps", name), moved_beside(name, original, mine, text))
    return text
