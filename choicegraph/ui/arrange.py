"""The order of the run in project.yaml's `run:`: which stage of which package runs where, what a loop repeats, and the
flows.

The page shows a flow as its stages from top to bottom, a loop as a box around some of them, and sends the whole
arrangement as it should be: `["aequilibrae.free_flow", {"loop": "demand_supply", "steps": ["activitysim.trips"]}]`. A
stage is `package.stage`, and a package without steps, which only brings tables or models, its name alone.

`run:` says the same in fewer words: a package by itself stands for every stage of it that no other entry names. So
`entries_for` finds the entries that make the arrangement and stay closest to those written, and `written` moves, adds and
takes out their lines, comments with them (list_entries.py). A project that takes `run:` from one it extends gets its own copy
first, and loses it again once it says what the parent's says (loop_settings.py).
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NamedTuple

import yaml

from .._yaml import load_yaml
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import Change, EditError, change
from ..core.editing.step_edits import _children, _indent, _join, _lines, flow as inline, shifted, with_comments
from ..core.packages.run_order import DEFAULT_FLOW, FLOW_NAME, LoopEntry, RunEntry, label_in, package_of, parse_flows
from ..errors import SpecError
from . import loop_settings
from .list_entries import _block, _list_at, _node, _spans, with_entry, without_entry

if TYPE_CHECKING:
    from ..core.packages.declarations import Declarations
    from .project_view import Workspace, _Loaded

PROJECT = "project.yaml"
GROUP = "run:"  # what the list of changes files the order of a flow under: run:<flow>
OPS = ("arrange", "add_flow", "delete_flow")
NEW_LOOP = {"max_iterations": 10, "until": {"demand_change": 0.01}}

Arrangement = list[Any]  # a stage, or {"loop": name, "steps": [stages]}


# ---------------------------------------------------------------------- what a flow runs
def arranged(entries: list[RunEntry], decl: "Declarations") -> Arrangement:
    """The stages that the entries of a flow run, in order, each loop with its own."""
    named: dict[str, set[str]] = {}
    for e in entries:
        for r in e.steps if isinstance(e, LoopEntry) else (e,):
            if r.stage is not None:
                named.setdefault(r.package, set()).add(r.stage)

    def stages(refs: Any) -> list[str]:
        out: list[str] = []
        for r in refs:
            pkg = decl.packages.get(r.package)
            every = list(pkg.stage_ids) if pkg else []
            if r.stage is not None:
                out.append(str(r))
            elif every:
                out += [f"{r.package}.{s}" for s in every if s not in named.get(r.package, ())]
            else:
                out.append(r.package)
        return out

    out: Arrangement = []
    for e in entries:
        if isinstance(e, LoopEntry):
            out.append({"loop": e.settings.name, "steps": stages(e.steps)})
        else:
            out += stages([e])
    return out


def _flat(run: Arrangement) -> list[str]:
    return [s for x in run for s in (x["steps"] if isinstance(x, dict) else [x])]


def _places(run: Arrangement) -> list[tuple[str, str]]:
    """Each stage with the loop it is in, "" for none."""
    return [
        (s, x["loop"] if isinstance(x, dict) else "") for x in run for s in (x["steps"] if isinstance(x, dict) else [x])
    ]


def entries_for(run: Arrangement, held: list[RunEntry], decl: "Declarations") -> list[Any]:
    """The entries of `run:` that make this arrangement: a name, or {"loop": name, "steps": [names]}. A package that
    stands for the rest of its stages (held) goes on doing so where the most of them still run one after the other."""
    refs = [r for e in held for r in (e.steps if isinstance(e, LoopEntry) else (e,))]
    whole = {r.package for r in refs if r.stage is None}
    named = {str(r) for r in refs if r.stage is not None}
    went = shifted(_flat(arranged(held, decl)), _flat(run))
    places = _places(run)
    rest: dict[str, set[int]] = {}  # a package -> the places in the run of the stages that its name alone stands for
    for package in dict.fromkeys(package_of(s) for s, _ in places):
        its = list(decl.packages[package].stage_ids) if package in decl.packages else []
        there = [label_in(s) for s, _ in places if package_of(s) == package]
        new = package not in {r.package for r in refs}
        if set(there) != set(its) or not (package in whole or new):  # its name would run a stage that is left out
            continue
        best: list[int] = []
        row: list[int] = []
        for k, (s, loop) in enumerate([*places, ("", "")]):
            stage = label_in(s)
            goes_on = package_of(s) == package and stage in its
            follows = row and places[row[-1]][1] == loop and row[-1] == k - 1
            if goes_on and follows and its.index(stage) > its.index(label_in(places[row[-1]][0])):
                row.append(k)
                continue
            for end in (0, -1):  # a stage that was named beside the rest stays so
                while row and places[row[end]][0] in named - went:
                    row.pop(end)
            worth = [sum(places[k][0] not in named for k in r) for r in (row, best)]
            if (worth[0], len(row)) > (worth[1], len(best)):
                best = row
            row = [k] if goes_on else []
        rest[package] = set(best)

    out: list[Any] = []
    k = 0
    for x in run:
        inside: list[str] = []
        for s in x["steps"] if isinstance(x, dict) else [x]:
            package = package_of(s)
            if k not in rest.get(package, ()):
                inside.append(s)
            elif k == min(rest[package]):
                inside.append(package)
            k += 1
        if isinstance(x, dict):
            out.append({"loop": x["loop"], "steps": inside})
        else:
            out += inside
    return out


# ---------------------------------------------------------------------- the lines of run:
def _flow_path(raw: Any, name: str) -> tuple:
    run = raw.get("run") if isinstance(raw, dict) else None
    if isinstance(run, dict):
        return ("run", name)
    if name != DEFAULT_FLOW:
        raise EditError(f"run: has no flow {name} any more; the page has been read again")
    return ("run",)


def _said(entry: Any) -> str:
    """An entry of a list as what it is known by: its name, or `loop:` and the loop's."""
    return f"loop:{entry['loop'].get('name')}" if isinstance(entry, dict) and "loop" in entry else str(entry)


