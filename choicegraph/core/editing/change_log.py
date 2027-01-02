"""The change log of a project: every change of its settings files, in `history/`, and the settings as they were at any of them.

    history/2027-01-ana.jsonl          the entries that one person's computer wrote in a month, one line of JSON each
    history/start-4a83cc71d0-ana.json.gz   the settings files as they were when the log began
    history/.gitattributes             lets Git keep both sides' lines where two branches wrote the same file

An entry says when (`at`, UTC), `by` whom and `how`, and has a `note`, if any. `changes` names what changed, for a reader, and `files` has the
lines that did, comments and all. Lines are only ever added. So the settings at an entry are the start with the lines of each entry up
to it, which `ChangeLog.state` works out.

`after` is the entry that this one follows. Git brings together the lines of two people who worked side by side, and then two
entries have none that follows them. The next look at the files writes one that follows both, "joined": its lines are what the files
hold then, next to the first of the two. Its id is made of what it says and not of when, so two computers that join the same two
write the same entry, and it counts once. An entry that follows one that is not there, as its file was never put in Git, is listed,
but nothing can go back by it.

`look` compares the files with the last entry and logs what differs. `written` is for code that changes them: what was changed
before it is an entry of its own, "by hand". Both hold a lock, so an app, a run and a command never log one change twice.

What a calibration or an estimation found is in a scenario that it writes again and again, which is not logged: to accept it is.

The lines are kept without their line ends, as Git may give each computer its own. The settings of one computer (local.yaml) are
not logged, and neither are the files of a project that is in a folder of this one. Of a file over a megabyte only a fingerprint is kept.

A log that can't be written, as on a read-only disk, stops nothing: the edit or the run goes on without it.
"""

from __future__ import annotations

import difflib
import getpass
import gzip
import hashlib
import heapq
import json
import re
import subprocess
import threading
from collections.abc import Iterable, Iterator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from ..._yaml import load_yaml
from ...errors import ChoicegraphError
from ...machine.locks import lock_file, lock_if_free
from ..packages.extensions import package_roots
from ..settings import calibration, extends, local, scenarios
from ..settings.fitted_values import ESTIMATE_MARK
from ..world.skim_catalog import INPUTS_OPTION, SKIMS_OPTION
from .file_changes import Difference, changes_between
from .files import plain, read, settings_files

FOLDER = "history"
LOCK = ".lock"
LARGEST = 1_000_000  # bytes of a file whose lines are kept
NAMED = 50  # the most changes that an entry names; `more` counts the others
NEW_FILE = 5  # a new file with more in it than this is one change
BEGAN, JOINED, BY_HAND = "log begins", "joined", "by hand"
APP, CHAT = "app", "AI chat"
CALIBRATED, ESTIMATED, PROMOTED = "calibration accepted", "estimation accepted", "scenario made the project"
SOUGHT, COPIED, WENT_BACK = "goal seek", "copied to edit", "went back"

_BESIDE = {
    ".gitattributes": "*.jsonl text eol=lf merge=union\n*.gz binary\n",
    ".gitignore": f"{LOCK}\n",
}
_CONFLICT = re.compile(r"^(<<<<<<<|>>>>>>>) ", re.MULTILINE)  # what Git leaves in a file that it could not merge

Text = list[str] | str  # a file's lines, or the fingerprint of one that is too large
State = dict[str, Text]  # by the file's path in the project


@dataclass(frozen=True)
class Entry:
    id: str
    after: tuple[str, ...]  # one; two or more where Git brought them together; none at the start
    at: str
    by: str
    how: str
    note: str = ""
    changes: list[dict] = field(default_factory=list)  # {of, name, at, was, now}, as the files write them
    files: dict[str, Any] = field(default_factory=dict)  # by path: [{line, was, now}], or {now} of a file kept whole
    more: int = 0  # changes that are not named
    said: dict[str, Any] = field(default_factory=dict, repr=False)  # the whole line


