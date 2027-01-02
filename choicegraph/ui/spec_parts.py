"""The rest of a spec, beside its terms: attributes, availability, nests, prepare: and settings, each entry with its
line, and what every name in them and in the terms means.

`read_parts` gives the entries as written. `Names` answers "what is this?" for a name in an expression: an
attribute's definitions (one per alternative, if they differ), a constant's value, a column's place in the tables
(the step that writes it, its formula in entities.yaml, what its codes mean), or where a level of service value
runs from and to. The page shows the answer under the line the name was clicked in; nothing here writes a file.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

import yaml

from .._yaml import compose
from ..core.tables.table_formulas import AGGREGATES
from ..core.world.links import relations_of
from ..errors import SpecError
from ..spec import ROOT
from ..spec_expressions import ALT, LEGS, SKIM_NS, one_line

if TYPE_CHECKING:
    from ..core.packages.columns import ColumnDecl
    from ..core.packages.declarations import Declarations
    from .spec_reader import Token

ATTRIBUTES, AVAILABILITY, PREPARE, NESTS = "attributes", "availability", "prepare", "nests"
SETTINGS = "settings"  # every other key of the spec
FORMULAS = frozenset({"filter", "keys", "od", "shadow_pricing", "sequence", "logsum_inputs", "group_option"})
SINGLE = ("filter", "available", "od", "keys")  # those whose entries are a formula each
_FOR = re.compile(r"for\s+(\w+)\s+in\s+(\w+)")
_TYPES = {"int": "whole number", "float": "number", "bool": "yes or no", "str": "text"}
_TIMETABLE = frozenset({"tt.fits", "tt.ends_at_start", "tt.begins_at_end"})  # its values that are a yes or no


@dataclass
class Part:
    """One entry of the spec outside its terms, as written."""

    index: int
    section: str  # attributes, availability, prepare or settings
    name: str  # ivt; for a setting its keys: od.orig
    under: str  # the entry it sits in: an alternative, `for alt in transit`; "" when it holds for all
    text: str
    line: int
    alternatives: list[str]  # the alternatives it holds for, when it sits under some
    tokens: list["Token"] = field(default_factory=list)
    comment: str = ""  # what a comment at its end says


@dataclass
class Meaning:
    """What a name stands for."""

    label: str
    kind: str
    says: str = ""
    parts: list[int] = field(default_factory=list)  # the entries of this spec that define it
    value: Any = None  # a constant's number or table; what a column's codes mean
    formula: list["Token"] = field(default_factory=list)  # a column's formula in entities.yaml
    steps: list[str] = field(default_factory=list)  # the steps that write the column, by id
    rows: list[str] = field(default_factory=list)  # for a column no step writes by name, those that make its rows
    file: str | None = None  # the spec behind a logsum, as this step lists it
    column: tuple[str, str] | None = None  # the table and column it is
    nowhere: bool = False  # no file of the project has it
    word: str = ""  # how it shows in a formula, in a word or two
    whose: str = ""  # whose data it is: a table, or what formula_names.py calls the rest
    codes: dict[str, str] = field(default_factory=dict)  # what its values mean, as a formula writes them


def covers(under: str, alternatives: list[str], sets: dict[str, list[str]]) -> list[str]:
    """The alternatives an entry holds for: one, or a set's for `for alt in set`."""
    loop = _FOR.fullmatch(under.strip())
    if loop:
        return sets.get(loop.group(2), [])
    return [under] if under in alternatives else []


def sets_of(raw: dict) -> dict[str, list[str]]:
    sets = raw.get("sets")
    return (
        {str(k): [str(m) for m in v] for k, v in sets.items() if isinstance(v, list)} if isinstance(sets, dict) else {}
    )


def alternatives_of(raw: dict) -> list[str]:
    alts = raw.get("alternatives")
    return [str(a) for a in alts] if isinstance(alts, list) else []


def choosers(raw: dict) -> str | None:
    """The table whose rows choose: unit:, or chooser: with its filter in a choice among entities."""
    said = raw.get("unit") or raw.get("chooser")
    return str(said).split()[0] if said else None