def _put_in(text: str, path: tuple, entry: Any, at: int) -> str:
    """The text with an entry put into a list, a loop as a block of its own."""
    node = _node(text, path)
    if isinstance(node, yaml.SequenceNode) and node.flow_style:
        held = _list_at(text, path)[1]
        if not isinstance(entry, dict) or len(path) > 2:
            return _in_a_row(text, path, [*held[:at], entry, *held[at:]])
        text = _as_block(text, path)
    if not isinstance(entry, dict):
        return with_entry(text, path, entry, at)
    raw, held = _list_at(text, path)
    hold = "a loop goes here"  # its line is written again as the loop's
    lines = _lines(with_entry(text, path, hold, at))
    k = next(k for k, s in enumerate(lines) if s.strip() == f"- {hold}")
    indent = _indent(lines[k])
    body = [f"{indent}    {key}: {inline(value)}\n" for key, value in entry["loop"].items()]
    lines[k : k + 1] = [f"{indent}- loop:\n", *body]
    want = copy.deepcopy(raw)
    _set_at(want, path, [*held[:at], entry, *held[at:]])
    return _read_back(_join(lines, text), want)


def _taken_out(text: str, path: tuple, index: int) -> str:
    node = _node(text, path)
    if isinstance(node, yaml.SequenceNode) and node.flow_style:
        held = _list_at(text, path)[1]
        return _in_a_row(text, path, [*held[:index], *held[index + 1 :]])
    return without_entry(text, path, index)


def _in_a_row(text: str, path: tuple, want: list) -> str:
    """The text with a list that is written `[a, b]` holding these."""
    node, raw = _node(text, path), load_yaml(text)
    _set_at(raw, path, want)
    return _read_back(text[: node.start_mark.index] + inline(want) + text[node.end_mark.index :], raw)


def _as_block(text: str, path: tuple) -> str:
    """The text with a list that is written `[a, b]` written an entry to a line, the comment beside it staying there."""
    node, raw = _node(text, path), load_yaml(text)
    lines = _lines(text)
    first, last = node.start_mark, node.end_mark
    indent = _indent(lines[first.line]) + "  "
    head, tail = lines[first.line][: first.column].rstrip(), lines[last.line][last.column :].strip()
    entries = [f"{indent}- {inline(e)}\n" for e in _list_at(text, path)[1]]
    lines[first.line : last.line + 1] = [head + (f"   {tail}" if tail else "") + "\n", *entries]
    return _read_back(_join(lines, text), raw)


def _set_at(raw: Any, path: tuple, want: list) -> None:
    _held_at(raw, path[:-1])[path[-1]] = want