class ChangeLog:
    """The log of the project in a folder. Ask `of` for it, which gives everyone in this process the same one."""

    def __init__(self, root: Path) -> None:
        self.root, self.folder = root, root / FOLDER
        self._held = threading.RLock()
        self._depth = 0  # of the blocks that hold the lock, one in another
        self._hows: list[str] = []  # of the blocks of `written` that are open
        self._read_from: object = None  # the files of the log as they were read
        self._entries: dict[str, Entry] = {}
        self._states: dict[str, State | None] = {}
        self._texts: dict[str, tuple[object, Text]] = {}  # the settings files as they were last read

    # ---------------------------------------------------------------- reading
    def entries(self) -> list[Entry]:
        """Every entry, each after those that it follows, and else by time."""
        with self._held:
            self._refresh()
            left = {e.id: {a for a in e.after if a in self._entries} for e in self._entries.values()}
            next_ones: dict[str, list[str]] = {}
            for one, befores in left.items():
                for a in befores:
                    next_ones.setdefault(a, []).append(one)
            ready = [(self._entries[one].at, one) for one, befores in left.items() if not befores]
            heapq.heapify(ready)
            out = []
            while ready:
                _, one = heapq.heappop(ready)
                out.append(self._entries[one])
                for after in next_ones.get(one, ()):
                    left[after].discard(one)
                    if not left[after]:
                        heapq.heappush(ready, (self._entries[after].at, after))
            return out

    def state(self, one: str) -> State | None:
        """The settings files as they were at an entry; None where the log does not have all that it takes."""
        with self._held:
            self._refresh()
            return self._state(one)

    def now(self) -> State:
        """The settings files as they are on the disk."""
        with self._held:
            return self._disk()

    def named(self, then: State, now: State) -> list[dict]:
        """What changed from one state to another, by name."""
        with self._held:
            return self._named(then, now)

    def last(self) -> list[str]:
        """The entries that none follows: one, but for two or more after Git brought two people's logs together."""
        with self._held:
            self._refresh()
            return self._last()

    def _last(self) -> list[str]:
        whole = [e for e in self._entries.values() if self._state(e.id) is not None]
        followed = {a for e in whole for a in e.after}
        return sorted(e.id for e in whole if e.id not in followed)

    def _state(self, one: str) -> State | None:
        way = []  # back to one that is known
        at: str | None = one
        while at is not None and at not in self._states:
            entry = self._entries.get(at)
            if entry is None or at in way:
                self._states[at] = None
                break
            way.append(at)
            at = entry.after[0] if entry.after else None
        state = None if at is None else self._states[at]
        for one_ in reversed(way):
            entry = self._entries[one_]
            state = self._start(entry) if not entry.after else None if state is None else _with(state, entry.files)
            self._states[one_] = state
        return self._states[one]

    def _start(self, entry: Entry) -> State | None:
        for path in sorted(self.folder.glob(f"start-{entry.id}-*.json.gz")):
            with suppress(OSError, EOFError, ValueError):
                texts = json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
                return {rel: _lines(t) if isinstance(t, str) else t["hash"] for rel, t in texts.items()}
        return None

    def _refresh(self) -> None:
        files = sorted(self.folder.glob("*.jsonl")) if self.folder.is_dir() else []
        starts = sorted(p.name for p in self.folder.glob("start-*.json.gz")) if files else []
        now = ([(p.name, *_stamp(p)) for p in files], starts)
        if now == self._read_from:
            return
        entries: dict[str, Entry] = {}
        for path in files:
            for line in path.read_bytes().decode("utf-8", "replace").splitlines():
                entry = _entry(line)
                if entry is not None and (entry.id not in entries or entry.at < entries[entry.id].at):
                    entries[entry.id] = entry
        if entries != self._entries:
            if any(entries.get(one) != e for one, e in self._entries.items()):
                self._states = {}
            self._entries = entries
        self._states = {one: s for one, s in self._states.items() if s is not None}  # what others lacked may be there
        self._read_from = now

    def _disk(self) -> State:
        """The settings files as they are now."""
        found: dict[str, tuple[object, Text]] = {}
        for path in _logged(self.root):
            rel = path.relative_to(self.root).as_posix()
            with suppress(FileNotFoundError):  # gone since
                stamp, known = _stamp(path), self._texts.get(rel)
                found[rel] = known if known is not None and known[0] == stamp else (stamp, _text_of(path))
        self._texts = found
        return {rel: text for rel, (_, text) in found.items()}

    # ---------------------------------------------------------------- writing
    @contextmanager
    def holding(self, wait: bool = True) -> Iterator[bool]:
        """Hold the log, in this process and among others. wait: False gives up at once where another holds it: False."""
        if not self._held.acquire(blocking=wait):
            yield False
            return
        try:
            with ExitStack() as stack:
                free = True
                if not self._depth:
                    with suppress(OSError, ImportError):  # no right to write there, or no locks: go on as if alone
                        self._ready()
                        path = self.folder / LOCK
                        if wait:
                            stack.enter_context(lock_file(path, mode=0o666))
                        else:
                            free = stack.enter_context(lock_if_free(path, mode=0o666))
                self._depth += 1
                try:
                    yield free
                finally:
                    self._depth -= 1
        finally:
            self._held.release()

    def look(
        self, how: str = BY_HAND, note: str = "", patient: bool = False, about: Mapping[str, Any] | None = None
    ) -> str | None:
        """Log what the files hold now that the last entry does not, and give the id of the last entry. patient: leave
        a change that is not finished, where a file does not read, or Git left a conflict in it, for the next look. None when
        nothing can be written. about: more that the entry says of itself."""
        with self.holding():
            try:
                self._refresh()
                return self._look(how, note, patient, about or {})
            except OSError:
                return None

    def _look(self, how: str, note: str, patient: bool, about: Mapping[str, Any]) -> str | None:
        heads, disk = self._last(), self._disk()
        then = self._state(heads[0]) if heads else None
        changed = [rel for rel in {**(then or {}), **disk} if (then or {}).get(rel) != disk.get(rel)]
        if patient and not all(_reads(rel, disk.get(rel)) for rel in changed):
            return heads[0] if len(heads) == 1 else None
        if then is None:
            return self._begin(disk)
        if len(heads) == 1 and not changed:
            return heads[0]
        body: dict[str, Any] = {"after": heads[0] if len(heads) == 1 else heads, "at": _now(), "by": who(self.root)}
        body["how"] = how if len(heads) == 1 else JOINED
        if note and len(heads) == 1:
            body["note"] = note
        if len(heads) == 1:
            body |= about
        files = {rel: _differs(then.get(rel), disk.get(rel)) for rel in sorted(changed)}
        named = self._named(then, disk)
        for other in heads[1:]:  # what neither side had: a conflict that someone settled, or a change made since
            theirs = [_key(c) for c in self._named(self._state(other) or {}, disk)]
            named = [c for c in named if _key(c) in theirs]
        if named:
            body["changes"] = named[:NAMED]
        if len(named) > NAMED:
            body["more"] = len(named) - NAMED
        body["files"] = files
        of = [heads, files] if len(heads) > 1 else body
        return self._add(_id(of), body)

    def add(
        self, how: str, note: str = "", about: Mapping[str, Any] | None = None, named: list[dict] | None = None
    ) -> Entry | None:
        """An entry that changes no file, such as the mark of new defaults. named: the changes that it is about. None when
        nothing can be written."""
        named = named or []
        with self.holding():
            try:
                self._refresh()
                heads = self._last()
                if len(heads) != 1:
                    return None
                body: dict[str, Any] = {"after": heads[0], "at": _now(), "by": who(self.root), "how": how}
                body |= {"note": note} if note else {}
                body |= about or {}
                body |= {"changes": named[:NAMED]} if named else {}
                body |= {"more": len(named) - NAMED} if len(named) > NAMED else {}
                one = self._add(_id(body), body)
                return self._entries[one]
            except OSError:
                return None

    def _begin(self, disk: State) -> str:
        texts = {rel: {"hash": t} if isinstance(t, str) else "\n".join(t) for rel, t in sorted(disk.items())}
        said = json.dumps(texts, ensure_ascii=False)
        one = _id(said)
        self._ready()
        path = self.folder / f"start-{one}-{_slug(who(self.root))}.json.gz"
        path.write_bytes(gzip.compress(said.encode("utf-8"), mtime=0))
        if one in self._entries:  # its start was lost, and the settings are as they were then
            self._read_from, self._states = None, {}
            return one
        return self._add(one, {"after": None, "at": _now(), "by": who(self.root), "how": BEGAN})

    def _add(self, one: str, body: Mapping[str, Any]) -> str:
        self._ready()
        line = json.dumps({"id": one, **body}, ensure_ascii=False)
        path = self.folder / f"{body['at'][:7]}-{_slug(body['by'])}.jsonl"
        with path.open("ab+") as f:
            if f.seek(0, 2):
                f.seek(-1, 2)
                line = line if f.read(1) == b"\n" else "\n" + line  # the last one was cut off
            f.write(line.encode("utf-8") + b"\n")
        self._read_from = None
        self._refresh()
        return one

    def _ready(self) -> None:
        self.folder.mkdir(exist_ok=True)
        for name, text in _BESIDE.items():
            if not (self.folder / name).exists():
                (self.folder / name).write_text(text, encoding="utf-8")

    # ---------------------------------------------------------------- what changed, by name
    def _named(self, then: State, now: State) -> list[dict]:
        out: list[dict] = []
        for rel in sorted({**then, **now}):
            was, is_now = then.get(rel), now.get(rel)
            if was != is_now:
                out += self._named_in(rel, was, is_now)
        return out

    def _named_in(self, rel: str, was: Text | None, now: Text | None) -> list[dict]:
        is_now = None if now is None else "new" if was is None else "changed"
        whole = {"of": rel, "name": "file", "was": None if was is None else "there", "now": is_now}
        path = Path(rel)
        if isinstance(was, str) or isinstance(now, str) or path.suffix == ".py":
            return [whole]
        sides = [None if side is None else "\n".join(side) for side in (was, now)]
        alone = None in sides
        theirs = _stands_in_for(self.root, path) if alone else None
        if theirs is not None:  # a copy of a starter's file, to change it
            sides, alone = [theirs if side is None else side for side in sides], False
        try:
            found = changes_between(sides[0] or "", sides[1] or "", path.suffix)
        except Exception:  # it does not read, and no name for a change is worth stopping a run
            return [whole]
        if alone and not 0 < len(found) <= NEW_FILE:
            return [whole]
        out = []
        for c in (one for d in found for one in _each(d)):
            of, name = path.stem if path.parent.name == "models" else path.with_suffix("").as_posix(), c.name
            if c.kind == "entry" and c.at[0] == "coefficients" and len(c.at) > 2:  # of project.yaml and of a scenario
                of, name = f"{of}/{c.at[1]}" if of != "project" else c.at[1], ".".join(c.at[2:])
            at = " ".join(x for x in c.at if x and x != "value") if c.kind in ("number", "text", "row") else ""
            out.append({"of": of, "name": name, **({"at": at} if at else {}), "was": c.was, "now": c.now})
        return out


