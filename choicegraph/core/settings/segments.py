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

import ast
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from ..._near import near
from ..._yaml import load_yaml, read_yaml
from ...errors import SpecError
from ...expressions import FUNCTIONS, NODES
from ...narrow import WEIGHT
from ...yaml_lines import at_file, key_lines, shown
from ..steps.step_checks import BAD_SPEC, Code, read_code
from ..steps.steps import ModelStep, PythonStep, ShippedStep
from ..tables import expr as cexpr
from ..world.links import partitioned_entities

if TYPE_CHECKING:
    from ..packages.decl import Declarations
    from .extends import Layer

FILE = "segments.yaml"
DESCRIPTION = "description"
FOLDERS = ("summaries", "models")  # what `choicegraph compare` calls its own folders, beside one for each segment
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")  # a folder of a run has the name


@dataclass(frozen=True)
class Segment:
    name: str
    filters: dict[str, str]  # table -> the rows it keeps, as a where: expression
    description: str = ""
    at: str = ""  # the file and line, for messages
    places: Mapping[str, str] = field(default_factory=dict, compare=False)  # table -> those of its filter

    def lines(self) -> list[str]:
        """The segment as segments.yaml has it."""
        return [
            f"{_scalar(self.name, key=True)}:",
            *(f"  {key}: {_scalar(text)}" for key, text in self._said().items()),
        ]

    def _said(self) -> dict[str, str]:
        return {**({DESCRIPTION: self.description} if self.description else {}), **self.filters}


def read(chain: list[Layer]) -> dict[str, Segment]:
    """name -> segment, of the project and the projects it extends, the project's own first."""
    out: dict[str, Segment] = {}
    for layer in chain:
        path = layer.folder / FILE
        for name, body, lines in _entries(path):
            segment = _parsed(path, name, body, lines)
            out.setdefault(name, segment)
    return out


def one(chain: list[Layer], name: str) -> Segment:
    """The segment of this name."""
    have = read(chain)
    if name not in have:
        others = (
            f"it has {', '.join(have)}" if have else f"write it in {FILE}, as {name}: {{households: income < 50000}}"
        )
        raise SpecError(f"the project has no segment {name!r}{near(name, have)}; {others}")
    return have[name]


def parse(name: str, filters: object, at: str = "", places: Mapping[str, str] | None = None) -> Segment:
    """A segment from its settings: a filter for each table, and a description:."""
    where = f"{at + ': ' if at else ''}{name}"
    if not _NAME.fullmatch(name):
        raise SpecError(f"{where}: the name of a segment has letters, digits, _ and - only")
    if name.lower() in FOLDERS:
        raise SpecError(
            f"{where}: `choicegraph compare` has a folder of this name for its tables; call the segment another"
        )
    if not isinstance(filters, dict) or not set(filters) - {DESCRIPTION}:
        raise SpecError(f"{where}: a segment has a filter for each table it narrows, as households: income < 50000")
    said = filters.get(DESCRIPTION) or ""
    kept: dict[str, str] = {}
    for table, text in filters.items():
        if table == DESCRIPTION:
            continue
        here = _at(name, str(table), at, places or {})
        if not isinstance(text, str) or not text.strip():
            raise SpecError(f"{here} is a filter over its columns, such as income < 50000, not {text!r}")
        _readable(cexpr.parse(text, here.removesuffix(":")), here)
        kept[str(table)] = " ".join(text.split())
    return Segment(name, kept, " ".join(str(said).split()), at, places or {})


_OTHER = {ast.BitAnd: "write and, not &", ast.BitOr: "write or, not |", ast.Invert: "write not, not ~"}


def _readable(tree: ast.AST, where: str) -> None:
    """Refuse what no formula can say, in the words of what to write instead."""
    for n in ast.walk(tree):
        if isinstance(n, ast.operator | ast.unaryop | ast.boolop | ast.cmpop) and type(n) not in NODES:
            raise SpecError(f"{where} {_OTHER.get(type(n), 'write == or !=, or isnull(column) for a missing value')}")
        if isinstance(n, ast.Compare):
            for op, listed in zip(n.ops, n.comparators, strict=True):
                if isinstance(op, ast.In | ast.NotIn) and not _written_out(listed):
                    raise SpecError(f"{where} in takes a written-out list, as in county_id in [4, 5]")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCTIONS:
            if not FUNCTIONS[n.func.id].takes(len(n.args)):
                raise SpecError(f"{where} {n.func.id} does not take {len(n.args)} values: {ast.unparse(n)}")


def _written_out(node: ast.AST) -> bool:
    if not isinstance(node, ast.List):
        return False
    try:
        ast.literal_eval(node)
    except ValueError:
        return False
    return True


