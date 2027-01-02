"""The tables of a project and what each column holds, for the Project screen: `entities:` as rows, and one edit of it.

    page(ws, loaded, "persons")     the columns, formulas, links and checks of a table, each with its settings
    set_column(ws, _, file, args)   one of them set: {at, value, page}; file: packages/NAME/entities.yaml of the project

`at` names a thing the way the changes do: (table, "attrs", column, "max"), (table, "derived", column), (table, "links",
link, "missing"), (table, "checks", formula, "level"), or (table, "as"). A thing itself is named without its key.

A project's entities.yaml goes over the starter's key by key (core.packages.entity_files), so the file gets only what is
new or other than below: a value that is as the starter has it leaves the file, and one that the starter has and the project
does not want is `null` there. An edit is worked out on what holds in the end (`want`), and `_said` says what the file
must say for it. In here an entity is in its `normal` form: a mapping for every column, and the checks by their formula.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from ..core.editing.files import as_was, plain, read
from ..core.editing.spec_edits import EditError
from ..core.editing.step_edits import flow
from ..core.packages import entity_files
from ..core.packages.columns import ColumnDecl, parse_attrs
from ..core.packages.step_dependencies import node_place
from ..core.tables.table_formulas import one_line
from ..errors import ChoicegraphError
from . import list_entries
from .settings import GONE, change_of, held, row_of, schema_at, text_of, typed, value_at, with_key, without_key, write

if TYPE_CHECKING:
    from ..core.packages.declarations import PackageDecl
    from .project_view import Workspace, _Loaded

FILE = "entities.yaml"
PARTS = ("attrs", "derived", "links", "checks")
OF_TABLE = ("key", "as", "weight", "not_imported")
KINDS = {"int": "whole number", "float": "number", "bool": "yes or no", "str": "text"}
_WORD = re.compile(r"[^\W\d]\w*")  # a name in a formula, which may be a column of this table or of one that it links to


# ---------------------------------------------------------------------- what the files say
def normal(entities: object) -> dict[str, dict]:
    """The `entities:` of a file with a mapping for every column and link, and the checks by their formula."""
    out = {}
    for table, body in (entities if isinstance(entities, dict) else {}).items():
        if not isinstance(body, dict):
            continue
        checks = [c for c in body.get("checks") or [] if isinstance(c, dict) and "that" in c]
        out[str(table)] = {
            **{k: body[k] for k in OF_TABLE if k in body},
            "attrs": {str(n): _mapping(c) for n, c in entity_files.attrs_of(body.get("attrs")).items()},
            "derived": {str(n): f if f is None else one_line(f) for n, f in (body.get("derived") or {}).items()},
            "links": {str(n): _mapping(k) for n, k in (body.get("links") or {}).items()},
            "checks": {one_line(c["that"]): {k: v for k, v in c.items() if k != "that"} for c in checks},
        }
    return out


def _mapping(said: object) -> dict:
    return {"type": said} if isinstance(said, str) else dict(said) if isinstance(said, dict) else {}


def _entities(path: Path) -> dict:
    return held(plain(read(path))).get("entities") or {}


def below(loaded: "_Loaded", pkg: "PackageDecl", own: Path) -> list[tuple[str, dict]]:
    """The entities.yaml files of a package under the project's own, nearest first: (whose it is, its entities)."""
    whose = {layer.folder / "packages" / pkg.name / FILE: layer.label for layer in loaded.decl.chain}
    files = [f for f in pkg.entity_files() if f != own]
    return [(whose.get(f, f"{pkg.name} extension"), _entities(f)) for f in files]


def united(own: object, under: Iterable[dict], package: str = "") -> dict[str, dict]:
    """What holds with these files, the nearest one's `entities:` first."""
    layers = [own if isinstance(own, dict) else {}, *under]
    return normal(entity_files.settled(entity_files.merge_files(layers, package)))