def _moved(text: str, path: tuple, index: int, to_path: tuple, at: int) -> str:
    """The text with entry `index` of one list put before entry `at` of another, or of the same without it: its
    lines with their comments where both are blocks, else what it says."""
    raw, held = _list_at(text, path)
    entry = held[index]
    source, goal = _node(text, path), _node(text, to_path)
    blocks = all(isinstance(n, yaml.SequenceNode) and not n.flow_style and n.value for n in (source, goal))
    if not blocks:
        if to_path == path:
            return _put_in(_taken_out(text, path, index), path, entry, at)
        n = len(to_path)
        after = (
            path[:n] == to_path and len(path) > n and path[n] >= at
        )  # the list it leaves stands under one further on
        path = (*to_path, path[n] + 1, *path[n + 1 :]) if after else path
        return _taken_out(_put_in(text, to_path, entry, at), path, index)
    lines = _lines(text)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    first, last = with_comments(text, *_spans(text, source)[index])
    indent, wide = goal.start_mark.column, source.start_mark.column
    chunk = [
        " " * indent + s[wide:] if s.strip() and len(_indent(s)) >= wide else s.lstrip(" ") for s in lines[first:last]
    ]
    spans = _spans(text, goal)
    if path == to_path:
        spans = [s for k, s in enumerate(spans) if k != index]
    into = with_comments(text, *spans[at])[0] if at < len(spans) else with_comments(text, *spans[-1])[1]
    if into >= last:
        lines[into:into] = chunk
        del lines[first:last]
    else:
        del lines[first:last]
        lines[into:into] = chunk
    want = copy.deepcopy(raw)
    left, joined = _held_at(want, path), _held_at(want, to_path)
    left.pop(index)
    joined.insert(at, entry)
    if not left:  # `steps:` with nothing under it, of a loop that goes next or is filled again
        want = _without_empty(want)
    out = _join(lines, text)
    return _read_back(out, want)


def _held_at(raw: Any, path: tuple) -> list:
    for key in path:
        raw = raw[key]
    return raw


def _without_empty(raw: Any) -> Any:
    if isinstance(raw, dict):
        return {k: None if v == [] else _without_empty(v) for k, v in raw.items()}
    return [_without_empty(v) for v in raw] if isinstance(raw, list) else raw


def _read_back(out: str, want: Any) -> str:
    try:
        got = load_yaml(out)
    except yaml.YAMLError:
        got = None
    if got != want:
        raise EditError("the edit did not read back as meant; nothing was written")
    return out


def _lists(text: str, name: str) -> dict[str, tuple]:
    """The lists of a flow: its own under "", and that of each loop under its name -> where they are."""
    raw = load_yaml(text)
    path = _flow_path(raw, name)
    out: dict[str, tuple] = {"": path}
    for k, e in enumerate(_held_at(raw, path)):
        if isinstance(e, dict) and "loop" in e:
            out[e["loop"]["name"]] = (*path, k, "loop", "steps")
    return out


def written(text: str, name: str, want: list[Any], loop_of: Callable[[str], dict]) -> str:
    """project.yaml's text whose flow `name` has these entries (entries_for). loop_of: what a loop that the flow does
    not have yet says, but for its steps."""
    goal: dict[str, list[str]] = {"": [f"loop:{e['loop']}" if isinstance(e, dict) else e for e in want]}
    goal.update({e["loop"]: e["steps"] for e in want if isinstance(e, dict)})
    for at in goal:
        for _ in range(200):  # each turn puts one entry where it belongs
            lists = _lists(text, name)
            held = {k: [_said(e) for e in _list_at(text, p)[1]] for k, p in lists.items()}
            mine, its = held[at], goal[at]
            k = next((k for k, (a, b) in enumerate(zip(mine, its)) if a != b), min(len(mine), len(its)))
            if k == len(its):
                break  # what is left over goes to where it belongs, or out, below
            entry = its[k]
            if entry in mine:
                down = k + 1 < len(mine) and mine[k + 1] == entry and mine[k] in its
                if down:
                    text = _moved(text, lists[at], k, lists[at], min(its.index(mine[k]), len(mine) - 1))
                else:
                    text = _moved(text, lists[at], mine.index(entry), lists[at], k)
                continue
            other = next((o for o, had in held.items() if entry in had and entry not in goal.get(o, ())), None)
            if other is not None:
                text = _moved(text, lists[other], held[other].index(entry), lists[at], k)
            elif entry.startswith("loop:"):
                loop = entry.removeprefix("loop:")
                text = _put_in(text, lists[at], {"loop": {**loop_of(loop), "steps": goal[loop]}}, k)
            else:
                text = _put_in(text, lists[at], entry, k)
    for at in goal:
        while True:
            lists = _lists(text, name)
            mine = [_said(e) for e in _list_at(text, lists[at])[1]]
            if len(mine) <= len(goal[at]):
                break
            text = _taken_out(text, lists[at], len(mine) - 1)
    return text


