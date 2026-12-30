"""ActivitySim's model-yaml CONSTANTS kept as named constants: `constants.yaml` and `c.name` in the specs.

A number, a table of numbers keyed by a code, or a list, that a model yaml's `CONSTANTS:` gives (a list also
from the global configs `constants.yaml`) is written once to the output project's constants.yaml and read as `c.name` (`c.name[column]` for a table), so a fuel cost is one
number to change. When two model yamls give a name with different values (MTC's walkThresh is 1.5 for tour
mode choice and 1.0 for trip mode choice) each model's gets `<name>_<model yaml>`.

A list is named where a row asks `x in it` or `x.isin(it)`: the spec writes `x in c.name`.

Stays a plain value in the specs: the numbers of the global configs `constants.yaml` (code names such as PTYPE_FULL),
text, `setting:` values, nested tables, recodings (a table of whole numbers named *_MAP, such as I_MODE_MAP), and
a constant that is only compared with ==, !=, in or not in (a code such as ID_SAN_FRANCISCO).

How it works: `Configs.yaml` replaces each such value in a model yaml's CONSTANTS with a `NamedInt`,
`NamedFloat` or `NamedTable` (a number or dict that remembers its constant's name), so the translators, which
already take the constants as a dict, write `c.name` where they meet one. Names that the written files read
are then written to constants.yaml and the rest are reported as inlined.
"""

from __future__ import annotations

import keyword
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from choicegraph._yaml import Dumper

NUMBER = (int, float)


def _is_number(v: object) -> bool:
    return isinstance(v, NUMBER) and not isinstance(v, bool)


def _is_table(v: object) -> bool:
    return (
        isinstance(v, dict)
        and bool(v)
        and all(_is_number(x) for x in v.values())
        and all(isinstance(k, int | str) and not isinstance(k, bool) for k in v)
        and not any(any(c in str(k) for c in "/|*") or not str(k).strip() for k in v)
    )


def _is_list(v: object) -> bool:
    """A list that constants.yaml takes: numbers, or words, none of them twice."""
    return (
        isinstance(v, list)
        and bool(v)
        and (all(map(_is_number, v)) or all(isinstance(x, str) for x in v))
        and len(set(v)) == len(v)
    )


def _usable(name: object) -> bool:
    return isinstance(name, str) and name.isidentifier() and not keyword.iskeyword(name) and name != "c"


def _recoding(name: str, value: object) -> bool:
    """I_MODE_MAP (mode name -> its code) and num_atwork_subtours_map: a table of whole numbers named *_map recodes
    a column; it is not an assumption to change, so it stays in the spec as the values it picks."""
    return (
        name.lower().endswith("map")
        and isinstance(value, dict)
        and all(isinstance(x, int) and not isinstance(x, bool) for x in value.values())
    )


class NamedInt(int):
    """A whole-number constant of a model yaml and the name it is written under."""

    cname: str
    book: "Book"


class NamedFloat(float):
    cname: str
    book: "Book"


class NamedTable(dict):
    """A table of numbers keyed by code."""

    cname: str
    book: "Book"

    def __deepcopy__(self, memo: dict) -> "NamedTable":
        return self  # a copy of an expression that reads it tells the same Book


class NamedList(list):
    """A list of numbers or of words."""

    cname: str
    book: "Book"

    def __deepcopy__(self, memo: dict) -> "NamedList":
        return self


Named = (NamedInt, NamedFloat)


def plain(v):
    """The ordinary number or dict of a named one."""
    if isinstance(v, NamedInt):
        return int(v)
    if isinstance(v, NamedFloat):
        return float(v)
    if isinstance(v, NamedTable):
        return dict(v)
    if isinstance(v, NamedList):
        return list(v)
    return v


def _represent(dumper, data):
    return dumper.represent_data(plain(data))


for _cls in (
    NamedInt,
    NamedFloat,
    NamedTable,
    NamedList,
):  # a named value that reaches a yaml dump is written as itself
    for _dumper in (Dumper, yaml.SafeDumper):
        _dumper.add_representer(_cls, _represent)


