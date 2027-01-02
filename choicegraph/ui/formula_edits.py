"""The edits the app makes to a spec beside its terms and numbers: formulas, options and nests.

    set_formula    write one formula: a new one, or in place of the one that stands there (was); says: the comment that tells
                   what it is
    delete_formula take one out
    add_option     put an alternative in: after the others, or after the one it is `like`, with all that one has
    delete_option  take an alternative out of all that names it: the sets, the nests, its rule, its values, its column
    set_group      write a set of alternatives (sets:), a new one or in place of the one that is there
    delete_group   take one out
    move_members   put alternatives and nests in another nest ("": in none)
    add_nest       make a nest of some of those that stand together, at the scale of the nest around it
    delete_nest    take a nest out; what it holds goes to the nest around it
    add_gain       what some members of a household gain by doing the same (interactions:), with a number of its own

A formula is an entry of `availability:`, `attributes:` or `prepare: derived:`, or one of the few keys that hold a
formula of their own (SINGLE). Each edit changes the lines of the entries it is about (step_edits.set_value). A spec
that read before the edit must read after it, as the loader reads it: else the loader's own words are the answer, and
nothing is written.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from .._yaml import compose, load_yaml, split_step, with_names
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import (
    Change,
    EditError,
    _comment,
    _indent,
    _split_comment,
    check_brackets,
    own_change,
    with_column,
    without_column,
)
from ..core.editing.spec_parts import ATTRIBUTES, AVAILABILITY, NESTS, PREPARE, SINGLE, sets_of
from ..core.editing.step_edits import _children, _comments, entry_value, flow, set_value
from ..errors import SpecError
from ..spec import ROOT, ChoiceModel, parse_spec
from ..spec_expressions import one_line
from ..utility_labels import names_to_label

if TYPE_CHECKING:
    from ..core.packages.declarations import PackageDecl
    from .project_view import Workspace, _Loaded

FORMULA_OPS = ("set_formula", "delete_formula")
OPTION_OPS = ("add_option", "delete_option", "set_group", "delete_group")
NEST_OPS = ("move_members", "add_nest", "delete_nest")
GAIN = "add_gain"
OPS = (*FORMULA_OPS, *OPTION_OPS, *NEST_OPS, GAIN)
SCALE = "mu"
TOGETHER = "interactions"
_NAME = re.compile(r"[^\W\d]\w*|\d+")
_BLOCK = re.compile(r"(.*?:\s+[>|][-+\d]*)\s*(#.*)?$")  # the line of a key whose text is written as a block below it
MOVED_ON = "the spec changed since the page read it; it has been read again"


def plan(
    ws: "Workspace",
    loaded: "_Loaded",
    label: str,
    found: tuple["PackageDecl", Path, Path | None],
    op: str,
    args: dict,
) -> list[Change]:
    """The changes one edit makes, not yet written: the spec, and its coefficients CSV when an option has a column in it
    or a nest its scale. label: the step's; found: its package, the spec and the CSV."""
    from ..spec_files import named_file

    pkg, spec, csv = found
    before = plain(read(spec))
    raw = _mapping(before)
    if op == GAIN:
        return _gain(ws, loaded, label, found, raw, args)
    edit: Callable[[str], str] = {
        "set_formula": lambda text: set_formula(text, raw, args),
        "delete_formula": lambda text: delete_formula(text, raw, args),
        "add_option": lambda text: add_option(text, raw, _word(args, "name"), args.get("like") or None),
        "delete_option": lambda text: delete_option(text, raw, _word(args, "name")),
        "set_group": lambda text: set_group(text, raw, args),
        "delete_group": lambda text: set_value(text, ("sets", _known(sets_of(raw), args)), None),
        "move_members": lambda text: move_members(text, raw, _members(args), str(args.get("to") or "")),
        "add_nest": lambda text: add_nest(text, raw, args),
        "delete_nest": lambda text: delete_nest(text, raw, _word(args, "name")),
    }[op]

    def edited(text: str) -> str:
        out = edit(text)
        return _read_back(
            text, out, spec, lambda name: named_file(spec, name, tuple(pkg.roots)), op.startswith("delete")
        )

    made = own_change(spec, edited, pkg, ws.root)
    if csv is None:
        return [made]
    if op in ("add_option", "delete_option"):
        name, like = str(args["name"]).strip(), args.get("like") or None
        change = own_change(
            csv,
            lambda text: with_column(text, name, like) if op == "add_option" else without_column(text, name),
            pkg,
            ws.root,
        )
        return [made, change] if change.after != read(csv) else [made]
    if op in ("add_nest", "delete_nest"):
        return [made, *_scale(ws, loaded, label, found, op, args, raw)]
    return [made]


