"""Segments: `segments.yaml` at the project root, the parts of the population a project is looked at by.

    # segments.yaml
    low_income_east_bay:
      households: income < 50000 and home_zone_id.county_id in [4, 5]
    commuters:
      description: full-time workers' trips to work and back
      persons: ptype == 1
      tours: tour_type == 'work'

A segment has a filter for each table it narrows, written like the `where:` of a summary, which may follow links
(home_zone_id.county_id). It narrows that table and what belongs to its rows, never what they belong to (core.dashboard.levels).
`choicegraph compare NAME --segment low_income_east_bay` and the Compare screen of `choicegraph ui` show runs under it.

A project that `extends:` another has its segments too; of two with one name the nearest project's counts, whole.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from ..._near import closest, near
from ..._yaml import read_yaml
from ...errors import SpecError
from ...yaml_lines import key_lines
from ..tables import expr as cexpr

if TYPE_CHECKING:
    from ..packages.decl import Declarations
    from .extends import Layer

FILE = "segments.yaml"
DESCRIPTION = "description"
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")  # a folder of a run has the name


@dataclass(frozen=True)
class Segment:
    name: str
    filters: dict[str, str]  # table -> the rows it keeps, as a where: expression
    description: str = ""
    at: str = ""  # the file and line, for messages

    def lines(self) -> list[str]:
        """The segment as segments.yaml has it."""
        said = {DESCRIPTION: self.description} if self.description else {}
        return [f"{self.name}:", *(f"  {key}: {_scalar(text)}" for key, text in {**said, **self.filters}.items())]


def read(chain: list[Layer]) -> dict[str, Segment]:
    """name -> segment, of the project and the projects it extends, the project's own first."""
    out: dict[str, Segment] = {}
    for layer in chain:
        path = layer.folder / FILE
        if path.is_file():
            for name, segment in _read_file(path, FILE if layer is chain[0] else str(path)).items():
                out.setdefault(name, segment)
    return out


def one(chain: list[Layer], name: str) -> Segment:
    """The segment of this name."""
    have = read(chain)
    if name not in have:
        others = f"; it has {', '.join(have)}" if have else f"; write it in {FILE}, as {{households: income < 50000}}"
        raise SpecError(f"the project has no segment {name!r}{closest(name, list(have), others)}")
    return have[name]


def parse(name: str, filters: object, at: str = "") -> Segment:
    """A segment from its settings: a filter for each table, and a description:."""
    where = f"{at + ': ' if at else ''}{name}"
    if not _NAME.fullmatch(name):
        raise SpecError(f"{where}: the name of a segment has letters, digits, _ and - only")
    if not isinstance(filters, dict) or not set(filters) - {DESCRIPTION}:
        raise SpecError(f"{where}: a segment has a filter for each table it narrows, as households: income < 50000")
    said = filters.get(DESCRIPTION) or ""
    kept: dict[str, str] = {}
    for table, text in filters.items():
        if table == DESCRIPTION:
            continue
        if not isinstance(text, str) or not text.strip():
            raise SpecError(f"{where}: {table}: is a filter over its columns, such as income < 50000, not {text!r}")
        cexpr.parse(text, f"{where}: {table}")
        kept[str(table)] = " ".join(text.split())
    return Segment(name, kept, str(said).strip(), at)


def problems(segment: Segment, decl: Declarations) -> list[str]:
    """What is wrong with the segment for this project: a table that belongs to no household, a column it does not have."""
    from ..dashboard.levels import levels

    known = levels(decl)
    out = []
    for table, text in segment.filters.items():
        where = f"{segment.at + ': ' if segment.at else ''}{segment.name}: {table}"
        if table not in known:
            others = f"; those are {', '.join(known)}"
            out.append(f"{where}: this table does not belong to households{near(table, known, others)}")
            continue
        tree = cexpr.parse(text, where)
        e = decl.entities[table]
        have = {e.key, *e.attrs, *e.derived, *(link.name for link in decl.one_links(table))}
        out += [f"{where}: {table} has no column {n!r}{near(n, have)}" for n in sorted(cexpr.names(tree) - have)]
        paths = [p for p in sorted(cexpr.paths(tree)) if decl.resolve_path(table, p) is None]
        out += [f"{where}: {p} leads to no column" for p in paths]
        out += [f"{where}: {p}" for p in decl.unknown_codes(table, tree)]
    return out


def write(root: Path, segment: Segment, replace: bool = False) -> list[str]:
    """Put the segment into the project's own segments.yaml (`put`). Returns the lines written."""
    path = Path(root) / FILE
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    path.write_text(put(text, segment, replace), encoding="utf-8")
    return segment.lines()


def has(text: str, name: str) -> bool:
    """Whether the text of a segments.yaml has a segment of this name."""
    return bool(text.strip()) and (name,) in key_lines(text)


def put(text: str, segment: Segment, replace: bool = False) -> str:
    """The text of a segments.yaml with the segment at its end or, with `replace`, in the place of the one of its name there.
    Everything else in the file stays as it is."""
    lines, rows = segment.lines(), text.splitlines()
    at = key_lines(text)[(segment.name,)] if has(text, segment.name) else None
    if at is None:
        gap = [""] if rows and rows[-1].strip() else []
        rows = [*rows, *gap, *lines]
    elif not replace:
        raise SpecError(f"{FILE}:{at}: the project has a segment {segment.name!r} already; give this one another name")
    else:
        end = next((i for i in range(at, len(rows)) if rows[i][:1].strip() and rows[i][0] != "#"), len(rows))
        while end > at and not rows[end - 1].strip():  # the blank lines before the next segment stay
            end -= 1
        rows[at - 1 : end] = lines
    new = "\n".join(rows) + "\n"
    if yaml.safe_load(new)[segment.name] != {
        **({DESCRIPTION: segment.description} if segment.description else {}),
        **segment.filters,
    }:
        raise SpecError(f"{FILE}: cannot write the segment {segment.name!r} into this file; add it by hand")
    return new


def meaning(segments: Mapping[str, Segment]) -> dict[str, dict[str, str]]:
    """name -> its filters: what a run keeps beside the tables it worked out under them."""
    return {name: dict(s.filters) for name, s in segments.items()}


def _read_file(path: Path, shown: str) -> dict[str, Segment]:
    raw = read_yaml(path)
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(f"{shown}: maps the name of each segment to its filters")
    lines = key_lines(path.read_text(encoding="utf-8"))
    return {str(n): parse(str(n), body, f"{shown}:{lines.get((n,), 1)}") for n, body in raw.items()}


def _scalar(text: str) -> str:
    """The text as a YAML value on one line: plain where YAML reads it back the same, else in quotes."""
    try:
        plain = yaml.safe_load(f"x: {text}") == {"x": text}
    except yaml.YAMLError:
        plain = False
    return text if plain else json.dumps(text, ensure_ascii=False)
