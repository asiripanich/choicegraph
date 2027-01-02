"""A model spec read for the editor: its terms, where each sits in the file, its coefficient rows, and which terms
use which rows.

A term is one item of `utilities:` (or `utility:` in a choice among entities). It runs from its `- ` line to the
line before the next item (or the next key), so a long term written over several lines with `>-` is one term.
Its text is split into tokens the page colours: coefficients (`p.name`), constants (`c.name`), data (`chooser.x`,
`od.DIST`), functions, numbers, text and the rest. A term that is switched off is a comment among them (`off_items`). A
coefficient row is one line of the spec's CSV, the one with its own name unless `coefficients:` names another, found in
the package's folders nearest first, as a run finds it. Everything else in the spec is in `parts` and `nests` (spec_parts.py).
"""

from __future__ import annotations

import ast
import csv
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

import yaml

from .._yaml import load_yaml, with_names
from ..core.settings.coefficient_rows import csv_lines
from ..spec_expressions import CONSTANT, PARAM, one_line
from ..yaml_lines import key_lines
from .files import header_at, plain, read
from .spec_parts import Names, Part, alternatives_of, nest_tree, read_parts

TERM_KEYS = ("utilities", "utility")
KEYWORDS = frozenset({"and", "or", "not", "in", "if", "else", "True", "False", "None", "alt"})
FIXED = ("name", "index", "value")  # the CSV's first columns; note is free text at the end
NOTE = "note"

_TOKEN = re.compile(
    r"""
    (?P<space>\s+)
  | (?P<text>'[^']*'|"[^"]*")
  | (?P<number>(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)
  | (?P<ref>[A-Za-z_]\w*(?:\[\s*alt\s*\])?(?:\.[A-Za-z_]\w*)+)
  | (?P<name>[A-Za-z_]\w*)
  | (?P<op>.)
    """,
    re.VERBOSE,
)


@dataclass
class Token:
    kind: str  # coefficient, constant, data, function, keyword, name, number, text, op, space
    text: str
    name: str | None = None  # a coefficient's or constant's name, without p. or c.
    ref: str | None = None  # its entry in the model's `names`, when there is something to say about it


@dataclass
class Term:
    index: int  # its place in the list, from 0
    text: str
    lines: tuple[int, int]  # first and last line in the file, from 1
    tokens: list[Token]
    coefficients: list[str]  # the coefficient rows it reads, in the order it names them
    missing: list[str] = field(default_factory=list)  # coefficients it names that have no row
    comment: str = ""  # what a comment at its end says


@dataclass
class OffTerm(Term):
    """A term that is switched off. Its index is its place among these."""

    after: int = -1  # the term that it stands under; -1: above them all


@dataclass
class Row:
    key: str  # name, or name/index when the row has an index
    name: str
    index: str
    line: int  # its line in the CSV, from 1
    values: dict[str, str]  # value and each alternative's column, as written ("" for a blank cell)
    note: str
    used_by: list[int]  # the terms that read it


@dataclass
class ModelView:
    file: str  # the spec, relative to the project when it is the project's own
    path: str  # its whole path
    key: str | None  # utilities or utility; None for a spec with no terms (a probability table)
    terms: list[Term]
    coefficients_file: str | None
    coefficients_path: str | None
    columns: list[str]  # the CSV's value columns: value, then the alternatives
    rows: list[Row]
    related: list[str]  # other specs this one reads, beside it: its sample spec and logsum specs, a group's members'
    problem: str | None = None  # why the spec could not be read
    alternatives: list[str] = field(default_factory=list)
    alternatives_from: str | None = None  # the table the alternatives are rows of
    parts: list[Part] = field(default_factory=list)  # the spec's other entries
    nests: dict | None = None  # {name, children} from the root
    names: dict = field(default_factory=dict)  # what the names in the terms and parts mean, by a token's ref
    roles: dict[str, str] = field(default_factory=dict)  # the related ones -> the setting that names each
    borrowed: list[str] = field(default_factory=list)  # the related ones that read this one's prepared columns
    off: list[OffTerm] = field(default_factory=list)  # the terms that are switched off
    raw: dict = field(default_factory=dict, repr=False)  # the spec as YAML reads it; not sent

    def explain(self, names: Names) -> None:
        """Say what each name in the terms and parts means, and in what that names, until nothing new turns up."""
        for term in [*self.terms, *self.off]:
            for t in term.tokens:
                t.ref = names.ask(t)
        for part in self.parts:
            names.ask_all(part)

    def to_json(self) -> dict:
        return asdict(replace(self, raw={}))


def _roles(raw: dict) -> dict[str, str]:
    """The other specs this one names -> the key it names each under: member_model, sample, a logsum's name."""
    out: dict[str, str] = {}
    for key, value in raw.items():
        if isinstance(value, str) and value.endswith(".yaml"):
            out.setdefault(value, str(key))
        for name, inner in value.items() if isinstance(value, dict) else ():
            if isinstance(inner, str) and inner.endswith(".yaml"):
                out.setdefault(inner, str(key) if name in ("spec", "member_model") else str(name))
    return out


