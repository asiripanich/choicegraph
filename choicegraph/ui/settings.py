"""The settings files of a project, changed one key at a time: project.yaml, local.yaml, constants.yaml, a scenario.

    with_key       a YAML file's text with one key set
    without_key    the same with it taken out
    with_note      the same with another comment beside a value
    row_of         a setting as the page shows it: its words, its control, its value and where that is from (settings_pages.py)
    set_key        the edit of the page: a key of a file of the project, by what was typed or picked for it
    set_text       a whole file: one that is new, one written as text, or one that goes
    write          changes of settings files, all of them or none

A key is named by its path in the file: `("save", "margin")`, with a whole number for an item of a list. Only its own
lines change. A mapping that is not there yet is written as a block, one key to a line, and one whose last key goes is
taken out too, but for the comments in it, which stay. Every edit is read back: the file must hold just what was meant.
What a file of its kind cannot hold (schema.py), or what the project does not load with, is refused, and nothing is
written. A step's own files are changed by spec_edits.py and step_edits.py, which copy a starter's or go to `steps:`.
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import yaml

from .. import schema
from .._yaml import compose, load_yaml
from ..core.editing.files import SKIP, as_was, header_at, plain, read, write as write_file
from ..core.editing.spec_edits import Change, EditError, NotRead, _reads as is_yaml, change, still_shown
from ..core.editing.step_edits import (
    _added,
    _children,
    _comments,
    _is_block,
    _join,
    _lines,
    _rewritten,
    flow,
    ready_for_a_key,
    with_comments,
)
from ..core.packages.declarations import DEFAULT_CHUNK_MB
from ..core.reporting.progress import HEARTBEAT
from ..core.settings import ai_chat
from ..errors import ChoicegraphError, SpecError
from ..yaml_lines import key_lines, locate
from .plain_names import plain_name

if TYPE_CHECKING:
    from .project_view import Workspace

GONE = object()  # in place of a value: the key is taken out
REPLACED = ("save", "skims")  # the mappings of project.yaml that a project writes whole, over its parent's
TEXTS = (".yaml", ".csv")  # the files that the app writes whole
# a kind of file -> what holds where no file says anything (tests/test_ui_settings.py loads a project with nothing set)
STANDARD: dict[str, dict] = {
    "project": {
        "method": "eet",
        "seed": 0,
        "sample": "all",
        "skip_failed_households": "none",
        "save": {"reasons": "none", "state": True, "margin": False, "checkpoints": "auto", "passes": "none"},
        ai_chat.KEY: {ai_chat.SIMULATED: False, ai_chat.SURVEYS: []},
    },
    "local": {"chunk_mb": int(DEFAULT_CHUNK_MB), "heartbeat": int(HEARTBEAT)},
}
_NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")

_KINDS = (  # a file of the project, by its path in it -> its kind in schema.KINDS
    (r"(?P<kind>project|local|constants|segments)\.yaml", ""),
    (r"scenarios/[^/]+\.yaml", "scenario"),
    (r"studies/[^/]+\.yaml", "study"),
    (r"calibrations/[^/]+/calibration\.yaml", "calibration"),
    (r"estimations/[^/]+/estimation\.yaml", "estimation"),
    (r"validation/validation\.yaml", "validation"),
    (r"packages/[^/]+/(?P<kind>package|entities)\.yaml", ""),
    (r".+\.parameters\.yaml", "parameters"),
    (r"packages/[^/]+/models/(.+/)?summaries\.yaml", "summaries"),
)


def kind_of(rel: str) -> str:
    """The kind of settings file that a path in a project is, as schema.KINDS names it; "" for another file."""
    for pattern, kind in _KINDS:
        if found := re.fullmatch(pattern, rel):
            return kind or found["kind"]
    return ""


# ---------------------------------------------------------------------- the text
def with_key(text: str, path: Sequence, value: object, block: bool = True) -> str:
    """A settings file's text (plain) with the key at path set to value. block: a mapping that is not there yet is
    written one key to a line, and not between { and }."""
    return _edited(text, tuple(path), value, block)


def without_key(text: str, path: Sequence) -> str:
    """A settings file's text (plain) without the key at path, and without the mappings that this leaves empty. One that
    has a comment of its own stays, as `{}` below that comment."""
    return _edited(text, tuple(path), GONE, True)


def _edited(text: str, path: tuple, value: object, block: bool) -> str:
    if not path:
        raise EditError("say which key to change")
    raw = held(text)
    want = changed(raw, path, value)
    if want == raw and flow(want) == flow(raw):
        return text
    if value is GONE and (kept := _with_a_comment(text, raw, path)):
        out, want = _emptied(text, kept), changed(raw, kept, {})
    else:
        out = _written(_opened(text, path) if value is not GONE and block else text, path, want, block)
    try:
        got = held(out)
    except EditError:
        got = None
    if got != want:
        raise EditError("the edit did not read back as meant; nothing was written")
    return out


def held(text: str) -> dict:
    """What a settings file's text holds; {} for one with comments alone."""
    try:
        raw = load_yaml(text)
    except yaml.YAMLError as exc:
        raise EditError(f"the file does not read as YAML: {_why(exc)}; put it right in the file first") from None
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise EditError("the file is not a mapping of keys to values")
    return raw