# ---------------------------------------------------------------------- what an edit writes
def with_said(text: str, at: tuple, want: Any, under: dict[str, dict], package: str = "") -> str:
    """The text (plain) of the project's file so that the thing at `at` (see above, without a key of it) is `want`: GONE
    for nothing. under: what holds without the file, in the normal form."""
    table, part, name = map(str, (*at, "", "")[:3])
    if not part:
        return _with_table(text, table, want)
    own = normal(held(text).get("entities"))
    theirs = under.get(table) or {}
    if table not in own:
        key = theirs.get("key")
        if key is None:
            raise EditError(f"the project has no table {table}")
        text = with_key(text, ("entities", table, "key"), key)
    root = ("entities", table, part)
    if part in OF_TABLE:
        there = theirs.get(part, GONE)
        out = without_key(text, root) if want is GONE or want == there or not want else with_key(text, root, want)
    elif part == "derived":
        there = theirs[part].get(name, GONE) if theirs else GONE
        same = want == there
        out = (
            without_key(text, (*root, name)) if same else with_key(text, (*root, name), None if want is GONE else want)
        )
    elif part == "checks":
        out = _with_check(text, root, name, want, theirs.get("checks", {}).get(name, GONE))
    else:
        out = _with_mapping(text, root, name, want, theirs.get(part, {}).get(name, GONE))
    left = held(out).get("entities", {}).get(table)
    return without_key(out, ("entities", table)) if theirs and isinstance(left, dict) and set(left) <= {"key"} else out


def _with_table(text: str, table: str, want: Any) -> str:
    if want is GONE:
        return without_key(text, ("entities", table))
    return with_key(text, ("entities", table), {"key": want["key"]})


def _over(want: dict, there: Any) -> dict:
    """What a file says to have `want` over what is there without it."""
    if there is GONE:
        return dict(want)
    out = {k: v for k, v in want.items() if k not in there or there[k] != v or type(there[k]) is not type(v)}
    return {**out, **{k: None for k in there if k not in want}}


def _with_mapping(text: str, root: tuple, name: str, want: Any, there: Any) -> str:
    """The text with a column or a link: key by key, so that the comments in it stay."""
    all_ = value_at(held(text), root)
    if not isinstance(all_, dict) and all_ is not GONE and all_ is not None:  # attrs: [age, ptype]
        text = with_key(text, root, dict(entity_files.attrs_of(all_)))
    at = (*root, name)
    said = {} if want is GONE else _over(want, there)
    if there is not GONE and said and "to" in there:  # which a link always says
        said = {"to": want["to"], **said}
    now = value_at(held(text), at)
    if not said:
        return text if now is GONE and there is not GONE else without_key(text, at) if want is GONE or there is not GONE else with_key(text, at, None)  # fmt: skip
    if not isinstance(now, dict) or not now:
        return with_key(text, at, said)
    for key in now.keys() - said.keys():
        text = without_key(text, (*at, key))
    for key, value in said.items():
        if key not in now or now[key] != value or type(now[key]) is not type(value):
            text = with_key(text, (*at, key), value)
    return text


def _with_check(text: str, root: tuple, that: str, want: Any, there: Any) -> str:
    listed = value_at(held(text), root)
    listed = listed if isinstance(listed, list) else []
    k = next((i for i, c in enumerate(listed) if isinstance(c, dict) and one_line(c.get("that", "")) == that), None)
    if want is GONE and there is not GONE:
        want = {"level": "none"}
    said = {} if want is GONE else _over(want, there)
    if want is GONE or there is not GONE and not said:
        return text if k is None else list_entries.without_entry(text, root, k)
    entry = {"that": that, **{key: v for key, v in said.items() if v is not None}}
    if k is None:
        return list_entries.with_entry(text, root, entry)
    for key in ("level", "says"):
        if key in entry:
            text = with_key(text, (*root, k, key), entry[key])
        elif key in listed[k]:
            text = without_key(text, (*root, k, key))
    return text


