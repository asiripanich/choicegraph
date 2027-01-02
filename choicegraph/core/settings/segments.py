"""Segments: `segments.yaml` at the project root, the parts of the population a project is looked at by.

    # segments.yaml
    low_income_east_bay:
      households: income < 50000 and home_zone_id.county_id in [4, 5]
    commuters:
      description: full-time workers' trips to work and back
      persons: ptype == 1
      tours: tour_type == 'work'

A segment has a filter for each table it narrows, written like the `where:` of a summary, which may follow links
(home_zone_id.county_id). It narrows that table and what belongs to its rows, never what they belong to (core.result_tables.filter_reach).
`choicegraph compare NAME --segment low_income_east_bay` and the Results screen of `choicegraph ui` show runs under it.

A project that `extends:` another has its segments too; of two with one name the nearest project's counts, whole.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import yaml

from ..._closest_name import near
from ..._yaml import load_yaml, read_yaml
from ...compact_columns import WEIGHT
from ...errors import SpecError
from ...expressions import FUNCTIONS, NODES
from ...machine.files import read_text
from ...spec import ChoiceModel
from ...yaml_lines import at_file, key_lines, shown
from ..steps.step_checks import BAD_SPEC, Code, read_code
from ..steps.steps import ModelStep, PythonStep, ShippedStep
from ..tables import table_formulas as cexpr
from ..world.links import partitioned_entities

if TYPE_CHECKING:
    from ..packages.declarations import Declarations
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
        filter_tree(text, here)
        kept[str(table)] = cexpr.one_line(text)
    return Segment(name, kept, " ".join(str(said).split()), at, places or {})


_OTHER = {ast.BitAnd: "write and, not &", ast.BitOr: "write or, not |", ast.Invert: "write not, not ~"}
DEEP = 100  # brackets in brackets: what works a filter out calls itself for each


def filter_tree(text: str, where: str) -> ast.AST:
    """The checked tree of a filter. where: starts a message about it. Refuses what no formula can say, in the words of what to
    write instead."""
    tree = cexpr.parse(text, where.removesuffix(":"))
    level: list[ast.AST] = [tree]
    for _ in range(DEEP):
        level = [inner for n in level for inner in ast.iter_child_nodes(n)]
    if level:
        raise SpecError(
            f"{where} {cexpr.one_line(text)[:60]}... is nested too deep; make a part of it a derived column"
        )
    for n in ast.walk(tree):
        if isinstance(n, ast.operator | ast.unaryop | ast.boolop | ast.cmpop) and type(n) not in NODES:
            raise SpecError(f"{where} {_OTHER.get(type(n), 'write == or !=, or isnull(column) for a missing value')}")
        if isinstance(n, ast.Compare):
            if none := next((side for side in (n.left, *n.comparators) if _is_none(side)), None):
                column = ast.unparse(n.left if none is not n.left else n.comparators[0])
                raise SpecError(
                    f"{where} None is no value to compare with; write isnull({column}) for the rows without a value, or "
                    f"not isnull({column}) for the others"
                )
            for op, listed in zip(n.ops, n.comparators, strict=True):
                if isinstance(op, ast.In | ast.NotIn) and not _written_out(listed):
                    raise SpecError(f"{where} in takes a written-out list, as in county_id in [4, 5]")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCTIONS:
            if not FUNCTIONS[n.func.id].takes(len(n.args)):
                raise SpecError(f"{where} {FUNCTIONS[n.func.id].mistake(len(n.args))}: {ast.unparse(n)}")
    return tree


def _is_none(node: ast.AST) -> bool:
    """None, or a list that has it."""
    return any(isinstance(n, ast.Constant) and n.value is None for n in (node, *getattr(node, "elts", ())))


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


# --------------------------------------------------------------------------- check
def check(chain: list[Layer], decl: Declarations, made: Mapping[str, set[str]]) -> list[str]:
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
            continue  # `check` says what is wrong with it
    return out


def problems(segment: Segment, decl: Declarations, made: Mapping[str, set[str]] | None = None) -> list[str]:
    """What is wrong with the segment for this project: a table that belongs to no household, a column or a constant it does
    not have, a value that is not one of a column's codes, a filter that is not true or false.
    made: the columns that steps make, by table, as check finds them; without it the steps are asked (`made_by_steps`)."""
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
        out += [f"{where} {p} leads to no column{end_of(decl, table, p)}" for p in paths]
        out += [
            f"{where} constants.yaml has no {n!r}{decl.constants.near(n)}"
            for n in sorted(cexpr.constants_read(tree))
            if decl.constants is not None and n not in decl.constants
        ]
        rows = [ast.unparse(a) for a in cexpr.aggregates(tree)]
        compared = [] if rows else compared_with(tree)
        chosen = _chosen(decl) if any(isinstance(value, str) for _, value in compared) else {}
        for path, value in dict.fromkeys(compared):
            wrong = _not_a_code(decl, table, path, value) or _not_a_text(decl, table, path, value, chosen)
            out += [f"{where} {p}" for p in wrong]
        out += [f"{where} a filter can't count other rows; make {a} a derived column in entities.yaml" for a in rows]
        if not rows and _is_flag(decl, table, tree) is False:
            out.append(f"{where} {text} is not true or false; say which rows to keep, such as income < 50000")
    return out


def made_by_steps(decl: Declarations) -> dict[str, set[str]]:
    """The columns that the project's steps make, by table, `*` for any table: what a step or its kind says it writes, a
    model's as:, the times that a sequence keeps, and the names in the code of a step that attaches columns. Check finds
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
                pass  # `check` says what is wrong with it
            code = read_code(package, function) if function else Code()
            says += [{table: frozenset(code.strings)} for table, verb in code.writes if verb == "attach"]
            for table, columns in ((t, c) for each in says for t, c in each.items()):
                out.setdefault(table, set()).update(columns)
    return out


