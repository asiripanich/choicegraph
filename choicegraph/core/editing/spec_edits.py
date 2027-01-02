"""The edits the app makes to a model's files, each a change of a few lines that leaves every other line as it was.

    set_term     replace term i of the utilities with new text
    add_term     put a new term after term i (or at the end)
                 either takes rows: too, those of the coefficients it names for the first time, written with it, and
                 name: the comment that says what the term is
    delete_term  take term i out
    move_terms   put some terms before another one, or after it
    switch_off   make comments of some terms, which a run does without, and switch_on terms of them again
    delete_off   take out terms that are switched off
    set_cells    change cells of coefficient rows (value, or an alternative's column), all of them or none
    add_rows     add coefficient rows at the end of the CSV
    delete_row   take a coefficient row out

A term is the lines from its `- ` to the line before the next item (`spec_reader.py`); a new term is written as
`- text` at the list's indent, or as a `>-` block when the text would not read back as itself. A row is one line
of the CSV (more when its note has a line break in it), rewritten with the csv module. After every edit the file is
read back: the list or the rows must be exactly what the edit meant, else nothing is written.

A file the project does not own (it comes from a project it extends, or from the extension) is first copied to
the same place in the project's own package folder, where the file overlay finds it first: a coefficient edit
copies only the CSV, a term edit only the spec. From then on the starter's later changes to that file no longer
reach the project, and "What this writes" says the file was copied.

`Session` keeps, for each file it has written, what the file held before its first edit. A change made since by hand,
or by an agent, goes into that too (files.py), so the app can tell its own edits from others. What differs, one number
or entry at a time, and taking it back, is in file_changes.py and change_history.py. It keeps the edits of each model's page too, so
that the last one, of one number or of many, can be taken back whole and made again.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple, cast

import yaml

from ..._yaml import compose, load_yaml
from ...errors import SpecError
from ...machine.files import insist
from ...spec import split_terms
from ...spec_expressions import one_line
from ..settings.coefficient_rows import csv_lines
from . import files
from .spec_reader import NOTE, TERM_KEYS, _term_spans, is_term, item_comment, off_items


class EditError(SpecError):
    """An edit that cannot be made: the page shows the message and nothing is written."""


class NotRead(EditError):
    """A file that would not read with an edit, and that the project loads without: a scenario, a study."""


@dataclass
class Change:
    path: Path
    before: str | None  # None: the file did not exist (a copy the edit made)
    after: str | None  # None: the file goes
    copied_from: Path | None = None
    start: str | None = None  # of a file that the edit makes: what its changes are counted from (None: the copied file)


def change(path: Path, edit: Callable[[str], str]) -> Change:
    """The change of a file that `edit` makes to its plain text (files.py), with the file's own line ends kept."""
    text = files.read(path)
    return Change(path, text, files.as_was(text, edit(files.plain(text))))


@dataclass
class _File:
    original: str  # what it held before the app's first edit, with the changes made since outside the app
    after: str | None  # what it held when the app last looked; None: no such file
    mine: (
        str  # what the app alone would have left: without a change made outside the app on or beside a line of its own
    )
    made: bool = False  # there was no such file before the app wrote it
    taken: bool = False  # the app took it away


@dataclass(frozen=True)
class _Turn:
    """What takes one edit back, or makes it again: what its files hold now, and what they held on the other side of it."""

    texts: dict[Path, tuple[str | None, str | None]]
    known: dict[Path, _File | None]  # what was known of the files there

    def with_(self, changes: list[Change], known: dict[Path, _File | None]) -> _Turn:
        """The same for that edit with more that it wrote."""
        texts = {c.path: (c.after, self.texts.get(c.path, (None, c.before))[1]) for c in changes}
        return _Turn({**self.texts, **texts}, {**known, **self.known})

    @property
    def changes(self) -> list[Change]:
        return [Change(path, now, then) for path, (now, then) in self.texts.items() if now != then]


Page = tuple[str, str]  # a step, and the spec of it that is open
TURNS = 100  # the most edits of a page that can be taken back