@dataclass
class Book:
    """The constants of one import: what each model yaml declares, the names they are written under, and what the
    translators read as `c.name`."""

    declared: dict[tuple[str, str], object] = field(default_factory=dict)  # (model yaml, name) -> value
    names: dict[tuple[str, str], str] = field(default_factory=dict)  # (model yaml, name) -> constants.yaml name
    read: set[str] = field(default_factory=set)  # constants.yaml names a translator wrote as c.name
    why: dict[str, str] = field(default_factory=dict)  # constants.yaml name -> why a translator wrote its values out

    @classmethod
    def of(cls, models: dict[str, dict]) -> "Book":
        """The constants of these model yamls: {the yaml's name: its CONSTANTS}."""
        book = cls()
        for stem, constants in models.items():
            for name, value in constants.items():
                if not _usable(name) or _recoding(name, value):
                    continue
                if _is_list(value) or stem != "constants" and (_is_number(value) or _is_table(value)):
                    book.declared[(stem, name)] = value
        by_name: dict[str, list[tuple[str, str]]] = {}
        for key in book.declared:
            by_name.setdefault(key[1], []).append(key)
        for name, keys in by_name.items():
            first = book.declared[keys[0]]
            agree = all(type(book.declared[k]) is type(first) and book.declared[k] == first for k in keys)
            for key in keys:
                book.names[key] = name if agree else f"{name}_{key[0]}"
        return book

    def wrap(self, stem: str, constants: dict) -> dict:
        """A model yaml's CONSTANTS with the ones that become named constants marked."""
        out = {}
        for name, value in constants.items():
            cname = self.names.get((stem, name))
            if cname is None:
                out[name] = value
                continue
            if isinstance(value, list):
                named: object = NamedList(value)
            elif isinstance(value, dict):
                named = NamedTable(value)
            elif isinstance(value, int):
                named = NamedInt(value)
            else:
                named = NamedFloat(value)
            named.cname, named.book = cname, self  # type: ignore[attr-defined]
            out[name] = named
        return out

    def use(self, v) -> str:
        self.read.add(v.cname)
        return v.cname

    def inline(self, v) -> None:
        self.why.setdefault(v.cname, "only compared with ==, != or in")

    def computed_key(self, v) -> None:
        self.why.setdefault(v.cname, "tables indexed by a computed value, not a column")

    def may_lack_a_key(self, v) -> None:
        self.why.setdefault(v.cname, "tables whose missing keys a row gives a value")

    def plain_for(self, constants: dict, step: str) -> dict:
        """`constants` as plain values, for a step that cannot read constants.yaml (its own expressions)."""
        for v in constants.values():
            if isinstance(v, (*Named, NamedTable, NamedList)):
                self.why.setdefault(v.cname, f"read by the {step} step, which does not read constants.yaml yet")
        return {k: plain(v) for k, v in constants.items()}

    # ---- writing
    def finish(self, out: Path) -> "Summary":
        """constants.yaml for the names the written files read as `c.name`; what each name was and what was inlined."""
        text = "\n".join(
            p.read_text(encoding="utf-8")
            for pattern in ("*.yaml", "*.csv")
            for p in sorted(out.rglob(pattern))
            if p.name != "constants.yaml" and p.name != "import_report.md"
        )
        in_files = set(re.findall(r"(?<![\w.])c\.([A-Za-z_]\w*)", text))
        made: dict[str, tuple[object, list[str]]] = {}
        for (stem, name), cname in self.names.items():
            if cname in in_files:
                value, models = made.setdefault(cname, (self.declared[(stem, name)], []))
                models.append(stem)
        summary = Summary()
        lines = ["# named constants from ActivitySim's CONSTANTS and lists (import_report.md lists what was left out)"]
        for cname, (value, models) in made.items():
            shown = (
                yaml.safe_dump(value, default_flow_style=True, width=10_000).strip()
                if isinstance(value, (dict, list))
                else repr(value)
            )
            if shown.endswith("\n..."):
                shown = shown[:-4].strip()
            lines.append(f"{cname}: {shown}  # {', '.join(sorted(models))}")
        if made:
            (out / "constants.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
        for (stem, name), cname in self.names.items():
            if cname in made:
                summary.made.append((cname, name, stem, self.declared[(stem, name)]))
            else:
                unread = (
                    "a list that no row asks with in"
                    if isinstance(self.declared[(stem, name)], list)
                    else "no imported model reads it"
                )
                summary.inlined.append((cname, stem, self.why.get(cname, unread)))
        return summary


@dataclass
class Summary:
    made: list[tuple[str, str, str, object]] = field(default_factory=list)  # (constant, ActivitySim name, yaml, value)
    inlined: list[tuple[str, str, str]] = field(default_factory=list)  # (name, yaml, why)

    def markdown(self) -> list[str]:
        if not (self.made or self.inlined):
            return []
        renamed = [m for m in self.made if m[0] != m[1]]
        out = [
            "",
            "## Constants",
            "",
            f"{len({m[0] for m in self.made})} named constants made in `constants.yaml` (a spec reads `c.name`); "
            f"{len(renamed)} renamed because model yamls give the name different values; "
            f"{len({n for n, _, _ in self.inlined})} left as plain values.",
        ]
        if renamed:
            out += ["", "Renamed (`<name>_<model yaml>`):", ""]
            out += [f"- `{name}` in {stem}.yaml is `c.{cname}`" for cname, name, stem, _ in renamed]
        if self.inlined:
            groups: dict[str, list[str]] = {}
            for name, _stem, why in self.inlined:
                if name not in groups.setdefault(why, []):
                    groups[why].append(name)
            out += ["", "Written as plain values:", ""]
            out += [f"- {why}: {', '.join(f'`{n}`' for n in names)}" for why, names in groups.items()]
        return out