def same(a: Mapping[str, str], b: Mapping[str, str]) -> bool:
    """Whether two sets of filters say the same, however they are spaced."""
    return a.keys() == b.keys() and all(a[t] == b[t] or _plain(a[t]) == _plain(b[t]) for t in a)


def _plain(text: str) -> str:
    return ast.dump(cexpr.parse(text))


# --------------------------------------------------------------------------- lint
def lint(chain: list[Layer], decl: Declarations, made: Mapping[str, set[str]]) -> list[str]:
    """Everything that is wrong with the segments of the project and the projects it extends, each with its file and line.
    made: the columns that steps make, by table. A file that is not made as one of segments is told by its schema."""
    out: list[str] = []
    seen: set[str] = set()
    for layer in chain:
        path = layer.folder / FILE
        try:
            entries = _entries(path, checked=False)
        except SpecError:
            continue
        for name, body, lines in entries:
            if not isinstance(body, dict) or not all(isinstance(text, str) for text in body.values()):
                seen.add(name)
                continue
            try:
                segment = _parsed(path, name, body, lines)
            except SpecError as exc:
                out.append(str(exc))
                continue
            if name not in seen:
                out += problems(segment, decl, made)
            seen.add(name)
    return out


def constants_read(chain: list[Layer]) -> set[str]:
    """The constants that a filter of any segment reads."""
    out: set[str] = set()
    for layer in chain:
        try:
            for name, body, lines in _entries(layer.folder / FILE):
                for text in _parsed(layer.folder / FILE, name, body, lines).filters.values():
                    out |= cexpr.constants_read(cexpr.parse(text))
        except SpecError:
            continue  # `lint` says what is wrong with it
    return out


def problems(segment: Segment, decl: Declarations, made: Mapping[str, set[str]] | None = None) -> list[str]:
    """What is wrong with the segment for this project: a table that belongs to no household, a column or a constant it does
    not have, a value that is not one of a column's codes, a filter that is not true or false.
    made: the columns that steps make, by table, as lint finds them; without it the steps are asked (`made_by_steps`)."""
    if made is None:
        wrong = problems(segment, decl, {})
        return problems(segment, decl, made_by_steps(decl)) if wrong else wrong  # it takes reading the steps' files
    divided = partitioned_entities(decl)
    known = [e for e in decl.entities if e in divided]
    out = []
    for table, text in segment.filters.items():
        where = _at(segment.name, table, segment.at, segment.places)
        if table not in divided:
            others = f"; those are {', '.join(known)}"
            out.append(f"{where} this table does not belong to households{near(table, known, others)}")
            continue
        tree = cexpr.parse(text, where.removesuffix(":"))
        e = decl.entities[table]
        have = {e.key, *e.attrs, *e.derived, *(link.name for link in decl.one_links(table)), WEIGHT}
        have |= {column for name in (table, "*") for column in made.get(name, ())}
        out += [f"{where} {table} has no column {n!r}{near(n, have)}" for n in sorted(cexpr.names(tree) - have)]
        made_there = {name: set(columns) for name, columns in made.items()}
        paths = [p for p in sorted(cexpr.paths(tree)) if decl.resolve_path(table, p, made_there) is None]
        out += [f"{where} {p} leads to no column{_end_of(decl, table, p)}" for p in paths]
        out += [
            f"{where} constants.yaml has no {n!r}{decl.constants.near(n)}"
            for n in sorted(cexpr.constants_read(tree))
            if decl.constants is not None and n not in decl.constants
        ]
        out += [f"{where} {p}" for p in [*decl.unknown_codes(table, tree), *_not_codes(decl, table, tree)]]
        rows = [ast.unparse(a) for a in cexpr.aggregates(tree)]
        out += [f"{where} a filter can't count other rows; make {a} a derived column in entities.yaml" for a in rows]
        if not rows and _is_flag(decl, table, tree) is False:
            out.append(f"{where} {text} is not true or false; say which rows to keep, such as income < 50000")
    return out


def made_by_steps(decl: Declarations) -> dict[str, set[str]]:
    """The columns that the project's steps make, by table, `*` for any table: what a step or its kind says it writes, a
    model's as:, the times that a sequence keeps, and the names in the code of a step that attaches columns. Lint finds
    the same as it goes through the steps; this is for a question about a segment alone."""
    out: dict[str, set[str]] = {}
    for package in decl.packages.values():
        for step in package.steps:
            says = [step.contract(decl)[0].columns]
            if step.as_column is not None:
                says.append({"*": frozenset({step.as_column[0]})})
            function = step.options.get("then")
            try:
                if isinstance(step, ModelStep):
                    sequence = getattr(model := step.load(), "sequence", None)
                    says += [{model.choosers: frozenset(sequence.keep)}] if sequence else []
                    says += [step.of_kind(decl)[0].columns] if "kind" in step.options else []
                elif isinstance(step, PythonStep) and not isinstance(step, ShippedStep):
                    function = step.target
            except BAD_SPEC:
                pass  # `lint` says what is wrong with it
            code = read_code(package, function) if function else Code()
            says += [{table: frozenset(code.strings)} for table, verb in code.writes if verb == "attach"]
            for table, columns in ((t, c) for each in says for t, c in each.items()):
                out.setdefault(table, set()).update(columns)
    return out