def with_flow(text: str, name: str, entries: list[Any], first: str = DEFAULT_FLOW) -> str:
    """The text with one more flow, last. A `run:` of one flow becomes that flow under its name, its lines as they are."""
    raw = load_yaml(text)
    run = raw["run"]
    start, last = _children(text, ())["run"]
    lines = _lines(text)
    if not lines[last - 1].endswith("\n"):
        lines[last - 1] += "\n"
    if isinstance(run, list):
        node = _node(text, ("run",))
        if node.flow_style:
            line = lines[start - 1]
            lines[start - 1 : last] = [
                "run:\n",
                f"  {first}: {line[node.start_mark.column :]}",
                *("  " + s for s in lines[start:last]),
            ]
        else:
            below = [("  " + s if s.strip() else s) for s in lines[start:last]]
            if node.start_mark.column == 0:  # a list may stand under its key's own column
                below = ["  " + s if s.strip() else s for s in below]
            lines[start:last] = [f"  {first}:\n", *below]
        run = {first: run}
        text = _read_back(_join(lines, text), {**raw, "run": run})
        start, last = _children(text, ())["run"]
        lines = _lines(text)
    node = _node(text, ("run",))
    if node.flow_style:
        raise EditError("run: is written on one line; write its flows a line each in project.yaml, then add one here")
    indent = " " * node.start_mark.column
    lines[last:last] = [f"{indent}{name}:\n", *(s for e in entries for s in _block(indent + "  ", e))]
    return _read_back(_join(lines, text), {**raw, "run": {**run, name: entries}})


def without_flow(text: str, name: str) -> str:
    raw = load_yaml(text)
    start, last = with_comments(text, *_span(text, ("run",), name))
    lines = _lines(text)
    del lines[start:last]
    return _read_back(_join(lines, text), {**raw, "run": {k: v for k, v in raw["run"].items() if k != name}})


def _span(text: str, path: tuple, key: str) -> tuple[int, int]:
    first, last = _children(text, path)[key]
    return first - 1, last


# ---------------------------------------------------------------------- the edits
def _flows(text: str) -> dict[str, list[RunEntry]] | None:
    """The flows that a project.yaml's text says; None when it writes no run:."""
    raw = load_yaml(plain(text)) or {}
    return parse_flows(raw["run"]) if isinstance(raw, dict) and "run" in raw else None


def _loops_of(text: str, name: str) -> dict[str, dict]:
    """Each loop of a flow as the text writes it, without its steps."""
    raw = load_yaml(plain(text)) or {}
    if "run" not in raw or name not in parse_flows(raw["run"]):
        return {}
    return {
        e["loop"]["name"]: {k: v for k, v in e["loop"].items() if k != "steps"}
        for e in _held_at(raw, _flow_path(raw, name))
        if isinstance(e, dict)
    }


def _same_run(a: str, b: str, decl: "Declarations") -> bool:
    """Whether run: of two texts runs the same, in the same loops, though they may say it in other words."""
    one, two = _flows(a), _flows(b)
    if one is None or two is None or list(one) != list(two):
        return False
    settings = [
        {(f, e.settings) for f, entries in flows.items() for e in entries if isinstance(e, LoopEntry)}
        for flows in (one, two)
    ]
    return settings[0] == settings[1] and all(arranged(one[f], decl) == arranged(two[f], decl) for f in one)


def _tidy(ws: "Workspace", loaded: "_Loaded", text: str) -> str:
    """The text without a run: of its own that says what the parent's says, or with the lines that run: had before the
    app wrote it when it runs the same again."""
    path, decl = ws.root / PROJECT, loaded.declarations
    original = ws.session.original(path)
    before = plain(original if original is not None else read(path))
    parent = loop_settings.parent_of(loaded)
    if _flows(before) is None:
        return loop_settings.without_needless_run(text, before, parent, lambda a, b: _same_run(a, b, decl))
    if ws.session.mine(path) not in (None, read(path)) or not _same_run(text, before, decl):
        return text
    theirs, mine = _span(before, (), "run"), _span(text, (), "run")
    lines, had = _lines(text), _lines(before)
    lines[mine[0] : mine[1]] = had[theirs[0] : theirs[1]]
    return _join(lines, text)