@dataclass
class Session:
    """What the app has written since it started: each file as it was, so that its own edits can be told from other
    changes, the files of the last revert, so that it can be taken back, and the edits of each model's page."""

    files: dict[Path, _File] = field(default_factory=dict)
    reverted: list[tuple[Path, str | None, str | None]] = field(default_factory=list)  # (file, before, after)
    known_then: dict[Path, _File] = field(default_factory=dict)  # what was known of the files before that revert
    nulled: dict[str, Change] = field(default_factory=dict)  # a step -> the edit of project.yaml that took it out
    # a step whose entry in steps: lost a comment -> (the entry's key, project.yaml with the comment, and without)
    lost: dict[str, tuple[str, str, str]] = field(default_factory=dict)
    steps_of: dict[Path, list[str]] = field(default_factory=dict)  # a model's file -> its steps, last seen in the run
    made_for: dict[Path, str] = field(default_factory=dict)  # a file that adding a step made -> the step
    # a page -> its edits by what takes each back, and those that were taken back since, by what makes each again
    turns: dict[Page, tuple[list[_Turn], list[_Turn]]] = field(default_factory=dict)
    page: Page | None = None  # the one that is being edited
    begun: bool = False  # whether that edit has written something yet

    def original(self, path: Path) -> str | None:
        """The file as it was before the app's edits, with the changes made outside the app since; None for a file
        the app has not written."""
        held = self._look(path)
        return None if held is None else held.original

    def mine(self, path: Path) -> str | None:
        """The file as the app alone would have left it: not the file as it is when someone changed a line that the
        app had changed, or one beside it."""
        held = self._look(path)
        return None if held is None else held.mine

    def made(self, path: Path) -> bool:
        """Whether there was no such file before the app wrote it."""
        return path in self.files and self.files[path].made

    def taken(self, path: Path) -> bool:
        """Whether the app took the file away."""
        return path in self.files and self.files[path].taken and not path.exists()

    def _look(self, path: Path) -> _File | None:
        """What is known of the file, with the changes made outside the app since the last look put in what it held
        before the app: all but those that touch the app's own."""
        held = self.files.get(path)
        if held is None:
            return None
        now = _now(path)
        if now == held.after or now is not None and not _reads(path, now):  # half written, by hand
            return held
        if now is not None and held.after is not None:
            held.original, held.mine, held.after = (
                files.ended_as(text, now) for text in (held.original, held.mine, held.after)
            )
            original, clear = _carried(path, held.original, held.after, now)
            mine = _carried(path, held.mine, held.after, clear)[0]
            if _reads(path, original) and _reads(path, mine):
                held.mine = mine
                held.original = original
            if now == held.original:
                held.mine = now
        held.after = now
        return held

    def count_from(self, base: Mapping[Path, str], now: Mapping[Path, str], came: Callable[[Path], str | None]) -> None:
        """Count the changes of these files from a base, by the change log, and no longer from when the app started: whoever
        made them, and whenever. base, now: by file, its plain text. came: what a file that the base does not have began as."""
        for path in {**base, **now}:
            was, is_now, held = base.get(path), now.get(path), self.files.get(path)
            if was == is_now:
                self.files.pop(path, None)
                continue
            text = files.read(path) if is_now is not None and path.exists() else None
            if text is not None and not _reads(path, text):  # half written, by hand
                continue
            if was is None:
                start = came(path)
                if start is None:
                    start = held.original if held is not None and held.made else is_now
            else:
                start = was
            if start and not _reads(path, start):
                start = is_now
            original = files.as_was(text, start or "") if text is not None else start or ""
            mine = original if text is None else text
            self.files[path] = _File(original, text, mine, made=was is None, taken=text is None)

    def write(self, changes: list[Change]) -> None:
        """Write one edit: every file of it, or none."""
        self._put(changes, back=False)
        self.reverted = []

    def revert(self, changes: list[Change]) -> None:
        """Write a revert, and keep what it took away."""
        for c in changes:
            self._look(c.path)
        known = {c.path: replace(self.files[c.path]) for c in changes if c.path in self.files}
        self._put(changes, back=True)
        self.known_then = known
        self.reverted = [(c.path, c.before, c.after) for c in changes]

    def brought_back(self) -> list[Change]:
        """The changes that undo the last revert."""
        for path, _, after in self.reverted:
            if _now(path) != after:
                raise EditError(f"{path.name} was changed since the revert; nothing was brought back")
        return [Change(path, after, before) for path, before, after in self.reverted]

    def bring_back(self, changes: list[Change]) -> None:
        """Write what the last revert took away. Which of it the app made, and which a person, is as it was before."""
        known = self.known_then
        self.write(changes)
        for c in changes:
            if c.path in known:
                self.files[c.path] = replace(known[c.path])
            else:
                self.files.pop(c.path, None)

    @contextmanager
    def edit_of(self, page: Page) -> Iterator[None]:
        """Inside the block, what is written is one edit of this page, however many files or times it takes."""
        self.page, self.begun = page, False
        try:
            yield
        finally:
            self.page = None

    def last(self, page: Page, again: bool = False) -> list[Change]:
        """The changes that take the last edit of a page back, or make the one that was taken back last again: none when
        there is no such edit, or its files have changed since."""
        turns = self.turns.get(page, ([], []))[again]
        changes = turns[-1].changes if turns else []
        return changes if all(_now(c.path) == c.before for c in changes) else []

    def turn(self, page: Page, again: bool, changes: list[Change]) -> None:
        """Write what `last` gave. What is known of its files is as it was on that side of the edit."""
        turns = self.turns[page]
        done, known = turns[again].pop(), self._known(changes)
        self.write(changes)
        for path, held in done.known.items():
            self.files.pop(path, None)
            if held is not None:
                self.files[path] = replace(held)
        turns[not again].append(_Turn({}, {}).with_(changes, known))

    def _known(self, changes: list[Change]) -> dict[Path, _File | None]:
        return {c.path: replace(self.files[c.path]) if c.path in self.files else None for c in changes}

    def _remember(self, changes: list[Change]) -> None:
        """Add these to the edit of the page that is being edited."""
        if self.page is None or not changes:
            return
        back, again = self.turns.setdefault(self.page, ([], []))
        again.clear()
        edit = back.pop() if self.begun else _Turn({}, {})
        back.append(edit.with_(changes, self._known(changes)))
        del back[:-TURNS]
        self.begun = True

    @contextmanager
    def all_or_nothing(self, changes: list[Change]) -> Iterator[None]:
        """Inside the block these changes are written; when it fails, the files and what is known of them are as
        they were."""
        known = {path: replace(held) for path, held in self.files.items()}
        reverted, known_then = self.reverted, self.known_then
        turns = {page: (list(back), list(again)) for page, (back, again) in self.turns.items()}
        try:
            yield
        except BaseException:
            for c in changes:
                if c.before is None or _now(c.path) == c.after:
                    _store(c.path, c.before)
            self.files, self.reverted, self.known_then, self.turns = known, reverted, known_then, turns
            raise

    def _put(self, changes: list[Change], back: bool) -> None:
        """back: the changes are a revert."""
        from .file_changes import in_their_places, sent_back, sent_last

        changes = [c for c in changes if c.after != c.before]
        with self.all_or_nothing(changes):
            self._remember(changes)
            for c in changes:
                held = self._look(c.path)
                if held is None:
                    start = c.start if c.start is not None else _source(c.copied_from)
                    start = c.before if c.before is not None else start
                    held = self.files[c.path] = _File(start, c.before, start, c.before is None)
                elif c.before is None and c.start is not None:  # it was there, went, and is made anew
                    held.original = c.start
                _store(c.path, c.after)
                if c.after is not None and c.before is not None:
                    moves = partial(sent_back, held.original) if back else sent_last
                    moves = in_their_places if c.path.name == "package.yaml" else moves
                    mine = _carried(c.path, held.mine, c.before, c.after, moves)[0]
                    held.mine = mine if _reads(c.path, mine) else held.mine
                if c.after is not None and (c.before is None or c.after == held.original):
                    held.mine = c.after
                held.after, held.taken = c.after, c.after is None


