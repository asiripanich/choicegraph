"""The edits the app makes to a step: its settings (`with:`), and its place in its package's step list.

    set_setting      give one setting a value, written as YAML (`10`, `{method: simulation}`)
    unset_setting    take a setting out (in project.yaml's steps:, a null)
    restore_setting  drop the project's change of a setting, so the starter's value is read again
    move_step        move a step to another place in its package
    take_out_step    take a step out of the run
    put_back_step    put back a step this project took out

Where a change goes:

- A setting of a step whose models/<step>.yaml the project owns: that file, in place (`set_file_with`): the line of
  the setting in a `with:` written as a block, else the `with:` line. Of a step written out in a package.yaml the
  project owns: the `with:` line of its item is rewritten as one flow mapping (a comment at its end is kept).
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

Like edits.py, every edit is read back: the file must load as exactly what the edit meant.
"""

from __future__ import annotations

import re
from typing import Any

import yaml

from .._yaml import STEP_KEYS, load_yaml
from ..core.packages import step_changes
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


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def _join(lines: list[str], original: str) -> str:
    out = "".join(lines)
    if out and not out.endswith("\n") and original.endswith("\n"):
        out += "\n"
    return out


def _check(out: str, raw: dict, key: str, want: object) -> str:
    """out, if it loads as raw with `key` set to want (or without it when want is None), else refused."""
    expect = {k: v for k, v in raw.items() if k != key}
    if want is not None:
        expect[key] = want
    try:
        got = load_yaml(out) or {}
    except yaml.YAMLError:
        got = None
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


def set_step_change(text: str, name: str, change: object) -> str:
    """project.yaml's text with `steps: name:` set to change: a mapping, TAKE_OUT (`name: null`, the step taken out
    of the run) or None (the entry taken out; steps: goes when it is empty)."""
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
    lines = _lines(text)
    kl = key_lines(text)
    kids = _children(text, ("steps",)) if steps else {}
    if steps and len(kids) != len(steps):
        raise EditError("write steps: in project.yaml as a block, one step to a key, to change it here")
    indent = _indent(lines[kids[next(iter(kids))][0] - 1]) if kids else "  "
    if change is TAKE_OUT:
        block = [f"{indent}{name}: null\n"]
    elif isinstance(change, dict) and change and set(change) <= set(step_changes.PLACES):  # a move: one line
        block = [f"{indent}{name}: {flow(change)}\n"]
    else:
        assert change is None or isinstance(change, dict)
        block = [f"{indent}{name}:\n"] + [f"{indent}  {k}: {flow(v)}\n" for k, v in (change or {}).items()]
    if name in kids:
        first, last = kids[name]
        lines[first - 1 : last] = block if change else []
        if not want:  # the last change went: so does steps:
            at = kl[("steps",)]
            if lines[at - 1].strip() == "steps:":
                del lines[at - 1]
    elif change:
        if ("steps",) in kl:
            at = kl[("steps",)]
            if kids:
                at = max(last for _, last in kids.values())
            else:
                lines[at - 1] = "steps:\n"  # `steps:` or `steps: {}`
            lines[at:at] = block
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines += ["steps:\n", *block]
    else:
        return text
    return _check(_join(lines, text), raw, "steps", want or None)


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
            if at == first:
                raise EditError("this step's item starts with with:; put another key first to change it here")
            later = [v for k, v in kl.items() if k[:2] == ("steps", index) and len(k) == 3 and v > at]
            end = (min(later) - 1) if later else last
            while end > at and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
                end -= 1
            line = lines[at - 1]
            prefix = line[: line.index("with:")]
            tail = _comment(line, item.get("with")) if end == at else ""
            lines[at - 1 : end] = [f"{prefix}with: {flow(new)}{tail}\n"] if new else []
    want = list(items)
    want[index] = want_item
    return _check(_join(lines, text), raw, "steps", want)