def _scale(
    ws: "Workspace", loaded: "_Loaded", label: str, found: tuple, op: str, args: dict, raw: dict
) -> list[Change]:
    """The change of the CSV that gives a new nest its scale: that of the nest around it, which leaves every choice as it
    was. When a nest goes, its row goes from a CSV of the project's own."""
    from . import model_numbers
    from .model_table import value_at

    pkg, _, csv = found
    name = str(args["name"]).strip()
    columns, rows = model_numbers.rows_of(ws, loaded, pkg, csv)
    if op == "delete_nest":
        row = next((r for r in rows if r.name == SCALE and r.index == name and r.line), None)
        if row is None or not ws.owned(csv):
            return []
        return model_numbers.plan(ws, loaded, label, found, "delete_row", {"line": row.line, "expect": row.key})
    if value_at(columns, rows, SCALE, name) is not None:
        return []
    within = _around(_nests(raw), _members(args))
    scale = (value_at(columns, rows, SCALE, within) if within else None) or "1"
    return model_numbers.plan(
        ws, loaded, label, found, "add_rows", {"rows": [{"name": SCALE, "index": name, "value": scale}]}
    )


def _mapping(text: str) -> dict:
    raw = load_yaml(text) or {}
    if not isinstance(raw, dict):
        raise EditError("the file is not a mapping")
    return raw


def _read_back(before: str, after: str, spec: Path, find: Callable[[str], Path], less: bool) -> str:
    """The text after an edit, refused in the loader's words when it does not read and the one before did. less: the edit
    took something out, so what no term reads any more goes from `labels:`, the names of the parts of a utility."""

    def load(text: str) -> ChoiceModel | str:
        try:
            return parse_spec(split_step(with_names(_mapping(text), spec))[1], find)
        except (SpecError, yaml.YAMLError) as exc:
            return str(exc).removeprefix(f"{spec.stem}.")

    now, was = load(after), load(before)
    if isinstance(was, str):
        return after  # a fault that stood there before, or a spec of an extension's own kind: check says so
    if isinstance(now, str):
        raise EditError(f"nothing was written: {now}")
    gone = names_to_label(was) - names_to_label(now) if less and now.labels else set()
    for label, names in now.labels.items():
        if not gone.isdisjoint(names):
            after = set_value(after, ("labels", label), [n for n in names if n not in gone] or None)
    return after


def _word(args: dict, key: str) -> str:
    word = str(args.get(key) or "").strip()
    if not _NAME.fullmatch(word):
        raise EditError(f"{word!r} is not a name: write letters, digits and _, not starting with a digit")
    return word


def _known(held: dict, args: dict) -> str:
    name = str(args.get("name") or "")
    if name not in held:
        raise EditError(MOVED_ON)
    return name


# ---------------------------------------------------------------------- formulas
def path_of(section: str, under: str, name: str) -> tuple[str, ...]:
    """Where the file has a formula, by what the page calls it (spec_parts.Part)."""
    if section == AVAILABILITY:
        return (AVAILABILITY, under) if under else (AVAILABILITY,)
    if section == ATTRIBUTES:
        return (ATTRIBUTES, under, name) if under else (ATTRIBUTES, name)
    if section == PREPARE:
        return (PREPARE, "derived", name)
    if name.split(".")[0] in SINGLE:
        return tuple(name.split("."))
    raise EditError(f"{name or section} is not a formula that is written here")


