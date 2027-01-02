"""The edits the app makes to a step: its settings (`with:`), and its place in its package's step list.

    set_setting      give one setting a value, written as YAML (`10`, `{method: simulation}`)
    unset_setting    take a setting out (in project.yaml's steps:, a null)
    restore_setting  drop the project's change of a setting, so the starter's value is read again
    move_step        move a step to another place in its package
    take_out_step    take a step out of the run
    put_back_step    put back a step this project took out

Where a change goes:

- A setting of a step whose models/<step>.yaml the project owns: that file, in place (`set_file_with`): the line of
  the setting, or of the entry of it that differs, in a `with:` written as a block, else the `with:` line. Of a step
  written out in a package.yaml the project owns: the same in its item (`set_step_with`).
- A setting of a starter's step: `steps:` in project.yaml (core/step_changes.py), the smallest
  change the grammar has, written as the merge patch from the starter's settings to the ones asked for. The
  starter's file is never copied for a setting. How a spec's shadow prices are found (`shadow_pricing:`) always goes
  there, since the rest of that block says what the prices must fit.
- A move or a take out of a step in a starter's package: one line in `steps:` of project.yaml, `null` to take it
  out, `after:` or `before:` another step or `first_in:` a stage to move it (core/step_changes.py). The starter's
  package.yaml is never copied, so its later changes to the step list still reach the project. A move that puts
  the step back where the starter has it drops the line instead.
- A move or a take out in a package.yaml the project owns, whose steps project.yaml does not rearrange: that
  file, in place (`reorder`, `reorder_stage`). Such moves stay inside a stage. In one list a stage is named on its first
  step (`- stage: long_term`), so when that step moves or goes, its `stage:` line moves to the step that is first now.

Every move, take out, put back and undo of an entry of `steps:`, in either file, takes the lines that `read_steps` gives
it: its own and its comments (`with_comments`). What stands between the entries stays where it is.

A mapping written as a block changes only at the keys that differ (`_rewritten`), so its comments stay; a value on
one line is written again as one line, with the comment at its end. Comments inside a value of several lines that is
written again as one go above it. Like spec_edits.py, every edit is read back: the file must load as exactly what the
edit meant.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, cast

import yaml

from .. import spec_expressions
from .._yaml import EXPONENT, STEP_KEYS, compose, load_yaml, scan
from ..core.packages import step_changes
from ..yaml_lines import key_lines
from .spec_edits import EditError
from .spec_reader import _term_spans

SETTING_OPS = ("set_setting", "unset_setting", "restore_setting")
LIST_OPS = ("move_step", "take_out_step", "put_back_step")
TAKE_OUT = object()  # set_step_change's change that takes the step out: `name: null`


class _Dumper(yaml.SafeDumper):
    """Writes the text '1e-3' in quotes: without them load_yaml reads a number."""


_Dumper.add_implicit_resolver(*EXPONENT)


AS_A_BLOCK = "write steps: in package.yaml as a block, one step to a line, to change it here"


def flow(value: object) -> str:
    """A value as one line of YAML, the way package.yaml writes settings: `10`, `[1, 2]`, `{a: 1}`."""
    out = yaml.dump(
        value, None, _Dumper, default_flow_style=True, sort_keys=False, width=10**9, allow_unicode=True
    ).strip()
    return out[: -len("...")].strip() if out.endswith("\n...") or out.endswith("...") else out


def parse_value(text: str) -> object:
    try:
        value = load_yaml(text)
    except yaml.YAMLError as exc:
        raise EditError(f"{text!r} does not read as YAML: {str(exc).splitlines()[0]}") from None
    if value is None:
        raise EditError("give a value; to take the setting out, use Take out")
    return value


def merge_patch(old: object, new: object) -> object:
    """The change that, merged into `old` (core.packages.step_changes.merge), gives `new`: keys that went become null."""
    if isinstance(old, dict) and isinstance(new, dict):
        out: dict = {k: None for k in old if k not in new}
        for k, v in new.items():
            if k not in old:
                out[k] = v
            elif old[k] != v:
                out[k] = merge_patch(old[k], v)
        return out
    return new


def keeping(own: object, patch: object, value: object) -> object:
    """The patch, and what the project's own change says already that `value` still has, such as a setting given the
    starter's value on purpose: an edit of one setting leaves the others as they are written."""
    if not isinstance(own, dict) or not isinstance(patch, dict) or not isinstance(value, dict):
        return patch
    out = {k: keeping(own.get(k), v, value.get(k)) for k, v in patch.items()}
    for k, v in own.items():
        if k not in out and (k in value and v == value[k] or k not in value and v is None):
            out[k] = v
    return out


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def _ended(text: str) -> list[str]:
    """The lines, the last one ended too."""
    return _lines(text if text.endswith("\n") else text + "\n")


def _join(lines: list[str], original: str) -> str:
    out = "".join(lines)
    if out and not out.endswith("\n") and original.endswith("\n"):
        out += "\n"
    return out


@lru_cache(maxsize=8)
def _comments(text: str) -> dict[int, tuple[int, str]]:
    """The comments of a YAML text: line (from 0) -> (the column it starts at, the comment). The one after a `>-` is
    part of the text for YAML, and not here."""
    out = {}
    at = 0
    for token in scan(text):
        for m in re.finditer(r"#[^\r\n]*", text[at : token.start_mark.index]):
            start = at + m.start()
            line = text.count("\n", 0, start)
            out[line] = (start - (text.rfind("\n", 0, start) + 1), m.group())
        at = max(at, token.end_mark.index)
    return out