def view(ws: "Workspace") -> dict:
    """The flow that this workspace reads, as the page arranges it."""
    loaded = ws.state().loaded
    if loaded is None:
        return {"error": ws.state().error}
    decl, name = loaded.declarations, loaded.graph.flow
    run = arranged(loaded.decl.flows[name], decl)
    every = [f"{p}.{s}" for p, pkg in decl.packages.items() for s in pkg.stage_ids]
    return {
        "error": None,
        "flow": name,
        "flows": list(loaded.decl.flows),
        "from": loop_settings.inherited(ws, loaded),
        "run": run,
        "out": [s for s in every if s not in _flat(run)],
    }


def _checked_run(run: Any, decl: "Declarations") -> Arrangement:
    """An arrangement as the page sent it, refused when it is not one that a run can have."""
    every = {f"{p}.{s}" for p, pkg in decl.packages.items() for s in pkg.stage_ids}
    every |= {p for p, pkg in decl.packages.items() if not pkg.stage_ids}
    out: Arrangement = []
    for x in run if isinstance(run, list) else []:
        if isinstance(x, dict):
            name, steps = str(x.get("loop") or "").strip(), [str(s) for s in x.get("steps") or []]
            if not FLOW_NAME.fullmatch(name):
                raise EditError(f"{name!r} is not a name: use letters, digits, _, - and .")
            if name in [y["loop"] for y in out if isinstance(y, dict)]:
                raise EditError(f"there is a loop {name} already")
            if not steps:
                raise EditError(f"loop {name} would hold nothing: take the loop out instead")
            out.append({"loop": name, "steps": steps})
        else:
            out.append(str(x))
    flat = _flat(out)
    strange = [s for s in flat if s not in every]
    if strange or len(set(flat)) < len(flat) or not flat:
        raise EditError(
            f"the project has no stage {strange[0]}" if strange else "each stage runs once, and a run has one at least"
        )
    return out


def edited(ws: "Workspace", loaded: "_Loaded", op: str, args: dict) -> Change:
    """The change of project.yaml that one edit of the page makes."""
    decl, flows = loaded.declarations, loaded.decl.flows
    name = str(args.get("flow") or loaded.graph.flow)
    parent = loop_settings.parent_of(loaded)
    if op != "add_flow" and name not in flows:
        raise EditError(f"run: has no flow {name} any more; the page has been read again")

    def own(text: str) -> str:
        if _flows(text) is not None:
            return text
        if parent is None:
            raise EditError("project.yaml has no run: to change")
        return loop_settings.with_run(text, parent)

    if op == "arrange":
        now = arranged(flows[name], decl)
        if args.get("was") is not None and args["was"] != now:
            raise EditError(
                "the order of the run was changed in the file meanwhile, so nothing was written; it has been read again"
            )
        want = _checked_run(args.get("run"), decl)
        _keeps_packages(want, name, loaded)
        entries = entries_for(want, flows[name], decl)

        # a loop that was taken out and comes back has the limits it had
        known = _loops_of(parent.text if parent else "", name) | _loops_of(
            ws.session.original(ws.root / PROJECT) or "", name
        )

        def edit(text: str) -> str:
            text = written(own(text), name, entries, lambda loop: known.get(loop) or {"name": loop, **NEW_LOOP})
            got = _flows(text)
            if got is None or arranged(got[name], decl) != want:
                raise EditError("the edit did not read back as meant; nothing was written")
            return _tidy(ws, loaded, text)

    elif op == "add_flow":
        like = str(args.get("like") or loaded.graph.flow)
        if not FLOW_NAME.fullmatch(name):
            raise EditError(f"{name!r} is not a name: use letters, digits, _, - and .")
        if name in flows:
            raise EditError(f"there is a flow {name} already")

        def edit(text: str) -> str:
            text = own(text)
            raw = load_yaml(text)
            entries = copy.deepcopy(_held_at(raw, _flow_path(raw, like)))
            return _tidy(ws, loaded, with_flow(text, name, entries))

    elif op == "delete_flow":
        if len(flows) < 2:
            raise EditError("a project has one flow at least")

        def edit(text: str) -> str:
            return _tidy(ws, loaded, without_flow(own(text), name))

    else:
        raise EditError(f"the run has no edit {op}")
    return change(ws.root / PROJECT, edit)