def _carried(path: Path, other: str, after: str, now: str, moves: Callable | None = None) -> tuple[str, str]:
    """What changed from `after` to `now` put onto another text of the file, and onto `after`, where it is clear of what
    they differ in (`files.carried`, and `steps_carried` for the entries of steps:)."""
    from .file_changes import steps_carried

    if path.name in ("project.yaml", "package.yaml"):
        return steps_carried(other, after, now, moves)
    return files.carried(other, after, now, path.suffix != ".csv")


def _store(path: Path, text: str | None) -> None:
    """Write a file, or take it away (None) with the folders that leaves empty."""
    if text is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        files.write(path, text)
        return
    files.may_write(path)
    insist(lambda: path.unlink(missing_ok=True), path.parent)
    for folder in path.parents:
        if not _emptied(folder) or folder.name == "packages":
            break


def _now(path: Path) -> str | None:
    """What a file holds; None when there is no such file."""
    return files.read(path) if path.exists() else None


def _reads(path: Path, text: str) -> bool:
    """Whether a YAML file's text is YAML; a CSV always reads."""
    if path.suffix == ".csv":
        return True
    try:
        load_yaml(files.plain(text))
    except yaml.YAMLError:
        return False
    return True


def _emptied(folder: Path) -> bool:
    """Take the folder away if nothing is left in it."""
    try:
        folder.rmdir()
    except OSError:
        return False
    return True