# ---------------------------------------------------------------------- one edit
def set_column(ws: "Workspace", _step: str, file: str, args: dict) -> dict:
    """One thing of a table set: {at, value, page, new}. A value that is text is what was typed; "" and null give back what
    the starter has, or take out what only the project has; the text "null" is nothing, though the starter has something.
    new: it must not be there yet."""
    with ws._at_once():
        loaded = ws._loaded()
        pkg, own = _package(ws, loaded, file)
        at = tuple(map(str, args.get("at") or ()))
        if not at or len(at) > 1 and at[1] not in (*PARTS, *OF_TABLE):
            raise EditError("say which column to change")
        under = united({}, [e for _, e in below(loaded, pkg, own)], pkg.name)

        def edit(text: str) -> str:
            now = united(held(text).get("entities"), [e for _, e in below(loaded, pkg, own)], pkg.name)
            if args.get("new"):
                _is_new(loaded, at)
            thing, want = _wanted(at, args.get("value"), now, under)
            return with_said(text, thing, want, under, pkg.name)

        return write(ws, [change_of(ws, file, edit)], args.get("page"))


def _package(ws: "Workspace", loaded: "_Loaded", file: str) -> tuple["PackageDecl", Path]:
    for pkg in loaded.declarations.packages.values():
        if file == f"packages/{pkg.name}/{FILE}":
            return pkg, ws.root / file
    raise EditError(f"{file or 'nothing'} does not say what a table of the project holds")


def _is_new(loaded: "_Loaded", at: tuple) -> None:
    entity = loaded.declarations.entities.get(at[0])
    if len(at) == 1:
        if entity is not None:
            raise EditError(f"there is a table {at[0]} already")
        return
    if entity is None or at[1] not in PARTS:
        raise EditError(f"the project has no table {at[0]}")
    links = {k.name for k in loaded.declarations.links.values() if k.source == at[0]}
    if at[1] == "checks" and any(one_line(c.that) == one_line(at[2]) for c in entity.checks):
        raise EditError(f"{at[0]} has this check already")
    if at[1] != "checks" and at[2] in {*entity.columns, *entity.derived, *links}:
        raise EditError(f"{at[0]} has {at[2]} already; pick another name")


def _wanted(at: tuple, value: Any, now: dict, under: dict) -> tuple[tuple, Any]:
    """(the thing that an edit is of, what it is to be): at may name a key of it, and the value what was typed for that."""
    table, *more = at
    if not more:
        key = value.get("key") if isinstance(value, dict) else value
        return at, GONE if key is None else {"key": str(key).strip()}
    part, *rest = more
    theirs = under.get(table) or {}
    if part in OF_TABLE:
        return at, theirs.get(part, GONE) if value in (None, "") else value
    name, key = one_line(rest[0]) if part == "checks" else rest[0], rest[1] if len(rest) > 1 else None
    thing = (table, part, name)
    there = theirs.get(part, {}).get(name, GONE)
    if part == "derived":
        text = one_line(value) if value is not None else ""
        return thing, there if not text else GONE if text == "null" else text
    if key is None:
        return thing, there if value is None else {k: v for k, v in dict(value).items() if v not in (None, "")}
    have = dict(now.get(table, {}).get(part, {}).get(name, {}))
    if part == "attrs" and key == "type":
        return thing, _of_kind(have, value, {} if there is GONE else there)
    got = typed(value, schema_at("entities", ("entities", table, part, *((0,) if part == "checks" else (name,)), key))) if isinstance(value, str) else GONE if value is None else value  # fmt: skip
    if got is GONE and there is not GONE:
        got = there.get(key, GONE)
    if key == "missing" and isinstance(value, bool):
        got = "ok" if value else None
    have.pop(key, None)
    said_by_none = key == "level" and got == "error" and there is GONE  # it is what holds without the key
    return thing, have if got is GONE or got is None or got is False or said_by_none else {**have, key: got}


