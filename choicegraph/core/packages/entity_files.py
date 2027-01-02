"""A package's entities.yaml in several folders: each one goes over the one below.

A package is looked up in a project's folder, in each project it extends, and in the installed
extension (core.packages.extensions.package_roots). Every other file is taken from the first folder that
has it; `entities.yaml` is taken from all of them, nearest first, and a project's file says only what it adds or
changes:

- the keys must agree;
- the columns, derived columns, links and checks are combined, and of what two files say the nearer one's holds, key
  by key: `age: {max: 110}` leaves the type and the unit of `age` as they are below;
- `null` takes out what a file below says: a key of a column or of a link, or a derived column. A check is known by its
  formula, and `level: none` ends it.

Two packages that declare the same entity must agree instead (core.packages.declarations.Declarations.add).

`read_entities` gives the tables and links a package declares. `merge_files` works on the loaded YAML, so a saved run's
config/ can hold one united file (core.saved.runs.write_config), and `columns` lists what a file declares, for
`choicegraph check`.
"""

from __future__ import annotations

from pathlib import Path

from ..._yaml import read_yaml
from ...errors import SpecError
from ..tables import table_formulas as cexpr
from .columns import parse_attrs, parse_checks
from .declarations import EntityDecl, LinkDecl

_LISTED = ("attrs", "derived", "links")


def attrs_of(body: object) -> dict:
    """attrs: as a mapping of column -> its declaration (None when it says nothing)."""
    if body is None:
        return {}
    if isinstance(body, str):
        return {body: None}
    if isinstance(body, list):
        return dict.fromkeys(body)
    return dict(body) if isinstance(body, dict) else {}


def _body(column: object) -> dict:
    """What a file says of a column, as a mapping: `bool` is {type: bool}, and nothing is {}."""
    return {"type": column} if isinstance(column, str) else column if isinstance(column, dict) else {}


def _over(near: object, far: object) -> object:
    return {**far, **near} if isinstance(near, dict) and isinstance(far, dict) else near


def _unite_attrs(near: dict, far: dict) -> dict:
    """The columns of two files, the nearer one's own first and the others in the order they have below."""
    out = {name: column for name, column in near.items() if name not in far}
    for name, column in far.items():
        mine = near.get(name)
        out[name] = column if mine in (None, {}) else {**_body(column), **_body(mine)} if _is_said(mine) else mine
    return out


def _is_said(column: object) -> bool:
    return isinstance(column, (str, dict))


def _formula(check: object) -> object:
    """What a check is known by."""
    return " ".join(str(check["that"]).split()) if isinstance(check, dict) and "that" in check else str(check)


def _unite_checks(near: list, far: list) -> list:
    mine = {_formula(c): c for c in near}
    theirs = {_formula(c) for c in far}
    return [*(c for c in near if _formula(c) not in theirs), *(_over(mine.get(_formula(c), c), c) for c in far)]


def _unite_entity(near: dict, far: dict, where: str) -> dict:
    if not isinstance(near, dict) or not isinstance(far, dict) or "key" not in near or "key" not in far:
        return near if isinstance(near, dict) and "key" in near else far
    if near["key"] != far["key"]:
        raise SpecError(
            f"{where}: key {far['key']!r} in one entities.yaml but {near['key']!r} in another; the keys must agree"
        )
    out = dict(near)
    if "attrs" in near or "attrs" in far:
        out["attrs"] = _unite_attrs(attrs_of(near.get("attrs")), attrs_of(far.get("attrs")))
    if "derived" in near or "derived" in far:
        out["derived"] = {**(far.get("derived") or {}), **(near.get("derived") or {})}
    if "links" in near or "links" in far:
        theirs, mine = far.get("links") or {}, near.get("links") or {}
        out["links"] = {**theirs, **{name: _over(link, theirs.get(name)) for name, link in mine.items()}}
    if "checks" in near or "checks" in far:
        out["checks"] = _unite_checks(near.get("checks") or [], far.get("checks") or [])
    if "not_imported" in near or "not_imported" in far:
        mine = near.get("not_imported") or []
        out["not_imported"] = [*mine, *(c for c in far.get("not_imported") or [] if c not in mine)]
    for flag in ("weight", "as"):
        if far.get(flag) and near.get(flag) and far[flag] != near[flag]:
            raise SpecError(f"{where}: {flag}: is {far[flag]!r} in one entities.yaml but {near[flag]!r} in another")
        if far.get(flag) and not near.get(flag):
            out[flag] = far[flag]
    for k, v in far.items():
        out.setdefault(k, v)
    return out


def merge_files(layers: list[dict], package: str) -> dict:
    """The `entities:` of several entities.yaml files as one, nearest file first (its own entities and columns come
    first). Each item is a file's `entities:` mapping. What a file takes out is still in it, as `null` or `level: none`,
    for the files below that are not among these."""
    out: dict = {}
    for layer in layers:
        for name, body in (layer or {}).items():
            out[name] = _unite_entity(out[name], body, f"{package}.entities.{name}") if name in out else body
    return out