def _why(exc: yaml.YAMLError) -> str:
    """What is wrong with a YAML text, and on which line."""
    mark, what = getattr(exc, "problem_mark", None), getattr(exc, "problem", None) or str(exc).splitlines()[0]
    return f"line {mark.line + 1}: {what}" if mark else what


def value_at(raw: object, path: Sequence) -> object:
    """What a file that has read as raw holds at path; GONE where it says nothing."""
    for key in path:
        if isinstance(key, int) and isinstance(raw, list):
            raw = raw[key] if 0 <= key < len(raw) else GONE
        elif isinstance(raw, dict):
            raw = next((v for k, v in raw.items() if str(k) == str(key)), GONE)
        else:
            return GONE
    return raw


def changed(raw: Any, path: tuple, value: object) -> Any:
    """What a file holds, with the key at path set to value, or taken out (GONE) with the mappings it leaves empty."""
    out = _changed(raw, path, value, ())
    return {} if out is GONE else out


def _changed(raw: Any, path: tuple, value: object, above: tuple) -> Any:
    key, rest = path[0], path[1:]
    where = ".".join(map(str, above)) or "the file"
    if isinstance(key, int) and isinstance(raw, list):
        if not 0 <= key < len(raw):
            raise EditError(f"{where} has no item {key + 1}")
        new = _changed(raw[key], rest, value, (*above, key)) if rest else value
        items = [*raw[:key], *([] if new is GONE else [new]), *raw[key + 1 :]]
        return items or GONE
    if raw is not None and not isinstance(raw, dict):
        raise EditError(f"{where} is {flow(raw)}, not a mapping of keys to values; give it whole")
    out = dict(raw or {})
    name = next((k for k in out if str(k) == str(key)), _as_key(key, out))
    new = _changed(out.get(name), rest, value, (*above, key)) if rest else value
    if new is GONE:
        out.pop(name, None)
    else:
        out[name] = new
    return out or GONE


def _as_key(key: object, beside: dict) -> object:
    """How a new key is written among these: a code such as 2 as a whole number, unless one of them is a name."""
    numbers = all(isinstance(k, int) and not isinstance(k, bool) for k in beside)
    return int(str(key)) if numbers and re.fullmatch(r"-?(0|[1-9]\d*)", str(key)) else key


def _with_a_comment(text: str, raw: dict, path: tuple) -> tuple:
    """The outermost mapping that is empty without the key at path and has a comment on a line of its own in it; ()
    for none."""
    left, lines = changed(raw, path, GONE), text.splitlines()
    alone = [n for n, (at, _) in _comments(text).items() if not lines[n][:at].strip()]
    for n in range(1, len(path)):
        if not isinstance(path[n - 1], int) and value_at(left, path[:n]) is GONE:
            first, last = _span(text, path[:n])
            if any(first < line < last for line in alone):
                return path[:n]
    return ()