def _of_kind(have: dict, value: Any, there: dict) -> dict:
    """A column once it holds something else: a type, "none" for what is not checked, or codes as [[code, meaning], ...].
    What does not go with that leaves it too."""
    left = {k: v for k, v in have.items() if k not in ("type", "codes")}
    if value is None or value == "":
        return left | {k: there[k] for k in ("type", "codes", "min", "max") if k in there}
    if isinstance(value, list):
        out = left | {"codes": _codes(value)}
    else:
        out = left if value == "none" else left | {"type": str(value)}
    gone = {"int": {"draw"}, "float": set(), "none": {"min", "max", "missing"}}.get(str(value), {"min", "max", "draw"})
    return {k: v for k, v in out.items() if k not in gone}


def _codes(pairs: list) -> dict | list:
    """Codes as the file has them: whole numbers where all of them are, and a list when none says what it means."""
    codes = [(str(code).strip(), " ".join(str(says or "").split())) for code, says in pairs if str(code).strip()]
    if len({c for c, _ in codes}) < len(codes):
        raise EditError("two of the codes are the same")
    if not codes:
        raise EditError("give a code, or pick another type")
    numbers = all(c.lstrip("-").isdecimal() and str(int(c)) == c for c, _ in codes)
    named = {int(c) if numbers else c: says or None for c, says in codes}
    return named if any(named.values()) else list(named)


# ---------------------------------------------------------------------- the changes, and taking them back
def base_of(theirs: dict[str, dict], then: dict[str, dict]) -> dict[str, dict]:
    """What the tables are compared with: the starter's, and what it does not have as it was before the app."""
    out = {}
    for table in {**theirs, **then}:
        a, b = theirs.get(table), then.get(table)
        if a is None or b is None:
            out[table] = a or b or {}
        else:
            out[table] = {**b, **a, **{part: {**b[part], **a[part]} for part in PARTS}}
    return out


def differences(was: dict[str, dict], now: dict[str, dict]) -> Iterator[tuple[tuple, Any, Any]]:
    """(at, what it was, what it is) of each table, column, link and check that only one of them has, and of each key of those
    that both have. at begins with "entities", as in the file."""
    for table in {**was, **now}:
        a: Any = was.get(table, GONE)
        b: Any = now.get(table, GONE)
        if a is GONE or b is GONE:
            yield ("entities", table), a, b
            continue
        for key in OF_TABLE:
            if a.get(key, GONE) != b.get(key, GONE):
                yield ("entities", table, key), a.get(key, GONE), b.get(key, GONE)
        for part in PARTS:
            for name in {**a[part], **b[part]}:
                at = ("entities", table, part, name)
                x: Any = a[part].get(name, GONE)
                y: Any = b[part].get(name, GONE)
                if not isinstance(x, dict) or not isinstance(y, dict):
                    if x is not y and x != y:
                        yield at, x, y
                    continue
                for key in {**x, **y}:
                    if x.get(key, GONE) != y.get(key, GONE):
                        yield (*at, key), x.get(key, GONE), y.get(key, GONE)


def own_file(loaded: "_Loaded", path: Path) -> "PackageDecl | None":
    """The package whose tables a file of the project describes."""
    return loaded.declarations.packages.get(path.parent.name)


def sides(loaded: "_Loaded", path: Path, texts: list[dict], from_starter: bool = True) -> tuple[dict, list[dict]]:
    """(what the tables are compared with, what holds with each of these contents of the project's file: as it is now, before
    the app, and as the app left it)."""
    pkg = own_file(loaded, path)
    under = [] if pkg is None else [e for _, e in below(loaded, pkg, path)]
    name = path.parent.name
    out = [united(raw.get("entities"), under, name) for raw in texts]
    return base_of(united({}, under, name), out[1]) if from_starter else out[1], out