_LOGS: dict[Path, ChangeLog] = {}


def of(root: str | Path) -> ChangeLog:
    """The log of the project in this folder."""
    root = Path(root).resolve()
    return _LOGS.setdefault(root, ChangeLog(root))


@contextmanager
def written(root: str | Path, how: str, note: str = "", about: Mapping[str, Any] | None = None) -> Iterator[None]:
    """Inside the block, code changes settings files of the project: what it changes is one entry, and what was changed before
    it another, "by hand". In a block inside another one, it is the inner one that says how."""
    log = of(root)
    with log.holding():
        log.look(log._hows[-1] if log._hows else BY_HAND)
        log._hows.append(how)
        try:
            yield
        finally:
            log._hows.pop()
            log.look(how, note, about=about)


def notice(root: str | Path) -> bool:
    """Log what was changed by hand, unless a file is being written just now: False, and the next look finds it."""
    log = of(root)
    with log.holding(wait=False) as free:
        if free:
            log.look(patient=True)
        return free


# --------------------------------------------------------------------- who and when
@lru_cache(maxsize=64)
def who(root: Path) -> str:
    """Who works on the project here: the name set in Git, else that of the computer's user."""
    with suppress(OSError, subprocess.SubprocessError):
        asked = ["git", "-C", str(root), "config", "user.name"]
        said = subprocess.run(asked, capture_output=True, encoding="utf-8", timeout=10, check=True).stdout
        if name := " ".join(said.split()):
            return name
    with suppress(Exception):  # the computer has no name for the user: what getpass raises then differs by system
        return getpass.getuser()
    return "someone"