def _at(raw: Any, path: tuple[str, ...]) -> Any:
    """What stands at the path, by the keys as text; None when nothing does."""
    for key in path:
        raw = next((v for k, v in raw.items() if str(k) == key), None) if isinstance(raw, dict) else None
    return raw


def _of_page(raw: dict, args: dict) -> tuple[str, ...]:
    path = path_of(str(args.get("section")), str(args.get("under") or ""), str(args.get("name") or ""))
    if path[0] == AVAILABILITY and len(path) > 1 and isinstance(raw.get(AVAILABILITY), str):
        raise EditError("one rule holds for every alternative of this model; change that one")
    now, was = _at(raw, path), args.get("was")
    if was is not None and (now is None or one_line(now) != str(was)):
        raise EditError(MOVED_ON)
    if was is None and now is not None:
        what = " ".join(filter(None, (str(args.get("name") or ""), f"of {path[1]}" if len(path) == 3 else "")))
        raise EditError(f"the spec has {what or path[-1]} already; change that one")
    return path


def set_formula(text: str, raw: dict, args: dict) -> str:
    path = _of_page(raw, args)
    if args.get("section") in (ATTRIBUTES, PREPARE) and not _NAME.fullmatch(path[-1]):
        raise EditError(f"{path[-1]!r} is not a name: write letters, digits and _, not starting with a digit")
    typed, comment = _split_comment(str(args.get("text") or ""))
    said = _comment(str(args["says"])) if args.get("says") is not None else comment or None
    words = one_line(typed)
    if not words:
        raise EditError("a formula cannot be empty; to take it out, press Delete")
    check_brackets(words)
    return dressed(set_value(text, path, entry_value(words, words=True)), path, words, said)


def delete_formula(text: str, raw: dict, args: dict) -> str:
    path = _of_page(raw, args)
    if args.get("was") is None:
        raise EditError(MOVED_ON)
    return set_value(text, path, None)


def dressed(text: str, path: tuple[str, ...], words: str, comment: str | None) -> str:
    """The text with the formula at `path` written as a person would: in a `>-` block where plain YAML would need quotes,
    and with this comment in place of the one its line had, which stays when comment is None."""
    kids = _children(text, path[:-1])
    if path[-1] not in kids:  # in a mapping written on one line
        return text
    first, last = kids[path[-1]]
    lines = text.splitlines(keepends=True)
    if "{" in lines[first - 1].partition(":")[0] or first != last and comment is None:
        return text
    if first != last:  # written over several lines, which stay when they are a block: the comment goes beside the key
        ind, name = _indent(lines[first - 1]), lines[first - 1].partition(":")[0].strip()
        if head := _BLOCK.match(lines[first - 1]):
            lines[first - 1] = f"{head[1]}{comment}\n"
        else:
            lines[first - 1 : last] = [f"{ind}{name}: >-{comment}\n", f"{ind}  {words}\n"]
        out = "".join(lines)
        return out if load_yaml(out) == load_yaml(text) else text
    held = _comments(text).get(first - 1)
    said = comment if comment is not None else f"  {held[1]}" if held else ""
    line = lines[first - 1][: held[0]] if held else lines[first - 1]
    value = line.rstrip()[len(_indent(line)) :]
    key = next((value[: m.start()] for m in re.finditer(r":\s", value) if _key(value[: m.start()]) == path[-1]), None)
    if key is None or not (said or held or value[len(key) + 1 :].lstrip().startswith(("'", '"'))):
        return text
    ind = _indent(line)
    quoted = value[len(key) + 1 :].lstrip().startswith(("'", '"'))
    lines[first - 1] = f"{ind}{key}: >-{said}\n{ind}  {words}\n" if quoted else f"{ind}{value}{said}\n"
    out = "".join(lines)
    return out if load_yaml(out) == load_yaml(text) else text


def _key(text: str) -> str:
    try:
        return str(load_yaml(text))
    except yaml.YAMLError:
        return ""