def take_back(loaded: "_Loaded", path: Path, text: str, then: dict, keys: Iterable[tuple], made_here: bool) -> str:
    """The file's text with these things as the starter has them, or as they were before the app where the starter has none
    or it is made_here."""
    pkg = own_file(loaded, path)
    under = united({}, [] if pkg is None else [e for _, e in below(loaded, pkg, path)], path.parent.name)
    base, (_, was, _) = sides(loaded, path, [then, then, then])
    to, now = was if made_here else base, plain(text)
    for _, table, *rest in keys:
        have = united(held(now).get("entities"), [_as_file(under)], path.parent.name)
        thing: tuple = (table, *rest[:2])
        want: Any = value_at(to, thing)
        if len(rest) == 3:  # one key of it: the others stay as they are
            now_ = cast(dict, value_at(have, thing))
            want = {k: v for k, v in now_.items() if k != rest[2]}
            old = value_at(to, (table, *rest))
            want |= {} if old is GONE else {rest[2]: old}
        if not rest and want is not GONE:
            raise EditError(f"the table {table} was taken out of the file by hand; put it back there")
        now = with_said(now, thing, want, under, path.parent.name)
    return as_was(text, now)


def _as_file(entities: dict[str, dict]) -> dict:
    """The normal form as a file would say it, to put another over it."""
    return {
        table: {**body, "checks": [{"that": that, **more} for that, more in body["checks"].items()]}
        for table, body in entities.items()
    }


def name_of(at: tuple) -> tuple[str, str]:
    """What the list of changes calls a thing: (persons.age, "largest")."""
    _, table, *rest = at
    if not rest:
        return table, "a table"
    title = (
        schema_at("entities", ("entities", table, rest[0], 0 if rest[0] == "checks" else "x", *rest[2:])).get("title")
        or ""
    )
    if len(rest) == 1:
        return table, {"as": "its short name"}.get(rest[0], rest[0].replace("_", " "))
    what = {"derived": "its formula", "attrs": "a column", "links": "a link", "checks": "a check"}[rest[0]]
    thing = f"check of {table}: {rest[1]}" if rest[0] == "checks" else f"{table}.{rest[1]}"
    return thing, title.lower() if len(rest) == 3 else what


# ---------------------------------------------------------------------- the page
@dataclass
class _Table:
    """A table as one package declares it."""

    ws: "Workspace"
    name: str
    file: str
    whose: list[tuple[str, dict[str, dict]]]  # the files below, nearest first, in the normal form
    own: dict
    theirs: dict  # what holds without the project's own file
    now: dict
    used: dict[str, list[str]]  # a column -> the steps that read it
    tables: list[str]

    def row(self, *at: str, **more: Any) -> dict:
        """One setting of a thing of the table, as setting.js draws it."""
        value: Any = value_at(self.now, at)
        there: Any = value_at(self.theirs, at)
        takes = schema_at(
            "entities", ("entities", self.name, at[0], *((0,) if at[0] == "checks" else at[1:2]), *at[2:])
        )
        source = next((label for label, said in self.whose if value_at(said.get(self.name, {}), at) is not GONE), "")
        nothing = value is GONE and there is not GONE
        row = row_of(
            self.file, ("entities", self.name, *at), takes, written=value if value != there else GONE, below=there,
            source=source, **{"key": at[-1], **more},
        )  # fmt: skip
        if nothing:
            row |= {"written": True, "value": None, "text": "", "from": "taken out here"}
        elif there is GONE and value is GONE:
            row["from"] = ""
        row["says"] = _sentence(row["says"])
        return row | {"at": [self.name, *at]}

    def is_own(self, part: str, name: str) -> bool:
        return name not in (self.theirs.get(part) or {})

    def source(self, part: str, name: str) -> str:
        said = next((label for label, s in self.whose if name in (s.get(self.name, {}).get(part) or {})), "")
        return "this project" if self.is_own(part, name) else said