def _source(copied: Path | None) -> str:
    """What a copy started as: the file it was copied from."""
    return files.read(copied) if copied is not None and copied.exists() else ""


# ---------------------------------------------------------------------- terms
def _terms_of(text: str) -> tuple[str, list]:
    raw = load_yaml(text) or {}
    key = next((k for k in TERM_KEYS if isinstance(raw.get(k), list)), None)
    if key is None:
        raise EditError("the spec has no utilities: list to edit")
    return key, list(raw[key])


_BLOCK = re.compile(r"(\s*-\s+[>|][-+\d]*)\s*(#.*)?$")  # the first line of an item that is written as a block
# quoted text, or a comment: a # at the start of a line or after a space
_QUOTE_OR_COMMENT = re.compile(r"""'[^']*'|"[^"]*"|(?:^|(?<=\s))#(.*)""", re.MULTILINE)


def _split_comment(text: str) -> tuple[str, str]:
    """What was typed for a term, as (the term, the comment to write at the end of its line: `  # why`, or "")."""
    said = []

    def take(m: re.Match) -> str:
        if m[1] is None:
            return m[0]
        said.append(m[1].lstrip("#").strip())
        return ""

    term = _QUOTE_OR_COMMENT.sub(take, text)
    return term, _comment(" ".join(said))


def _comment(words: str) -> str:
    """The comment at the end of a line that says this: `  # why`, "" for nothing to say."""
    words = " ".join(words.split()).lstrip("#").strip()
    return f"  # {words}" if words else ""


def _check_term(text: str) -> str:
    words = one_line(text)
    if not words:
        raise EditError("a term cannot be empty")
    check_brackets(words)
    parts = split_terms(words)
    if len(parts) > 1:
        raise EditError(f"one term per item: this holds {len(parts)} ({'; '.join(parts)}); add each as its own term")
    return words


def check_brackets(words: str) -> None:
    depth = 0
    for ch in re.sub(r"'[^']*'|\"[^\"]*\"", "", words):  # a bracket inside quoted text is text
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if depth < 0:
            raise EditError(f"the brackets of {words!r} close before they open")
    if depth:
        raise EditError(f"the brackets of {words!r} do not close")


def _item(indent: str, text: str, comment: str = "") -> list[str]:
    """A list item holding text, at the indent of the list's dashes: `- text`, or a `>-` block when plain YAML would
    read the text as something else. comment: what follows on its first line (`  # why`)."""
    try:
        plain = yaml.safe_load(f"- {text}") == [text]
    except yaml.YAMLError:
        plain = False
    if plain:
        return [f"{indent}- {text}{comment}"]
    return [f"{indent}- >-{comment}", f"{indent}  {text}"]


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _on_their_lines(text: str, key: str) -> None:
    if next(v for k, v in cast(Any, compose(text)).value if k.value == key).flow_style:
        raise EditError(
            f"{key}: is written between [ and ]; give each term a line of its own (- term) to change it here"
        )


def _still(there: list[str], index: int, expect: str | None) -> None:
    """Refuse an edit of a term that is not there, or that reads otherwise than on the page (expect)."""
    if not 0 <= index < len(there):
        raise EditError(f"the spec has no term {index + 1}")
    if expect is not None and there[index] != expect:
        raise EditError("the spec changed since the page read it; it has been read again")


