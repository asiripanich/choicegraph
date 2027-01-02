"""Entries of a list in a settings file: put one in, take one out, and leave every other line as it is.

    parameters:
      - rows: {tour_mode: "asc[*/bus]"}     # an entry is a mapping, one key to a line, or a plain name
        group: alt

The path to a list is its keys, and whole numbers for items of the lists on the way: ("run", 1, "loop", "steps"). A
list that is not there is made, as a block. The comments right above an entry go with it. Like every edit, it is read
back: the file must load as just what the edit meant.
"""

from __future__ import annotations

import copy
from typing import Any

import yaml

from .._yaml import compose, load_yaml
from ..core.editing.spec_edits import EditError
from ..core.editing.step_edits import (
    _children,
    _indent,
    _join,
    _lines,
    _rewritten,
    flow,
    ready_for_a_key,
    with_comments,
)

Path = tuple[str | int, ...]


def with_entry(text: str, path: Path, entry: object, at: int | None = None) -> str:
    """The text with an entry put into the list at `path`, before entry `at` (None: after the last)."""
    raw, held = _list_at(text, path)
    at = len(held) if at is None else at
    if not 0 <= at <= len(held):
        raise EditError(f"{_said(path)} has no entry {at + 1}")
    want = [*held[:at], entry, *held[at:]]
    node = _node(text, path)
    if isinstance(node, yaml.SequenceNode) and not node.flow_style and node.value:
        lines, spans = _lines(text), _spans(text, node)
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        first = with_comments(text, *spans[at])[0] if at < len(held) else with_comments(text, *spans[-1])[1]
        indent = " " * node.start_mark.column
        out = _join(lines[:first] + _block(indent, entry) + lines[first:], text)
    elif not held:
        out = _made(text, raw, path, entry)
    else:
        out = _whole(text, path, held, want)
    return _checked(out, raw, path, want)


def with_entries(text: str, key: str, entries: list) -> str:
    """The text with these entries put in after the last of a key of the file, at once where the file does not have the key."""
    raw, _ = _list_at(text, (key,))
    if key in raw or not entries:
        for entry in entries:
            text = with_entry(text, (key,), entry)
        return text
    out = ready_for_a_key(text) + "".join([f"{key}:\n", *(line for e in entries for line in _block("  ", e))])
    return _checked(out, raw, (key,), entries)


def without_entry(text: str, path: Path, index: int) -> str:
    """The text without entry `index` of the list at `path`. The key goes with its last entry."""
    raw, held = _list_at(text, path)
    if not 0 <= index < len(held):
        raise EditError(f"{_said(path)} has no entry {index + 1}")
    want = [*held[:index], *held[index + 1 :]]
    node = _node(text, path)
    if want and isinstance(node, yaml.SequenceNode) and not node.flow_style:
        lines = _lines(text)
        first, last = with_comments(text, *_spans(text, node)[index])
        out = _join(lines[:first] + lines[last:], text)
    else:
        out = _whole(text, path, held, want)
    return _checked(out, raw, path, want)


# ---------------------------------------------------------------------- where things are
def _said(path: Path) -> str:
    return ".".join(map(str, path)) or "the file"


def _at(raw: Any, path: Path) -> Any:
    for key in path:
        if isinstance(raw, list) and isinstance(key, int) and key < len(raw):
            raw = raw[key]
        elif isinstance(raw, dict):
            raw = next((v for k, v in raw.items() if str(k) == str(key)), None)
        else:
            return None
    return raw


def _list_at(text: str, path: Path) -> tuple[Any, list]:
    """What the file holds, and the list at `path`: none is an empty one, and one entry by itself is a list of it."""
    try:
        raw = load_yaml(text) or {}
    except yaml.YAMLError as exc:
        raise EditError(f"the file does not read as YAML: {str(exc).splitlines()[0]}") from None
    held = _at(raw, path)
    if path and not isinstance(_at(raw, path[:-1]), dict):
        raise EditError(f"the file has no {_said(path[:-1])} to hold {path[-1]}")
    return raw, [] if held is None else held if isinstance(held, list) else [held]