def _sentence(says: str) -> str:
    return says and says[0].upper() + says[1:] + ("" if says.endswith(".") else ".")


def page(ws: "Workspace", loaded: "_Loaded", name: str) -> dict:
    """The tables of the project, and one of them with all that it holds. name: "" for the first."""
    entities = loaded.declarations.entities
    theirs = {  # in the order of the starter: the project's own file has only what it changes
        n: None
        for pkg in loaded.declarations.packages.values()
        for _, said in below(loaded, pkg, ws.root / "packages" / pkg.name / FILE)
        for n in said
    }
    order = [*(n for n in theirs if n in entities), *(n for n in entities if n not in theirs)]
    listed = [
        {"name": n, "columns": len(e.attrs) + len(e.derived), "links": sum(k.source == n for k in loaded.declarations.links.values())}
        for n, e in ((n, entities[n]) for n in order)
    ]  # fmt: skip
    if name and name not in entities:
        raise EditError(f"the project has no table {name}; it has {', '.join(order)}")
    name = name or next(iter(order), "")
    first = next(iter(loaded.declarations.packages), "")
    out = {
        "title": name or "Tables and columns", "says": "What each column holds. A run checks its inputs against it, and the check before a run does the formulas.",
        "file": f"packages/{first}/{FILE}", "groups": [], "tables": listed, "table": name,
        "add": f"packages/{first}/{FILE}" if first else None,
    }  # fmt: skip
    if not name:
        return out
    used = _readers(loaded, name)
    shown = [
        _table(ws, loaded, pkg, name, used) for pkg in entities[name].packages if pkg in loaded.declarations.packages
    ]
    here = [t for t in shown if t is not None]
    if not here:
        return out | {"says": "It is declared in a package.yaml or by the project's code, and is changed there."}
    parts: dict[str, list[dict]] = {part: [] for part in PARTS}
    for t in here:
        for part, draw in (("attrs", _column), ("derived", _formula), ("links", _link), ("checks", _check)):
            seen = {x["name"] for x in parts[part]}
            names = t.now[part] if part != "checks" else {**t.now[part], **t.theirs[part]}
            parts[part] += [draw(t, n) for n in names if n not in seen]
    main = here[0]
    key = entities[name].key
    return out | {
        "file": main.file,
        "key": key,
        "starter": next((label for label, said in main.whose if name in said), ""),
        "says": f"Each row has its own {key}. A run checks its inputs against what is here, and the check before a run does the formulas.",
        "parts": parts,
        "rows": _of_table(main),
    }


def _readers(loaded: "_Loaded", table: str) -> dict[str, list[str]]:
    """A column of the table -> the steps that read it, in the order of the run, and `table NAME` for a formula or a check
    of a table."""
    ids = {place: sid for sid, place in loaded.ids.items()}
    out: dict[str, list[str]] = {}
    for t in loaded.graph.touched:
        sid = ids.get(node_place(t.step))
        for column in sorted(c for e, c in t.reads if e == table) if sid else ():
            out.setdefault(column, []).append(str(sid))
    for name, entity in sorted(loaded.declarations.entities.items()):
        formulas = [*entity.derived.values(), *(c.that for c in entity.checks)]
        for word in sorted({w for f in formulas for w in _WORD.findall(f)}):
            out.setdefault(word, []).append(f"table {name}")
    return out


def _table(ws: "Workspace", loaded: "_Loaded", package: str, name: str, used: dict) -> _Table | None:
    pkg = loaded.declarations.packages[package]
    path = ws.root / "packages" / package / FILE
    files = below(loaded, pkg, path)
    own = _entities(path) if path.is_file() else {}
    now = united(own, [e for _, e in files], package)
    if name not in now:
        return None
    theirs = united({}, [e for _, e in files], package).get(name) or {
        "attrs": {},
        "derived": {},
        "links": {},
        "checks": {},
    }
    whose = [(label, normal(e)) for label, e in files]
    file = path.relative_to(ws.root).as_posix()
    return _Table(
        ws, name, file, whose, normal(own).get(name, {}), theirs, now[name], used, list(loaded.declarations.entities)
    )