def _end_of(decl: Declarations, table: str, path: str) -> str:
    """What the name at the end of a path may be: a column of the table that its links lead to."""
    links, _, last = path.rpartition(".")
    hops = decl.resolve_path(table, links)
    link = hops and decl.link(hops[0][-1].target if hops[0] else table, hops[1])
    if not link or link.target not in decl.entities:
        first, _, rest = path.partition(".")
        have = [li.name for li in decl.one_links(table)]
        whole = next((name for name in have if name.startswith(first)), None)  # home_zone_id for home_zone
        return f"; did you mean '{whole}.{rest}'?" if whole else near(first, have)
    e = decl.entities[link.target]
    return near(last, [*e.attrs, *e.derived, *(li.name for li in decl.one_links(link.target))])


def _not_codes(decl: Declarations, table: str, tree: ast.AST) -> list[str]:
    """The values in a written-out list (county_id in [4, 99]) that are no codes of the column."""
    out = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.In | ast.NotIn)):
            continue
        listed = n.comparators[0]
        if not isinstance(n.left, ast.Name | ast.Attribute) or not isinstance(listed, ast.List):
            continue
        path = ast.unparse(n.left)
        found = decl.resolve_path(table, path)
        for value in listed.elts if found is not None else ():
            if found is not None and isinstance(value, ast.Constant):
                hops, name = found
                out += decl.code_problem(hops[-1].target if hops else table, name, value.value, path)
    return out


def _is_flag(decl: Declarations, table: str, tree: ast.AST) -> bool | None:
    """Whether a formula is true or false for each row, as far as the declarations tell: None when they do not."""
    if isinstance(tree, ast.Compare | ast.BoolOp):
        return True
    if isinstance(tree, ast.UnaryOp):
        return isinstance(tree.op, ast.Not)
    if isinstance(tree, ast.Constant):
        return isinstance(tree.value, bool)
    if isinstance(tree, ast.Call) and isinstance(tree.func, ast.Name):
        if tree.func.id == "where":
            ends = {_is_flag(decl, table, a) for a in tree.args[1:]}
            return ends.pop() if len(ends) == 1 else None
        return tree.func.id == "isnull"
    if not isinstance(tree, ast.Name | ast.Attribute):
        return False  # arithmetic, or a number of constants.yaml
    found = decl.resolve_path(table, ast.unparse(tree))
    if found is None:
        return None  # a constant, or a column that a step makes
    hops, name = found
    e = decl.entities[hops[-1].target if hops else table]
    if name in e.derived:
        return _is_flag(decl, e.name, cexpr.parse(e.derived[name]))
    if name in e.attrs:
        return None if e.attrs[name].type is None else e.attrs[name].type == "bool"
    return False  # the table's key, or a link


# --------------------------------------------------------------------------- writing one
def write(root: Path, segment: Segment, replace: bool = False, dry: bool = False) -> list[str]:
    """Put the segment into the project's own segments.yaml (`put`). Returns the lines of the segment. dry: check that it can
    be written, and write nothing."""
    path = Path(root) / FILE
    try:
        text = path.read_bytes().decode("utf-8") if path.is_file() else ""
    except UnicodeDecodeError:
        raise SpecError(f"{shown(path)}: is not UTF-8 text, so nothing can be written into it") from None
    written = put(text, segment, replace, shown(path))
    if not dry:
        path.write_bytes(written.encode("utf-8"))
    return parse(segment.name, segment._said()).lines()


def has(text: str, name: str) -> bool:
    """Whether the text of a segments.yaml has a segment of this name."""
    return bool(text.strip()) and (name,) in key_lines(text)