def with_comments(text: str, first: int, last: int) -> tuple[int, int]:
    """The lines of an entry, from `first` to before `last`, with those of the comments that go where it goes: right
    above it, and at its end where they stand further in than it does."""
    lines = text.splitlines()
    alone = {n: at for n, (at, _) in _comments(text).items() if not lines[n][:at].strip()}
    indent = len(_indent(lines[first]))
    while alone.get(first - 1, indent + 1) <= indent:
        first -= 1
    while alone.get(last, indent) > indent:
        last += 1
    return first, last


def ready_for_a_key(text: str) -> str:
    """The text of a settings file that gets one more key at its end: a comment that ends it is not about that key, so a
    blank line comes between them, and `with_comments` leaves the comment where it is."""
    text += "" if not text or text.endswith("\n") else "\n"
    return text + "\n" if text and text.splitlines()[-1].startswith("#") else text


def _is_block(node: object) -> bool:
    """Whether a value is a mapping written one key to a line."""
    return isinstance(node, yaml.MappingNode) and not node.flow_style and bool(node.value)


def _rewritten(text: str, path: tuple, held: dict, want: dict, add: Any = None) -> str:
    """The text with the block mapping at `path` holding `want` in place of `held`: only the lines of the keys that
    differ change, however deep they are. add(indent, key, value): the lines of a new key; one line when not given."""
    lines, comments = _lines(text), _comments(text)
    edits: list[tuple[int, int, list[str]]] = []

    def written(first: int, last: int, start: str, value: object) -> list[str]:
        """The lines that say value, for the key on line `first` (from 1), which starts as `start`."""
        inner = [comments[n] for n in range(first - 1, last) if n in comments]
        tail = ""
        if first == last and inner:
            before = lines[first - 1][: inner[0][0]]
            tail, inner = before[len(before.rstrip()) :] + inner[0][1], []
        elif block := re.search(r":\s+[>|][-+0-9]*(\s+#.*)", lines[first - 1]):
            tail = block.group(1).rstrip()
        indent = " " * (len(start) - len(start.lstrip(" -")))
        above = [f"{indent}{said}\n" for _, said in inner]
        line = f"{start}: {flow(value)}{tail}\n"
        return [line, *above] if start.lstrip().startswith("- ") else [*above, line]

    def walk(node: Any, path: tuple, held: dict, want: dict) -> None:
        kids = _children(text, path)
        keys = {str(k): k for k in held}
        for k, v in node.value:
            name = str(k.value)
            if name not in keys or name not in kids:
                raise EditError(f"write {name}: on a line of its own, without an anchor, to change it here")
            key, (first, last) = keys[name], kids[name]
            start = lines[first - 1][: k.end_mark.column]
            if key not in want:
                if start.lstrip().startswith("- "):
                    raise EditError(f"its item starts with {name}:; put another key first to change it here")
                edits.append((first - 1, last, []))
            elif want[key] == held[key] and flow(want[key]) == flow(held[key]):
                continue
            elif _is_block(v) and isinstance(want[key], dict) and want[key]:
                walk(v, (*path, name), held[key], want[key])
            else:
                edits.append((first - 1, last, written(first, last, start, want[key])))
        new = [k for k in want if k not in held]
        if new:
            indent, below = " " * node.value[0][0].start_mark.column, max(kids.values())
            end = with_comments(text, below[0] - 1, below[1])[1]  # after the comments inside the last one
            if not lines[end - 1].endswith("\n"):
                lines[end - 1] += "\n"
            for k in new:
                said = add(indent, k, want[k]) if add else [f"{indent}{flow(k)}: {flow(want[k])}\n"]
                edits.append((end, end, said))

    node: Any = compose(text)
    for key in path:
        node = node.value[key] if isinstance(key, int) else next(v for k, v in node.value if str(k.value) == key)
    if not _is_block(node):
        raise EditError(f"write {'.'.join(map(str, path)) or 'the file'} as a block, one key to a line, to change it")
    walk(node, path, held, want)
    for first, last, new in sorted(reversed(edits), key=lambda e: (-e[0], e[0] == e[1])):
        lines[first:last] = new
    return _join(lines, text)


def _check(out: str, raw: dict, key: str, want: object) -> str:
    """out, if it loads as raw with `key` set to want (or without it when want is None), else refused."""
    expect = {k: v for k, v in raw.items() if k != key}
    if want is not None:
        expect[key] = want
    got: Any = None
    try:
        got = load_yaml(out) or {}
        if key == "steps" and want is None and not got.get(key, True):  # `steps: {}`, kept for its comment
            del got[key]
    except yaml.YAMLError:
        pass
    if got != expect:
        raise EditError("the edit did not read back as meant; nothing was written")
    return out