def _comment(line: str, value: object, key: str = "with:") -> str:
    """The comment at the end of a one-line `with: {...}  # ...`, kept when the line is rewritten."""
    for m in re.finditer(r"\s+#", line):
        try:
            if yaml.safe_load(line[: m.start()].split(key, 1)[1]) == value:
                return line[m.start() :].rstrip("\r\n")
        except yaml.YAMLError:
            continue
    return ""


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


_STAGE = re.compile(r"^(\s*)- stage:\s*(.+?)\s*$")


def _strip_stage(chunk: list[str]) -> tuple[str, list[str]]:
    """The item's lines without its `stage:` line, and that line's value text."""
    m = _STAGE.match(chunk[0].rstrip("\r\n"))
    if not m or len(chunk) < 2 or _indent(chunk[1]) != m.group(1) + "  ":
        raise EditError("the stage's first step must start with its own `- stage: name` line to be moved here")
    return m.group(2), [m.group(1) + "- " + chunk[1].lstrip(), *chunk[2:]]


def _add_stage(chunk: list[str], stage: str) -> list[str]:
    m = re.match(r"^(\s*)- (.*)$", chunk[0].rstrip("\r\n"))
    if not m or m.group(2).startswith("{"):
        raise EditError("write this step in package.yaml as a block (one key to a line) to move it here")
    ind, rest = m.group(1), m.group(2)
    if ":" not in rest.split("#", 1)[0]:  # a bare `- activitysim.x`
        rest = f"use: {rest}"
    return [f"{ind}- stage: {stage}\n", f"{ind}  {rest}\n", *chunk[1:]]


def reorder(text: str, index: int, to: int | None) -> str:
    """package.yaml's text with step `index` moved to place `to` of its stage (None: taken out)."""
    raw, items, spans = _items(text)
    if not 0 <= index < len(items):
        raise EditError(f"the package has no step {index + 1}")
    lo, hi = stage_range(text, index)
    if to is not None and not lo <= to <= hi:
        raise EditError("a step moves inside its stage; to move it to another stage, edit package.yaml")
    if to is None and lo == hi:
        raise EditError("it is the only step of its stage; take the stage out in package.yaml")
    lines = _lines(text)
    chunks = [lines[a - 1 : b] for a, b in spans[lo : hi + 1]]
    gaps = [lines[spans[k][1] : spans[k + 1][0] - 1] for k in range(lo, hi)]  # comments between items stay put
    order = list(range(lo, hi + 1))
    order.remove(index)
    if to is not None:
        order.insert(to - lo, index)
    stage = None
    if _starts(items[lo]) and order[0] != lo:  # the stage line goes to the step that is first now
        stage, chunks[0] = _strip_stage(chunks[0])
        chunks[order[0] - lo] = _add_stage(chunks[order[0] - lo], stage)
    body = _laid_out([chunks[k - lo] for k in order], gaps, index - lo if to is None else None)
    lines[spans[lo][0] - 1 : spans[hi][1]] = body
    want_items = [dict(it) if isinstance(it, dict) else it for it in items]
    if stage is not None:
        name = want_items[lo].pop("stage")
        moved = want_items[order[0]]
        want_items[order[0]] = {"stage": name, **(moved if isinstance(moved, dict) else {"use": moved})}
    want = want_items[:lo] + [want_items[k] for k in order] + want_items[hi + 1 :]
    return _check(_join(lines, text), raw, "steps", want)