def _emptied(text: str, path: tuple) -> str:
    """The text with the mapping at path holding nothing, `{}`, and the comments in it left where they are."""
    lines, comments = _lines(text), _comments(text)
    (first, last), (key, _) = _span(text, path), _node(text, path)
    head, own = lines[first][: key.end_mark.column], [n for n in range(first + 1, last) if n in comments]
    tail = f"  {comments[first][1]}" if first in comments else ""
    kept = [lines[n] for n in own if not lines[n][: comments[n][0]].strip()]
    return _join([*lines[:first], f"{head}: {{}}{tail}\n", *kept, *lines[last:]], text)


def _node(text: str, path: tuple) -> tuple[Any, Any]:
    """(the node of the key at path, the node of its value); the key's is None for an item of a list."""
    key: Any = None
    node: Any = compose(text)
    for name in path:
        if isinstance(name, int):
            key, node = None, node.value[name]
        else:
            key, node = next((k, v) for k, v in node.value if k.value == str(name))
    return key, node


def _span(text: str, path: tuple) -> tuple[int, int]:
    """The lines of the key at path, from 0 to before the second, with the comments that stand inside it."""
    first, last = _children(text, path[:-1])[str(path[-1])]
    return first - 1, with_comments(text, first - 1, last)[1]


def _opened(text: str, path: tuple) -> str:
    """The text with a key above path that holds nothing, or `{}`, with nothing after it, for the lines of a block."""
    raw: Any = load_yaml(text)
    if raw == {}:  # the whole file
        node: Any = compose(text)
        above, below = text[: node.start_mark.index], text[node.end_mark.index :].lstrip(" ")
        return above + (below.removeprefix("\n") if above.endswith("\n") or not above else below)
    for n in range(1, len(path)):
        if value_at(raw, path[:n]) in (None, {}):
            key, node = _node(text, path[:n])
            if key is None or key.start_mark.line != node.end_mark.line:
                return text
            return text[: node.start_mark.index].rstrip(" ") + text[node.end_mark.index :]
    return text


def _written(text: str, path: tuple, want: dict, block: bool) -> str:
    """The text, holding want: only the lines that this changes are others. path: where it differs."""
    raw = load_yaml(text)
    if raw is None:  # nothing yet but comments
        return ready_for_a_key(text) + "".join(s for k, v in want.items() for s in _said("", k, v, block))
    for n in range(1, len(path)):  # a key with nothing after it gets a block
        if value_at(raw, path[:n]) is None and value_at(want, path[:n]) not in (None, GONE, {}) and block:
            key, _ = _node(text, path[:n])
            if key is None:
                break
            lines, inner = _lines(text), cast(dict, value_at(want, path[:n]))
            if not lines[key.start_mark.line].endswith("\n"):
                lines[key.start_mark.line] += "\n"
            indent = " " * (key.start_mark.column + 2)
            at = key.start_mark.line + 1
            lines[at:at] = [s for k, v in inner.items() for s in _said(indent, k, v, block)]
            return _join(lines, text)
    item = max((n for n in range(1, len(path)) if isinstance(path[n - 1], int)), default=0)  # the item it is in
    base = path[:item]
    now, new = value_at(raw, base), value_at(want, base)
    if item and (new is GONE or not isinstance(now, dict) or not isinstance(new, dict)):
        base, now, new = (), raw, want
    elif item:
        _, node = _node(text, base)
        if not _is_block(node):  # `- {move: x, link: y}`
            if node.start_mark.line != node.end_mark.line:
                raise EditError(
                    f"write {'.'.join(map(str, base))} on one line, or one key to a line, to change it here"
                )
            return text[: node.start_mark.index] + flow(new) + text[node.end_mark.index :]
    return _rewritten(text, base, cast(dict, now), cast(dict, new), partial(_said, block=block))