# ---------------------------------------------------------------------- what steps: lists, in project.yaml or package.yaml
def listed(steps: Any) -> dict[str, Any]:
    """What `steps:` holds, in order: an entry of project.yaml by its name; a step of a package.yaml by its label
    (`day: tours` in a list by stage), less its `stage:`; and the start of each stage (`day:`), which says nothing."""
    out: dict[str, Any] = {}

    def put(key: str, value: object) -> None:
        while key in out:  # od_matrices.trips and a model named trips
            key += "'"
        out[key] = value

    if isinstance(steps, dict):
        for name, value in steps.items():
            put(f"{name}:" if isinstance(value, list) else str(name), None if isinstance(value, list) else value)
            for item in value if isinstance(value, list) else ():
                put(f"{name}: {label_of(item)}", item)
        return out
    for item in steps or []:
        if isinstance(item, dict) and "stage" in item:
            put(f"{item['stage']}:", None)
            item = {k: v for k, v in item.items() if k != "stage"}
        if item:
            put(label_of(item), {"use": item} if isinstance(item, str) else item)
    return out


@dataclass(frozen=True)
class StepList:
    """`steps:` of a text, as `listed` names what it holds."""

    things: dict[str, Any]
    at: dict[str, tuple[int, int]]  # the lines of each, from 0 to before the second, with the comments that go with it
    line: dict[str, int]  # where each starts, below those comments
    # the start of a stage written `day: [a, b]`, or "" for a list without stages written so -> where each step is
    one_line: dict[str, dict[str, tuple[int, int]]]
    in_place: bool  # a package.yaml, where a step runs where it stands


@lru_cache(maxsize=32)
def read_steps(text: str) -> StepList:
    """What steps: lists and where. A stage written `day: [a, b]` is one thing, and so is a step with its `stage:` when
    that is not on an item of its own (`apart`)."""
    raw, root = load_yaml(text), cast(Any, compose(text))
    raw = raw.get("steps") if isinstance(raw, dict) else None
    if not raw:
        return StepList({}, {}, {}, {}, False)
    node: Any = next(v for k, v in root.value if k.value == "steps")
    lists = [v for _, v in node.value if isinstance(v, yaml.SequenceNode)] if isinstance(raw, dict) else []
    if not isinstance(raw, (dict, list)) or isinstance(raw, dict) and node.flow_style and len(lists) < len(node.value):
        raise EditError("write steps: as a block, one step to a line, to change it here")
    things = listed(raw)
    names, line, one_line = iter(things), {}, {}
    if isinstance(raw, list) and node.flow_style:
        if any(name.endswith(":") for name in things):
            raise EditError(AS_A_BLOCK)
        one_line[""] = {name: (n.start_mark.index, n.end_mark.index) for name, n in zip(things, node.value)}
        return StepList(things, {}, {}, one_line, True)
    for part in node.value:
        if isinstance(raw, list):
            said = [k.value for k, _ in part.value] if isinstance(part, yaml.MappingNode) else []
            if "stage" in said and len(said) > 1:
                next(names)
            line[next(names)] = part.start_mark.line
            continue
        name = next(names)
        line[name] = part[0].start_mark.line
        if part[1] in lists and part[1].flow_style:
            one_line[name] = {next(names): (n.start_mark.index, n.end_mark.index) for n in part[1].value}
        elif part[1] in lists:
            line.update((next(names), n.start_mark.line) for n in part[1].value)
    if node.flow_style:
        line = {}
    lines, at = text.splitlines(), {}
    for (name, first), end in zip(line.items(), [*[*line.values()][1:], _children(text, ())["steps"][1]]):
        while end - 1 > first and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
            end -= 1
        above, below = with_comments(text, first, end)
        at[name] = (above, end if name.endswith(":") else below)  # what is under a stage's line is of its first step
    return StepList(things, at, line, one_line, isinstance(raw, list) or bool(lists))


def _as_meant(out: str, text: str, want: dict[str, Any]) -> str:
    """out, if it reads as text does but for steps:, which lists just this in this order; else refused."""
    try:
        got, had = load_yaml(out) or {}, dict(load_yaml(text) or {})
        said = listed(got.get("steps"))
        if list(said.items()) == list(want.items()) and {**got, "steps": 0} == {**had, "steps": 0}:
            return out
    except (yaml.YAMLError, AttributeError):
        pass
    raise EditError("the edit did not read back as meant; nothing was written")


def joined(order: list, others: list, loose: Collection = ()) -> list:
    """The order with what only `others` has put in, each after what it follows there. loose: those of the others that
    say nothing of a place, as they have moved."""
    out = list(order)
    for k, x in enumerate(others):
        if x not in order:
            above = next((y for y in reversed(others[:k]) if y in out and y not in loose), None)
            at = 0 if above is None else out.index(above) + 1
            while at < len(out) and out[at] in others[:k]:  # as what moved up from right here
                at += 1
            out.insert(at, x)
    return out


def shifted(then: list, now: list, light: Collection = ()) -> set:
    """What stands in another order now, of what is in both, when anyone may have moved it: all but the most that kept
    their order. light: those that stay out of that row before the others do. Of two that changed places it is the
    last."""
    place = {x: k for k, x in enumerate(then) if x in now}
    rows: list[tuple[int, int, list]] = [(0, 0, [])]  # the best row that is in order and ends with each, with its worth
    for x in (x for x in now if x in place):
        n, m, row = max((r for r in rows if not r[2] or place[r[2][-1]] < place[x]), key=lambda r: r[:2])
        rows.append((n + (x not in light), m + 1, [*row, x]))
    return place.keys() - set(max(rows, key=lambda r: r[:2])[2])


