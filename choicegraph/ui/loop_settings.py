"""The settings of a loop in project.yaml's `run:`: its most passes (`max_iterations`), when it stops before them
(`until: {demand_change}`), which the page shows in percent, how many versions of the skims it keeps (`keep_versions`)
and what it is for (`description`). Its place and its steps are arrange.py's.

An edit replaces the value where it stands, so every other line and comment stays. A key is added under
`max_iterations:` when the loop has none. Left blank, `until:` stays with nothing in it, its comments kept, and another
key that the app added goes again. A project that
takes `run:` from one it extends gets that block copied to its own project.yaml with the new number, since a project's
`run:` replaces its parent's whole; the copy goes again once it says what the parent's says.

A change is a number that differs from the parent's loop of the same name, or, in a project whose parents have no such
loop, from what project.yaml held before the app wrote it (as `change_history.py` compares any file).
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NamedTuple

import yaml

from .._yaml import compose, load_yaml
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import Change, EditError, change
from ..core.editing.step_edits import _children, flow, ready_for_a_key, with_comments
from ..core.packages.run_order import DEFAULT_FLOW, LoopDecl, LoopEntry, parse_flows
from ..errors import SpecError

if TYPE_CHECKING:
    from .project_view import Workspace, _Loaded

PROJECT = "project.yaml"
PASSES, UNDER, KEPT, SAYS = "max_iterations", "demand_change", "keep_versions", "description"
NAMES = {PASSES: "most passes", UNDER: "stop once demand moves under", KEPT: "versions of the skims kept", SAYS: "what the loop is for"}  # fmt: skip
STANDARD: dict[str, Any] = {KEPT: 2, SAYS: ""}  # what holds for a loop that does not write the key
ALL = "all"
GROUP = "loop:"  # what the list of changes files a loop's numbers under: loop:<name>, beside the steps' ids

Limits = dict[tuple[str, str], dict[str, Any]]  # (flow, loop) -> each key of NAMES: what holds


class Parent(NamedTuple):
    """The nearest project that this one extends and that writes `run:`."""

    label: str
    text: str
    limits: Limits


def settings_of(loop: LoopDecl) -> dict[str, Any]:
    return {
        PASSES: loop.max_iterations,
        UNDER: loop.demand_change,
        KEPT: ALL if loop.keep_versions is None else loop.keep_versions,
        SAYS: " ".join(loop.description.split()),
    }


def limits_of(flows: dict) -> Limits:
    return {
        (name, e.settings.name): settings_of(e.settings)
        for name, entries in flows.items()
        for e in entries
        if isinstance(e, LoopEntry)
    }


def _limits(text: str) -> Limits | None:
    """The limits that a project.yaml's text says; None when it writes no run:."""
    raw = load_yaml(plain(text)) or {}
    return limits_of(parse_flows(raw["run"])) if isinstance(raw, dict) and "run" in raw else None


def parent_of(loaded: "_Loaded") -> Parent | None:
    for layer in loaded.decl.chain[1:]:
        text = plain(read(layer.folder / PROJECT))
        limits = _limits(text)
        if limits is not None:
            return Parent(layer.label, text, limits)
    return None


def inherited(ws: "Workspace", loaded: "_Loaded") -> str | None:
    """The project whose `run:` this one runs, when it writes none itself."""
    parent = parent_of(loaded)
    return parent.label if parent and _limits(read(ws.root / PROJECT)) is None else None


def shown(value: Any, key: str) -> str:
    """A setting as its box on the page holds it: as it is, and a share of demand in percent."""
    if value is None:
        return ""
    return f"{value * 100:.10g}" if key == UNDER else str(value)


def said(value: Any, key: str) -> str:
    """A setting as the list of changes says it."""
    if value is None:
        return "off"
    return shown(value, key) + ("%" if key == UNDER else "") or "nothing"


