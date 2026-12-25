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
  file, in place. Such moves stay inside a stage. In a list by stage (`steps: {long_term: [a, b]}`) the names change
  places (`reorder_stage`). In one list (`reorder`) a stage is named on its first step (`- stage: long_term`), so when the first step moves or goes, its `stage:` line moves to the step that is first
  now. Comments between items stay where they are.

A mapping written as a block changes only at the keys that differ (`_rewritten`), so its comments stay; a value on
one line is written again as one line, with the comment at its end. Comments inside a value of several lines that is
written again as one go above it. Like edits.py, every edit is read back: the file must load as exactly what the
edit meant.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

import yaml

from .._yaml import STEP_KEYS, load_yaml
from ..core import step_changes
from ..yaml_lines import key_lines
from .edits import EditError
from .model import _term_spans

SETTING_OPS = ("set_setting", "unset_setting", "restore_setting")
LIST_OPS = ("move_step", "take_out_step", "put_back_step")
TAKE_OUT = object()  # set_step_change's change that takes the step out: `name: null`


def flow(value: object) -> str:
    """A value as one line of YAML, the way package.yaml writes settings: `10`, `[1, 2]`, `{a: 1}`."""
    out = yaml.safe_dump(value, default_flow_style=True, sort_keys=False, width=10**9, allow_unicode=True).strip()
    return out[: -len("...")].strip() if out.endswith("\n...") or out.endswith("...") else out


def parse_value(text: str) -> object:
    try:
        value = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise EditError(f"{text!r} does not read as YAML: {str(exc).splitlines()[0]}") from None
    if value is None:
        raise EditError("give a value; to take the setting out, use Take out")
    return value


def merge_patch(old: object, new: object) -> object:
    """The change that, merged into `old` (core.step_changes.merge), gives `new`: keys that went become null."""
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
    for token in yaml.scan(text):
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
            indent, end = " " * node.value[0][0].start_mark.column, max(last for _, last in kids.values())
            if not lines[end - 1].endswith("\n"):
                lines[end - 1] += "\n"
            for k in new:
                said = add(indent, k, want[k]) if add else [f"{indent}{k}: {flow(want[k])}\n"]
                edits.append((end, end, said))

    node: Any = yaml.compose(text)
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


def entries_with_comments(text: str) -> dict[str, tuple[int, int]]:
    """The lines of each entry of steps: in project.yaml, a block, from the first, counted from 0, to before the
    second, with the comments that go with it."""
    return {k: with_comments(text, first - 1, last) for k, (first, last) in _children(text, ("steps",)).items()}


def put_last(text: str, name: str) -> str:
    """project.yaml's text with the entry of steps: of this name after the others, as it is written, with the comments
    that go with it."""
    text = _steps_as_block(text)
    spans = entries_with_comments(text)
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
    node: Any = yaml.compose(text)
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
        del lines[slice(*entries_with_comments(text)[name])]
        if not want and head:  # the last change went: so does steps:, unless a comment stands there
            lines[head - 1 : head] = [f"steps: {{}}{tail}\n"] if tail else []
    elif change:
        if head:
            at = max((last for _, last in entries_with_comments(text).values()), default=head)
            if not kids:
                lines[head - 1] = f"steps:{tail}\n"  # it was `steps:` or `steps: {}`
            if not lines[at - 1].endswith("\n"):
                lines[at - 1] += "\n"
            lines[at:at] = block
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines += ["steps:\n", *block]
    return _check(_join(lines, text), raw, "steps", want or None)


def _steps_as_block(text: str) -> str:
    """project.yaml's text with a `steps: {a: null}` written on one line written as a block, one step to a line."""
    node: Any = yaml.compose(text)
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
    lines = _lines(text)
    first, last = spans[index]
    head = lines[first - 1]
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
    root: Any = yaml.compose(text)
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