def in_order(text: str, order: list[str], out: Collection[str] = ()) -> str:
    """The text with what steps: lists in this order, and some left out: each goes with its lines, comments and all, into
    the places there are, and what is between them stays."""
    held, lines = read_steps(text), _ended(text)
    order = joined([x for x in order if x in held.things], list(held.things))
    said, at = [], 0
    for (first, last), name in zip(held.at.values(), [x for x in order if x in held.at]):
        said += [*lines[at:first], *(lines[slice(*held.at[name])] if name not in out else [])]
        at = last
    left = [x for x in order if x not in out]
    done = "".join([*said, *lines[at:]]) if order != list(held.things) or out else text
    for stage, steps in held.one_line.items():
        if stage in left or not stage:
            done = _on_one_line(done, stage, [x for x in left if x in steps])
    return _as_meant(done, text, {x: held.things[x] for x in left})


def _on_one_line(text: str, stage: str, order: list[str], new: str = "") -> str:
    """The text with the steps of a stage written `day: [a, b]` in this order; what is between them stays. new: how the
    one that is not there is written."""
    at = read_steps(text).one_line[stage]
    if not order:
        raise EditError(f"stage {stage[:-1]} would have no step left; take the stage out in package.yaml by hand")
    words, ends = {x: text[a:b] for x, (a, b) in at.items()}, list(at.values())
    between = [text[a[1] : b[0]] for a, b in zip(ends, ends[1:])]
    for k in reversed([k for k, x in enumerate(at) if x not in order]):
        del between[min(k, len(between) - 1)]
    for k in [k for k, x in enumerate(order) if x not in at]:
        between.insert(max(k - 1, 0), ", ")
    said = "".join(words.get(x, new) + gap for x, gap in zip(order, [*between, ""]))
    return text[: ends[0][0]] + said + text[ends[-1][1] :]


def put_in(text: str, name: str, value: object, before: list[str], source: str | None = None) -> str:
    """The text with one more thing in steps:, after the last of those `before` it that is there and has not moved. source:
    another text that has it: it is written as there, comments and all, and goes under what stood above it there."""
    held, lines = read_steps(text), _ended(text)
    there = list(held.things)
    loose = shifted(before, there)
    above = next((x for x in reversed(before) if x in there and x not in loose), None)
    order = [*there]
    order.insert(there.index(above) + 1 if above else 0, name)
    want = {x: held.things.get(x, value) for x in order}
    stage = next((s for s, steps in held.one_line.items() if not s or above == s or above in steps), None)
    theirs = read_steps(source) if source else None
    if stage is not None:
        spans = {x: at for steps in theirs.one_line.values() for x, at in steps.items()} if theirs else {}
        said = source[slice(*spans[name])] if source and name in spans else flow(value)
        steps = [x for x in order if x == name or x in held.one_line[stage]]
        return _as_meant(_on_one_line(text, stage, steps, said), text, want)
    at = held.at[above][1] if above else key_lines(text)[("steps",)]
    if source and theirs and name in theirs.at:
        block, was = _ended(source), theirs.at
        start = was[above][1] if above in was else key_lines(source)[("steps",)]
        gone = {n for x in was if x in loose or x not in there for n in range(*was[x])}
        at = under(block, was[name][0], start, gone, lines, at)
        block = block[slice(*was[name])]
    else:
        its = {x: n for x, n in held.line.items() if not x.endswith(":")}
        below = [n for x, n in its.items() if there.index(x) >= order.index(name)]
        like = lines[[*below, *reversed(its.values()), -1][0]]  # the step below, or else the last one
        block = [f"{_indent(like)}- {flow(value)}\n"]
    return _as_meant("".join([*lines[:at], *block, *lines[at:]]), text, want)


def under(theirs: list[str], first: int, start: int, gone: set[int], lines: list[str], at: int) -> int:
    """Where what stood on line `first` of `theirs` goes in `lines`: after `at`, the end of the last thing above it
    that `lines` has too (it ends at `start` in theirs), and after the comments and blank lines that came between.
    gone: the lines of what `lines` does not have."""
    for n in range(start, first):
        if n in gone:
            continue
        if at >= len(lines) or lines[at].strip() != theirs[n].strip():
            break
        at += 1
    return at


def indented(block: list[str], like: str) -> list[str]:
    if not block:
        return []
    had = len(block[0]) - len(block[0].lstrip())
    want = len(like) - len(like.lstrip())
    return [" " * want + s[had:] if s.strip() else s for s in block]


# ---------------------------------------------------------------------- project.yaml steps:
def _children(text: str, path: tuple) -> dict[str, tuple[int, int]]:
    """(first, last) line of each key of the mapping at `path`, less trailing blank and comment lines."""
    lines = key_lines(text)
    file_lines = text.splitlines()
    kids = sorted((v, k[-1]) for k, v in lines.items() if len(k) == len(path) + 1 and k[: len(path)] == path)
    out = {}
    for n, (first, name) in enumerate(kids):
        if n + 1 < len(kids):
            last = kids[n + 1][0] - 1
        else:
            later = [v for k, v in lines.items() if len(k) <= len(path) and v > first]
            last = min(later) - 1 if later else len(file_lines)
        while last > first and (not file_lines[last - 1].strip() or file_lines[last - 1].lstrip().startswith("#")):
            last -= 1
        out[name] = (first, last)
    return out