def read_parts(text: str, raw: dict, terms_key: str | None, tokens: Callable[[str], list["Token"]]) -> list[Part]:
    """Every entry of the spec but its terms and its nests, in the order of the file."""
    from .step_edits import _comments  # here, as it reads specs too

    root = compose(text)
    if not isinstance(root, yaml.MappingNode):
        return []
    alternatives, sets = alternatives_of(raw), sets_of(raw)
    comments, lines = _comments(text) if "#" in text else {}, text.splitlines()
    out: list[Part] = []

    def said(line: int, node: yaml.Node) -> str:
        """The comment after an entry: at the end of its one line, or on the first line of a block."""
        block = re.search(r":\s+[>|][-+0-9]*\s+#(.*)", lines[line - 1])
        last = comments.get(line - 1) if node.end_mark.line == line - 1 else None
        return (block[1] if block else last[1] if last else "").strip().lstrip("# ")

    def add(section: str, name: str, under: str, node: yaml.Node, line: int, expression: bool) -> None:
        words = _written(text, node)
        toks = tokens(words) if expression else []
        why = said(line, node) if expression else ""
        out.append(Part(len(out), section, name, under, words, line, covers(under, alternatives, sets), toks, why))

    for key, node in root.value:
        top, line = str(key.value), key.start_mark.line + 1
        if top in (terms_key, NESTS):
            continue
        if top in (ATTRIBUTES, AVAILABILITY) and isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                name, at = str(k.value), k.start_mark.line + 1
                if top == AVAILABILITY:
                    add(top, "", name, v, at, True)
                elif isinstance(v, yaml.MappingNode):
                    for k2, v2 in v.value:
                        add(top, str(k2.value), name, v2, k2.start_mark.line + 1, True)
                else:
                    add(top, name, "", v, at, True)
        elif top == AVAILABILITY:  # one condition for every alternative
            add(top, "", "", node, line, True)
        elif top == PREPARE and isinstance(node, yaml.MappingNode):
            for k, v in node.value:
                if k.value == "derived" and isinstance(v, yaml.MappingNode):
                    for k2, v2 in v.value:
                        add(top, str(k2.value), "", v2, k2.start_mark.line + 1, True)
                else:
                    add(top, f"{k.value}:", "", v, k.start_mark.line + 1, False)
        elif top != "with":  # the step's own settings, which the page shows and edits above the model
            for name, v, at in _leaves(node, top, line):
                add(SETTINGS, name, "", v, at, top in FORMULAS)
    return out


def _leaves(node: yaml.Node, name: str, line: int) -> Iterator[tuple[str, yaml.Node, int]]:
    """The entries under a key: a mapping or list written over several lines gives one for each item."""
    if isinstance(node, yaml.MappingNode) and (not node.flow_style or name.split(".")[0] in SINGLE):
        for k, v in node.value:
            yield from _leaves(v, f"{name}.{k.value}", k.start_mark.line + 1)
    elif isinstance(node, yaml.SequenceNode) and not node.flow_style:
        if all(isinstance(v, yaml.ScalarNode) for v in node.value):
            yield name, node, line
            return
        for i, v in enumerate(node.value):
            yield from _leaves(v, f"{name}[{i + 1}]", v.start_mark.line + 1)
    else:
        yield name, node, line


def _written(text: str, node: yaml.Node) -> str:
    if isinstance(node, yaml.ScalarNode):
        return one_line(node.value)
    if isinstance(node, yaml.SequenceNode) and not node.flow_style:
        return ", ".join(str(v.value) for v in node.value)
    return one_line(text[node.start_mark.index : node.end_mark.index])


def nest_tree(raw: dict) -> dict | None:
    """The nests as a tree of {name, children}, from the root; an alternative has no children. None: no nests."""
    nests = raw.get(NESTS)
    if not isinstance(nests, dict) or not nests:
        return None
    sets = sets_of(raw)
    members = {
        str(k): sets.get(v, []) if isinstance(v, str) else [str(m) for m in v] if isinstance(v, list) else []
        for k, v in nests.items()
    }
    top = members.pop(ROOT, None)
    if top is None:
        inside = {m for ms in members.values() for m in ms}
        top = [n for n in [*members, *alternatives_of(raw)] if n not in inside]

    def grow(name: str, above: tuple[str, ...]) -> dict:
        if name in above:  # a nest inside itself: check says so
            return {"name": name, "children": []}
        # a nest may have the name of the set it holds, as `auto: auto`
        return {"name": name, "children": [grow(m, (*above, name)) for m in members.get(name, [])]}

    return {"name": ROOT, "children": [grow(m, ()) for m in top]}