def _column(t: _Table, name: str) -> dict:
    said, at = t.now["attrs"][name], ("attrs", name)
    try:
        holds = parse_attrs({name: said}, t.name)[name]
    except ChoicegraphError:
        holds = ColumnDecl()
    way = "codes" if holds.codes else holds.type or "none"
    pairs = [[c, says] for c, says in holds.codes.items()]
    kinds: list[list] = [
        ["none", "Anything, not checked", "none"],
        *([k, w[0].upper() + w[1:], k] for k, w in KINDS.items()),
    ]
    kind = t.row(*at, "type", control={
        "kind": "ways", "way": way, "text": pairs, "box": {"kind": "codes"} if way == "codes" else None,
        "choices": [*kinds, ["codes", "One of some codes", None, {"kind": "codes"}]],
    })  # fmt: skip
    if way == "codes":
        codes = t.row(*at, "codes")
        kind |= {k: codes[k] for k in ("written", "from", "below")}
    kind["also"] = ["codes"]
    rows = [kind]
    if way in ("int", "float"):
        for key, words in (("min", "At least"), ("max", "At most")):
            value = said.get(key)
            box = {"kind": "number"}
            row = t.row(*at, key, name=words)
            row["control"] = {
                "kind": "ways", "way": "none" if value is None else "some", "text": text_of(value), "box": None if value is None else box,
                "choices": [["none", "No limit", "null"], ["some", "A limit", None, box]],
            }  # fmt: skip
            rows.append(row)
    if way != "none":
        rows.append(_may_be_empty(t, *at))
    rows += [
        t.row(*at, "unit", control={"kind": "text", "empty": "such as years"}),
        t.row(*at, "description", control={"kind": "text", "wide": True}),
    ]
    if way in ("float", "none"):
        rows.append(_draw(t, at, said))
    return {
        "name": name, "holds": _holds(holds), "says": holds.description, "own": t.is_own("attrs", name),
        "from": t.source("attrs", name), "used": t.used.get(name, []), "rows": rows, "file": t.file,
        "codes": [f"{c} {says}".strip() for c, says in pairs],
    }  # fmt: skip


def _may_be_empty(t: _Table, *at: str) -> dict:
    row = t.row(*at, "missing", control={"kind": "switch", "on": "Yes", "off": "No: an empty one stops the run"})
    empty = value_at(t.now, (*at, "missing")) == "ok"
    row |= {"value": empty, "below": value_at(t.theirs, (*at, "missing")) == "ok"}
    return row | {"says": "For what only some rows have, or a model fills in."}


def _draw(t: _Table, at: tuple, said: dict) -> dict:
    how, name = next(iter((said.get("draw") or {"none": ""}).items()))
    box = {"kind": "text", "empty": "a name for the draw"}
    forms = [
        [k, w, None, {**box, "wrap": [f"{{{k}: ", "}"]}]
        for k, w in (("normal", "Normal"), ("uniform", "Between 0 and 1"))
    ]
    control = {"kind": "ways", "way": how, "text": name, "choices": [["none", "No", "null"], *forms]}
    control["box"] = next((f[3] for f in forms if f[0] == how), None)
    return t.row(
        *at,
        "draw",
        control=control,
        says="For a column that the inputs do not have: a number for each row, the same in every run.",
    )


def _holds(c: ColumnDecl) -> str:
    """What a column holds, in a few words: `whole number, 0 to 120, years`."""
    codes = f"{len(c.codes)} code{'s' if len(c.codes) != 1 else ''}" if c.codes else ""
    words = [codes or KINDS.get(c.type or "", "not checked"), c.range, c.unit, "may be empty" if c.missing else ""]
    return ", ".join(w for w in words if w)