def put_last(text: str, name: str) -> str:
    """project.yaml's text with the entry of steps: of this name after the others, as it is written, with the comments
    that go with it."""
    text = _steps_as_block(text)
    spans = read_steps(text).at
    if name not in spans:
        raise EditError("write steps: in project.yaml as a block, one step to a key, to change it here")
    first, last = spans[name]
    end, lines = max(e for _, e in spans.values()), _lines(text)
    if not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    return "".join([*lines[:first], *lines[last:end], *lines[first:last], *lines[end:]])


def _with_place_named(text: str, name: str, held: dict, change: dict) -> tuple[str, dict]:
    """The text, and what the step's entry, a block, holds then, with the word for its place (after:) the one that
    change has (before:), so that the comments on that line stay."""
    was, now = (next((k for k in step_changes.PLACES if k in side), None) for side in (held, change))
    if was is None or now is None or was == now:
        return text, held
    lines, first = _lines(text), _children(text, ("steps", name))[was][0]
    lines[first - 1] = lines[first - 1].replace(was, now, 1)
    return "".join(lines), {now if k == was else k: v for k, v in held.items()}


def set_step_change(text: str, name: str, change: object, at_end: bool = False) -> str:
    """project.yaml's text with `steps: name:` set to change: a mapping, TAKE_OUT (`name: null`, the step taken out
    of the run) or None (the entry taken out, with its comments; steps: goes when it is empty). at_end: the entry goes
    after the others."""
    raw = load_yaml(text) or {}
    if not isinstance(raw, dict):
        raise EditError("project.yaml is not a mapping")
    steps = raw.get("steps")
    if steps is not None and not isinstance(steps, dict):
        raise EditError("project.yaml: steps: is not a mapping")
    want = dict(steps or {})
    if change is TAKE_OUT:
        want[name] = None
    elif change:
        want[name] = change
    else:
        want.pop(name, None)
    if at_end and steps and name in steps:
        text = put_last(text, name)
    if want == (steps or {}):
        return text
    text = _steps_as_block(text)
    node: Any = compose(text)
    listed: Any = next((v for k, v in node.value if k.value == "steps"), None) if node is not None else None
    entry = next((v for k, v in listed.value if k.value == name), None) if _is_block(listed) else None
    if isinstance(change, dict) and change and _is_block(entry):
        text, held = _with_place_named(text, name, (steps or {})[name], change)
        return _check(_rewritten(text, ("steps", name), held, change), raw, "steps", want)
    lines, comments = _lines(text), _comments(text)
    kids = _children(text, ("steps",)) if steps else {}
    if steps and len(kids) != len(steps):
        raise EditError("write steps: in project.yaml as a block, one step to a key, to change it here")
    head = key_lines(text).get(("steps",))
    said = lines[head - 1][: comments[head - 1][0]] if head and head - 1 in comments else ""
    tail = said[len(said.rstrip()) :] + comments[head - 1][1] if head and said else ""  # the comment after steps:
    indent = _indent(lines[kids[next(iter(kids))][0] - 1]) if kids else "  "
    if change is TAKE_OUT:
        block = [f"{indent}{name}: null\n"]
    elif isinstance(change, dict) and change and set(change) <= set(step_changes.PLACES):  # a move: one line
        block = [f"{indent}{name}: {flow(change)}\n"]
    else:
        assert change is None or isinstance(change, dict)
        block = [f"{indent}{name}:\n"] + [f"{indent}  {k}: {flow(v)}\n" for k, v in (change or {}).items()]
    if name in kids and change:
        first, last = kids[name]
        end = comments.get(last - 1)
        if end and first == last:  # the comment at the end of its one line
            before = lines[last - 1][: end[0]]
            block[0] = block[0].rstrip("\n") + before[len(before.rstrip()) :] + end[1] + "\n"
        else:
            block = [f"{indent}{comments[n][1]}\n" for n in range(first - 1, last) if n in comments] + block
        lines[first - 1 : last] = block
    elif name in kids:
        del lines[slice(*read_steps(text).at[name])]
        if not want and head:  # the last change went: so does steps:, unless a comment stands there
            lines[head - 1 : head] = [f"steps: {{}}{tail}\n"] if tail else []
            while len(lines) < head and lines and not lines[-1].strip():  # it stood last: the blank line above it too
                lines.pop()
    elif change:
        if head:
            at = max((last for _, last in read_steps(text).at.values()), default=head)
            if not kids:
                lines[head - 1] = f"steps:{tail}\n"  # it was `steps:` or `steps: {}`
            if not lines[at - 1].endswith("\n"):
                lines[at - 1] += "\n"
            lines[at:at] = block
        else:
            lines = [*ready_for_a_key("".join(lines)).splitlines(keepends=True), "steps:\n", *block]
    return _check(_join(lines, text), raw, "steps", want or None)


def _steps_as_block(text: str) -> str:
    """project.yaml's text with a `steps: {a: null}` written on one line written as a block, one step to a line."""
    node: Any = compose(text)
    pair = next(((k, v) for k, v in node.value if k.value == "steps"), None) if node is not None else None
    if pair is None or not isinstance(pair[1], yaml.MappingNode) or not pair[1].flow_style or not pair[1].value:
        return text
    lines, steps = _lines(text), dict(load_yaml(text) or {})["steps"]
    first, last = _children(text, ())["steps"]
    said = [c for n, c in _comments(text).items() if first - 1 <= n < last]
    lines[first - 1 : last] = [
        "steps:" + "".join(f"  {c}" for _, c in said[:1]) + "\n",
        *(f"  {c}\n" for _, c in said[1:]),
        *(f"  {k}: {flow(v)}\n" for k, v in steps.items()),
    ]
    return _join(lines, text)