def typed(text: str, key: str) -> Any:
    """What was typed into a box, as project.yaml holds it: None to stop at no share of demand."""
    text = text.strip()
    if key == PASSES:
        if not (text.isascii() and text.isdigit() and int(text) >= 1):
            raise EditError(f"the most passes is a whole number of 1 or more, not {text or 'blank'}")
        return int(text)
    if key == SAYS:
        return " ".join(text.split())
    if key == KEPT:
        if text in ("", ALL):
            return text or STANDARD[KEPT]
        if not (text.isascii() and text.isdigit() and int(text) >= 1):
            raise EditError(f"how many versions to keep is a whole number of 1 or more, or all, not {text}")
        return int(text)
    text = text.removesuffix("%").strip()
    if not text:
        return None
    try:
        percent = float(text)
    except ValueError:
        percent = math.nan
    if not (math.isfinite(percent) and percent > 0):
        raise EditError(f"a share of demand is a number above 0, such as 1 for 1%, not {text}; blank runs every pass")
    return float(f"{percent / 100:.12g}")


# ---------------------------------------------------------------------- the text
def _value(node: Any, key: str) -> Any:
    """The node of a key of a mapping node, or None."""
    if not isinstance(node, yaml.MappingNode):
        return None
    return next((v for k, v in node.value if k.value == key), None)


def _loop_of(raw: dict, flow_name: str, name: str) -> tuple[tuple, dict]:
    """Where the loop's mapping is in a project.yaml that has read as raw, and the mapping."""
    run = raw["run"]
    path: tuple = ("run",)
    if isinstance(run, dict):
        run, path = run.get(flow_name), (*path, flow_name)
    elif flow_name != DEFAULT_FLOW:
        run = None
    for i, item in enumerate(run or []):
        if isinstance(item, dict) and isinstance(item.get("loop"), dict) and item["loop"].get("name") == name:
            return (*path, i, "loop"), item["loop"]
    raise EditError(f"run: has no loop {name} any more; the page has been read again")


def _node(text: str, path: tuple) -> Any:
    node: Any = compose(text)
    for key in path:
        node = node.value[key] if isinstance(key, int) else _value(node, key)
    return node


def _put(text: str, start: int, end: int, new: str) -> str:
    return text[:start] + new + text[end:]


def _added_under(text: str, loop: Any, name: str, value: Any) -> str:
    """The text with a key of the loop written after its `max_iterations:`."""
    key, passes = next((k, v) for k, v in loop.value if k.value == PASSES)
    entry = f"{name}: {flow(value)}"
    if loop.flow_style:
        return _put(text, passes.end_mark.index, passes.end_mark.index, f", {entry}")
    lines = (text if text.endswith("\n") else text + "\n").splitlines(keepends=True)
    lines.insert(passes.end_mark.line + 1, " " * key.start_mark.column + entry + "\n")
    return "".join(lines)


def _emptied(text: str, loop: Any) -> str:
    """The text with the loop's `until:` saying nothing, `{}`, so that a comment on its line stays where it is."""
    key, value = next((k, v) for k, v in loop.value if k.value == "until")
    if value.flow_style:
        return _put(text, value.start_mark.index, value.end_mark.index, "{}")
    lines = text.splitlines(keepends=True)
    first, last = key.start_mark.line, value.value[-1][1].end_mark.line
    said = [s.split("#", 1)[1].rstrip() for s in lines[first : last + 1] if "#" in s]
    head = lines[first][: key.end_mark.column]
    lines[first : last + 1] = [f"{head}: {{}}" + "".join(f"  #{c}" for c in said[:1]) + "\n"] + [
        f"{' ' * key.start_mark.column}#{c}\n" for c in said[1:]
    ]
    return "".join(lines)


def _without(text: str, flow_name: str, name: str, written: str) -> str:
    """The text without a key of the loop that the app added: for taking that back."""
    loop = _node(text, _loop_of(load_yaml(text), flow_name, name)[0])
    key, value = next((k, v) for k, v in loop.value if k.value == written)
    start, stop = key.start_mark.index, value.end_mark.index
    if loop.flow_style:
        before = text[:start].rstrip()
        if before.endswith(","):
            return _put(text, len(before) - 1, stop, "")
        return _put(text, start, stop + len(text[stop:]) - len(text[stop:].lstrip(", ")), "")
    lines = text.splitlines(keepends=True)
    line = lines[key.start_mark.line]
    comment = line[line.index("#") :] if "#" in line else ""
    lines[key.start_mark.line] = " " * key.start_mark.column + comment if comment else ""
    return "".join(lines)