def tokens(text: str) -> list[Token]:
    """The term split into the tokens the page colours."""
    out: list[Token] = []
    for m in _TOKEN.finditer(text):
        kind, value = m.lastgroup or "op", m.group()
        if kind == "ref":
            head, _, rest = value.partition(".")
            if head == PARAM:
                out.append(Token("coefficient", value, rest.split(".")[0]))
            elif head == CONSTANT:
                out.append(Token("constant", value, rest))
            else:
                out.append(Token("data", value))
            continue
        if kind == "name":
            if value in KEYWORDS:
                kind = "keyword"
            elif text[m.end() :].lstrip().startswith("("):  # skim(...) in a prepare: formula is one too
                kind = "function"
        out.append(Token(kind, value))
    return out


def _term_spans(text: str, key: str, count: int) -> list[tuple[int, int]]:
    """(first, last) line of each item of `key`'s list: from its line to the line before the next item or the
    next key, less trailing blank and comment lines."""
    lines = key_lines(text)
    file_lines = text.splitlines()
    tops = sorted(v for k, v in lines.items() if len(k) == 1)
    starts = [lines[(key, i)] for i in range(count)]
    spans = []
    for i, first in enumerate(starts):
        if i + 1 < count:
            last = starts[i + 1] - 1
        else:
            later = [t for t in tops if t > first]
            last = (later[0] - 1) if later else len(file_lines)
        while last > first and (not file_lines[last - 1].strip() or file_lines[last - 1].lstrip().startswith("#")):
            last -= 1
        spans.append((first, last))
    return spans


class OffItem(NamedTuple):
    """An item of a list of terms that is commented out."""

    lines: tuple[int, int]  # first and last line in the file, from 1
    written: list[str]  # its lines without the #, from its dash on
    text: str


_DASH = re.compile(r"\s*#\s*(?=-\s)")  # what stands before the dash of an item that is a comment


def off_items(text: str, key: str, spans: list[tuple[int, int]], raw: dict) -> list[OffItem]:
    """The terms of `key`'s list that are switched off: `# - p.x * (a == 1)  # why`, on one line or on several, between
    its other terms (`spans`) or below them. A comment is one when it reads as a term once its # goes (`is_term`)."""
    lines = text.splitlines()
    at = {k[0]: v for k, v in key_lines(text).items() if len(k) == 1}
    end = min((v for v in at.values() if v > at[key]), default=len(lines) + 1)  # the line of the next key
    inside = {n for first, last in spans for n in range(first, last + 1)}
    out: list[OffItem] = []
    n = at[key]
    while (n := n + 1) < end:
        head = None if n in inside else _DASH.match(lines[n - 1])
        if head is None:
            continue
        dash, last = head.end(), n
        while last + 1 < end and last + 1 not in inside and re.fullmatch(r"\s*#\s*", lines[last][: dash + 1]):
            last += 1  # a comment too, whose text begins deeper than the dash
        for until in (last, n):  # what follows may be a sentence about it
            written = [s[dash:] + "\n" for s in lines[n - 1 : until]]
            while not written[-1].strip():
                written.pop()
            words = _item_of(written)
            if words is not None and is_term(words, raw):
                n += len(written) - 1
                out.append(OffItem((n - len(written) + 1, n), written, words))
                break
    return out


def _item_of(written: list[str]) -> str | None:
    """The text of the one item that these lines are, or None when they are something else."""
    try:
        got = load_yaml("".join(written))
    except yaml.YAMLError:
        return None
    return one_line(got[0]) if isinstance(got, list) and len(got) == 1 and isinstance(got[0], str) else None