# ---------------------------------------------------------------------- package.yaml
def _items(text: str) -> tuple[dict, list, list[tuple[int, int]]]:
    raw = load_yaml(text) or {}
    items = raw.get("steps") or []
    if not isinstance(items, list):
        raise EditError("package.yaml: steps: is not a list")
    return raw, items, _term_spans(text, "steps", len(items))


def set_step_with(text: str, index: int, new: dict | None) -> str:
    """package.yaml's text with step `index`'s with: set to new (None or {}: taken out)."""
    raw, items, spans = _items(text)
    if not 0 <= index < len(items):
        raise EditError(f"the package has no step {index + 1}")
    item = items[index]
    lines = _ended(text)
    first, last = spans[index]
    head = lines[first - 1]
    if not head.lstrip().startswith("- "):
        raise EditError(AS_A_BLOCK)
    ind = _indent(head)
    want_item = dict(item) if isinstance(item, dict) else {"use": item}
    if new:
        want_item["with"] = new
    else:
        want_item.pop("with", None)
    if isinstance(item, str):  # `- activitysim.free_parking`: write it as a mapping to give it settings
        if not new:
            return text
        lines[first - 1 : last] = [f"{ind}- use: {item}\n", f"{ind}  with: {flow(new)}\n"]
    elif not isinstance(item, dict) or head.lstrip()[2:].startswith("{"):
        raise EditError("write this step in package.yaml as a block (one key to a line) to change it here")
    else:
        kl = key_lines(text)
        at = kl.get(("steps", index, "with"))
        if at is None:
            if not new:
                return text
            lines.insert(last, f"{ind}  with: {flow(new)}\n")
        else:
            held = item.get("with")
            entry: Any = next(v for k, v in _step_node(text, index).value if k.value == "with")
            if new and isinstance(held, dict) and _is_block(entry):
                lines = _lines(_rewritten(text, ("steps", index, "with"), held, new))
            else:
                both = {**item, "with": new} if new else {k: v for k, v in item.items() if k != "with"}
                lines = _lines(_rewritten(text, ("steps", index), item, both))
    want = list(items)
    want[index] = want_item
    return _check(_join(lines, text), raw, "steps", want)


def _step_node(text: str, index: int) -> Any:
    root: Any = compose(text)
    return next(v for k, v in root.value if k.value == "steps").value[index]


def _stages(items: list) -> list[str | None]:
    """The stage each item belongs to (None before the first stage:)."""
    out, stage = [], None
    for it in items:
        if isinstance(it, dict) and "stage" in it:
            stage = it["stage"]
        out.append(stage)
    return out


def stage_range(text: str, index: int) -> tuple[int, int]:
    """(first, last) index of the steps in the same stage as step `index`."""
    _, items, _ = _items(text)
    stages = _stages(items)
    lo = hi = index
    while lo > 0 and stages[lo - 1] == stages[index] and not _starts(items[lo]):
        lo -= 1
    while hi + 1 < len(items) and stages[hi + 1] == stages[index] and not _starts(items[hi + 1]):
        hi += 1
    return lo, hi


def _starts(item: object) -> bool:
    return isinstance(item, dict) and "stage" in item


_STAGE = re.compile(r"^(\s*)- stage:\s*\S")


def _top(chunk: list[str], first: int) -> int:
    """Which of an item's lines is the first from `first` that is no comment."""
    return next((n for n in range(first, len(chunk)) if not chunk[n].lstrip().startswith("#")), first)


def apart(text: str) -> str:
    """A package.yaml's text with each `- stage: day` line of a list an item of its own, and the comments under it above
    the step: then a step moves, goes and comes there as in any list. Any other text is as it was."""
    steps = (load_yaml(text) or {}).get("steps")
    if not isinstance(steps, list) or read_steps(text).one_line:
        return text
    lines = _ended(text)
    for first, last in reversed(_term_spans(text, "steps", len(steps))):
        chunk = lines[first - 1 : last]
        m, k = _STAGE.match(chunk[0]), _top(chunk, 1)
        if m and k < len(chunk) and _indent(chunk[k]) == m.group(1) + "  ":
            above = [m.group(1) + s.lstrip() for s in chunk[1:k]]
            lines[first - 1 : last] = [chunk[0], *above, f"{m.group(1)}- {chunk[k].lstrip()}", *chunk[k + 1 :]]
    return "".join(lines)


def together(text: str) -> str:
    """What `apart` took apart, with each stage named on the step that is its first now; refused when it has none."""
    if not isinstance((load_yaml(text) or {}).get("steps"), list):
        return text
    held, lines = read_steps(text), _ended(text)
    names = list(held.things)
    empty = next((x for x, step in zip(names, [*names[1:], ":"]) if x.endswith(":") and step.endswith(":")), None)
    if empty:
        raise EditError(f"stage {empty[:-1]} would have no step left; change its - stage: line in package.yaml by hand")
    for (name, (_, head)), (first, last) in reversed(list(zip(held.at.items(), [*held.at.values()][1:]))):
        if not name.endswith(":"):
            continue
        chunk = lines[first:last]
        k = _top(chunk, 0)
        m = re.match(r"(?s)^(\s*)- (.*)$", chunk[k])
        if not m or m.group(2).startswith("{"):
            raise EditError("write this step in package.yaml as a block (one key to a line) to move it here")
        ind, rest = m.groups()
        if ":" not in rest.split("#", 1)[0]:  # a bare `- activitysim.x`
            rest = f"use: {rest}"
        chunk = [*(f"{ind}  {s.lstrip()}" for s in chunk[:k]), f"{ind}  {rest}", *chunk[k + 1 :]]
        lines[head - 1 : last] = [*lines[head:first], lines[head - 1], *chunk]
    return _as_meant("".join(lines), text, held.things)