def end_of(decl: Declarations, table: str, path: str) -> str:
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


def compared_with(tree: ast.AST) -> list[tuple[str, object]]:
    """(column or link path, value) for each value that a filter names: ptype == 1, ptype != 1, county_id in [4, 5]."""
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Compare):
            continue
        sides = [n.left, *n.comparators]
        for op, a, b in zip(n.ops, sides, sides[1:]):
            both = isinstance(op, ast.Eq | ast.NotEq)
            for column, held in ((a, b), (b, a)) if both else ((a, b),) if isinstance(b, ast.List) else ():
                if isinstance(column, ast.Name | ast.Attribute):
                    values = held.elts if isinstance(held, ast.List) else [held]
                    out += [(ast.unparse(column), ast.literal_eval(v)) for v in values if _written_out(ast.List([v]))]
    return out


def _not_a_code(decl: Declarations, table: str, path: str, value: object) -> list[str]:
    """What is wrong with comparing a column with a value that is not one of its codes."""
    found = decl.resolve_path(table, path)
    if found is None:
        return []
    hops, name = found
    return decl.code_problem(hops[-1].target if hops else table, name, value, path)


class _Texts(NamedTuple):
    """The texts that a column can hold."""

    its: set[str]
    whose: str  # what they are, for a message
    more: Collection[str] = ()  # those in the project's own Python that writes the table: one may be of the column


def _not_a_text(
    decl: Declarations, table: str, path: str, value: object, chosen: Mapping[tuple[str, str], _Texts]
) -> list[str]:
    """What is wrong with comparing a column with a text that it never holds. chosen: `_chosen`."""
    found = _texts(decl, table, cexpr.parse(path), chosen)
    if not isinstance(value, str) or found is None or value in found.its or value in found.more:
        return []
    known = f" ({', '.join(sorted(found.its)[:12])}{', ...' if len(found.its) > 12 else ''})"
    return [f"compares {path} with {value!r}, which is not one of {found.whose}{near(value, found.its, known)}"]


def _texts(decl: Declarations, table: str, tree: ast.AST, chosen: Mapping[tuple[str, str], _Texts]) -> _Texts | None:
    """The texts that a formula, a column or a link path can give, where that is known."""
    whose = "the values of its formula"
    if isinstance(tree, ast.Constant) and isinstance(tree.value, str):
        return _Texts({tree.value}, whose)
    if isinstance(tree, ast.Call) and isinstance(tree.func, ast.Name) and tree.func.id == "where":
        one, other = (_texts(decl, table, end, chosen) for end in tree.args[1:])
        return _Texts(one.its | other.its, whose, {*one.more, *other.more}) if one and other else None
    if not isinstance(tree, ast.Name | ast.Attribute):
        return None
    *links, name = ast.unparse(tree).split(".")
    for each in links:
        link = decl.link(table, each)
        if link is None:
            return None
        table = link.target
    formula = decl.entities[table].derived.get(name)
    return chosen.get((table, name)) if formula is None else _texts(decl, table, cexpr.parse(formula), chosen)