def _formula(t: _Table, name: str) -> dict:
    row = t.row("derived", name, name=name, key="", mono=True, says="", control={"kind": "text", "wide": True})
    return {"name": name, "row": row, "own": t.is_own("derived", name), "used": t.used.get(name, [])}


def _link(t: _Table, name: str) -> dict:
    said, at = t.now["links"][name], ("links", name)
    own, many = t.is_own("links", name), bool(said.get("many"))
    to = (
        {"kind": "list", "choices": [[n, n] for n in t.tables]}
        if own
        else {"kind": "said", "text": str(said.get("to", ""))}
    )
    rows = [t.row(*at, "to", control=to, says="The table that each row belongs to a row of.")]
    if not many:
        rows += [
            _may_be_empty(t, *at),
            t.row(*at, "back", control={"kind": "text", "empty": "such as members"}, says=f"What {said.get('to')} call these rows, to count or add them up."),
        ]  # fmt: skip
    words = [f"{'many ' if many else ''}{said.get('to')}", f"seen from there as {said['back']}" if said.get("back") else "", "may be empty" if said.get("missing") else ""]  # fmt: skip
    return {
        "name": name, "holds": ", ".join(w for w in words if w), "says": "", "own": own, "from": t.source("links", name),
        "used": t.used.get(name, []), "rows": rows, "file": t.file, "codes": [],
    }  # fmt: skip


def _check(t: _Table, that: str) -> dict:
    said = t.now["checks"].get(that)
    own, at = t.is_own("checks", that), ("checks", that)
    level = "none" if said is None else said.get("level", "error")
    levels = [["error", "The run stops"], ["warn", "It only says so"], *([] if own else [["none", "Not checked"]])]
    row = t.row(*at, "level", control={"kind": "buttons", "choices": levels})
    there = t.theirs["checks"].get(that, {}).get("level", "error")
    row |= {"value": level, "below": there, "written": own or level != there, "from": t.source("checks", that)}
    rows = (
        [row]
        if said is None
        else [row, t.row(*at, "says", control={"kind": "text", "wide": True, "empty": "what holds for a good row"})]
    )
    words = {"error": "stops the run", "warn": "only says so", "none": "not checked"}[level]
    return {
        "name": that, "holds": words, "says": (said or t.theirs["checks"].get(that, {})).get("says", ""), "own": own,
        "from": t.source("checks", that), "used": [], "rows": rows, "file": t.file, "codes": [],
    }  # fmt: skip


def _of_table(t: _Table) -> list[dict]:
    """The settings of the table itself."""
    fixed = {"kind": "said"}
    alias, weight = t.now.get("as"), t.now.get("weight")
    rows = [
        t.row("as", name="Short name", says="What a formula may call the row of the chooser.",
              control={**fixed, "text": str(alias)} if t.theirs.get("as") else {"kind": "text", "empty": t.name}),
        t.row("weight", name="Rows have a weight", says="Each stands for as many as its column weight says.",
              control={**fixed, "text": "Yes"} if t.theirs.get("weight") else {"kind": "switch", "on": "Yes", "off": "No"}),
    ]  # fmt: skip
    rows[1]["value"] = bool(weight)
    if t.now.get("not_imported"):
        rows.append(t.row("not_imported", name="Left to write", control={"kind": "names"}, says="What the ActivitySim import could not turn into a formula. Take each out once you have written it."))  # fmt: skip
    return rows


def said(value: object) -> str | None:
    """A value as the list of changes says it."""
    if value is GONE or value is None:
        return None
    if isinstance(value, dict):
        value = {k: v for k, v in value.items() if v not in ({}, None)}
        return flow(value) if value else "not checked"
    return value if isinstance(value, str) and value.strip() else flow(value)