def _moved(text: str, steps: list[str], index: int, to: int | None) -> str:
    """The text with one of the steps of a stage, and its comments, at another place among them, or out (None)."""
    if to is not None and not 0 <= to < len(steps):
        raise EditError("a step moves inside its stage; to move it to another stage, edit package.yaml")
    if to is None and len(steps) == 1:
        raise EditError("it is the only step of its stage; take the stage out in package.yaml")
    name, turn = steps[index], [x for x in steps if x != steps[index]]
    turn.insert(index if to is None else to, name)
    text = apart(text)
    order = placed(list(read_steps(text).things), turn)
    return together(in_order(text, order, [name] if to is None else []))


def placed(there: list[str], turn: list[str]) -> list[str]:
    """The order `there` with these of it in this order, in the places they have among the others."""
    its = iter(turn)
    return [next(its) if x in turn else x for x in there]


def _steps_of(text: str, stage: str | None = None) -> list[str]:
    """The steps that a package.yaml lists, or those of a stage of a list by stage, as `listed` names them."""
    steps = load_yaml(text)["steps"]
    return [x for x in listed({stage: steps[stage]} if stage is not None else steps) if not x.endswith(":")]


def reorder(text: str, index: int, to: int | None) -> str:
    """package.yaml's text, whose steps: is one list, with step `index`, and its comments, moved to place `to` of its
    stage (None: taken out)."""
    steps = _steps_of(text)
    if not 0 <= index < len(steps):
        raise EditError(f"the package has no step {index + 1}")
    lo, hi = stage_range(text, index)
    return _moved(text, steps[lo : hi + 1], index - lo, None if to is None else to - lo)


def reorder_stage(text: str, stage: str, index: int, to: int | None) -> str:
    """`reorder` for a package.yaml whose steps: is by stage: the step at place `index` of the stage."""
    return _moved(text, _steps_of(text, stage), index, to)


def add_to_stage(text: str, stage: str, name: str, before: list[str], source: str | None = None) -> str:
    """package.yaml's text, whose steps: is by stage, with a step put in a stage, after the last of the steps
    `before` it that are there, or first. source: the file before the step was taken out, for its comments."""
    above = [f"{stage}:", *(f"{stage}: {label}" for label in before)]
    value = load_yaml(name)
    return put_in(text, f"{stage}: {label_of(value)}", value, above, source)


def add_from(text: str, source: str, index: int) -> str:
    """package.yaml's text, whose steps: is one list, with step `index` of `source`, the file before it was taken out,
    put back in its stage, after the steps that stood before it."""
    text, source = apart(text), apart(source)
    name, theirs = _steps_of(source)[index], read_steps(source).things
    before = _above(name, list(theirs), list(read_steps(text).things))
    return together(put_in(text, name, theirs[name], before, source))


def _above(name: str, theirs: list[str], there: list[str]) -> list[str]:
    """What stood above a step in its stage in the order `theirs`, the stage as `there` names it now: one that is gone was renamed when
    the steps it had are in one other."""
    before = theirs[: theirs.index(name)]
    stage = next((x for x in reversed(before) if x.endswith(":")), None)
    if stage is None:
        return before
    if stage in there:
        return before[before.index(stage) :]
    was, now = stages_of(theirs), stages_of(there)
    other = {now[x] for x in now if was.get(x) == stage}
    if len(other) != 1:
        raise EditError("its stage is gone from package.yaml; put the step back by hand")
    renamed = other.pop()  # "": they are in no stage now
    return [renamed if x == stage else x for x in before if renamed or x != stage]


def stages_of(order: list[str]) -> dict[str, str]:
    """The stage that each step of an order is in, by the step's label."""
    stage, out = "", {}
    for x in order:
        if x.endswith(":"):
            stage = x
        else:
            out[re.split(r": |\.", x)[-1]] = stage
    return out


def steps_without(base: str, now: str, back: Collection[str], order: list[str]) -> str:
    """package.yaml's text `now` with these things of steps: (`listed`) as base has them, or out when it has them not, and
    these others in the order that base has them in. A step whose place alone goes back is written as it is now."""
    theirs, text = apart(base), apart(now)
    had, held, lines = read_steps(theirs), read_steps(text), _ended(text)
    # the comments above a stage that goes back are of the step below it, but for those that come back with the stage
    stages = [x for x in back if x.endswith(":")]
    its = {s.strip() for x in stages if x in had.at for s in _ended(theirs)[slice(*had.at[x])]}
    firsts = [step for x, step in zip(had.things, [*had.things][1:]) if x in stages]
    for x in reversed([x for x in held.at if x in stages or x in firsts]):
        first, last = held.at[x]
        above = [s for s in lines[first : held.line[x]] if s.strip() not in its]
        lines[first:last] = above if x in stages else [*above, *lines[held.line[x] : last]]
    text = "".join(lines)
    there = list(read_steps(text).things)
    text = in_order(text, placed(there, [x for x in had.things if x in order and x in there]))
    for k, x in enumerate(had.things):
        here = read_steps(text)
        if x in back and x in here.at:
            lines, block = _ended(text), _ended(theirs)[slice(*had.at[x])]
            lines[slice(*here.at[x])] = indented(block, lines[here.at[x][0]])
            text = "".join(lines)
        elif x in back:
            above = list(had.things)[:k] if x.endswith(":") else _above(x, list(had.things), list(here.things))
            text = put_in(text, x, had.things[x], above, theirs)
    new = set(back) - set(had.things)  # out last, as a stage is never without a step
    return together(in_order(text, list(read_steps(text).things), new) if new else text)