def given_by(own: dict, file: str) -> dict[str, str]:
    """The columns a step's own spec gives the sample or logsum spec in `file`: its prepare: formulas, and the
    values under logsum_inputs: for that logsum."""
    prepare, inputs, logsums = own.get(PREPARE), own.get("logsum_inputs"), own.get("logsums")
    out = dict(prepare.get("derived") or {}) if isinstance(prepare, dict) else {}
    if isinstance(inputs, dict) and isinstance(logsums, dict):
        for name, spec in logsums.items():
            if spec == file and isinstance(inputs.get(name), dict):
                out.update(inputs[name])
    return {str(k): one_line(v) for k, v in out.items()}


class Names:
    """What the names in one step's spec mean. `ask` answers for a token and keeps the answer in `found`."""

    def __init__(
        self,
        raw: dict,
        parts: list[Part],
        tokens: Callable[[str], list["Token"]],
        declared: "Declarations",
        constants: dict[str, Any],
        origins: dict[str, str],
        written: dict[str, list[str]],
        chooser: str | None,
        given: dict[str, str] | None,
    ) -> None:
        """written: `table.column`, or `table rows` -> the steps before this one that write it. chooser: the choosers' table.
        given: for a sample or logsum spec, the columns the step's own spec makes for it (`given_by`), and its own
        prepare: is not used."""
        self.raw, self.parts, self.tokens = raw, parts, tokens
        self.declared, self.constants, self.origins, self.written = declared, constants, origins, written
        self.chooser, self.given = chooser, given
        self.home = choosers(raw) or chooser  # whose columns this spec's own prepare: reads
        carry = raw["sequence"].get("carry") if isinstance(raw.get("sequence"), dict) else None
        self.previous = {f"{c}_previous" for c in carry} if isinstance(carry, list) else set()
        self.found: dict[str, Meaning] = {}
        self._relations: dict[str, dict[str, tuple[str, str]]] = {}
        self._at: dict[tuple[str, str], list[int]] = {}
        for p in parts:
            self._at.setdefault((p.section, p.name), []).append(p.index)
        adds = raw.get(PREPARE, {}).get("adds") if isinstance(raw.get(PREPARE), dict) else None
        self.adds = {str(a) for a in adds} if isinstance(adds, list) else set()

    def ask(self, token: "Token", part: Part | None = None) -> str | None:
        """The key in `found` of what the token means, or None for one that explains itself."""
        if token.kind == "constant" and token.name:
            return self._keep(token.text, lambda: self._constant(token.name or ""))
        inside = part is not None and part.section == PREPARE  # its names are the choosers' own columns
        if token.kind == "name":
            return self._bare(token.text, part, inside)
        if token.kind != "data":
            return None
        head, *rest = token.text.split(".")
        if head == "chooser":
            return self._column(token.text, rest, None)
        if inside:
            return self._column(token.text, [head, *rest], part)
        leg, each, _ = head.partition("[")
        if leg in SKIM_NS:  # od[alt].TOTIVT: what each alternative reads there
            return self._keep(token.text, lambda: self._leg(leg, token.text, None if each else rest[0]))
        if head in ("orig", "dest", "via"):
            return self._keep(token.text, lambda: self._zone(head, token.text, rest))
        if head == "logsum":
            return self._keep(token.text, lambda: self._logsum(rest[0]))
        if head == ALT:
            table = self.raw.get("alternatives_from")
            says = (
                f"A column of the alternatives table, {table}."
                if isinstance(table, str)
                else "A number of the alternative."
            )
            return self._keep(token.text, lambda: Meaning(token.text, "alternative's column", says))
        if head == "tt":
            says = "How the alternative meets the time the chooser has left in the day."
            return self._keep(token.text, lambda: Meaning(token.text, "timetable", says))
        return self._column(token.text, [head, *rest], None)

    def ask_all(self, part: Part) -> None:
        """What each token of an entry means. In a count or a sum of other rows, count(members, age >= 18), a name is a column
        of those rows. In od:, a word without a dot is no name of the data: it is the value for every chooser."""
        if part.section == SETTINGS and part.name.startswith("od.") and "." not in part.text:
            for t in part.tokens:
                t.ref = self._fixed(part.name, part.text.strip("'\""))
            return
        inside = self.counted(part.tokens, self.home) if part.section == PREPARE else {}
        for i, t in enumerate(part.tokens):
            t.ref = self._of_rows(t, *inside[i]) if i in inside else self.ask(t, part)

    def _fixed(self, setting: str, value: str) -> str:
        if value == ALT:
            says = "Each of the zones to choose from."
        elif setting.endswith("period"):
            says = "The same time of day for everyone, not looked up in the data."
        else:
            says = "The same zone for everyone, not looked up in the data."
        key = f"{value} (fixed)"  # no column has such a name
        return self._keep(key, lambda: Meaning(value, "fixed", says))

    def counted(self, tokens: list["Token"], table: str | None) -> dict[int, tuple[str, str]]:
        """Of the names inside counts and sums of other rows, in a formula on `table`: the place of each -> (what the formula
        calls the rows, their table)."""
        out: dict[int, tuple[str, str]] = {}
        rows, depth, opens = None, 0, False  # depth: how many brackets of the count are open
        for i, t in enumerate(tokens):
            if t.text == "(" and (opens or depth):
                depth, opens = depth + 1, False
            elif t.text == ")" and depth:
                depth -= 1
            elif not depth:
                rows, opens = None, t.kind == "function" and t.text in AGGREGATES
            elif t.kind in ("name", "data"):
                if rows is None:
                    try:
                        rows = (t.text, self.declared.rows_of(str(table), t.text)[1])
                    except SpecError:  # check says so
                        depth = 0
                        continue
                out[i] = rows
        return out

    def _of_rows(self, token: "Token", rows: str, table: str) -> str:
        """A name in a count or a sum: the rows, or a column of theirs."""
        if token.text == rows:
            says = f"The rows of {table} that belong to each row of {self.home}."
            return self._keep(f"{rows} (rows)", lambda: Meaning(rows, "linked rows", says))
        label = f"{rows}.{token.text}"
        return self._keep(label, lambda: self.column_at(label, table, token.text.split("."), ""))

    def json(self) -> dict:
        return {k: asdict(v) for k, v in self.found.items()}

    def sources(self, key: str, formula: str) -> tuple[list[str], list[str]]:
        """Where a prepared column's value comes from: (the steps that write what its formula reads, by id; the
        columns of the inputs it reads). A column that is itself a formula is followed to what that reads."""
        steps: dict[str, None] = {}
        inputs: dict[str, None] = {}

        def follow(formula: str, table: str | None, made: set[str], depth: int) -> None:
            tokens = self.tokens(formula)
            counted = self.counted(tokens, table)
            for i, t in enumerate(tokens):
                if t.kind not in ("name", "data") or depth > 5:
                    continue
                path = [n for n in t.text.split(".") if n != "chooser"]
                if i in counted:  # a column of the rows that it counts, or the rows
                    rows, of = counted[i]
                    if t.text == rows:
                        steps.update(dict.fromkeys(self.written.get(f"{of} rows", [])))
                    else:
                        follow(t.text, of, made, depth + 1)
                    continue
                mine = self._at.get((PREPARE, path[0])) if len(path) == 1 and path[0] not in made else None
                if mine and depth == 0:
                    follow(self.parts[mine[0]].text, table, {*made, path[0]}, depth)
                    continue
                found = self.column_at(t.text, table, path, "")
                if found.formula and found.column:
                    follow("".join(f.text for f in found.formula), found.column[0], made, depth + 1)
                steps.update(dict.fromkeys(found.steps or found.rows))
                if found.column and not (found.steps or found.rows or found.formula):
                    inputs[".".join(found.column)] = None

        follow(formula, self.home, {key}, 0)
        return list(steps), list(inputs)

    def standard(self, key: str) -> str:
        """What the choosers' own column of this name is, when that is a column of another table: tour.tour_type."""
        found = self.column_at(key, self.home, [key], "")
        formula = "".join(t.text for t in found.formula)
        return formula if re.fullmatch(r"\w+\.\w+", formula) else key

    def about(self, text: str, part: Part | None = None) -> Meaning | None:
        """What a name means, without listing it among those the page shows."""
        kept = dict(self.found)
        try:
            key = next((self.ask(t, part) for t in self.tokens(text)), None)
            return self.found.get(key) if key else None
        finally:
            self.found = kept

    def codes(self, key: str) -> dict[str, str]:
        """What the values of a key of the coefficients, or of a column (`chooser.ptype`), mean where the project
        declares it: `codes:` of the column it comes from."""
        keys = self.raw.get("keys")
        said = keys.get(key) if isinstance(keys, dict) else None
        source = said.get("from") if isinstance(said, dict) else said
        found, part = self.about(str(source or key)), None
        for _ in range(5):  # a prepared column that is another column by a new name
            if found is None or found.value is not None or len(found.parts) != 1 or found.kind == "key":
                break
            part = self.parts[found.parts[0]]
            if not re.fullmatch(r"[\w.]+", part.text):
                break
            found = self.about(part.text, part if part.section == PREPARE else None)
        value = found.value if found is not None and found.column else None
        return {k: str(v) for k, v in value.items()} if isinstance(value, dict) else {}

    def member_codes(self, member: str, column: str) -> dict[str, str]:
        """The same for a column of a group's members, whose table is the one with the key `member`."""
        table = next((n for n, e in self.declared.entities.items() if e.key == member), None)
        attr = self.declared.entities[table].attrs.get(column) if table else None
        return {str(k): str(v) for k, v in ((attr.codes if attr else None) or {}).items()}

    def yes_no(self, node: ast.AST, where: "Part | str | None" = None, depth: int = 0) -> bool:
        """Whether an expression is 1 or 0 (yes or no) and nothing else, following the names in it. where: the entry
        of prepare: it is in, or the table whose formula it is; None for the spec's terms and attributes."""
        if isinstance(node, (ast.Compare, ast.BoolOp)):
            return True
        if isinstance(node, ast.Constant):
            return node.value in (0, 1)
        if isinstance(node, ast.UnaryOp):
            return isinstance(node.op, ast.Not)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mult):
                return self.yes_no(node.left, where, depth) and self.yes_no(node.right, where, depth)
            some = _sum(node)
            return len(some) > 1 and _one_at_most(some) and all(self.yes_no(n, where, depth) for n in some)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "where":
            return len(node.args) == 3 and all(self.yes_no(n, where, depth) for n in node.args[1:])
        if not isinstance(node, (ast.Name, ast.Attribute)) or depth > 6:
            return False
        text = ast.unparse(node)
        if text in _TIMETABLE:
            return True
        if not re.fullmatch(r"[\w.]+", text):  # od[alt].ivt
            return False
        if isinstance(where, str):
            found = self.column_at(text, where, [n for n in text.split(".") if n != "chooser"], "")
        else:
            asked = self.about(text, where)
            if asked is None or asked.kind not in ("attribute", "column", "column made for this step"):
                return False
            found = asked
        if found.column is not None:
            declared = self.declared.entities[found.column[0]].attrs.get(found.column[1])
            if declared is not None:
                only = set(declared.codes) if declared.codes else {declared.min, declared.max}
                if declared.type == "bool" or declared.type == "int" and only <= {0, 1}:
                    return True
        made = [self.parts[i] for i in found.parts if self.parts[i].section == PREPARE]
        if any(p.text.strip() in ("0", "1") for p in made):  # `occup: 1` holds the place of a value the step fills in
            return False
        inside: list[tuple[str, Part | str | None]] = [
            (p.text, p if p.section == PREPARE else None) for p in (self.parts[i] for i in found.parts)
        ]
        if found.formula:
            inside.append(
                ("".join(t.text for t in found.formula), found.column[0] if found.column else self.home or "")
            )
        try:
            return bool(inside) and all(
                self.yes_no(ast.parse(said.strip(), mode="eval").body, at, depth + 1) for said, at in inside
            )
        except (SyntaxError, RecursionError):
            return False

    def _keep(self, key: str, make: Callable[[], Meaning]) -> str:
        if key not in self.found:
            self.found[key] = make()
        return key

    def _bare(self, name: str, part: Part | None, inside: bool) -> str | None:
        if inside:
            return self._column(f"chooser.{name}", [name], part)
        at = self._at.get((ATTRIBUTES, name))
        if at:
            return self._keep(name, lambda: self._attribute(name, at))
        key = [p.index for p in self.parts if p.section == SETTINGS and _under(p.name, f"keys.{name}")]
        if not key and isinstance(self.raw.get("keys"), dict) and name in self.raw["keys"]:
            key = [p.index for p in self.parts if p.section == SETTINGS and p.name == "keys"]  # on one line
        if key:
            says = "A key: it picks the coefficient's row for the chooser."
            return self._keep(name, lambda: Meaning(name, "key", says, key))
        return None

    def _attribute(self, name: str, at: list[int]) -> Meaning:
        for_all = any(not self.parts[i].under for i in at)
        has = {a for i in at for a in self.parts[i].alternatives}
        without = [a for a in alternatives_of(self.raw) if a not in has]
        if for_all:
            says = "The same for every alternative." if not has else "Some alternatives have their own."
        else:
            says = "Differs by alternative." + (f" 0 for {', '.join(without)}." if without else "")
        return Meaning(name, "attribute", says, at)

    def _constant(self, name: str) -> Meaning:
        name = name.split(".")[0]
        if name not in self.constants:
            return Meaning(f"c.{name}", "constant", "constants.yaml has no such name.", nowhere=True)
        return Meaning(
            f"c.{name}", "constant", f"From {self.origins.get(name, 'constants.yaml')}.", value=self.constants[name]
        )

    def _leg(self, leg: str, label: str, skim: str | None) -> Meaning:
        start, end, period = LEGS[leg]
        od = self.raw.get("od") if isinstance(self.raw.get("od"), dict) else {}
        assert isinstance(od, dict)

        def place(role: str) -> str:
            if role == "dest" and role not in od and self.raw.get("alternatives_from"):
                return "each zone"
            return str(od.get(role, role))

        when = od.get(period, od.get("period"))
        what = f"Level of service {skim}" if skim else "Level of service, by alternative"
        says = f"{what}, from {place(start)} to {place(end)}" + (f", in period {when}." if when is not None else ".")
        sets = [] if skim else [p.index for p in self.parts if _under(p.name, "skim_sets")]
        return Meaning(label, "level of service", says, sets)

    def _zone(self, role: str, label: str, rest: list[str]) -> Meaning:
        od = self.raw.get("od") if isinstance(self.raw.get("od"), dict) else {}
        assert isinstance(od, dict)
        at = od.get(role)
        says = f"Of the zone {at}." if at else "Of each zone the chooser may pick." if role == "dest" else ""
        return self.column_at(label, "zones" if "zones" in self.declared.entities else None, rest, says)

    def _logsum(self, name: str) -> Meaning:
        files = self.raw.get("logsums")
        file = files.get(name) if isinstance(files, dict) else None
        inputs = [p.index for p in self.parts if _under(p.name, f"logsum_inputs.{name}") or p.name == "logsum_inputs"]
        return Meaning(f"logsum.{name}", "logsum", f"The logsum of {name}, for this alternative.", inputs, file=file)

    def _column(self, label: str, path: list[str], part: Part | None) -> str:
        """chooser.x, a relation's column (hh.cars), or a name in a prepare: formula (`part`), which may be another
        name of prepare:."""
        name = path[0]
        table = self.chooser if part is None else self.home
        if len(path) == 1 and name in self.previous:
            says = f"The {name.removesuffix('_previous')} this chooser's round before chose (sequence: carry)."
            return self._keep(label, lambda: Meaning(label, "column made for this step", says))
        if part is None and self.given is not None:  # a sample or logsum spec reads the step's columns
            if len(path) == 1 and name in self.given:
                formula = self.tokens(self.given[name])
                says = "The step's own spec makes it for this one:"
                return self._keep(label, lambda: Meaning(label, "column made for this step", says, formula=formula))
            return self._keep(label, lambda: self.column_at(label, table, path, ""))
        if len(path) == 1 and part is not None and part.name == name:  # `origin: origin` reads the table's own
            return self._keep(f"{label} (table)", lambda: self.column_at(label, table, path, ""))
        if len(path) == 1 and (PREPARE, name) in self._at:
            at = self._at[PREPARE, name]
            return self._keep(label, lambda: Meaning(label, "column made for this step", "", at))
        if len(path) == 1 and name in self.adds:
            at = self._at.get((PREPARE, "python:"), [])
            return self._keep(label, lambda: Meaning(label, "column made for this step", "Made by python code.", at))
        return self._keep(label, lambda: self.column_at(label, table, path, ""))

    def column_at(self, label: str, table: str | None, path: list[str], says: str) -> Meaning:
        *links, column = path
        for step in links:
            table = self._follow(table, step)
        entity = self.declared.entities.get(table) if table else None
        if entity is None or table is None:
            full = ".".join(path)
            if full in self.declared.measures:
                return Meaning(
                    label, "measure", "A value one package makes for others.", steps=self.written.get(full, [])
                )
            return Meaning(label, "column", says or "Nothing the project declares has this name.", nowhere=not says)
        full = f"{table}.{column}"
        formula = entity.derived.get(column)
        steps = self.written.get(full, [])
        known = [f"Column {column} of {table}." if column in entity.columns or formula or steps else ""]
        nowhere = not known[0] and full not in self.declared.links
        if full in self.declared.links:
            known = [f"Link from {table} to {self.declared.links[full].target}."]
        elif formula:
            known = [f"Column {column} of {table}, worked out in entities.yaml:"]
        elif nowhere:
            known = [f"Column {column} of {table}, which no entities.yaml lists."]
        declared = entity.attrs.get(column)
        if declared is not None:
            known.append(_holds(declared))
        return Meaning(
            label,
            "column",
            " ".join(t for t in [says, *known] if t),
            column=(table, column),
            nowhere=nowhere,
            value={str(k): v for k, v in declared.codes.items() if v} or None if declared is not None else None,
            formula=self.tokens(str(formula)) if formula else [],
            steps=steps,
            rows=[] if steps or formula else self.written.get(f"{table} rows", []),
        )

    def _follow(self, table: str | None, step: str) -> str | None:
        """The table that a link's name leads to, or a name that several links stand behind (a tour's household), or a table's
        name in specs (person, hh)."""
        link = self.declared.links.get(f"{table}.{step}")
        if link is not None:
            return link.target
        if table in self.declared.entities and step in (far := self.relations(table)):
            return far[step][0]
        return next((n for n, e in self.declared.entities.items() if step in (e.alias, n)), None)

    def relations(self, table: str) -> dict[str, tuple[str, str]]:
        """What the rows of a table are linked to, as a formula names it -> (the table, the path of links): links.relations_of."""
        if table not in self._relations:
            self._relations[table] = relations_of(self.declared, table)
        return self._relations[table]