def edit_terms(
    text: str, op: str, index: int | None, new: str | None, expect: str | None, name: str | None = None
) -> str:
    """The spec's text with one term edit made. new: the term, and after a # the comment that names it; without one, a
    changed term keeps its own. name: that comment on its own, "" for none; it wins. expect: the term's text as the page read
    it (refused if it changed)."""
    key, items = _terms_of(text)
    lines = text.splitlines(keepends=True)
    spans = _term_spans(text, key, len(items))
    _on_their_lines(text, key)
    if index is not None:
        _still([one_line(x) for x in items], index, expect)
    want = list(items)
    new, comment = _split_comment(new or "")
    if name is not None:
        comment = _comment(name)
    if op == "set_term":
        assert index is not None
        words = _check_term(new)
        first, last = spans[index]
        if name is None:
            comment = comment or item_comment(lines[first - 1 : last], items[index])
        body = [s + "\n" for s in _item(_indent(lines[first - 1]), words, comment)]
        head = _BLOCK.match(lines[first - 1])
        if head and words == one_line(items[index]):  # only what it is called: the lines of the formula stay
            body = [f"{head[1]}{comment}\n", *lines[first:last]]
        lines[first - 1 : last] = body
        want[index] = words
    elif op == "add_term":
        words = _check_term(new)
        at = spans[index][1] if index is not None else spans[-1][1] if spans else None
        if at is None:
            raise EditError("the utilities list is empty; add the first term by hand")
        ref = lines[spans[index if index is not None else -1][0] - 1]
        if lines and not lines[at - 1].endswith("\n"):
            lines[at - 1] += "\n"
        lines[at:at] = [s + "\n" for s in _item(_indent(ref), words, comment)]
        want.insert((index + 1) if index is not None else len(want), words)
    elif op == "delete_term":
        assert index is not None
        if len(items) == 1:
            raise EditError("a model needs at least one term; add another before taking this one out")
        first, last = spans[index]
        del lines[first - 1 : last]
        del want[index]
    else:
        raise EditError(f"no term edit {op}")
    out = "".join(lines)
    if out.endswith("\n") and not text.endswith("\n"):
        out = out[:-1]
    got = _terms_of(out)[1]
    if [one_line(t) for t in got] != [one_line(t) for t in want]:
        raise EditError("the edit did not read back as meant; nothing was written")
    return out


class _Line(NamedTuple):
    """A term as the list has it: switched on, or off, which is a comment."""

    first: int  # its lines in the file, from 1
    last: int
    on: bool
    text: str
    written: list[str]  # of one that is off: its lines without the #


def _lines_of(text: str) -> list[_Line]:
    """Every term of a spec, on or off, in the order of the file."""
    key, items = _terms_of(text)
    spans = _term_spans(text, key, len(items))
    out = [_Line(first, last, True, one_line(x), []) for x, (first, last) in zip(items, spans)]
    out += [_Line(*x.lines, False, x.text, x.written) for x in off_items(text, key, spans, load_yaml(text))]
    return sorted(out)