def put(text: str, segment: Segment, replace: bool = False, file: str = FILE) -> str:
    """The text of a segments.yaml with the segment at its end or, with `replace`, in the place of the one of its name there.
    Everything else in the file stays as it is, and so do the comments in the segment and the filters that do not change.
    file: what messages call it."""
    segment = parse(segment.name, segment._said())
    before = (read_yaml(Path(file), text) if text.strip() else None) or {}
    if not isinstance(before, dict):
        raise SpecError(f"{file}: maps the name of each segment to its filters, so nothing can be written into it")
    before = {str(name): body for name, body in before.items()}
    rows = text.removesuffix("\n").split("\n") if text else []  # each with its own \r
    lines = key_lines(text)
    at = lines.get((segment.name,))
    if at is not None and not replace:
        raise SpecError(
            f"{file}:{at}: the project has a segment {segment.name!r} already; give this one another name, or replace it"
        )
    if at is None:
        at = len(rows) + 1
        new = [*([""] if rows and rows[-1].strip() else []), *segment.lines()]
    else:
        stop = next((i for i in range(at, len(rows)) if rows[i][:1].strip() and rows[i][0] != "#"), len(rows))
        while stop > at and (not rows[stop - 1].strip() or rows[stop - 1][0] == "#"):
            stop -= 1  # blank lines and comments before the next segment are the next one's
        new = _changed(rows[at - 1 : stop], segment, before.get(segment.name), lines, at)
        del rows[at - 1 : stop]
    windows = "\r\n" in text
    rows[at - 1 : at - 1] = [row + "\r" if windows and not row.endswith("\r") else row for row in new]
    if windows and not rows[-1].endswith("\r"):
        rows[-1] += "\r"
    written = "\n".join(rows) + "\n"
    try:
        after = load_yaml(written)
    except yaml.YAMLError:
        after = None
    said = {**before, segment.name: segment._said()}
    if not isinstance(after, dict) or _says(after, segment.name) != _says(said, segment.name):
        raise SpecError(
            f"{file}: the segment {segment.name!r} can't be written into this file as it is; add it by hand"
        )
    return written


def _says(raw: dict, name: str) -> dict[str, object]:
    """The segments of a file, that of this name with its texts on one line."""
    out = {str(n): body for n, body in raw.items()}
    mine = out.get(name)
    return {
        **out,
        name: {str(k): " ".join(str(v).split()) for k, v in mine.items()} if isinstance(mine, dict) else mine,
    }


def _changed(block: list[str], segment: Segment, was: object, lines: Mapping[tuple, int], at: int) -> list[str]:
    """The lines of a segment, changed to say what `segment` says: a filter that stays the same keeps its lines, and the
    comments above a filter stay with it."""
    starts = {str(k): lines[segment.name, str(k)] - at for k in was} if isinstance(was, dict) else {}
    if not isinstance(was, dict) or 0 in starts.values():  # written on one line, as {households: income < 50000}
        return segment.lines()
    said = segment._said()
    out, done = [block[0]], 1
    for key, start in starts.items():
        deep = len(block[start]) - len(block[start].lstrip())
        stop = start + 1
        while stop < len(block) and (not block[stop].strip() or len(block[stop]) - len(block[stop].lstrip()) > deep):
            stop += 1
        if key in said:
            same = " ".join(str(was.get(key)).split()) == said[key]
            pad = " " * deep
            out += [*block[done:start], *(block[start:stop] if same else [f"{pad}{key}: {_scalar(said[key])}"])]
        done = stop
    pad = " " * min((len(block[s]) - len(block[s].lstrip()) for s in starts.values()), default=2)
    out += [f"{pad}{key}: {_scalar(text)}" for key, text in said.items() if key not in starts]
    return [*out, *block[done:]]


def meaning(segments: Mapping[str, Segment]) -> dict[str, dict[str, str]]:
    """name -> its filters: what a run keeps beside the tables it worked out under them."""
    return {name: dict(s.filters) for name, s in segments.items()}


# --------------------------------------------------------------------------- reading the file
def _entries(path: Path, checked: bool = True) -> list[tuple[str, object, dict[tuple, int]]]:
    """(name, what it says, the lines of the file) for each segment of a file; [] when there is no file. checked: stop at
    the first thing that is not made as the file's schema says."""
    if not path.is_file():
        return []
    with at_file(path):
        raw = read_yaml(path, kind="segments" if checked else "") or {}
    if not isinstance(raw, dict):
        raise SpecError(f"{shown(path)}: maps the name of each segment to its filters")
    lines = key_lines(path.read_text(encoding="utf-8"))
    return [(str(name), body, lines) for name, body in raw.items()]


def _parsed(path: Path, name: str, body: object, lines: Mapping[tuple, int]) -> Segment:
    places = {str(t): f"{shown(path)}:{lines.get((name, str(t)), 1)}" for t in body} if isinstance(body, dict) else {}
    return parse(name, body, f"{shown(path)}:{lines.get((name,), 1)}", places)


def _at(name: str, table: str, at: str, places: Mapping[str, str]) -> str:
    """How a message about the filter of a table starts."""
    here = places.get(table, at)
    return f"{here + ': ' if here else ''}{name}: {table}:"


def _scalar(text: str, key: bool = False) -> str:
    """The text as a YAML value on one line, or as a key: plain where YAML reads it back the same, else in quotes."""
    try:
        plain = yaml.safe_load(f"{text}: x") == {text: "x"} if key else yaml.safe_load(f"x: {text}") == {"x": text}
    except yaml.YAMLError:
        plain = False
    return text if plain else json.dumps(text, ensure_ascii=False)