def set_limit(text: str, flow_name: str, name: str, key: str, value: Any) -> str:
    """project.yaml's text with one setting of a loop set (None: no share of demand stops it), and every other line as
    it was."""
    raw = load_yaml(text)
    path, body = _loop_of(raw, flow_name, name)
    held = (body.get("until") or {}).get(UNDER) if key == UNDER else body.get(key, STANDARD.get(key))
    if held == value:
        return text
    want = copy.deepcopy(raw)
    mine = _loop_of(want, flow_name, name)[1]
    loop = _node(text, path)
    if key != UNDER:
        mine[key] = value
        node = _value(loop, key)
        if node is None:
            out = _added_under(text, loop, key, value)
        elif getattr(node, "style", None) in ("|", ">"):  # a text of several lines
            out = _put(text, node.start_mark.index, node.end_mark.index, flow(value) + "\n")
        else:
            out = _put(text, node.start_mark.index, node.end_mark.index, flow(value))
    elif value is None:
        mine["until"] = {}
        out = _emptied(text, loop)
    else:
        mine["until"] = {UNDER: value}
        until = _value(loop, "until")
        node = _value(until, UNDER)
        if node is not None:
            out = _put(text, node.start_mark.index, node.end_mark.index, flow(value))
        elif isinstance(until, yaml.MappingNode):  # `until: {}`
            out = _put(text, until.start_mark.index, until.end_mark.index, flow({UNDER: value}))
        elif until is not None:  # `until:` with nothing after it
            colon = text.index(":", next(k for k, _ in loop.value if k.value == "until").end_mark.index) + 1
            out = _put(text, colon, colon, " " + flow({UNDER: value}))
        else:
            out = _added_under(text, loop, "until", {UNDER: value})
    try:
        got = load_yaml(out)
    except yaml.YAMLError:
        got = None
    if got != want:  # such as a number that an alias writes elsewhere
        raise EditError("the edit did not read back as meant; write the number in project.yaml by hand")
    return out


def with_run(text: str, parent: Parent) -> str:
    """project.yaml's text with the parent's `run:` block at its end, comments and all."""
    first, last = _children(parent.text, ())["run"]
    above, below = with_comments(parent.text, first - 1, last)
    block = "".join(parent.text.splitlines(keepends=True)[above:below])
    return ready_for_a_key(text) + block + ("" if block.endswith("\n") else "\n")


def _says_same(a: str, b: str) -> bool:
    return parse_flows(load_yaml(a)["run"]) == parse_flows(load_yaml(b)["run"])


def without_needless_run(
    text: str, original: str, parent: Parent | None, same: Callable[[str, str], bool] = _says_same
) -> str:
    """The text without a `run:` that the app copied from the parent and that says what the parent's says again. same:
    whether two texts' do."""
    if parent is None or _limits(original) is not None or _limits(text) is None:
        return text
    if not same(text, parent.text):
        return text
    first, last = _children(text, ())["run"]
    above, below = with_comments(text, first - 1, last)
    lines = text.splitlines(keepends=True)
    kept = lines[:above] + lines[below:]
    while below == len(lines) and kept and not kept[-1].strip():  # it stood last: the blank line above it too
        kept.pop()
    out, had = "".join(kept), plain(original)
    return had if out.rstrip("\n") == had.rstrip("\n") else out