def _said(indent: str, key: object, value: object, block: bool = True) -> list[str]:
    """The lines of a new key."""
    return _added(indent, key, value) if block else [f"{indent}{flow(key)}: {flow(value)}\n"]


# ---------------------------------------------------------------------- the comment beside a value
def note_at(text: str, path: Sequence) -> str:
    """The comment at the end of the line of the key at path, without its #; "" for none, or no such key."""
    if not path or value_at(held(text), path) is GONE or isinstance(path[-1], int):
        return ""
    said = _comments(text).get(_span(text, tuple(path))[0], (0, ""))[1]
    return said.lstrip("#").strip()


def with_note(text: str, path: Sequence, note: str) -> str:
    """The text with this comment at the end of the line of the key at path, where the one that it had stood; "" for
    none."""
    words = " ".join(note.split()).lstrip("#").strip()
    if words == note_at(text, path):
        return text
    lines, first = _lines(text), _span(text, tuple(path))[0]
    line, had = lines[first].rstrip("\n"), _comments(text).get(first)
    said = line[: had[0]] if had else f"{line}  "
    lines[first] = (f"{said}# {words}" if words else said.rstrip()) + "\n"
    out = _join(lines, text)
    if held(out) != held(text) or note_at(out, path) != words:
        raise EditError("the comment did not read back as meant; nothing was written")
    return out


# ---------------------------------------------------------------------- what is typed
def typed(text: str, takes: dict, like: object = GONE) -> object:
    """What was typed for a key, as a value that the key takes (takes: its schema): text for one that takes text, and
    else what it reads as in YAML. Digits are a decimal number (012 is 12, not YAML's 10), and nothing takes the key
    out. like: the value that the key has; where it takes anything and has a text such as "05", it gets a text again."""
    words = text.strip()
    if not words:
        return GONE
    if not takes and isinstance(like, str) and not isinstance(typed(like, {}), str):
        return words

    def fits(value: object) -> bool:
        return not schema._problems(value, takes, ())

    if _NUMBER.fullmatch(words) and math.isfinite(number := float(words)):
        whole = int(number) if number.is_integer() else number
        tries = [int(words)] if words.lstrip("+-").isdigit() else [number, whole]
        return next((n for n in tries if fits(n)), words if fits(words) else tries[0])
    try:
        value = load_yaml(words)
    except yaml.YAMLError as exc:
        if takes and fits(words):
            return words
        raise EditError(f"{words!r} does not read as YAML: {_why(exc)}") from None
    if isinstance(value, (int, float)) and not isinstance(value, bool):  # 0x10, 1_000, 1:30
        return words
    return words if takes and fits(words) and ("#" in words or not fits(value)) else value  # YAML passes over # and on


def typed_list(text: str, holds: object = GONE) -> list | None:
    """The list that was typed for a constant without its brackets, as "WALK, BIKE" or "1, 2"; one word or number where
    it is a list already. holds: the constant's value, GONE for a new one. None for anything else, which `typed` reads."""
    words = text.strip()
    if not words or words[0] in "[{" or not (holds is GONE or isinstance(holds, list)):
        return None
    if "," not in words and (holds is GONE or len(words.split()) > 1):
        return None
    if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d*)?", words):
        plain_number = words.replace(",", "")
        raise EditError(f"write {plain_number} without the comma; in a list, put a space after each comma")

    def item(word: str) -> object:
        if _NUMBER.fullmatch(word) and math.isfinite(number := float(word)):
            return int(number) if number.is_integer() else number
        quoted = len(word) > 1 and word[0] == word[-1] and word[0] in "\"'"
        return word[1:-1] if quoted else word

    return [item(word) for x in words.split(",") if (word := x.strip())] or None


def _of_the_page(value: object) -> object:
    """A value from the page, whose JSON has only text for a key: one that YAML reads as a whole number is one."""
    if isinstance(value, dict):
        whole = re.compile(r"-?(0|[1-9]\d*)")
        return {int(k) if whole.fullmatch(k) else k: _of_the_page(v) for k, v in value.items()}
    return [_of_the_page(v) for v in value] if isinstance(value, list) else value