def _keeps_packages(run: Arrangement, name: str, loaded: "_Loaded") -> None:
    """A package that no flow names is no part of the project, with its tables: refused."""
    others = {
        package_of(s)
        for f, e in loaded.decl.flows.items()
        if f != name
        for s in _flat(arranged(e, loaded.declarations))
    }
    kept = others | {package_of(s) for s in _flat(run)}
    gone = next(
        (
            package_of(s)
            for s in _flat(arranged(loaded.decl.flows[name], loaded.declarations))
            if package_of(s) not in kept
        ),
        None,
    )
    if gone:
        raise EditError(
            f"this is the last stage of {gone} in the run: without one, the package and its tables would leave the project"
        )


# ---------------------------------------------------------------------- the list of changes
class Changed(NamedTuple):
    flow: str
    was: str | None  # None: the flow is new
    now: str | None  # None: it is gone
    held: str | None  # what it was when the app started
    here: bool
    older: bool


def _words(entries: list[RunEntry] | None) -> str | None:
    if entries is None:
        return None
    return ", ".join(
        f"loop {e.settings.name} [{', '.join(map(str, e.steps))}]" if isinstance(e, LoopEntry) else str(e)
        for e in entries
    )


def _base(ws: "Workspace", loaded: "_Loaded", then: dict | None, theirs: dict | None) -> dict | None:
    """What the flows are compared with: the parent's, when this project runs the parent's packages in the same loops or
    runs the parent's own, else, and with defaults of its own, what they were before the changes."""
    if theirs is None or then is None or not ws.from_starter(loaded):
        return theirs if then is None else then

    def held(flows: dict) -> set[str]:
        return {package_of(s) for e in flows.values() for s in _flat(arranged(e, loaded.declarations))}

    return theirs if held(then) <= held(theirs) else then


def changed(ws: "Workspace", loaded: "_Loaded") -> list[Changed]:
    """The flows that run in another order, or in other loops, than those they are compared with."""
    path, decl = ws.root / PROJECT, loaded.declarations
    parent = loop_settings.parent_of(loaded)
    text = read(path)
    original, mine = ws.session.original(path), ws.session.mine(path)
    try:
        theirs = _flows(parent.text) if parent else None
        then, apps = (_flows(t if t is not None else text) for t in (original, mine))
    except (yaml.YAMLError, SpecError):  # being edited by hand
        return []
    old: dict = then or theirs or {}
    apps = apps or theirs or {}
    base = _base(ws, loaded, old, theirs) or {}
    now = loaded.decl.flows

    def runs(flows: dict, name: str) -> Arrangement | None:
        return arranged(flows[name], decl) if name in flows else None

    out = []
    for name in dict.fromkeys([*now, *base]):
        if runs(now, name) == runs(base, name):
            continue
        here = runs(apps, name) != runs(old, name) and runs(apps, name) == runs(now, name)
        older = not here or runs(old, name) != runs(base, name)
        out.append(Changed(name, _words(base.get(name)), _words(now.get(name)), _words(old.get(name)), here, older))
    return out


def take_back(ws: "Workspace", loaded: "_Loaded", text: str, names: list[str], made_here: bool) -> str:
    """project.yaml's text (plain) with these flows as they were. A loop that is there still keeps its limits."""
    if not names:
        return text
    parent = loop_settings.parent_of(loaded)
    original = plain(ws.session.original(ws.root / PROJECT) or text)
    then_text = original if _flows(original) is not None or parent is None else parent.text
    theirs = _flows(parent.text) if parent else None
    then = _flows(then_text) or {}
    to_parents = not made_here and _base(ws, loaded, then, theirs) == theirs
    if parent and theirs and to_parents:
        then, then_text = theirs, parent.text
    raw = load_yaml(then_text)
    for name in names:
        now = _flows(text) or {}
        if name not in then:
            text = without_flow(text, name) if name in now else text
        elif name not in now:
            text = with_flow(text, name, _held_at(raw, _flow_path(raw, name)))
        else:
            source = _held_at(raw, _flow_path(raw, name))
            want = [
                {"loop": e["loop"]["name"], "steps": [str(s) for s in e["loop"]["steps"]]}
                if isinstance(e, dict)
                else str(e)
                for e in source
            ]
            text = written(text, name, want, _loops_of(then_text, name).__getitem__)
    return _tidy(ws, loaded, text)