# ---------------------------------------------------------------------- lists
def set_list(text: str, path: tuple[str, ...], want: list) -> str:
    """The text with the list at `path` holding these. One written an item to a line changes at the lines of the items
    that come and go, with the comments of the others as they were; any other is written again on its line."""
    node: Any = compose(text)
    for key in path:
        node = next((v for k, v in getattr(node, "value", ()) if k.value == key), None) if node is not None else None
    if (
        not isinstance(node, yaml.SequenceNode)
        or node.flow_style
        or any(n.start_mark.line != n.end_mark.line for n in node.value)
    ):
        return set_value(text, path, want)
    lines = text.splitlines(keepends=True)
    lines[-1] = lines[-1] if lines[-1].endswith("\n") else lines[-1] + "\n"
    at = {str(n.value): n.start_mark.line for n in node.value}
    order = [str(m) for m in want]
    if [m for m in at if m in order] != [m for m in order if m in at] or not any(m in at for m in order):
        return set_value(text, path, want)
    dash = " " * node.start_mark.column + "- "
    out, above = {n: [line] for n, line in enumerate(lines)}, -1
    for m, value in zip(order, want):
        if m in at:
            above = at[m]
        else:  # after the one before it, or above the first
            put = f"{dash}{flow(value)}\n"
            first = min(at.values())
            out[first].insert(0, put) if above < 0 else out[above].append(put)
    for m, n in at.items():
        if m not in order:
            out[n] = [s for s in out[n] if s is not lines[n]]
    done = "".join(s for n in range(len(lines)) for s in out[n])
    return done if load_yaml(done) == load_yaml(set_value(text, path, want)) else set_value(text, path, want)


# ---------------------------------------------------------------------- options, and the sets of them
def _options(raw: dict) -> list:
    held = raw.get("alternatives")
    if not isinstance(held, list):
        raise EditError("the alternatives of this model are the rows of a table; change them there")
    return held


def _code(name: str) -> object:
    """An option's name as YAML reads it: the 2 of [0, 1, 2] is a number."""
    return load_yaml(name)


def _lists(raw: dict) -> Iterator[tuple[tuple[str, str], list]]:
    """The lists of the spec that hold options: its sets, and its nests that are written out."""
    for block in ("sets", NESTS):
        for name, members in raw[block].items() if isinstance(raw.get(block), dict) else ():
            if isinstance(members, list):
                yield (block, str(name)), members


def _after(members: list, like: str | None, name: str) -> list:
    """The members with one more, after the one it is like, or last."""
    at = next((n + 1 for n, m in enumerate(members) if str(m) == like), len(members))
    return [*members[:at], _code(name), *members[at:]]


def add_option(text: str, raw: dict, name: str, like: str | None) -> str:
    options = _options(raw)
    if name in map(str, options):
        raise EditError(f"the model has an alternative {name} already")
    text = set_list(text, ("alternatives",), _after(options, like, name))
    if like is None:
        root = _at(raw, (NESTS, ROOT))
        return set_list(text, (NESTS, ROOT), [*root, _code(name)]) if isinstance(root, list) else text
    if like not in map(str, options):
        raise EditError(MOVED_ON)
    for path, members in _lists(raw):
        if like in map(str, members):
            text = set_list(text, path, _after(members, like, name))
    for path in ((AVAILABILITY, like), (ATTRIBUTES, like)):
        if (held := _at(raw, path)) is not None:
            text = set_value(text, (path[0], name), held)
    return text


def delete_option(text: str, raw: dict, name: str) -> str:
    options = _options(raw)
    if name not in map(str, options):
        raise EditError(MOVED_ON)
    if len(options) < 3:
        raise EditError("a model needs two alternatives at least; add another before taking this one out")
    for path in ((AVAILABILITY, name), (ATTRIBUTES, name)):
        if _at(raw, path) is not None:
            text = set_value(text, path, None)
    for path, members in _lists(raw):
        if name not in map(str, members):
            continue
        if len(members) == 1:
            raise EditError(f"{name} is the only one in {path[1]}; take {path[1]} out first")
        text = set_list(text, path, [m for m in members if str(m) != name])
    return set_list(text, ("alternatives",), [a for a in options if str(a) != name])