def as_json(value: object) -> object:
    """A value as the page gets it: every key text, and a date too."""
    return None if value is GONE else json.loads(json.dumps(_text_keys(value), default=str))


def _text_keys(value: object) -> object:
    if isinstance(value, dict):
        return {str(k): _text_keys(v) for k, v in value.items()}
    return [_text_keys(v) for v in value] if isinstance(value, list) else value


def schema_at(kind: str, path: Sequence) -> dict:
    """The schema of a key of a file of this kind; {} where it takes anything, or does not know the key."""
    return _schema_at(schema.schema(kind), tuple(path)) or {}


def _schema_at(s: dict, path: tuple) -> dict | None:
    if not path:
        return s
    key, rest = path[0], path[1:]
    for form in s.get("anyOf", [s]):
        if form is not s and "anyOf" in form:
            found = _schema_at(form, path)
        elif isinstance(key, int):
            found = _schema_at(form["items"], rest) if isinstance(form.get("items"), dict) else None
        elif str(key) in (form.get("properties") or {}):
            found = _schema_at(form["properties"][str(key)], rest)
        elif isinstance(form.get("additionalProperties"), dict):
            found = _schema_at(form["additionalProperties"], rest)
        else:
            found = None
        if found is not None:
            return found
    return None


# ---------------------------------------------------------------------- a row of the page
def control_of(takes: dict) -> dict:
    """What the page draws for a key, by what its schema takes: a switch for yes or no, buttons for one of a few, a
    list for one of more, a box for a number, a text or names, and a box of YAML for any other shape."""
    forms = [f for f in takes.get("anyOf", [takes]) if f.get("type") != "null"]
    if len(forms) != 1:
        return {"kind": "yaml"}
    form = forms[0]
    if "enum" in form:
        choices = [[v, plain_name(str(v))] for v in form["enum"] if v is not None]
        return {"kind": "buttons" if len(choices) <= 4 else "list", "choices": choices}
    types = form.get("type")
    types = [t for t in ([types] if isinstance(types, str) else types or ()) if t != "null"]
    if types == ["boolean"]:
        return {"kind": "switch", "on": "Yes", "off": "No"}
    if types in (["integer"], ["number"]):
        low = {"min": form["minimum"]} if "minimum" in form else {}
        return {"kind": "number", "whole": types == ["integer"], **low}
    if types == ["array"] and form.get("items", {}).get("type") == "string":
        return {"kind": "names"}
    return {"kind": "text"} if types and not {"array", "object"} & set(types) else {"kind": "yaml"}


def text_of(value: object) -> str:
    """What a box says of a value: 10 for 10.0, and nothing where there is none."""
    if value is GONE or value is None or isinstance(value, str):
        return value if isinstance(value, str) else ""
    return flow(int(value) if isinstance(value, float) and value.is_integer() and abs(value) < 1e15 else value)


def row_of(
    file: str, path: Sequence, takes: dict, *, written: object, below: object = GONE, source: str = "", **more
) -> dict:
    """One setting as the page shows it. takes: the schema of its key. written: what the file says, below: what holds
    without that, from `source`; GONE where they say nothing. more: what the page of the setting says better."""
    key, there = ".".join(map(str, path)), written is not GONE
    here, value = kind_of(file) == "local", written if there else below
    return {
        "file": file,
        "path": list(path),
        "name": takes.get("title") or key,
        "key": key,
        "says": takes.get("description", ""),
        "control": control_of(takes),
        "value": as_json(value),
        "text": text_of(value),
        "written": there,
        "below": as_json(below),
        "here": here,  # for this computer only
        "from": ("this computer" if here else "this project") if there else source or "standard value",
        "note": "",
        "warn": "",
        **more,
    }