def _slug(name: str) -> str:
    """A person's name in the name of a file."""
    said = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]
    return said if name.isascii() and said else f"{said}-{_id(name)[:6]}".strip("-")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _id(said: object) -> str:
    text = said if isinstance(said, str) else json.dumps(said, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def _key(change: Mapping) -> tuple:
    return tuple(change.get(k) for k in ("of", "name", "at", "now"))


# --------------------------------------------------------------------- the files
def _logged(root: Path) -> Iterator[Path]:
    """The settings files that are logged."""
    leave = [root / "runs"]
    with suppress(ChoicegraphError, yaml.YAMLError, OSError):  # local.yaml does not read, which whoever needs it says
        leave.append(local.runs_folder(root))
        options = local.read(root).options
        leave += [root / str(options[key]) for key in (INPUTS_OPTION, SKIMS_OPTION) if options.get(key)]
    found = _found_by_a_command(root)
    inside: list[Path] = []  # the folders of other projects
    for path in settings_files(root, leave):
        here = path.parent
        if here != root and here not in inside and (here / "project.yaml").is_file():
            inside.append(here)
        if path != root / local.FILE and path not in found and not any(path.is_relative_to(other) for other in inside):
            yield path


def _found_by_a_command(root: Path) -> set[Path]:
    """The scenarios in which a calibration or an estimation keeps what it found, with their CSVs: each pass writes them anew."""
    out = set()
    for path in (root / scenarios.FOLDER).glob("*.yaml"):
        with suppress(OSError):
            with path.open("rb") as f:
                head = f.read(100).decode("utf-8", "replace")
            if head.startswith((calibration.MARK, ESTIMATE_MARK)):
                out |= {path, *path.parent.glob(f"{path.stem}_*.csv")}
    return out


def _stands_in_for(root: Path, rel: Path) -> str | None:
    """The text of the file of a starter, or of an extension, that a file of the project takes the place of."""
    if rel.parts[0] != "packages" or len(rel.parts) < 3:
        return None
    with suppress(ChoicegraphError, yaml.YAMLError, OSError, ValueError, KeyError, TypeError):
        folders = [layer.folder for layer in extends.resolve(root).chain]
        for folder in package_roots(folders, rel.parts[1]):
            path = Path(folder).joinpath(*rel.parts[2:])
            if path.is_file() and not path.resolve().is_relative_to(root):
                return plain(read(path))
    return None


def _each(c: Difference) -> list[Difference]:
    """A model whose values are between { and } is as many changes as there are values that differ."""
    if c.kind != "entry" or len(c.at) != 2 or c.at[0] != "coefficients":
        return [c]
    was: Any = load_yaml(c.was) if c.was else {}
    now: Any = load_yaml(c.now) if c.now else {}
    if not isinstance(was, dict) or not isinstance(now, dict) or was == now:
        return [c]
    return [
        replace(c, at=(*c.at, str(k)), was=str(was[k]) if k in was else None, now=str(now[k]) if k in now else None)
        for k in {**was, **now}
        if was.get(k) != now.get(k)
    ]


def _stamp(path: Path) -> tuple:
    about = path.stat()
    return about.st_mtime_ns, about.st_size, about.st_ino


def _text_of(path: Path) -> Text:
    try:
        if path.stat().st_size <= LARGEST:
            return _lines(plain(read(path)))
    except UnicodeDecodeError:
        pass
    with path.open("rb") as f:
        return "sha256:" + hashlib.file_digest(f, "sha256").hexdigest()


def _lines(text: str) -> list[str]:
    """The lines, with an empty one last where the text ends with a line end: joined by line ends they are the text again."""
    return text.split("\n")


def _reads(rel: str, text: Text | None) -> bool:
    """Whether a file can be one that somebody finished writing."""
    if text is None or isinstance(text, str):
        return True
    said = "\n".join(text)
    if _CONFLICT.search(said):
        return False
    if rel.endswith((".csv", ".py")):
        return True
    try:
        load_yaml(said)
    except yaml.YAMLError:
        return False
    return True


# --------------------------------------------------------------------- the lines
def _differs(was: Text | None, now: Text | None) -> Any:
    """What an entry keeps of a file: the lines that differ, each place with its line in the file before, from 1. {now} where
    a side has only a fingerprint, with the other side whole."""
    if isinstance(was, str) or isinstance(now, str):
        return {"now": now}
    a, b = was or [], now or []
    first = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    end = next((k for k, (x, y) in enumerate(zip(a[first:][::-1], b[first:][::-1])) if x != y), None)
    end = min(len(a), len(b)) - first if end is None else end
    a, b = a[first : len(a) - end], b[first : len(b) - end]
    # a line that stands everywhere, such as an empty one, is passed over in a long change, which would take minutes
    ops = difflib.SequenceMatcher(None, a, b, autojunk=True).get_opcodes()
    return [{"line": first + i + 1, "was": a[i:j], "now": b[k:n]} for op, i, j, k, n in ops if op != "equal"]


def _with(state: State, files: Mapping[str, Any]) -> State | None:
    """The settings after an entry with these lines; None when they are not those of this state."""
    out = dict(state)
    for rel, differs in files.items():
        was = out.pop(rel, None)
        if isinstance(differs, dict):
            if differs["now"] is not None:
                out[rel] = differs["now"]
            continue
        if isinstance(was, str):
            return None
        lines, now, at = was or [], list[str](), 0
        for d in differs:
            first = d["line"] - 1
            if lines[first : first + len(d["was"])] != d["was"]:
                return None
            now += [*lines[at:first], *d["now"]]
            at = first + len(d["was"])
        now += lines[at:]
        if now:  # a file that is there has a line, if an empty one
            out[rel] = now
    return out


def _entry(line: str) -> Entry | None:
    """An entry from its line; None for a line that is none: cut off, or of a conflict that Git left."""
    with suppress(ValueError, TypeError, KeyError):
        said = json.loads(line)
        after = said["after"]
        befores: Iterable[str] = () if after is None else (after,) if isinstance(after, str) else after
        rest = {k: said[k] for k in ("note", "changes", "files", "more") if k in said}
        return Entry(said["id"], tuple(befores), said["at"], said["by"], said["how"], **rest, said=said)
    return None