def set_group(text: str, raw: dict, args: dict) -> str:
    name, was = _word(args, "name"), args.get("was")
    now = sets_of(raw).get(name)
    if was is None and now is not None:
        raise EditError(f"the spec has a group {name} already; change that one")
    if was is not None and now != [str(m) for m in was]:
        raise EditError(MOVED_ON)
    members = _members(args)
    if not members:
        raise EditError("a group needs one alternative at least; to take it out, press Delete")
    if set(members) - set(map(str, _options(raw))):
        raise EditError(MOVED_ON)
    return set_list(text, ("sets", name), [a for a in _options(raw) if str(a) in members])


# ---------------------------------------------------------------------- nests
def _nests(raw: dict) -> dict[str, list[str]]:
    """Each nest's members, without `root`."""
    sets, held = sets_of(raw), raw.get(NESTS)
    out = {}
    for name, members in held.items() if isinstance(held, dict) else ():
        if str(name) != ROOT:
            listed = sets.get(members, []) if isinstance(members, str) else members
            out[str(name)] = [str(m) for m in listed] if isinstance(listed, list) else []
    return out


def _with_nests(text: str, raw: dict, want: dict[str, list[str]]) -> str:
    """The spec with these nests: only those that differ are written, and `root:` and `type:` follow."""
    held, codes = _nests(raw), {str(a): a for a in _options(raw)}
    if empty := next((n for n, members in want.items() if not members), None):
        raise EditError(f"nest {empty} would hold nothing; take it out instead")
    if not want:
        text = set_value(text, (NESTS,), None)
        return set_value(text, ("type",), "mnl") if raw.get("type") == "nested_logit" else text
    for name in held:
        if name not in want:
            text = set_value(text, (NESTS, name), None)
    for name, members in want.items():
        if held.get(name) != members:
            text = set_list(text, (NESTS, name), [codes.get(m, m) for m in members])
    if (root := _at(raw, (NESTS, ROOT))) is not None:
        inside = {m for members in want.values() for m in members}
        outside = [n for n in [*want, *codes] if n not in inside]
        was = [str(m) for m in root]
        now = [m for m in was if m in outside] + [m for m in outside if m not in was]
        text = set_list(text, (NESTS, ROOT), [codes.get(m, m) for m in now]) if now != was else text
    return set_value(text, ("type",), "nested_logit") if raw.get("type") == "mnl" else text


def _members(args: dict) -> list[str]:
    return [str(m) for m in args.get("members") or []]


def move_members(text: str, raw: dict, members: list[str], to: str) -> str:
    nests = _nests(raw)
    if not members or {*members, *filter(None, [to])} - {*nests, *map(str, _options(raw))} or to and to not in nests:
        raise EditError(MOVED_ON)
    for name in members:
        inner = [name]
        for n in inner:
            inner += [m for m in nests.get(n, []) if m in nests and m not in inner]
        if to in inner:
            raise EditError(f"nest {to} is {'the same nest' if to == name else f'inside {name}'}; it cannot go there")
    out = {n: [m for m in held if m not in members] for n, held in nests.items()}
    if to:
        its = nests[to]
        out[to] = [*its, *(m for m in members if m not in its)]
    return _with_nests(text, raw, out)


def _around(nests: dict[str, list[str]], members: list[str]) -> str:
    """The nest that holds these, or "" when none does."""
    above = {next((n for n, ms in nests.items() if m in ms), "") for m in members}
    if len(above) != 1:
        raise EditError("a nest is made of what stands together: these are in different nests")
    return above.pop()


def add_nest(text: str, raw: dict, args: dict) -> str:
    name, nests = _word(args, "name"), _nests(raw)
    members = _members(args)
    if name in nests or name == ROOT or name in map(str, _options(raw)):
        raise EditError(
            f"{name} is the name of {'a nest' if name in nests else 'an alternative'} already; give another"
        )
    if not members:
        raise EditError("choose what the nest holds")
    within = _around(nests, members)
    out = {n: [m for m in ms if m not in members] for n, ms in nests.items()}
    if within:
        out[within] = [*out[within], name]
    return _with_nests(text, raw, {**out, name: members})