# ---------------------------------------------------------------------- in the project
def set_key(ws: "Workspace", _step: str, file: str, args: dict) -> dict:
    """One key of a settings file of the project set to a value: {file, path, value, was, note}. A value that is text is
    what was typed; "" and null take the key out, any other is the value itself. A constant that is as the projects below
    have it goes too. was: what the page showed for the key in this file (null: nothing); the edit is refused when the
    file says something else by now. note: the comment beside the value; without a value, only that changes. The answer
    has the value that the file now holds."""
    with ws._at_once():
        return _set_key(ws, file, args)


def _set_key(ws: "Workspace", file: str, args: dict) -> dict:
    from .data_page import as_mapping
    from .settings_changed import parents

    path = tuple(k if isinstance(k, int) else str(k) for k in args.get("path") or ())
    kind, given, loaded = kind_of(file), args.get("value"), ws.state().loaded
    if not kind:
        raise EditError(f"{file or 'nothing'} is no settings file of the project")
    below = loaded.below() if kind == "project" and loaded is not None else {}
    if isinstance(given, str):
        holds = value_at({"options": loaded.decl.options}, path) if loaded is not None else GONE
        items = None
        if kind == "constants" and len(path) == 1:
            now = loaded.decl.constants.values.get(str(path[0]), GONE) if loaded is not None else GONE
            items = typed_list(given, now)
        value = typed(given, schema_at(kind, path), holds) if items is None else items
    else:
        value = GONE if given is None else _of_the_page(given)
    if kind == "constants" and value is not GONE and loaded is not None:
        value = GONE if value_at(parents(loaded), path) == value else value

    def edit(text: str) -> str:
        text = as_mapping(text, path) if kind in ("project", "scenario") else text
        now = value_at(held(text), path)
        if "was" in args and as_json(now) != as_json(args["was"]):
            said = ["" if x is None else flow(x) for x in (as_json(now), args["was"], as_json(value))]
            still_shown(".".join(map(str, path)), *said)
        if "value" not in args and now is GONE:
            raise EditError(f"{'.'.join(map(str, path))} is not in {file}; give it a value first")
        if "value" in args and is_whole(below, path):
            return _with_whole(text, path, value, below[path[0]])
        out = with_key(text, path, value) if value is not GONE else text
        if value is not GONE or "value" not in args:
            return with_note(out, path, str(args["note"])) if args.get("note") is not None else out
        out = without_key(text, path)
        if kind == "scenario" and not held(out):  # an empty file is no scenario, one that changes nothing is
            out = with_key(out, (path[0] if len(path) > 1 else "constants",), {})
        return out

    change = change_of(ws, file, edit)
    now = value_at(held(plain(change.after or "")), path)
    return {**write(ws, [change], args.get("page")), "value": as_json(now)}


def is_whole(below: dict, path: Sequence) -> bool:
    """Whether a key stands in a mapping of project.yaml that replaces its parent's whole (core.settings.extends), where
    the parent, whose project.yaml reads as below, has one."""
    return len(path) > 1 and path[0] in REPLACED and isinstance(below.get(path[0]), dict)


def _with_whole(text: str, path: tuple, value: object, theirs: dict) -> str:
    """project.yaml with a key of such a mapping set or taken out: the mapping holds what the parent's says of the other
    keys too, and it goes once it says the same."""
    raw = held(text)
    new = changed(raw.get(path[0], theirs), path[1:], value)
    return without_key(text, path[:1]) if new == theirs else with_key(text, path[:1], new)


def set_text(ws: "Workspace", _step: str, file: str, args: dict) -> dict:
    """A whole file of the project: {file, text, was}. text: null takes the file away. was: the text that the page had
    of it (null: it is new); the edit is refused when the file is another by now."""
    text = args.get("text")
    with ws._at_once():
        path = file_in(ws, file)
        before = read(path) if path.exists() else None
        if "was" in args:
            was = args["was"]
            if was is None and before is not None:
                raise EditError(f"the project has {file} already; pick another name")
            if was is not None and (before is None or _ended(plain(before)) != _ended(plain(str(was)))):
                gone = "taken away" if before is None else "changed"
                raise EditError(f"{file} was {gone} while you wrote; nothing was written. Open it again")
        if text is None and before is None:
            raise EditError(f"the project has no {file}")
        after = None if text is None else as_was(before or "", _ended(plain(str(text))))
        made = Change(path, before, after)
        try:
            if before is None or after is None or is_yaml(path, before):
                return write(ws, [made], args.get("page"), whole=True)
            # a file that reads no more is mended as by hand: nothing in it is there to compare with, or to go back to
            _fits_its_kind(ws, made)
            write_file(path, after)
            return {"changes": ws.changes()}
        except EditError as exc:
            raise EditError(_with_line(str(exc), after)) from None


