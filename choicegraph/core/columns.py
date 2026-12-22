"""What a table's columns hold: attrs: and checks: in entities.yaml.

    persons:
      key: person_id
      attrs:
        age:    {type: int, min: 0, max: 120, unit: years}
        ptype:  {codes: {1: full-time worker, 2: part-time worker}}
        cdap_activity: {codes: [M, N, H], missing: ok}   # filled in by a model
        worker: bool                                     # short for {type: bool}
        region:                                          # no type: not checked
        vot_draw: {type: float, draw: {normal: vot}}     # a random draw per row, when the input has no such column
      checks:
        - {that: ptype != 5 or age >= 65, level: warn, says: retirees are 65 or older}

A plain list of names (attrs: [age, ptype]) declares columns without types. The input
checks (checks.py), lint, the schema and `choicegraph tables` all read this declaration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..spec import SpecError
from . import expr as cexpr

if TYPE_CHECKING:
    from .decl import Declarations

TYPES = ("int", "float", "bool", "str")
COLUMN_KEYS = ("type", "min", "max", "codes", "missing", "unit", "description", "draw")
DRAWS = ("normal", "uniform")
LEVELS = ("error", "warn")


@dataclass(frozen=True)
class ColumnDecl:
    type: str | None = None  # one of TYPES; None: the column is not checked
    min: float | None = None
    max: float | None = None
    codes: dict = field(default_factory=dict)  # every value the column may hold -> what it means ("" if not said)
    missing: bool = False  # True: rows may have no value
    unit: str = ""
    description: str = ""
    draw: tuple[str, str] | None = None  # (normal or uniform, name): a keyed random draw fills the column

    @property
    def range(self) -> str:
        if self.min is not None and self.max is not None:
            return f"{self.min:g} to {self.max:g}"
        if self.min is not None:
            return f"{self.min:g} or more"
        return f"{self.max:g} or less" if self.max is not None else ""


@dataclass(frozen=True)
class CheckDecl:
    that: str  # a formula that is true for a good row
    level: str = "error"  # error stops the run, warn reports and carries on
    says: str = ""


def parse_attrs(raw: object, where: str) -> dict[str, ColumnDecl]:
    """attrs: as column -> what it holds, from a list of names or a mapping."""
    if raw is None:
        return {}
    if isinstance(raw, str):
        raw = [raw]
    if isinstance(raw, list):
        if not all(isinstance(a, str) for a in raw):
            raise SpecError(f"{where}: is a list of names, or maps each name to what it holds")
        return {a: ColumnDecl() for a in raw}
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: is a list of names, or maps each name to what it holds")
    return {str(name): _column(body, f"{where}.{name}") for name, body in raw.items()}


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _column(body: object, where: str) -> ColumnDecl:
    if body is None:
        return ColumnDecl()
    if isinstance(body, str):
        body = {"type": body}
    if not isinstance(body, dict):
        raise SpecError(f"{where}: is a type ({', '.join(TYPES)}), or a mapping such as {{type: int, min: 0}}")
    unknown = set(body) - set(COLUMN_KEYS)
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(map(str, unknown))}; a column takes {', '.join(COLUMN_KEYS)}")
    kind = body.get("type")
    if kind is not None and kind not in TYPES:
        raise SpecError(f"{where}: type: is one of {', '.join(TYPES)}, not {kind!r}")
    codes = _codes(body.get("codes"), where)
    if codes:
        of = "int" if isinstance(next(iter(codes)), int) else "str"
        if kind not in (None, of):
            raise SpecError(f"{where}: type: is {kind}, but its codes are {of}")
        kind = of
    low, high = body.get("min"), body.get("max")
    for key, value in (("min", low), ("max", high)):
        if value is None:
            continue
        if kind not in ("int", "float") or codes:
            raise SpecError(f"{where}: {key}: is for a column of type int or float without codes")
        if not _number(value):
            raise SpecError(f"{where}: {key}: is a number, not {value!r}")
    if low is not None and high is not None and low > high:
        raise SpecError(f"{where}: min: {low} is above max: {high}")
    if body.get("missing", "ok") != "ok":
        raise SpecError(f"{where}: missing: takes ok; without it, a missing value is an error")
    if "missing" in body and kind is None:
        raise SpecError(f"{where}: missing: ok needs a type: or codes:; a column without them is not checked")
    return ColumnDecl(
        kind,
        low,
        high,
        codes,
        "missing" in body,
        str(body.get("unit") or ""),
        str(body.get("description") or ""),
        _draw(body["draw"], kind, where) if "draw" in body else None,
    )


def _draw(raw: object, kind: str | None, where: str) -> tuple[str, str]:
    if not isinstance(raw, dict) or len(raw) != 1 or next(iter(raw)) not in DRAWS:
        raise SpecError(f"{where}: draw: is {{normal: name}} or {{uniform: name}}, not {raw!r}")
    if kind not in (None, "float"):
        raise SpecError(f"{where}: draw: fills a column of type float, not {kind}")
    how, name = next(iter(raw.items()))
    return how, str(name)


def _codes(raw: object, where: str) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, (list, dict)) or not raw:
        raise SpecError(f"{where}: codes: is a list of values, or maps each value to what it means")
    codes = {c: str(raw[c] or "") for c in raw} if isinstance(raw, dict) else dict.fromkeys(raw, "")
    if any(isinstance(c, bool) for c in codes):
        raise SpecError(f"{where}: codes: YAML reads an unquoted yes, no, on or off as true or false; quote it")
    if {type(c) for c in codes} not in ({int}, {str}):
        raise SpecError(f"{where}: codes: are all whole numbers or all text, not {list(codes)}")
    return codes


def parse_checks(raw: object, where: str) -> list[CheckDecl]:
    out = []
    if raw is not None and not isinstance(raw, list):
        raise SpecError(f"{where}: is a list of {{that: formula, level: warn, says: ...}}")
    for i, body in enumerate(raw or []):
        at = f"{where}[{i}]"
        if not isinstance(body, dict) or "that" not in body or set(body) - {"that", "level", "says"}:
            raise SpecError(f"{at}: is {{that: formula, level: warn, says: ...}}; level: and says: may be left out")
        level = body.get("level", LEVELS[0])
        if level not in LEVELS:
            raise SpecError(f"{at}: level: is {' or '.join(LEVELS)}, not {level!r}")
        cexpr.parse(body["that"], f"{at}.that")
        out.append(CheckDecl(" ".join(str(body["that"]).split()), level, str(body.get("says") or "")))
    return out


def merge(have: ColumnDecl, new: ColumnDecl, where: str) -> ColumnDecl:
    """One column declared by two packages: what one leaves unsaid, the other may say."""
    if new == ColumnDecl() or new == have:
        return have
    if have == ColumnDecl():
        return new
    raise SpecError(f"{where}: two packages say different things about this column; keep it in one, or make them agree")


def _first(need, nodes: dict) -> str:
    """The step that first reads a needed column."""
    node = nodes.get(need.first)
    return node.label if node is not None else need.first


def to_markdown(decl: Declarations, needs: list | None = None, nodes: dict | None = None) -> str:
    """Every table as a Markdown section: its stored columns, links and derived columns.

    `needs` (SystemGraph.needs) marks what the inputs must fill: the columns and links that a step
    reads before any step writes them, with the step that reads each first."""
    out = []
    needed = {(n.entity, n.column): n for n in needs or ()}
    for e in decl.entities.values():
        out.append(f"## {e.name}\n\nKey: `{e.key}`.\n")
        if e.attrs:
            heads = ["column", "type", "unit", "values", "missing", "meaning"] + (["input must fill"] if needs else [])
            out.append("| " + " | ".join(heads) + " |\n|" + "---|" * len(heads))
            for name, c in e.attrs.items():
                values = c.range or ", ".join(f"{code} {says}".strip() for code, says in c.codes.items())
                missing = "" if c.type is None else "ok" if c.missing else "no"
                cells = [f"`{name}`", c.type or "not checked", c.unit, values, missing, c.description]
                if needs:
                    cells.append(
                        f"yes, first read by {_first(needed[e.name, name], nodes or {})}"
                        if (e.name, name) in needed
                        else ""
                    )
                out.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
            out.append("")
        links = [link for link in decl.links.values() if link.source == e.name]
        if links:
            out += [
                f"- `{k.name}` links to {'many ' if k.many else ''}`{k.target}`"
                + (
                    f" (input must fill it, first read by {_first(needed[e.name, k.name], nodes or {})})"
                    if (e.name, k.name) in needed
                    else ""
                )
                for k in links
            ] + [""]
        if e.derived:
            out.append("| derived column | formula |\n|---|---|")
            out += [f"| `{n}` | `{' '.join(f.split())}` |" for n, f in e.derived.items()] + [""]
        if e.checks:
            out += [f"- check ({c.level}): `{c.that}`" + (f", {c.says}" if c.says else "") for c in e.checks] + [""]
    return "\n".join(out).rstrip() + "\n"