def delete_nest(text: str, raw: dict, name: str) -> str:
    nests = _nests(raw)
    if name not in nests:
        raise EditError(MOVED_ON)
    out = {}
    for n, members in nests.items():
        if n != name:
            out[n] = [x for m in members for x in (nests[name] if m == name else [m])]
    return _with_nests(text, raw, out)


# ---------------------------------------------------------- what a group gains by doing the same
def _gain(ws: "Workspace", loaded: "_Loaded", label: str, found: tuple, raw: dict, args: dict) -> list[Change]:
    """One more rule of `interactions:`, for members of these types or for a whole group of so many, and its number."""
    from . import model_numbers

    pkg, spec, csv = found
    rules = [r for r in raw.get(TOGETHER) or [] if isinstance(r, dict)]
    alt = next((a for a in raw.get("member_alternatives") or [] if str(a) == str(args.get("alt"))), None)
    if alt is None:
        raise EditError(MOVED_ON)
    if csv is None:
        raise EditError("the model has no file of coefficients: name one in Settings first")
    rule, who = {"alt": alt, **_who(raw, args)}, sorted(map(str, args.get("types") or ()))
    if any(_whose(r) == _whose(rule) for r in rules):
        raise EditError("the model has a coefficient for that already: change it in the table")
    name = _name_of_gain(
        rules, str(alt), who or ["all", str(rule["all_members"])], set(_names_in(ws, loaded, pkg, csv))
    )
    line = {**rule, "coef": name}
    return [
        own_change(spec, lambda text: _one_more(text, (TOGETHER,), line), pkg, ws.root),
        *model_numbers.plan(
            ws,
            loaded,
            label,
            found,
            "add_rows",
            {"rows": [{"name": name, "index": "", "value": str(args.get("value"))}]},
        ),
    ]


def _whose(rule: dict) -> tuple:
    """What a rule is about, by the text of each: the choice, and who makes it."""
    return str(rule.get("alt")), sorted(map(str, rule.get("types") or ())), str(rule.get("all_members"))


def _who(raw: dict, args: dict) -> dict:
    most, types = int(raw.get("max_cardinality", 3)), args.get("types")
    if not types:
        count = str(args.get("all") or "")
        if not count.isdigit() or int(count) < 2:
            raise EditError("say how many people: 2 or more")
        return {"all_members": int(count)}
    if not raw.get("member_type"):
        raise EditError("the model does not say which column has the type of a member: set it in Settings first")
    if len(types) > most:
        raise EditError(f"at most {most} people here: Settings has the most members of one interaction")
    return {"types": [_code(str(t)) for t in types]}


def _names_in(ws: "Workspace", loaded: "_Loaded", pkg: "PackageDecl", csv: Path) -> Iterator[str]:
    from . import model_numbers

    yield from (r.name for r in model_numbers.rows_of(ws, loaded, pkg, csv)[1])


def _name_of_gain(rules: list[dict], alt: str, who: list[str], taken: set[str]) -> str:
    """The number's name, as the model names the others: coef_H_11 beside coef_H_12."""
    others = (str(r.get("coef")).removeprefix("p.").partition(f"{r.get('alt')}_") for r in rules)
    start = next((before for before, found, _ in others if found), "coef_")
    joined = ("" if all(len(w) == 1 for w in who) else "_").join(who)
    name = re.sub(r"\W", "_", f"{start}{alt}_{joined}")
    return next(n for n in (name, *(f"{name}_{k}" for k in range(2, 1000))) if n not in taken)


def _one_more(text: str, path: tuple[str, ...], item: dict) -> str:
    """The text with one more item at the end of a list, on a line of its own when each of the others has one."""
    held = _at(_mapping(text), path)
    root = compose(text)
    node = next((v for k, v in root.value if k.value == path[0]), None) if root is not None else None
    if not held or node is None or node.flow_style:
        return set_value(text, path, [*(held or []), item])
    last = node.value[-1]
    lines = text.splitlines(keepends=True)
    at = last.end_mark.line + (1 if last.end_mark.column else 0)
    if lines[at - 1][-1:] != "\n":
        lines[at - 1] += "\n"
    return "".join([*lines[:at], f"{' ' * node.start_mark.column}- {flow(item)}\n", *lines[at:]])