def _with_line(why: str, text: str | None) -> str:
    """What is wrong with a file's text, and at which of its lines, when that is not said and a key of it is named."""
    said = why.partition("nothing was written: ")
    at = None if text is None or re.search(r"\bline \d|:\d+: ", why) else locate(said[2] or why, key_lines(plain(text)))
    return f"{said[0]}{said[1]}line {at[1]}: {said[2]}" if at and said[2] else f"line {at[1]}: {why}" if at else why


def _ended(text: str) -> str:
    return text if not text or text.endswith("\n") else text + "\n"


def file_in(ws: "Workspace", rel: str) -> Path:
    """The path of a file of the project's own that the app may write, by its path in the project."""
    path = Path(os.path.normpath(ws.root / rel))
    parts = path.relative_to(ws.root).parts if path.is_relative_to(ws.root) else ()
    if not parts or parts[0] in SKIP or any(part.startswith(".") for part in parts) or path.suffix not in TEXTS:
        raise EditError(f"{rel or 'nothing'} is no settings file of the project")
    return path


def change_of(ws: "Workspace", rel: str, edit: Callable[[str], str]) -> Change:
    """The change of a file of the project that `edit` makes to its plain text, which is "" for one that is not there. A
    file that the app made and that ends up with nothing in it goes."""
    path = file_in(ws, rel)
    if not path.exists():
        return Change(path, None, edit("") or None)
    made = change(path, edit)
    if ws.session.made(path) and made.after is not None and not made.after.strip():
        return Change(path, made.before, None)
    return made


def write(ws: "Workspace", changes: Sequence[Change], page: object = None, whole: bool = False) -> dict:
    """Write these changes of settings files, all of them or none, and answer with every change so far. Refused: a file
    that breaks the schema of its kind where it did not before, and one that the project, or its own reader, does not
    load with. page: a page of settings to answer with too, as it now reads. whole: the files were written as text, so
    a refusal keeps the line that the load says."""
    from .settings_pages import page as page_of

    changes = [c for c in changes if c.before != c.after]
    with ws._at_once():
        for c in changes:
            _fits_its_kind(ws, c)
        if changes:
            ws._write_if_it_loads(list(changes), ws.session.write, _reads_too(ws, changes), whole)
        out: dict = {"changes": ws.changes()}
        if page:
            out["page"] = page_of(ws, str(page))
        return out


def _fits_its_kind(ws: "Workspace", c: Change) -> None:
    """Refuse a change that breaks the schema of the file's kind in a way that the file did not before."""
    if c.after is None:
        return
    if c.path.suffix != ".yaml":
        _fits_its_header(ws, c)
        return
    kind = kind_of(c.path.relative_to(ws.root).as_posix()) or _model(ws, c.path)
    try:
        now = load_yaml(plain(c.after))
    except yaml.YAMLError as exc:
        raise EditError(f"{ws._shown(c.path)} would not read as YAML: {_why(exc)}") from None
    if not kind:
        return
    try:
        old = schema.problems(load_yaml(plain(c.before or "")), kind)
    except yaml.YAMLError:
        old = []
    new = [p for p in schema.problems(now, kind) if p not in old]
    if new:
        raise EditError(new[0])


def _model(ws: "Workspace", path: Path) -> str:
    """The kind of a file that a model of the run reads; "" for another file."""
    loaded = ws._current().loaded
    if loaded is None:
        return ""
    of = (loaded.ids[step] for step in loaded.files(ws).get(path, []) if step in loaded.ids)
    steps = (loaded.declarations.packages[package].steps[index] for package, index in of)
    return "model" if any(loaded.kind(step) == "model" for step in steps) else ""