def edited(
    ws: "Workspace", loaded: "_Loaded", name: str, key: str, value: str, was: str | None, flow_name: str | None = None
) -> Change:
    """The change of project.yaml that sets a limit of a loop of a flow (None: the one the app shows). was: what the box held when
    the new value was typed, as the file has it or as someone typed it (0.5 %), refused when the file says something else by
    now."""
    if key not in NAMES:
        raise EditError(f"a loop has no limit {key}")
    new = typed(value, key)
    flow_name, parent = flow_name or loaded.graph.flow, parent_of(loaded)
    held = limits_of(loaded.decl.flows).get((flow_name, name))
    if held is None:
        raise EditError(f"run: has no loop {name} any more; the page has been read again")
    now = shown(held[key], key)
    if was is not None and was != now and shown(typed(was, key), key) != now:
        raise EditError(
            f"the loop's {NAMES[key]} was changed in the file while you typed: it is {now or 'blank'} now. "
            f"{value.strip() or 'The blank'} was not written; type it again to replace it"
        )
    path = ws.root / PROJECT
    original = ws.session.original(path)
    before = original if original is not None else read(path)

    def edit(text: str) -> str:
        if _limits(text) is None:
            if parent is None:
                raise EditError("project.yaml has no run: to change")
            if held[key] == new:
                return text
            text = with_run(text, parent)
        text = _settled(set_limit(text, flow_name, name, key, new), before, parent, flow_name, name, key)
        return without_needless_run(text, before, parent)

    return change(path, edit)


# ---------------------------------------------------------------------- the list of changes
class Changed(NamedTuple):
    flow: str
    loop: str
    key: str
    was: Any  # what it is compared with
    now: Any
    held: Any  # what it was when the app started
    here: bool  # the app has made it since
    older: bool  # it differed already


def changed(ws: "Workspace", loaded: "_Loaded") -> list[Changed]:
    path = ws.root / PROJECT
    parent = parent_of(loaded)
    theirs = parent.limits if parent else {}
    text = read(path)
    original, mine = ws.session.original(path), ws.session.mine(path)

    def said_by(source: str | None) -> Limits:
        found = _limits(source if source is not None else text)
        return theirs if found is None else found

    try:
        then, apps = said_by(original), said_by(mine)
    except (yaml.YAMLError, SpecError):  # being edited by hand
        return []
    out = []
    for (flow_name, name), now in limits_of(loaded.decl.flows).items():
        at = (flow_name, name)
        base = (ws.from_starter(loaded) and theirs.get(at)) or then.get(at) or theirs.get(at)
        if base is None:
            continue
        for key in NAMES:
            if now[key] == base[key]:
                continue
            held = then.get(at, base)[key]
            here = apps.get(at, base)[key] != held and apps.get(at, base)[key] == now[key]
            older = not here or held != base[key]
            out.append(Changed(flow_name, name, key, base[key], now[key], held, here, older))
    return out


def _writes(before: str, parent: Parent | None, flow_name: str, name: str, key: str) -> bool:
    """Whether the loop had the key before the app wrote: in project.yaml, or in the parent's."""
    text = plain(before)
    if _limits(text) is None:
        if parent is None:
            return False
        text = parent.text
    try:
        return key in _loop_of(load_yaml(text), flow_name, name)[1]
    except EditError:  # a loop that the app made
        return False


def _settled(text: str, before: str, parent: Parent | None, flow_name: str, name: str, key: str) -> str:
    """The text without a key that the app added and that says no more than its absence does."""
    body = _loop_of(load_yaml(text), flow_name, name)[1]
    if key not in STANDARD or body.get(key) != STANDARD[key] or _writes(before, parent, flow_name, name, key):
        return text
    return _without(text, flow_name, name, key)


def take_back(ws: "Workspace", loaded: "_Loaded", text: str, items: list, made_here: bool) -> str:
    """project.yaml's text (plain) with these changes of the list taken back (change_history.Item, of kind loop)."""
    found = {(c.flow, c.loop, c.key): c for c in changed(ws, loaded)}
    path, parent = ws.root / PROJECT, parent_of(loaded)
    original = ws.session.original(path)
    before = original if original is not None else read(path)
    for item in items:
        flow_name, name, key = item.of.split("\0")
        c = found.get((flow_name, name, key))
        if c is None:
            raise EditError("the change is not there any more; the list has been read again")
        value = c.held if made_here else c.was
        text = set_limit(text, flow_name, name, key, value)
        if value is None and not _writes(before, parent, flow_name, name, "until"):
            text = _without(text, flow_name, name, "until")
        text = _settled(text, before, parent, flow_name, name, key)
    return without_needless_run(text, before, parent)