def edit_lines(text: str, op: str, terms: list[dict], beside: int | None = None, after: bool = False) -> str:
    """The spec's text with some whole terms moved, switched off, switched on, or taken out while they are off. terms:
    {index, expect} of each, its place among those that are on, or off, and its text as the page read it. A move puts them
    together, before the term `beside` or after it, in the order that they have."""
    _on_their_lines(text, _terms_of(text)[0])
    every, lines = _lines_of(text), text.splitlines(keepends=True)
    on = [x for x in every if x.on]
    mine = on if op in ("move_terms", "switch_off") else [x for x in every if not x.on]
    for t in terms:
        _still([x.text for x in mine], t["index"], t.get("expect"))
    chosen = sorted(mine[i] for i in {t["index"] for t in terms})
    if not chosen:
        raise EditError("no term was named")
    lines[-1] += "" if lines[-1].endswith("\n") else "\n"
    dent = _indent(lines[on[0].first - 1])
    taken = {n for x in chosen for n in range(x.first, x.last + 1)}
    at, put = 0, list[str]()  # which line new lines go in after, and these
    want: list[_Line] = []  # the terms that there are then
    if op == "switch_off":
        if len(chosen) == len(on):
            raise EditError("a model needs at least one term; add another before switching this one off")
        lone = next((x for x in chosen if not is_term(x.text, load_yaml(text))), None)
        if lone is not None:
            raise EditError(f"{lone.text!r} would read as a remark once it is a comment; take it out instead")
    if op == "move_terms":
        if beside is None or not 0 <= beside < len(on) or on[beside] in chosen:
            raise EditError("the place to move to is not there any more")
        at = on[beside].last if after else on[beside].first - 1
        put = [s for x in chosen for s in lines[x.first - 1 : x.last]]
        for x in every:
            its = [x] if x not in chosen else []
            want += [*its, *chosen] if x == on[beside] and after else [*chosen, *its] if x == on[beside] else its
    elif op in ("switch_off", "switch_on"):
        for x in chosen:
            lines[x.first - 1 : x.last] = (
                [dent + s if s.strip() else s for s in x.written]
                if op == "switch_on"
                else [f"{dent}# {s[len(dent) :]}" if s.strip() else f"{dent}#\n" for s in lines[x.first - 1 : x.last]]
            )
        taken = set()  # each as many lines as it was, the # where its dash is
        want = [x._replace(on=not x.on) if x in chosen else x for x in every]
    elif op == "delete_off":
        want = [x for x in every if x not in chosen]
    else:
        raise EditError(f"no edit of terms {op}")
    kept = [(n, s) for n, s in enumerate(lines, start=1) if n not in taken]
    out = "".join([*(s for n, s in kept if n <= at), *put, *(s for n, s in kept if n > at)])
    if not text.endswith("\n"):
        out = out[:-1]
    if [(x.on, x.text) for x in _lines_of(out)] != [(x.on, x.text) for x in want]:
        raise EditError("the edit did not read back as meant; nothing was written")
    return out


# ---------------------------------------------------------------------- rows
def _rows(text: str) -> tuple[list[str], int, list[str]]:
    """(the CSV's lines, a row in each, which of them is the header, from 0, and its columns)."""
    lines = csv_lines(text)
    top = files.header_at(lines)
    return lines, top, next(csv.reader([lines[top]])) if top < len(lines) else []


def _line(cells: list[str], end: str) -> str:
    buf = io.StringIO()
    csv.writer(buf, lineterminator="").writerow(cells)
    return buf.getvalue() + end


def _written(line: str, width: int) -> list[str]:
    """The line's cells as the file writes them, quotes and all, with blank ones up to `width`: joined with commas
    they are the line again, so changing one cell leaves the others as they were written."""
    text = line.rstrip("\r\n")
    cells = next(csv.reader([text]))
    raw = [m.group(1) for m in re.finditer(r'(?:^|,)("(?:[^"]|"")*"|[^,]*)', text)]
    if next(csv.reader([",".join(raw)])) != cells or len(raw) != len(cells):  # quotes in odd places
        raw = [_line([c], "") if c else "" for c in cells]
    return raw + [""] * (width - len(raw))


def _number(value: str) -> str:
    value = value.strip()
    if value == "":
        return ""
    try:
        x = float(value)
    except ValueError:
        raise EditError(f"{value!r} is not a number; a cell holds a number or is blank") from None
    if not math.isfinite(x):
        raise EditError(f"{value!r} is not a finite number")
    if not _NUMBER.fullmatch(value):  # Python reads 1_000 and digits of other scripts too, a run does not
        raise EditError(f"{value!r} is not a number a run reads; write it as {x:.15g}")
    return value