def _fits_its_header(ws: "Workspace", c: Change) -> None:
    """Refuse a CSV with a row of more cells than its header has, which nothing reads, where it had none before."""
    if _too_long(plain(c.before or "")) is None and (found := _too_long(plain(c.after or ""))) is not None:
        line, cells, header = found
        raise EditError(f"line {line} of {ws._shown(c.path)} has {cells} cells, and its header has {header}")


def _too_long(text: str) -> tuple[int, int, int] | None:
    """(line, its cells, those of the header) of the first row of a CSV with more cells than the header."""
    lines = text.split("\n")
    top = header_at(lines)
    if '"' in text or top == len(lines):  # a cell between quotes may hold a comma, or run over lines
        return None
    header = lines[top].count(",") + 1
    rows = ((n, s.count(",") + 1) for n, s in enumerate(lines, 1) if not s.lstrip().startswith("#"))
    return next(((n, cells, header) for n, cells in rows if cells > header), None)


# ---------------------------------------------------------------------- what the project's load does not read
def _scenario(ws: "Workspace", path: Path) -> None:
    """Read a scenario as a run of it would."""
    from ..core.settings.project_settings import ProjectDecl

    ProjectDecl.load(ws.root, flow=ws.flow, scenario=path.stem).declarations()


def _sample(_ws: "Workspace", path: Path) -> None:
    """Read `sample:`, which is a problem of check's and no error of the load; a file of ids is read when a run starts."""
    from ..core.world.run_tables import parse_sample

    which = held(plain(read(path))).get("sample")
    if not (isinstance(which, str) and which.endswith((".csv", ".parquet"))):
        parse_sample(which, "sample")


def _calibration(ws: "Workspace", path: Path) -> None:
    from .calibration_edit import KIND

    _reads(KIND.reads(ws, ws._loaded(), path.parent.name))


def _estimation(ws: "Workspace", path: Path) -> None:
    from .estimation_edit import KIND

    _reads(KIND.reads(ws, ws._loaded(), path.parent.name))


def _validation(ws: "Workspace", path: Path) -> None:
    from .validation_edit import _against

    _reads(next(iter(_against(ws)), None))


def _reads(why: str | None) -> None:
    if why is not None:
        raise SpecError(why)


def _study(ws: "Workspace", path: Path) -> None:
    """Read a study, and find what each of its entries stands for in the project and in its scenarios."""
    from .study_cells import check

    check(ws, path.stem)


# a kind -> what raises where a file of it does not read
READERS: dict[str, Callable[["Workspace", Path], None]] = {
    "scenario": _scenario,
    "project": _sample,
    "local": _sample,
    "calibration": _calibration,
    "estimation": _estimation,
    "study": _study,
    "validation": _validation,
}


def _reads_too(ws: "Workspace", changes: Sequence[Change]) -> Callable[[], None]:
    """What raises, once these changes are written, when a file that the project's load does not read reads no more. One
    that did not read before may be mended bit by bit."""
    read_before = {}
    for c in changes:
        reader = READERS.get(kind_of(c.path.relative_to(ws.root).as_posix()))
        if reader is not None and c.after is not None:
            read_before[c.path] = (reader, c.before is None or _why_not(ws, reader, c.path) == "")

    def check() -> None:
        for path, (reader, fine) in read_before.items():
            why = _why_not(ws, reader, path) if fine else ""
            if why:
                raise NotRead(why)

    return check


def _why_not(ws: "Workspace", reader: Callable[["Workspace", Path], None], path: Path) -> str:
    """Why a file does not read; "" when it does."""
    from .project_view import shorter

    try:
        reader(ws, path)
    except (ChoicegraphError, yaml.YAMLError, OSError, KeyError, ValueError, TypeError) as exc:
        return shorter(str(exc), ws.root) or type(exc).__name__
    return ""