def _chosen(decl: Declarations) -> dict[tuple[str, str], _Texts]:
    """The alternatives of each column that models make of their choice (as:), one of them for every row of the table. A
    model with a filter: leaves the other rows what they had: the purpose home of a trip is no alternative of any."""
    made: dict[tuple[str, str], dict[str, set[str]]] = {}  # the column -> each model that makes it -> its alternatives
    whole: set[tuple[str, str]] = set()  # those that a model makes for every row
    unknown: set[tuple[str, str]] = set()  # a yes or no, a number, or what the project's own Python makes
    own: dict[str, set[str]] = {}  # table -> every text in the project's own Python that adds its rows
    for package in decl.packages.values():
        for step in package.steps:
            shipped = isinstance(step, ShippedStep) or not isinstance(step, PythonStep)
            if function := step.options.get("then") if shipped else step.target:
                writes, code = step.contract(decl)[0], read_code(package, function)
                unknown |= {(table, column) for table, columns in writes.columns.items() for column in columns}
                for table in {*writes.rows, *(table for table, _ in code.writes)} - set(writes.columns):
                    own.setdefault(table, set()).update(code.strings)
            if not isinstance(step, ModelStep) or step.as_column is None:
                continue
            try:
                model = step.load()
            except BAD_SPEC:
                continue  # `check` says what is wrong with it
            at, label = (getattr(model, "chooser", None) or model.choosers, step.as_column[0]), step.as_column[1]
            listed = isinstance(model, ChoiceModel) and model.alternatives_from is None  # or they are rows of a table
            names = {a.name for a in model.alternatives} if listed else set()
            made.setdefault(at, {})[step.label] = names
            if label is not None or all(map(_is_whole, names)):
                unknown.add(at)
            elif model.filter is None:
                whole.add(at)
    return {
        at: _Texts(set().union(*models.values()), f"the alternatives of {' and '.join(models)}", own.get(at[0], set()))
        for at, models in made.items()
        if at in whole - unknown and at[1] not in own.get(at[0], ())
    }


def _is_whole(name: str) -> bool:
    return name.lstrip("-").isdigit()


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


def renamed(text: str, name: str, now: str) -> str:
    """The text of a segments.yaml with another name for one of its segments, on the line where it stands."""
    rows, at = text.split("\n"), key_lines(text)[(name,)] - 1
    rows[at] = re.sub(r"""^("[^"]*"|'[^']*'|[^\s:]+)(?=\s*:)""", lambda _: _scalar(now, key=True), rows[at], count=1)
    return "\n".join(rows)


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
        name: {str(k): cexpr.one_line(v) for k, v in mine.items()} if isinstance(mine, dict) else mine,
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
            same = cexpr.one_line(was.get(key)) == said[key]
            pad = " " * deep
            out += [*block[done:start], *(block[start:stop] if same else [f"{pad}{key}: {_scalar(said[key])}"])]
        done = stop
    pad = " " * min((len(block[s]) - len(block[s].lstrip()) for s in starts.values()), default=2)
    out += [f"{pad}{key}: {_scalar(text)}" for key, text in said.items() if key not in starts]
    return [*out, *block[done:]]


# --------------------------------------------------------------------------- reading the file
def _entries(path: Path, checked: bool = True) -> list[tuple[str, object, dict[tuple, int]]]:
    """(name, what it says, the lines of the file) for each segment of a file; [] when there is no file. checked: stop at
    the first thing that is not made as the file's schema says."""
    if not path.is_file():
        return []
    try:  # once, for what it says and its lines: the app may write it meanwhile, or take it out with its last segment
        text = read_text(path)
    except FileNotFoundError:
        return []
    with at_file(path):
        raw = read_yaml(path, text, kind="segments" if checked else "") or {}
    if not isinstance(raw, dict):
        raise SpecError(f"{shown(path)}: maps the name of each segment to its filters")
    lines = key_lines(text)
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
