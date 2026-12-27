"""A package's entities.yaml in several folders: each one adds to the one below.

A package is looked up in a project's folder, in each project it extends, and in the installed
extension (core.packages.extensions.package_roots). Every other file is taken from the first folder that
has it; `entities.yaml` is taken from all of them, nearest first, and the files are united the way
two packages that declare the same entity are (core.packages.decl.Declarations.add):

- the keys must agree;
- the columns, derived columns, links and checks are combined: a project's file adds its region's
  columns to the tables the extension declares, without repeating the extension's file;
- a column, derived column or link declared in two files must say the same thing in both (what one
  leaves unsaid the other may say).

`read_entities` gives the tables and links a package declares. `merge_files` works on the loaded YAML, so a saved run's
config/ can hold one united file (core.saved.runs.write_config), and `columns` lists what a file declares, for
`choicegraph lint`.
"""

from __future__ import annotations

from pathlib import Path

from ..._yaml import read_yaml
from ...errors import SpecError
from ..tables import expr as cexpr
from .columns import ColumnDecl, parse_attrs, parse_checks
from .decl import EntityDecl, LinkDecl

_LISTED = ("attrs", "derived", "links")


def _attrs(body: object) -> dict:
    """attrs: as a mapping of column -> its declaration (None when it says nothing)."""
    if body is None:
        return {}
    if isinstance(body, str):
        return {body: None}
    if isinstance(body, list):
        return dict.fromkeys(body)
    return dict(body) if isinstance(body, dict) else {}


def _says(column: object, where: str) -> ColumnDecl:
    return parse_attrs({"c": column}, where)["c"]


def _unite_attrs(have: dict, new: dict, where: str) -> dict:
    out = dict(have)
    for name, column in new.items():
        if name not in out:
            out[name] = column
            continue
        mine, theirs = _says(out[name], f"{where}.{name}"), _says(column, f"{where}.{name}")
        if theirs == ColumnDecl() or theirs == mine:
            continue
        if mine == ColumnDecl():
            out[name] = column
            continue
        raise SpecError(f"{where}.{name}: two entities.yaml files say different things about this column")
    return out


def _unite_link(have: object, new: object, where: str) -> object:
    """One link in two files: the same target and many:, and back: and missing: from whichever says it."""
    if not (isinstance(have, dict) and isinstance(new, dict)):
        if have == new:
            return have
        raise SpecError(f"{where}: two entities.yaml files declare this link differently")
    mine, theirs = have.get("back"), new.get("back")
    if mine and theirs and mine != theirs:
        raise SpecError(f"{where}: back: is {theirs!r} in one entities.yaml but {mine!r} in another")
    if any(have.get(k) != new.get(k) for k in {*have, *new} - {"back", "missing"}):
        raise SpecError(f"{where}: two entities.yaml files declare this link differently")
    return {**new, **have, **({"back": theirs} if theirs and not mine else {})}


def _unite_map(have: dict, new: dict, what: str, where: str) -> dict:
    out = dict(have)
    for name, value in new.items():
        if name not in out:
            out[name] = value
        elif what == "links":
            out[name] = _unite_link(out[name], value, f"{where}.links.{name}")
        elif out[name] != value:
            raise SpecError(f"{where}.{what}.{name}: two entities.yaml files declare it differently")
    return out


def _unite_entity(have: dict, new: dict, where: str) -> dict:
    if not isinstance(have, dict) or not isinstance(new, dict) or "key" not in have or "key" not in new:
        return have if isinstance(have, dict) and "key" in have else new
    if have["key"] != new["key"]:
        raise SpecError(
            f"{where}: key {new['key']!r} in one entities.yaml but {have['key']!r} in another; the keys must agree"
        )
    out = dict(have)
    if "attrs" in have or "attrs" in new:
        out["attrs"] = _unite_attrs(_attrs(have.get("attrs")), _attrs(new.get("attrs")), f"{where}.attrs")
    for what in ("derived", "links"):
        if what in have or what in new:
            out[what] = _unite_map(have.get(what) or {}, new.get(what) or {}, what, where)
    for what in ("checks", "not_imported"):
        if what in have or what in new:
            out[what] = [*(have.get(what) or []), *(c for c in new.get(what) or [] if c not in (have.get(what) or []))]
    for flag in ("weight", "as"):
        if new.get(flag) and have.get(flag) and new[flag] != have[flag]:
            raise SpecError(f"{where}: {flag}: is {new[flag]!r} in one entities.yaml but {have[flag]!r} in another")
        if new.get(flag) and not have.get(flag):
            out[flag] = new[flag]
    for k, v in new.items():
        out.setdefault(k, v)
    return out


def merge_files(layers: list[dict], package: str) -> dict:
    """The `entities:` of several entities.yaml files united, nearest file first (its entities and
    columns come first). Each item is a file's `entities:` mapping."""
    out: dict = {}
    for layer in layers:
        for name, body in (layer or {}).items():
            out[name] = _unite_entity(out[name], body, f"{package}.entities.{name}") if name in out else body
    return out


def columns(entities: dict) -> dict[str, list[str]]:
    """What a file declares, entity -> its columns, derived columns and links, in the file's order."""
    out: dict[str, list[str]] = {}
    for name, body in (entities or {}).items():
        if isinstance(body, dict):
            names: list[str] = []
            for what in _LISTED:
                got = _attrs(body.get(what)) if what == "attrs" else (body.get(what) or {})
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