_NUMBER = re.compile(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", re.ASCII)


def _with_column(lines: list[str], top: int, header: list[str], column: str) -> tuple[list[str], list[str]]:
    """Every line with a blank cell for a column the CSV lacks, before note (or at the end)."""
    at = header.index(NOTE) if NOTE in header else len(header)
    out = []
    for n, line in enumerate(lines):
        end = "\n" if line.endswith("\n") else ""
        if n != top and (not line.strip() or line.lstrip().startswith("#")):
            out.append(line)
            continue
        cells = _written(line, len(header))
        cells.insert(at, column if n == top else "")
        out.append(",".join(cells) + end)
    return out, [*header[:at], column, *header[at:]]


def with_column(text: str, name: str, like: str | None) -> str:
    """The CSV's text with a column for one more alternative, where it has them: the cells of `like`, or blank ones."""
    lines, top, header = _rows(text)
    if name in header or not [c for c in header if c not in ("name", "index", "value", NOTE)]:
        return text
    lines, header = _with_column(lines, top, header, name)
    if like in header:
        a, b = header.index(like), header.index(name)
        for n, line in enumerate(lines):
            if n > top and line.strip() and not line.lstrip().startswith("#"):
                cells = _written(line, len(header))
                cells[b] = cells[a]
                lines[n] = ",".join(cells) + ("\n" if line.endswith("\n") else "")
    return "".join(lines)


def without_column(text: str, name: str) -> str:
    """The CSV's text without the column of an alternative."""
    lines, top, header = _rows(text)
    if name not in header or name in ("name", "index", "value", NOTE):
        return text
    at = header.index(name)
    for n, line in enumerate(lines):
        if n == top or line.strip() and not line.lstrip().startswith("#"):
            cells = _written(line, len(header))
            lines[n] = ",".join([*cells[:at], *cells[at + 1 :]]) + ("\n" if line.endswith("\n") else "")
    return "".join(lines)


def _key(cells: dict[str, str]) -> str:
    name, index = cells.get("name", ""), cells.get("index", "")
    return f"{name}/{index}" if index else name


def still_shown(key: str, now: str, was: str | None, value: str) -> None:
    """Refuse a new value for a number that is no longer what the page showed when it was typed (was; None: not said)."""
    if was is not None and now.strip() != str(was).strip():
        raise EditError(
            f"{key} was changed in the file while you typed: it is {now.strip() or 'blank'} now, not "
            f"{str(was).strip() or 'blank'}. {value.strip() or 'The blank'} was not written; type it again "
            f"to replace it"
        )


def _checked(row: str, header: list[str], expect: str | None, values: dict[str, str], was: str | None) -> None:
    """Refuse an edit of a row that is no longer the one of this key (expect), or no longer has what the page showed (was)."""
    got = dict(zip(header, next(csv.reader([row.rstrip("\r\n")]))))
    if expect is not None and _key(got) != expect:
        raise EditError("the CSV changed since the page read it; it has been read again")
    for column, value in values.items():
        still_shown(_key(got), got.get(column, ""), was, value)


def edit_cells(text: str, cells: list[dict]) -> str:
    """The CSV's text with some cells set: {line, column, value}, the line from 1, with the row's key as the page read it
    (expect) and what the page showed in the cell (was)."""
    lines, top, header = _rows(text)
    if "name" not in header:
        raise EditError("the coefficients CSV has no name column")
    rows: dict[int, dict[str, str]] = {}
    for cell in cells:
        line, column, value = cell["line"], str(cell["column"]), str(cell["value"])
        if not top + 2 <= line <= len(lines):
            raise EditError(f"the CSV has no row on line {line}")
        if column in ("name", "index"):
            raise EditError("change a row's values here; to rename it, add a new row and take this one out")
        _checked(lines[line - 1], header, cell.get("expect"), {column: value}, cell.get("was"))
        rows.setdefault(line, {})[column] = value.strip() if column == NOTE else _number(value)
    for column in dict.fromkeys(c for values in rows.values() for c in values):
        if column != NOTE and column not in header:
            lines, header = _with_column(lines, top, header, column)
    for line, values in rows.items():
        written = _written(lines[line - 1], len(header))
        for column, value in values.items():
            if column in header:
                written[header.index(column)] = _line([value], "") if value else ""
        lines[line - 1] = ",".join(written) + ("\n" if lines[line - 1].endswith("\n") else "")
    return _reads_back(lines, top)


def edit_rows(
    text: str, op: str, line: int | None, expect: str | None, values: dict[str, str], was: str | None = None
) -> str:
    """The CSV's text with one row edit made. line: the row's line (from 1); expect: its key (name or name/index) as
    the page read it. values: the cells to set (set_cells: of this one row; add_rows: of one new row). was: what the
    page showed in the cells when the new value was typed (refused if the file holds something else)."""
    if op == "set_cells":
        return edit_cells(
            text, [{"line": line, "expect": expect, "column": c, "value": v, "was": was} for c, v in values.items()]
        )
    lines, top, header = _rows(text)
    if "name" not in header:
        raise EditError("the coefficients CSV has no name column")
    if op == "delete_row":
        assert line is not None
        if not top + 2 <= line <= len(lines):
            raise EditError(f"the CSV has no row on line {line}")
        _checked(lines[line - 1], header, expect, {}, None)
        del lines[line - 1]
    elif op == "add_rows":
        for column in values:
            if column not in ("name", "index", NOTE) and column not in header:
                lines, header = _with_column(lines, top, header, column)
        clean = {
            c: (v.strip() if c in ("name", "index", NOTE) else _number(v)) for c, v in values.items() if c in header
        }
        name = clean.get("name", "")
        if not name or not name.replace("_", "a").isalnum() or name[0].isdigit():
            raise EditError(f"{name!r} is not a coefficient name: letters, digits and _, not starting with a digit")
        key = _key(clean)
        for row in csv.DictReader(io.StringIO("".join(lines[top:]))):
            if _key({k: (v or "").strip() for k, v in row.items() if k}) == key:
                raise EditError(f"the CSV already has a row {key}")
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(_line([clean.get(c, "") for c in header], "\n"))
    else:
        raise EditError(f"no row edit {op}")
    return _reads_back(lines, top)


def _reads_back(lines: list[str], top: int) -> str:
    """The text of these lines, once it reads as a CSV of coefficients."""
    try:
        list(csv.DictReader(io.StringIO("".join(lines[top:]))))
    except csv.Error as exc:
        raise EditError(f"the edit would break the CSV: {exc}") from None
    return "".join(lines)


# ---------------------------------------------------------------------- applying
TERM_OPS = ("set_term", "add_term", "delete_term")
LINE_OPS = ("move_terms", "switch_off", "switch_on", "delete_off")
ROW_OPS = ("set_cells", "add_rows", "delete_row")


def own_copy(path: Path, pkg, project_root: Path) -> Path:
    """Where the project's own copy of a package file goes: the same relative path in the project's package folder."""
    return project_root / "packages" / pkg.name / pkg.relative(path)


def plan_edit(op: str, spec: Path, csv_path: Path | None, pkg, project_root: Path, args: dict) -> list[Change]:
    """The changes one edit makes, not yet written: the file it edits (a copy in the project when the project does
    not own it), and for a term that comes with rows: the CSV too."""
    if op in TERM_OPS and args.get("rows"):
        term = {k: v for k, v in args.items() if k != "rows"}
        both = [(op, term), ("add_rows", {"rows": args["rows"]})]
        return [c for one, its in both for c in plan_edit(one, spec, csv_path, pkg, project_root, its)]
    if op in TERM_OPS:
        target = spec

        def edit(text: str) -> str:
            return edit_terms(text, op, args.get("index"), args.get("text"), args.get("expect"), args.get("name"))

    elif op in LINE_OPS:
        target = spec

        def edit(text: str) -> str:
            return edit_lines(text, op, args.get("terms") or [], args.get("beside"), bool(args.get("after")))

    elif op in ROW_OPS:
        if csv_path is None:
            raise EditError("the spec names no coefficients file that exists")
        target = csv_path

        def edit(text: str) -> str:
            if op == "delete_row":
                return edit_rows(text, op, args.get("line"), args.get("expect"), {})
            if op == "set_cells":
                return edit_cells(text, args.get("cells") or [])
            for row in args.get("rows") or []:
                text = edit_rows(text, op, None, None, {str(k): str(v) for k, v in row.items()})
            return text

    else:
        raise EditError(f"no edit {op}")
    return [own_change(target, edit, pkg, project_root)]


def own_change(target: Path, edit: Callable[[str], str], pkg, project_root: Path) -> Change:
    """The change `edit` makes to a package's file, or to the project's own copy of it, made now, when the project
    does not own the file."""
    made = change(target, edit)
    root = project_root.resolve()
    if target.resolve().is_relative_to(root):
        return made
    copy = own_copy(target, pkg, root)
    if copy.exists():
        raise EditError(f"{copy} exists but the run does not read it; check the package's folders")
    return Change(copy, None, made.after, copied_from=target)