def _sum(node: ast.AST) -> list[ast.expr]:
    """The parts of a + b + c."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return [*_sum(node.left), *_sum(node.right)]
    return [node] if isinstance(node, ast.expr) else []


def _one_at_most(some: list[ast.expr]) -> bool:
    """Whether each part asks another value of the same column (`ptype == 1 and ...`), so that one holds at most."""

    def asks(node: ast.expr) -> dict[str, object]:
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            return {**asks(node.left), **asks(node.right)}
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
            return {k: v for n in node.values for k, v in asks(n).items()}
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.Eq):
            value = node.comparators[0]
            return {ast.unparse(node.left): value.value} if isinstance(value, ast.Constant) else {}
        return {}

    asked = [asks(n) for n in some]
    return any(all(c in a for a in asked) and len({a[c] for a in asked}) == len(some) for c in asked[0])


def _under(name: str, key: str) -> bool:
    return name == key or name.startswith((f"{key}.", f"{key}["))


def _holds(c: "ColumnDecl") -> str:
    """A declared column's type, range, unit and description in a few words."""
    words = [w for w in (_TYPES.get(c.type or "", ""), c.range, c.unit) if w]
    said = ", ".join(words)
    return " ".join(t for t in [f"{said[0].upper()}{said[1:]}." if said else "", c.description] if t)