def says(body: dict, name: str) -> bool:
    """Whether an entity in a file says something of a column, a derived column or a link, and does not only name it."""
    given = [body.get("derived") or {}, body.get("links") or {}]
    return any(name in some for some in given) or attrs_of(body.get("attrs")).get(name) not in (None, {})


def settled(entities: dict) -> dict:
    """The same without what the files take out."""
    return {name: _settled(body) if isinstance(body, dict) else body for name, body in entities.items()}


def _settled(body: dict) -> dict:
    out = dict(body)
    if isinstance(body.get("attrs"), dict):
        out["attrs"] = {name: _there(c) if isinstance(c, dict) else c for name, c in body["attrs"].items()}
    if isinstance(body.get("derived"), dict):
        out["derived"] = _there(body["derived"])
    if isinstance(body.get("links"), dict):
        out["links"] = {name: _there(k) if isinstance(k, dict) else k for name, k in body["links"].items()}
    if isinstance(body.get("checks"), list):
        out["checks"] = [c for c in body["checks"] if not (isinstance(c, dict) and c.get("level") == "none")]
    return out


def _there(said: dict) -> dict:
    return {k: v for k, v in said.items() if v is not None}


def columns(entities: dict) -> dict[str, list[str]]:
    """What a file declares, entity -> its columns, derived columns and links, in the file's order."""
    out: dict[str, list[str]] = {}
    for name, body in (entities or {}).items():
        if isinstance(body, dict):
            names: list[str] = []
            for what in _LISTED:
                got = attrs_of(body.get(what)) if what == "attrs" else (body.get(what) or {})
                names += [str(c) for c in got]
            out[str(name)] = names
    return out


def read_entities(raw: dict, files: list[Path], package: str) -> tuple[dict[str, EntityDecl], dict[str, LinkDecl]]:
    """The entities and links a package declares: in its package.yaml (raw), and in the entities.yaml of each of its
    folders (files), united."""
    loaded = [read_yaml(p, kind="entities") or {} for p in files]
    bodies = raw.get("entities") or {}
    if files:
        extra = merge_files([f.get("entities") or {} for f in loaded], package)
        clash = set(extra) & set(bodies)
        if clash:
            raise SpecError(f"{package}: entities {sorted(clash)} are declared in both package.yaml and entities.yaml")
        bodies = {**bodies, **extra}
    if "links" in raw or any("links" in f for f in loaded):
        raise SpecError(
            f"{package}: links are declared under the entity that holds them "
            f"(entities: {{persons: {{links: {{household: {{to: households}}}}}}}}), not in a links: list"
        )
    bodies = settled(bodies)
    entities = {n: _entity(n, b, package) for n, b in bodies.items()}
    return entities, {link.id: link for n, b in bodies.items() for link in _links(n, b, package)}


def _entity(name: str, body: dict, pkg: str) -> EntityDecl:
    where = f"{pkg}.entities.{name}"
    if not isinstance(body, dict) or "key" not in body:
        raise SpecError(f"{where}: needs a mapping with at least 'key'")
    unknown = set(body) - {"key", "attrs", "derived", "weight", "as", "links", "checks", "not_imported"}
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}")
    derived = {str(k): str(v) for k, v in (body.get("derived") or {}).items()}
    for k, v in derived.items():
        cexpr.parse(v, f"{where}.derived.{k}")
    return EntityDecl(
        name,
        body["key"],
        parse_attrs(body.get("attrs"), f"{where}.attrs"),
        derived,
        bool(body.get("weight", False)),
        body.get("as"),
        [pkg],
        parse_checks(body.get("checks"), f"{where}.checks"),
        list(body.get("not_imported") or []),
    )


def _links(entity: str, body: dict, pkg: str) -> list[LinkDecl]:
    """The links an entity declares under links:, each {to:, many:, back:, missing:}."""
    raw = body.get("links") or {}
    if not isinstance(raw, dict):
        raise SpecError(f"{pkg}.entities.{entity}.links: must map each link's name to {{to: entity, ...}}")
    out = []
    for name, b in raw.items():
        where = f"{pkg}.entities.{entity}.links.{name}"
        if not isinstance(b, dict) or "to" not in b:
            raise SpecError(f"{where}: needs 'to' (the entity it points to)")
        unknown = set(b) - {"to", "many", "back", "missing"}
        if unknown:
            raise SpecError(f"{where}: unknown keys {sorted(unknown)}")
        back = b.get("back")
        if back is not None and (not str(back).isidentifier() or b.get("many")):
            raise SpecError(f"{where}: back: names the rows that point here, as one word, on a link to one row")
        if "missing" in b and (b["missing"] != "ok" or b.get("many")):
            raise SpecError(f"{where}: missing: takes ok, on a link to one row; without it, an empty link is an error")
        out.append(
            LinkDecl(
                str(name),
                entity,
                b["to"],
                bool(b.get("many", False)),
                [pkg],
                str(back) if back is not None else None,
                "missing" in b,
            )
        )
    return out