def is_term(words: str, raw: dict) -> bool:
    """Whether this can be nothing but a term: a formula that reads a coefficient or a column (`p.x`, `od.TIME`) or an
    attribute of the spec, and not a word or two that a person wrote."""
    try:
        tree = ast.parse(words, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    known = raw.get("attributes") or {}
    return any(isinstance(x, ast.Attribute) or isinstance(x, ast.Name) and x.id in known for x in ast.walk(tree))


def item_comment(lines: list[str], value: object) -> str:
    """The comment at the end of a list item's text (`- text  # why`, or on the `>-` line of a block), with the
    space before it; "" when there is none."""
    block = re.match(r"\s*-\s+[>|][-+0-9]*(\s+#.*)", lines[0])
    if block:
        return block.group(1).rstrip()
    for m in re.finditer(r"\s+#", lines[-1]):
        try:
            if load_yaml("".join(lines[:-1]) + lines[-1][: m.start()]) == [value]:
                return lines[-1][m.start() :].rstrip()
        except yaml.YAMLError:
            continue
    return ""


def read_rows(path: Path) -> tuple[list[str], list[Row]]:
    """The CSV's value columns (value, then alternatives) and its rows as written."""
    return rows_in(plain(read(path)))


def rows_in(text: str) -> tuple[list[str], list[Row]]:
    """The same of a CSV's text."""
    lines = csv_lines(text)
    top = header_at(lines) + 1
    header = next(csv.reader(lines[top - 1 : top]), [])
    columns = [c for c in header if c not in ("name", "index", NOTE)]
    rows = []
    for n, line in enumerate(lines[top:], start=top + 1):
        cells = next(csv.reader([line]))
        if not cells or not any(c.strip() for c in cells) or cells[0].lstrip().startswith("#"):
            continue  # a blank line or a comment
        got = dict(zip(header, cells))
        name, index = got.get("name", ""), got.get("index", "")
        rows.append(
            Row(
                key=f"{name}/{index}" if index else name,
                name=name,
                index=index,
                line=n,
                values={c: got.get(c, "") for c in columns},
                note=got.get(NOTE, ""),
                used_by=[],
            )
        )
    return columns, rows


def _term(i: int, item: object, lines: tuple[int, int], written: list[str]) -> Term:
    """An item of the list, which is written in these lines, as a term."""
    words = one_line(item)
    toks = tokens(words)
    coefs = list(dict.fromkeys(t.name for t in toks if t.kind == "coefficient" and t.name))
    why = item_comment(written, item) if any("#" in s for s in written) else ""
    return Term(i, words, lines, toks, coefs, comment=why.strip().lstrip("# "))


def read_model(spec: Path, find_coefficients, shown: str, rows_of: Callable = read_rows) -> ModelView:
    """The spec at `spec` for the editor. find_coefficients(file name) gives the CSV that it names (the nearest folder of
    the package that has it), or None. rows_of(path): the columns and rows of that CSV as a run reads them."""
    try:
        text = plain(read(spec))
        raw = load_yaml(text) or {}
    except (OSError, yaml.YAMLError) as exc:
        return ModelView(shown, str(spec), None, [], None, None, [], [], [], problem=str(exc))
    if not isinstance(raw, dict):
        return ModelView(shown, str(spec), None, [], None, None, [], [], [], problem="the spec is not a mapping")
    raw = with_names(raw, spec)
    key = next((k for k in TERM_KEYS if isinstance(raw.get(k), list)), None)
    terms: list[Term] = []
    off: list[OffTerm] = []
    if key is not None:
        items = raw[key]
        file_lines = text.splitlines(keepends=True)
        spans = _term_spans(text, key, len(items))
        terms = [_term(i, x, at, file_lines[at[0] - 1 : at[1]]) for i, (x, at) in enumerate(zip(items, spans))]
        for i, x in enumerate(off_items(text, key, spans, raw)):
            it = _term(i, load_yaml("".join(x.written))[0], x.lines, x.written)
            off.append(OffTerm(**vars(it), after=sum(last < x.lines[0] for _, last in spans) - 1))
    # a sample or logsum spec computes utilities for this one's choosers; the others are models a kind reads (cdap's)
    related, others = [], [v for v in raw.values() if isinstance(v, str) and v.endswith(".yaml")]
    if isinstance(raw.get("group_option"), dict) and isinstance(raw["group_option"].get("member_model"), str):
        others.append(raw["group_option"]["member_model"])
    sample = raw.get("sample")
    if isinstance(sample, dict) and isinstance(sample.get("spec"), str):
        related.append(sample["spec"])
    if isinstance(raw.get("logsums"), dict):
        related += [v for v in raw["logsums"].values() if isinstance(v, str)]
    if isinstance(raw.get("logsum_via"), str):
        related.append(raw["logsum_via"])
    columns: list[str] = []
    rows: list[Row] = []
    csv_name = raw.get("coefficients") if isinstance(raw.get("coefficients"), str) else None
    csv_path = find_coefficients(csv_name) if csv_name else None
    if csv_path is not None:
        columns, rows = rows_of(csv_path)
    by_name: dict[str, list[Row]] = {}
    for row in rows:
        by_name.setdefault(row.name, []).append(row)
    for term in terms:
        for name in term.coefficients:
            if name not in by_name:
                term.missing.append(name)
            for row in by_name.get(name, ()):
                row.used_by.append(term.index)
    return ModelView(
        file=shown,
        path=str(spec),
        key=key,
        terms=terms,
        coefficients_file=csv_name,
        coefficients_path=None if csv_path is None else str(csv_path),
        columns=columns,
        rows=rows,
        related=list(dict.fromkeys([*related, *others])),
        roles=_roles(raw),
        borrowed=list(dict.fromkeys(related)),
        alternatives=alternatives_of(raw),
        alternatives_from=raw["alternatives_from"] if isinstance(raw.get("alternatives_from"), str) else None,
        parts=read_parts(text, raw, key, tokens),
        nests=nest_tree(raw),
        off=off,
        raw=raw,
    )