def _with_comments(text: str, items: list, spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The lines of each item, from 0, with the comments that go with it. One above a `- stage:` line is the stage's, and
    stays with that line."""
    out = [with_comments(text, first - 1, last) for first, last in spans]
    return [(b[0] - 1 if _starts(it) else first, last) for it, b, (first, last) in zip(items, spans, out)]


_STAGE = re.compile(r"^(\s*)- stage:\s*(.+?)\s*$")


def _top(chunk: list[str], first: int) -> int:
    """Which of an item's lines is the first from `first` that is no comment."""
    return next((n for n in range(first, len(chunk)) if not chunk[n].lstrip().startswith("#")), first)


def _strip_stage(chunk: list[str]) -> tuple[str, list[str]]:
    """The item's lines without its `stage:` line, and that line's value text. The comments under that line go above the
    item."""
    m, k = _STAGE.match(chunk[0].rstrip("\r\n")), _top(chunk, 1)
    if not m or len(chunk) <= k or _indent(chunk[k]) != m.group(1) + "  ":
        raise EditError("the stage's first step must start with its own `- stage: name` line to be moved here")
    above = [m.group(1) + s.lstrip() for s in chunk[1:k]]
    return m.group(2), [*above, m.group(1) + "- " + chunk[k].lstrip(), *chunk[k + 1 :]]


def _add_stage(chunk: list[str], stage: str) -> list[str]:
    """The item's lines with a `stage:` line, and the comments above the item under that."""
    k = _top(chunk, 0)
    m = re.match(r"^(\s*)- (.*)$", chunk[k].rstrip("\r\n"))
    if not m or m.group(2).startswith("{"):
        raise EditError("write this step in package.yaml as a block (one key to a line) to move it here")
    ind, rest = m.group(1), m.group(2)
    if ":" not in rest.split("#", 1)[0]:  # a bare `- activitysim.x`
        rest = f"use: {rest}"
    return [
        f"{ind}- stage: {stage}\n",
        *(f"{ind}  {s.lstrip()}" for s in chunk[:k]),
        f"{ind}  {rest}\n",
        *chunk[k + 1 :],
    ]


def reorder(text: str, index: int, to: int | None) -> str:
    """package.yaml's text with step `index`, and its comments, moved to place `to` of its stage (None: taken out)."""
    raw, items, spans = _items(text)
    if not 0 <= index < len(items):
        raise EditError(f"the package has no step {index + 1}")
    lo, hi = stage_range(text, index)
    if to is not None and not lo <= to <= hi:
        raise EditError("a step moves inside its stage; to move it to another stage, edit package.yaml")
    if to is None and lo == hi:
        raise EditError("it is the only step of its stage; take the stage out in package.yaml")
    lines, spans = _ended(text), _with_comments(text, items, spans)
    chunks = [lines[a:b] for a, b in spans[lo : hi + 1]]
    gaps = [lines[spans[k][1] : spans[k + 1][0]] for k in range(lo, hi)]  # what a blank line sets apart stays put
    order = list(range(lo, hi + 1))
    order.remove(index)
    if to is not None:
        order.insert(to - lo, index)
    stage = None
    if _starts(items[lo]) and order[0] != lo:  # the stage line goes to the step that is first now
        stage, chunks[0] = _strip_stage(chunks[0])
        chunks[order[0] - lo] = _add_stage(chunks[order[0] - lo], stage)
    body = _laid_out([chunks[k - lo] for k in order], gaps, index - lo if to is None else None)
    lines[spans[lo][0] : spans[hi][1]] = body
    want_items = [dict(it) if isinstance(it, dict) else it for it in items]
    if stage is not None:
        name = want_items[lo].pop("stage")
        moved = want_items[order[0]]
        want_items[order[0]] = {"stage": name, **(moved if isinstance(moved, dict) else {"use": moved})}
    want = want_items[:lo] + [want_items[k] for k in order] + want_items[hi + 1 :]
    return _check(_join(lines, text), raw, "steps", want)


def _laid_out(chunks: list[list[str]], gaps: list[list[str]], gone: int | None) -> list[str]:
    """The items' lines (`chunks`, in their new order) with what is between them (`gaps`) where it was.
    gone: the place an item was taken out of, so that there is one gap fewer, and no comment lost."""
    lead: list[str] = []
    trail: list[str] = []
    if gone == 0 and gaps:
        lead, gaps = gaps[0], gaps[1:]
    elif gone is not None and gaps and gone == len(gaps):
        gaps, trail = gaps[:-1], gaps[-1]
    elif gone is not None and gaps:
        gaps = [*gaps[: gone - 1], gaps[gone - 1] + gaps[gone], *gaps[gone + 1 :]]
    body = list(lead)
    for n, chunk in enumerate(chunks):
        body += chunk
        if n < len(gaps):
            body += gaps[n]
    return body + trail


def _stage_list(text: str, stage: str) -> tuple[Any, list[tuple[int, int]]]:
    """The list of a stage in a package.yaml whose steps: is by stage, and, when it is written as a block, the lines
    of each item, from 0, with the comments that go with it."""
    root: Any = yaml.compose(text)
    listed = next(v for k, v in next(v for k, v in root.value if k.value == "steps").value if k.value == stage)
    if listed.flow_style:
        return listed, []
    lines, starts = _lines(text), [n.start_mark.line for n in listed.value]
    ends = [*starts[1:], max(v for k, v in key_lines(text).items() if k[:3] == ("steps", stage, len(starts) - 1))]
    out = []
    for first, end in zip(starts, ends):
        while end - 1 > first and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
            end -= 1
        out.append(with_comments(text, first, end))
    return listed, out


def add_to_stage(text: str, stage: str, name: str, before: list[str], source: str | None = None) -> str:
    """package.yaml's text, whose steps: is by stage, with a step put in a stage, after the last of the steps
    `before` it that are there, or first. source: the file before the step was taken out, for its comments."""
    raw = load_yaml(text) or {}
    items = raw["steps"][stage]
    k = max((n + 1 for n, item in enumerate(items) if label_of(item) in before), default=0)
    listed, spans = _stage_list(text, stage)
    marks = [(n.start_mark.index, n.end_mark.index) for n in listed.value]
    if listed.flow_style:
        at, said = (marks[k - 1][1], f", {name}") if k else (marks[0][0], f"{name}, ")
        out = text[:at] + said + text[at:]
    else:
        lines, at = _ended(text), spans[k][0] if k < len(items) else spans[-1][1]
        block = [f"{_indent(lines[listed.value[0].start_mark.line])}- {name}\n"]
        if source and (theirs := _stage_list(source, stage)[1]):
            block = _ended(source)[slice(*theirs[len(before)])]
        lines[at:at] = block
        out = _join(lines, text)
    want = {**raw["steps"], stage: [*items[:k], name, *items[k:]]}
    return _check(out, raw, "steps", want)


def add_from(text: str, source: str, index: int) -> str:
    """package.yaml's text, whose steps: is one list, with step `index` of `source`, the file before it was taken out,
    put back in its stage, after the steps that stood before it."""
    _, theirs, spans = _items(source)
    raw, items, here = _items(text)
    lo, hi = stage_range(source, index)
    names = [label_of(item) for item in items]
    rest = [names.index(label_of(theirs[k])) for k in range(lo, hi + 1) if label_of(theirs[k]) in names]
    if not rest:
        raise EditError("its stage is gone from package.yaml; put the step back by hand")
    above = [names.index(label_of(theirs[k])) for k in range(lo, index) if label_of(theirs[k]) in names]
    after = max(above) if above else min(rest)
    lines, source_lines = _ended(text), _ended(source)
    here, spans = _with_comments(text, items, here), _with_comments(source, theirs, spans)
    chunk = source_lines[slice(*spans[index])]
    if _starts(theirs[index]):
        chunk = _strip_stage(chunk)[1]
    at = here[after][1]
    if above:  # under what was between it and the step above
        for line in source_lines[spans[index - 1][1] : spans[index][0]]:
            if at >= len(lines) or lines[at] != line:
                break
            at += 1
    lines[at:at] = chunk
    item = (
        {k: v for k, v in theirs[index].items() if k != "stage"} if isinstance(theirs[index], dict) else theirs[index]
    )
    out = _check(_join(lines, text), raw, "steps", [*items[: after + 1], item, *items[after + 1 :]])
    return out if above else reorder(out, after + 1, after)


def label_of(item: object) -> str:
    """The name a list of steps gives one of its steps, by which it is found in another version of the list."""
    said: object = item
    if isinstance(item, dict):
        said = next((item[k] for k in ("name", "use", "model", "python", "od_matrices") if item.get(k)), "")
        said = said.get("name") if isinstance(said, dict) else said
    return str(said).removeprefix("models/").removesuffix(".yaml").rpartition(".")[2]


def reorder_stage(text: str, stage: str, index: int, to: int | None) -> str:
    """package.yaml's text, whose steps: is by stage, with step `index` of the stage moved to place `to` of it
    (None: taken out)."""
    raw = load_yaml(text) or {}
    items = raw["steps"][stage]
    if to is not None and not 0 <= to < len(items):
        raise EditError("a step moves inside its stage; to move it to another stage, edit package.yaml")
    if to is None and len(items) == 1:
        raise EditError("it is the only step of its stage; take the stage out in package.yaml")
    order = list(range(len(items)))
    order.remove(index)
    if to is not None:
        order.insert(to, index)
    listed, spans = _stage_list(text, stage)
    at = [(n.start_mark.index, n.end_mark.index) for n in listed.value]
    if listed.flow_style:  # [a, b, c]: the names change places, whatever is between them stays
        words = [text[a:b] for a, b in at]
        out = text
        if to is None:
            first, last = (at[index][0], at[index + 1][0]) if index + 1 < len(at) else (at[index - 1][1], at[index][1])
            out = text[:first] + text[last:]
        else:
            for (a, b), k in reversed(list(zip(at, order))):
                out = out[:a] + words[k] + out[b:]
    else:
        lines = _ended(text)
        chunks = [lines[a:b] for a, b in spans]
        gaps = [lines[spans[k][1] : spans[k + 1][0]] for k in range(len(spans) - 1)]
        lines[spans[0][0] : spans[-1][1]] = _laid_out([chunks[k] for k in order], gaps, index if to is None else None)
        out = _join(lines, text)
    return _check(out, raw, "steps", {**raw["steps"], stage: [items[k] for k in order]})


def _listed(text: str, path: tuple) -> list[tuple[Any, tuple[int, int]]]:
    """Each item of the list of steps at path, `steps:` or a stage of it, with its lines and the comments that go with
    it; empty for a list on one line."""
    if len(path) == 2:
        return list(zip(load_yaml(text)["steps"][path[1]], _stage_list(text, path[1])[1]))
    _, items, spans = _items(text)
    return list(zip(items, _with_comments(text, items, spans)))


def list_as_it_was(base: str, now: str, path: tuple, other: str) -> str:
    """package.yaml's text `now` with the list of steps at path as base has it, step by step: one that says the same in
    both goes as it is written now, comments and all, any other as base writes it. `other`, which has the list too,
    when that does not come out saying the same."""
    try:
        theirs, mine = _listed(base, path), _listed(now, path)
        lines, was = _ended(now), _ended(base)
        text, spans = (now, mine) if len(mine) == len(theirs) else (base, theirs)  # what is between the steps
        ends = [key_lines(text)[path], *(last for _, (_, last) in spans)]
        body, above, end = [], [], mine[-1][1][1]
        for (item, at), before, (_, (first, _)) in zip(theirs, ends, spans):
            same, above = next((m for m in mine if m[0] == item), None), _ended(text)[before:first]
            body += above + (lines[slice(*same[1])] if same else was[slice(*at)])
        if text == base and not same and lines[end : end + len(above)] == above:  # left when the last step went
            end += len(above)
        lines[key_lines(now)[path] : end] = body
        out = _join(lines, now)
        return out if load_yaml(out) == load_yaml(other) else other
    except (yaml.YAMLError, LookupError, ValueError):
        return other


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
    said = _block({key: value}) if isinstance(value, dict) else [f"{key}: {flow(value)}"]
    return [f"{indent}{s}\n" for s in said]


def entry_value(text: str, words: bool) -> object:
    """What an entry is set to: None to take it out, the YAML the text reads as, or, for a formula (words), the text
    itself unless it is a number or a truth value."""
    if not text.strip():
        return None
    if words:
        try:
            value = yaml.safe_load(text)
        except yaml.YAMLError:
            return text.strip()
        return value if isinstance(value, (bool, int, float)) else " ".join(text.split())
    return parse_value(text)


def _block(value: dict) -> list[str]:
    out: list[str] = []
    for k, v in value.items():
        if isinstance(v, dict) and v:
            out += [f"{k}:", *(f"  {s}" for s in _block(v))]
        else:
            out.append(f"{k}: {flow(v)}")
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