def _node(text: str, path: Path) -> Any:
    node: Any = compose(text)
    for key in path:
        if isinstance(node, yaml.SequenceNode) and isinstance(key, int):
            node = node.value[key]
        elif isinstance(node, yaml.MappingNode):
            node = next((v for k, v in node.value if str(k.value) == str(key)), None)
        else:
            return None
    return node


def _spans(text: str, node: Any) -> list[tuple[int, int]]:
    """The lines of each entry of a list written as a block, from 0 and to before the second number, less the blank lines and
    the comments after it."""
    lines, column = text.splitlines(), node.start_mark.column
    starts = []
    for item in node.value:
        line = item.start_mark.line
        while not lines[line][column:].startswith("-"):  # what an entry says may start under its dash
            line -= 1
        starts.append(line)
    inside = [n for n in range(starts[-1] + 1, len(lines)) if lines[n].strip() and not _comment(lines[n])]
    end = next((n for n in inside if len(_indent(lines[n])) <= column), len(lines))
    out = []
    for first, last in zip(starts, [*starts[1:], end], strict=True):
        while last > first + 1 and (not lines[last - 1].strip() or _comment(lines[last - 1])):
            last -= 1
        out.append((first, last))
    return out


def _comment(line: str) -> bool:
    return line.lstrip().startswith("#")


# ---------------------------------------------------------------------- the lines
def _block(indent: str, entry: object) -> list[str]:
    if not isinstance(entry, dict) or not entry:
        return [f"{indent}- {flow(entry)}\n"]
    return [f"{indent}{'  ' if n else '- '}{flow(k)}: {flow(v)}\n" for n, (k, v) in enumerate(entry.items())]


def _made(text: str, raw: Any, path: Path, entry: object) -> str:
    """The text with a list of this one entry, at the end of the mapping it is in, or in the place of an empty one."""
    above, key = path[:-1], str(path[-1])
    parent = _node(text, above)
    if above and (parent is None or parent.flow_style):
        return _whole(text, path, [], [entry])
    kids = _children(text, above) if parent is not None else {}
    lines = _lines(text)
    if key in kids:
        first, last = kids[key]
        indent = _indent(lines[first - 1])
        lines[first - 1 : last] = [f"{indent}{key}:\n", *_block(indent + "  ", entry)]
        return _join(lines, text)
    if not above:
        return ready_for_a_key(text) + "".join([f"{key}:\n", *_block("  ", entry)])
    indent, end = " " * parent.start_mark.column, max(last for _, last in kids.values())
    if not lines[end - 1].endswith("\n"):
        lines[end - 1] += "\n"
    lines[end:end] = [f"{indent}{key}:\n", *_block(indent + "  ", entry)]
    return _join(lines, text)


def _whole(text: str, path: Path, held: list, want: list) -> str:
    """The text with the list written again on one line, or its key taken out where it is empty."""
    raw = load_yaml(text) or {}
    parent = _at(raw, path[:-1])
    key = next((k for k in parent if str(k) == str(path[-1])), path[-1])
    new = {**parent, key: want} if want else {k: v for k, v in parent.items() if k != key}
    return _rewritten(text, path[:-1], parent, new)


def _checked(out: str, raw: Any, path: Path, want: list) -> str:
    expect = copy.deepcopy(raw)
    parent = _at(expect, path[:-1])
    key = next((k for k in parent if str(k) == str(path[-1])), path[-1])
    if want:
        parent[key] = want
    else:
        parent.pop(key, None)
    try:
        got = load_yaml(out) or {}
    except yaml.YAMLError:
        got = None
    if got != expect:
        raise EditError("the edit did not read back as meant; nothing was written")
    return out