def _laid_out(chunks: list[list[str]], gaps: list[list[str]], gone: int | None) -> list[str]:
    """The items' lines (`chunks`, in their new order) with the comments between them (`gaps`) where they were.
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
    root: Any = yaml.compose(text)
    steps = next(v for k, v in root.value if k.value == "steps")
    listed = next(v for k, v in steps.value if k.value == stage)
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
        lines = _lines(text)
        last = max(v for k, v in key_lines(text).items() if k[:3] == ("steps", stage, len(items) - 1))
        starts = [n.start_mark.line for n in listed.value]
        spans = []
        for k, first in enumerate(starts):
            end = starts[k + 1] if k + 1 < len(starts) else last
            while end - 1 > first and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
                end -= 1
            spans.append((first, end))
        if not lines[spans[-1][1] - 1].endswith("\n"):
            lines[spans[-1][1] - 1] += "\n"
        chunks = [lines[a:b] for a, b in spans]
        gaps = [lines[spans[k][1] : spans[k + 1][0]] for k in range(len(spans) - 1)]
        lines[spans[0][0] : spans[-1][1]] = _laid_out([chunks[k] for k in order], gaps, index if to is None else None)
        out = _join(lines, text)
    return _check(out, raw, "steps", {**raw["steps"], stage: [items[k] for k in order]})


# ---------------------------------------------------------------------- models/<step>.yaml
def set_file_with(text: str, new: dict | None) -> str:
    """The text of a step's own file with its with: set to new (None or {}: taken out). A with: written as a block
    changes only at the settings that differ, so its comments stay."""
    raw = load_yaml(text) or {}
    old = raw.get("with") or {}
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
    first, last = keys["with"]
    kids = _children(text, ("with",))
    if new and kids and min(a for a, _ in kids.values()) > first and len(kids) == len(old):
        indent = _indent(lines[next(iter(kids.values()))[0] - 1])
        if any(k not in old for k in new):
            end = max(b for _, b in kids.values())
            if not lines[end - 1].endswith("\n"):
                lines[end - 1] += "\n"
            lines[end:end] = [f"{indent}{k}: {flow(v)}\n" for k, v in new.items() if k not in old]
        for k, (a, b) in sorted(kids.items(), key=lambda kid: -kid[1][0]):
            if k not in new:
                del lines[a - 1 : b]
            elif new[k] != old[k]:
                tail = _comment(lines[a - 1], old[k], f"{k}:") if a == b else ""
                lines[a - 1 : b] = [f"{indent}{k}: {flow(new[k])}{tail}\n"]
    else:
        tail = _comment(lines[first - 1], old) if first == last else ""
        lines[first - 1 : last] = [f"with: {flow(new)}{tail}\n"] if new else []
    return _check(_join(lines, text), raw, "with", new or None)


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
    if want == raw:
        return text
    lines = _lines(text)
    node: Any = yaml.compose(text)
    depth, held, new = 0, raw, want  # down to the last mapping written as a block
    while True:
        found = next((v for k, v in node.value if str(k.value) == path[depth]), None)
        inside = isinstance(found, yaml.MappingNode) and not found.flow_style and depth + 1 < len(path)
        if not inside or path[depth] not in new:
            break
        node, held, new, depth = found, held[path[depth]], new[path[depth]], depth + 1
    key = path[depth]
    kids = _children(text, path[:depth])
    indent = " " * node.value[0][0].start_mark.column if node.value else ""
    if key in new:
        line = f"{indent}{key}: {flow(new[key])}"
        if isinstance(new[key], dict) and key not in held:  # a new key above it: as a block
            line = "\n".join(f"{indent}{s}" for s in _block({key: new[key]}))
        if key in kids:
            first, last = kids[key]
            tail = _comment(lines[first - 1], held[key], f"{key}:") if first == last else ""
            lines[first - 1 : last] = [f"{line}{tail}\n"]
        else:
            body = [first for name, (first, _) in kids.items() if name in BODY] if depth == 0 else []
            at = min(body) - 1 if body else max((last for _, last in kids.values()), default=len(lines))
            while body and at and lines[at - 1].lstrip().startswith("#"):  # its comment stays with the body
                at -= 1
            if at and not lines[at - 1].endswith("\n"):
                lines[at - 1] += "\n"
            lines[at:at] = [f"{line}\n"]
    else:
        first, last = kids[key]
        del lines[first - 1 : last]
    out = _join(lines, text)
    try:
        got = load_yaml(out) or {}
    except yaml.YAMLError:
        got = None
    if got != want:
        raise EditError("the edit did not read back as meant; nothing was written")
    return out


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