def label_of(item: object) -> str:
    """The name a list of steps gives one of its steps, by which it is found in another version of the list."""
    said: object = item
    if isinstance(item, dict):
        said = next((item[k] for k in ("name", "use", "model", "python", "od_matrices") if item.get(k)), "")
        said = said.get("name") if isinstance(said, dict) else said
    return str(said).removeprefix("models/").removesuffix(".yaml").rpartition(".")[2]


# ---------------------------------------------------------------------- models/<step>.yaml
def set_file_with(text: str, new: dict | None) -> str:
    """The text of a step's own file with its with: set to new (None or {}: taken out). A with: written as a block
    changes only at the settings that differ, so its comments stay."""
    raw = load_yaml(text) or {}
    lines = _lines(text)
    keys = _children(text, ())
    if "with" not in keys:
        if not new:
            return text
        settings = [last for key, (_, last) in keys.items() if key in STEP_KEYS]
        at = settings[-1] if settings else min(first for first, _ in keys.values()) - 1 if keys else len(lines)
        if at and not lines[at - 1].endswith("\n"):
            lines[at - 1] += "\n"
        lines[at:at] = [f"with: {flow(new)}\n"]
        return _check(_join(lines, text), raw, "with", new)
    if new:
        want = {**raw, "with": new}
    else:
        want = {k: v for k, v in raw.items() if k != "with"}
    return _check(_rewritten(text, (), raw, want), raw, "with", new or None)


# ---------------------------------------------------------------------- one entry of a spec
BODY = ("attributes", "availability", "utilities", "utility", "probabilities", "interactions", "classes", "nests")


def set_value(text: str, path: tuple[str, ...], value: object) -> str:
    """A spec's text with the entry at `path` set to value, or taken out (None). Only the lines of the entry change;
    one inside a mapping written on one line changes that line. A key above it that is not there is added, before the
    spec's body."""
    raw = load_yaml(text) or {}
    if not isinstance(raw, dict) or not path:
        raise EditError("the file is not a mapping")
    want = with_value(raw, path, value)
    if flow(want) == flow(raw):
        return text
    new = {k: v for k, v in want.items() if k not in raw}
    lines = _lines(_rewritten(text, (), raw, {k: v for k, v in want.items() if k in raw}, _added) if raw else text)
    if new:  # before the spec's body, and the comment above that
        kids = _children("".join(lines), ())
        body = [first for name, (first, _) in kids.items() if name in BODY]
        at = min(body) - 1 if body else max((last for _, last in kids.values()), default=len(lines))
        while body and at and lines[at - 1].lstrip().startswith("#"):
            at -= 1
        if at and not lines[at - 1].endswith("\n"):
            lines[at - 1] += "\n"
        lines[at:at] = [s for k, v in new.items() for s in _added("", k, v)]
    out = _join(lines, text)
    try:
        got = load_yaml(out) or {}
    except yaml.YAMLError:
        got = None
    if got != want:
        raise EditError("the edit did not read back as meant; nothing was written")
    return out


def _added(indent: str, key: object, value: object) -> list[str]:
    """The lines of a new entry of a spec: a mapping as a block."""
    said = _block({key: value}) if isinstance(value, dict) else [f"{flow(key)}: {flow(value)}"]
    return [f"{indent}{s}\n" for s in said]


def entry_value(text: str, words: bool) -> object:
    """What an entry is set to: None to take it out, the YAML the text reads as, or, for a formula (words), the text
    itself unless it is a number or a truth value."""
    if not text.strip():
        return None
    if words:
        try:
            value = load_yaml(text)
        except yaml.YAMLError:
            return text.strip()
        return value if isinstance(value, (bool, int, float)) else spec_expressions.one_line(text)
    return parse_value(text)


def _block(value: dict) -> list[str]:
    out: list[str] = []
    for k, v in value.items():
        if isinstance(v, dict) and v:
            out += [f"{flow(k)}:", *(f"  {s}" for s in _block(v))]
        else:
            out.append(f"{flow(k)}: {flow(v)}")
    return out


def with_value(raw: Any, path: tuple[str, ...], value: object) -> dict:
    """raw with the entry at path set, or taken out with the mappings it leaves empty."""
    out = dict(raw) if isinstance(raw, dict) else {}
    key = next((k for k in out if str(k) == path[0]), path[0])
    if len(path) > 1:
        below = with_value(out.get(key), path[1:], value)
        if below or value is not None:
            out[key] = below
        else:
            out.pop(key, None)
    elif value is None:
        out.pop(key, None)
    else:
        out[key] = value
    return out
