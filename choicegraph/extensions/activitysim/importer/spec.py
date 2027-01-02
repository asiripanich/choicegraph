"""ActivitySim spec importer: expression CSV + coefficients -> choicegraph format 2.

A coefficient cell is a coefficient name (a parameter p.<name>) or a number
(a fixed term). Cells of -999 or below, or coefficients worth -999 or below,
are ActivitySim's way of saying "unavailable"; they become availability
conditions. With a coefficient template, every coefficient becomes a parameter
indexed by the segment column (p.coef_ivt[chooser.tour_purpose]).

Rows that cannot be converted are listed in the report with the reason, so the
modeller can turn them into derived variables in the data layer.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

import polars as pl

from choicegraph._yaml import Dumper, to_yaml

from . import shared_coefficients
from .coefficients import Coefficients
from .configs import extension_yaml
from .translate_expressions import (
    ImportError_,
    Translator,
    guarded,
    guarded_attributes,
    inlined,
    no_if_blank,
    note_kind,
    parsed,
    says,
)

# The columns that say what a chooser of a tour mode choice is. A logsum has choosers that are no tours or have no hours
OF_A_TOUR = ("is_tour", "has_hours")


@dataclass
class Unavailable:
    """A cell of a spec that is worth -999 or less: a rule of `availability:`, not a term."""

    label: str  # the row's
    alternative: str
    coefficient: str  # the cell: a name or a number
    segments: tuple[str, ...] | None  # where the coefficient is -999; None: in all
    condition: str  # when the alternative is not available


@dataclass
class Imported:
    yaml: dict
    coefficients: pl.DataFrame
    skipped: list = field(default_factory=list)  # (label, expression, reason)
    unavailable: list[Unavailable] = field(default_factory=list)
    rows: int = 0
    header: str = ""  # a comment above the spec: the file it comes from
    labels: list = field(default_factory=list)  # the label of the row each utility term comes from
    remarks: list[tuple[str, str]] = field(default_factory=list)  # (label, what the report says of the row)
    absent: dict[str, Any] = field(default_factory=dict)  # as Preprocessed has it
    files: dict[str, Imported] = field(default_factory=dict)  # merged from several files: what the report says of each
    sources: pl.DataFrame = field(
        default_factory=shared_coefficients.empty
    )  # where each cell of `coefficients` came from (shared_coefficients.py)

    def insert(self, keys: dict, after: str = "") -> None:
        self.yaml = with_keys(self.yaml, keys, after)

    def rename_alternatives(self, new: Mapping[str, str | int]) -> None:
        """Every place that names an alternative says its new name: {old: new}."""
        self.yaml["alternatives"] = [new.get(a, a) for a in self.yaml["alternatives"]]
        if "availability" in self.yaml:
            self.yaml["availability"] = {new.get(a, a): v for a, v in self.yaml["availability"].items()}
        if "nests" in self.yaml:  # NL: the members of a nest are alternatives too
            self.yaml["nests"] = {k: [str(new.get(a, a)) for a in v] for k, v in self.yaml["nests"].items()}
        self.coefficients = self.coefficients.rename({a: str(b) for a, b in new.items()}, strict=False)
        self.sources = shared_coefficients.rename_alts(self.sources, new)


def with_keys(spec: dict, keys: dict, after: str = "") -> dict:
    """The spec with these keys after its od:, or its unit: when it has no od:, or after the key given."""
    after = after or ("od" if "od" in spec else "unit")
    rest = [(key, value) for key, value in spec.items() if key not in keys]
    at = [key for key, _ in rest].index(after) + 1
    return dict([*rest[:at], *keys.items(), *rest[at:]])


def change_strings(node: Any, change: Callable[[str], str]) -> Any:
    """The yaml structure with every string that is a value changed."""
    if isinstance(node, dict):
        return {key: change_strings(value, change) for key, value in node.items()}
    if isinstance(node, list):
        return [change_strings(value, change) for value in node]
    return change(node) if isinstance(node, str) else node


class _Block(str):
    """A long string, which its YAML file has as a | block."""


Dumper.add_representer(
    _Block, lambda dumper, text: dumper.represent_scalar("tag:yaml.org,2002:str", str(text), style="|")
)


def dump_yaml(d: dict) -> str:
    blocks = change_strings(d, lambda text: _Block(text) if len(text) > 100 else text)
    return to_yaml(blocks, allow_unicode=True)


@dataclass
class Preprocessed:
    """A mode choice's preprocessor as attributes of its spec."""

    attributes: dict[str, str] = field(default_factory=dict)  # name -> expression, in the order they are read
    skipped: list[tuple[str, str, str]] = field(default_factory=list)  # (target, expression, reason)
    reach: dict[str, str] = field(default_factory=dict)  # chooser columns they read that a link gives: 'link.column'
    not_tour: dict[str, float] = field(default_factory=dict)  # the number a target is for a chooser that is no tour
    absent: dict[str, Any] = field(default_factory=dict)  # what a column reads as for a chooser that lacks it
    remarks: list[tuple[str, str]] = field(default_factory=list)  # (target, what the report says of the row)


def import_preprocessor(
    rows: list[tuple[str, str]], translator: Translator, skip: Mapping[str, list[str]] | None = None
) -> Preprocessed:
    """The (target, expression) rows of an ActivitySim preprocessor CSV, but for those to skip: a target and the
    expressions of it that the project has already.

    Each target becomes a local name; later rows may use earlier ones. Targets that are
    assigned more than once get the last definition with earlier ones inlined.
    """
    out = Preprocessed(reach=translator.reach, absent=translator.absent)
    trees: dict[str, ast.expr] = {}
    for target, expr in rows:
        if not expr or says(expr, (skip or {}).get(target, ())):
            continue
        if m := re.fullmatch(rf"df\.{re.escape(target)} if _DF_IS_TOUR else (-?[\d.]+)", expr):
            out.not_tour[target] = float(m[1]) if "." in m[1] else int(m[1])  # a person's logsum gives the column so
            expr = f"df.{target}"
        try:
            tree = translator.translate(expr)
        except ImportError_ as exc:
            out.skipped.append((target, expr, str(exc)))
            continue
        if "in df.columns" in expr and (
            isinstance(tree, ast.Constant) or ast.unparse(tree) in translator.flags.values()
        ):
            translator.made[target] = tree  # _DF_IS_TOUR: known, or a condition that the rows after it hold
            continue
        note_kind(translator.kinds, target, tree)
        (translator.zeros.add if translator._only_zero(tree) else translator.zeros.discard)(target)
        out.remarks += [(target, remark) for remark in translator.remarks]
        if target in trees:  # x is given again: the rows so far, and f(x) in x = f(x), read the earlier definition
            old = trees[target]
            tree = inlined(tree, target, old)
            trees = {t: inlined(other, target, old) for t, other in trees.items()}
        if ast.unparse(tree) == f"{translator.default_ns}.{target}":
            continue  # df.ptype -> ptype: the chooser already has the column (a prepare: column of the same name)
        trees.pop(target, None)  # a redefinition moves to its new place
        trees[target] = tree
        translator.made[target] = ast.Name(target, ast.Load())
    out.attributes = {target: ast.unparse(tree) for target, tree in trees.items()}
    return out


def name_cells(sheet: pl.DataFrame, columns: list[str]) -> tuple[pl.DataFrame, dict[str, dict[str, float]]]:
    """A spec whose columns hold the coefficients as numbers (ARC's trip_departure_choice: a column per direction),
    with each row's numbers named after the row, the same name in every column, so the columns merge into one term
    each. Returns the new sheet and each column's named values."""
    label = sheet.columns[0]
    seen: dict[str, int] = {}
    rows: list = []
    values: dict[str, dict[str, float]] = {c: {} for c in columns}
    for r in sheet.iter_rows(named=True):
        if (r.get("Expression") or "").strip():
            base = re.sub(r"\W+", "_", (r.get(label) or "row").strip()).strip("_").lower() or "row"
            seen[base] = seen.get(base, 0) + 1
            name = f"coef_{base}" if seen[base] == 1 else f"coef_{base}_{seen[base]}"
            for c in columns:
                cell = (r.get(c) or "").strip()
                if cell:
                    values[c][name] = float(cell)
                    r[c] = name
        rows.append(r)
    return pl.DataFrame(rows, schema=sheet.schema), values


def import_spec(
    sheet: pl.DataFrame,
    coefs: Coefficients,
    *,
    model: str,
    unit: str,
    constants: dict | None = None,
    names: dict | None = None,
    nests: dict | None = None,
    alternatives: list | None = None,
    alternatives_from: str | None = None,
    od: dict | None = None,
    header: str = "",
    derived: dict | None = None,
    flags: dict | None = None,
    kinds: Mapping[str, str] | None = None,
    members: Callable[[ast.expr], str] | None = None,
    missing: Mapping[str, ast.expr] | None = None,
    blanks: Collection[str] = (),
    chosen: Collection[str] = (),
    also: str = "",
) -> Imported:
    """Import a simple_simulate (alternatives as columns) or interaction spec (one Coefficient column).

    sheet:     the spec's rows (configs.read_table)
    names:     column name -> 'ns.column' (e.g. {'start': 'alt.start', 'size_term': 'dest.size_work'})
    nests:     ActivitySim NESTS block (nested logit)
    kinds, members, missing: what the translator asks of the tables (Translator)
    also:      more text of the spec that reads the attributes `derived`
    blanks:    chooser columns that are a blank for some: a rule that compares one does not hold for them, as in pandas
    chosen:    columns of a yes or no that a model gives its choosers only, and so a no for everyone else

    Each row is one term of `utilities:`. Its cells are one row of the coefficients CSV:
    `value` when every alternative reads the same coefficient, else a column per
    alternative and `p.name[alt]`.
    """
    label_col = "Label" if "Label" in sheet.columns else sheet.columns[0]
    columns = [c for c in sheet.columns if c not in (label_col, "Description", "Expression")]
    one = next((c for c in columns if c.lower() == "coefficient"), None)  # the column of an interaction spec
    column_of = {"alt": one} if one else {a: a for a in alternatives or columns}
    alts = list(column_of)
    derived = {name: ast.unparse(no_if_blank(parsed(text), chosen)) for name, text in (derived or {}).items()}
    blanks = {*blanks, *chosen}
    translator = Translator(
        constants or {},
        names,
        flags=flags,
        coefficients=coefs.expressions(),
        kinds=kinds,
        members=members,
        missing=missing,
        of_alternatives=one is not None,
    )
    translator.made = {name: ast.Name(name, ast.Load()) for name in derived}
    data: list[tuple[str, ast.expr, dict]] = []  # (row label, data, {alternative: (coefficient, factor)})
    unavailable: list[Unavailable] = []
    tables = extension_yaml("entities.yaml")["entities"].values()
    links = {link for table in tables for link in table.get("links", ())}
    of_rules, blank = guarded_attributes(derived, blanks, links)
    skipped = []
    remarks: list[tuple[str, str]] = []
    if any(a.startswith("Unnamed: ") for a in alts):
        remarks.append(("the header", "a column without a name is one more alternative, as it is in ActivitySim"))
    rows = 0
    for r in sheet.iter_rows(named=True):
        label, expr = ((r.get(c) or "").strip() for c in (label_col, "Expression"))
        cells = {a: cell for a, c in column_of.items() if (cell := (r.get(c) or "").strip())}
        if not expr:
            if cells:
                said = "it has a coefficient and an empty Expression, so ActivitySim leaves the row out, and so does the import"
                remarks.append((label, said))
            continue
        rows += 1
        temporary = re.match(r"^(_\w+)\s*@(.*)$", expr, re.S)
        if not (cells or temporary):
            continue  # a row with no coefficient in any column is no term, whatever its expression reads
        try:
            tree = translator.translate(temporary[2] if temporary else expr)
            tree = no_if_blank(tree, chosen, kept=[*translator.missing.values()])
        except ImportError_ as exc:
            skipped.append((label, expr, str(exc)))
            continue
        if isinstance(tree, ast.Constant) and tree.value is False:
            why = ". ".join(translator.remarks) or "it is never true"
            remarks.append((label, f"{why}: the term is 0 for everyone, so it is left out"))
            continue
        remarks += [(label, remark) for remark in translator.remarks]
        if temporary:
            translator.made[temporary[1]] = tree
            continue
        row = {}
        for a, cell in cells.items():
            coef, factor = _cell(cell)
            if isinstance(coef, str) and coef not in coefs:
                raise ImportError_(f"{model}: coefficient {coef!r} not in the coefficients file")
            where = coefs.unavailable(coef)
            if where != ():
                condition = tree if where is None else ast.BoolOp(ast.And(), [tree, coefs.in_segments(where)])
                name = coef if isinstance(coef, str) else cell
                rule = ast.unparse(guarded(condition, blanks, links, blank))
                unavailable.append(Unavailable(label, a, name, where, rule))
            if where is not None and coef != 0:  # the row is a term for the other segments
                row[a] = coef, factor
        if row:
            data.append((label, tree, row))

    listed = alts if not (one or alternatives_from) else []
    key = coefs.segment.split(".")[1] if coefs.segment else None  # the name the coefficients index by
    if key in derived:
        key = coefs.segment
    terms, labels, table, sources = _terms_and_rows(data, listed, coefs, key)
    utilities = [ast.unparse(t) for t in terms]

    out: dict = {"model": model, "type": "mnl", "unit": unit}
    if alternatives_from:
        out["alternatives_from"] = alternatives_from
    if od:
        out["od"] = od
    out["coefficients"] = f"{model}.csv"
    if coefs.segments and key != coefs.segment:
        out["keys"] = {key: {"from": coefs.segment, "values": coefs.segments}}
    if derived:
        conditions = [u.condition for u in unavailable]
        derived = {**derived, **{name: of_rules[name] for name in reached(derived, conditions)}}
        out["attributes"] = reached(derived, [*utilities, *conditions, also])
    out["alternatives"] = alts
    out["utilities"] = utilities or [0]
    if unavailable:
        rules = {a: [f"not ({u.condition})" for u in unavailable if u.alternative == a] for a in alts}
        out["availability"] = {a: " and ".join(those) for a, those in rules.items() if those}
    if nests:
        out["type"] = "nested_logit"
        out["nests"], scales, top, nest_sources = _nests(nests, coefs)
        sources += nest_sources
        table += scales
        skipped += top
    used = [c for c in listed if any(c in r for r in table)]
    schema = {"name": pl.String, "index": pl.String, "value": pl.Float64, **dict.fromkeys(used, pl.Float64)}
    frame = pl.DataFrame(table, schema=schema).unique(subset=["name", "index"], keep="first", maintain_order=True)
    return Imported(
        out,
        frame,
        skipped,
        unavailable,
        rows=rows,
        header=header,
        labels=labels,
        remarks=remarks,
        absent=translator.absent,
        sources=shared_coefficients.records(sources),
    )


def reached(attributes: dict[str, str], texts: list[str]) -> dict[str, str]:
    """The attributes that the texts read, by themselves or through another attribute."""
    keep: set[str] = set()
    while texts:
        new = set(re.findall(r"[A-Za-z_]\w*", " ".join(texts))) & attributes.keys() - keep
        keep |= new
        texts = [attributes[name] for name in new]
    return {name: text for name, text in attributes.items() if name in keep}


def _nests(
    top: dict, coefs: Coefficients
) -> tuple[dict[str, list[str]], list[dict], list[tuple[str, str, str]], list[tuple]]:
    """An ActivitySim NESTS block as `nests:`, the p.mu rows of their scales, and the coefficient of the top nest as a
    row not converted if it is not 1. ActivitySim gives a nest's coefficient relative to the nest it is in;
    choicegraph's scales are absolute (Daly form): the product down the nest's path, so nests with the same path of
    coefficients have one scale. Last, where each scale came from (shared_coefficients.py): held when all of its path is."""
    nests: dict[str, list[str]] = {}
    rows = []
    segments: list = coefs.segments or [None]
    sources: list[tuple] = []

    def walk(node: dict | str, above: list[float], path: list[str | float]) -> str:
        """The member's name. above: the scale of the nest it is in, in each segment; path: the coefficients down to
        that nest."""
        if isinstance(node, str):
            return node
        name = node["name"]
        scale = [mu * coefs.value(node["coefficient"], seg) for mu, seg in zip(above, segments, strict=True)]
        path = [*path, node["coefficient"]]
        members = [walk(child, scale, path) for child in node["alternatives"]]
        if len(set(scale)) > 1:
            raise NotImplementedError(f"nest {name}: its scale differs by segment, and a nest has one p.mu row")
        nests[name] = members
        rows.append({"name": "mu", "index": name, "value": scale[0]})
        named = [(source, held) for source, held in (coefs.source(c, segments[0]) for c in path) if source]
        source = shared_coefficients.NEST + " x ".join(source for source, _ in named) if named else ""
        sources.append(("mu", name, "", source, all(held for _, held in named)))
        return name

    scale = [coefs.value(top["coefficient"], seg) for seg in segments]
    for child in top["alternatives"]:
        walk(child, scale, [top["coefficient"]])
    given = f"{top['name']}: {', '.join(f'{mu:g}' for mu in sorted(set(scale)))}"
    why = "the coefficient of the top nest: divide every term by it"
    return nests, rows, [("NESTS", given, why)] if set(scale) != {1} else [], sources


def _cell(text: str) -> tuple[str | float, float]:
    """The coefficient, a name or a number, that a spec's cell gives, and the factor in front of it: "2 * coef_x", or
    "-coef_x"."""
    if m := re.match(r"^(?:([-+]?\d*\.?\d+)\s*\*|-)\s*([A-Za-z_]\w*)$", text):
        factor = float(m[1] or -1)
        return m[2], int(factor) if factor.is_integer() else factor
    try:
        return float(text), 1
    except ValueError:
        return text, 1


def _terms_and_rows(
    data, listed, coefs: Coefficients, key
) -> tuple[list[ast.expr], list[str], list[dict], list[tuple]]:
    """One term, its label, the coefficient rows and where their cells came from (shared_coefficients.py) for each spec row. `listed` are the
    alternatives that can have a column of their own (none for a table of alternatives
    or an interaction spec, which has one Coefficient column)."""
    groups = []  # (label, data, factor, {alternative: coefficient name or number})
    for label, tree, row in data:
        by_factor: dict = {}
        for a, (coef, factor) in row.items():
            by_factor.setdefault(factor, {})[a] = coef
        groups += [(label, tree, factor, those) for factor, those in by_factor.items()]

    def plain(those) -> bool:
        return not listed or (len(those) == len(listed) and len(set(those.values())) == 1)

    # a parameter is read either with [alt] or without it, so names are kept apart
    taken: dict[str, tuple | None] = {}  # name -> None (no [alt]) or its cells
    for _label, _tree, _factor, those in groups:
        if plain(those):
            taken.update({c: None for c in those.values() if isinstance(c, str)})

    def named(label, those) -> str:
        cells_of = tuple(sorted(those.items(), key=lambda kv: kv[0]))
        names = set(those.values())
        first = next(iter(names))
        if len(names) == 1 and isinstance(first, str):
            stem = first
        else:
            stem = re.sub(r"\W+", "_", label.removeprefix("util_")).strip("_") or "b"
            stem = stem if stem[0].isalpha() else f"b_{stem}"
        name, n = stem, 2
        while name in taken and taken[name] != cells_of:
            name, n = f"{stem}_{n}", n + 1
        taken[name] = cells_of
        return name

    terms, rows_out, written, sources = [], [], set(), []

    def term(par, data, factor):
        if factor != 1:
            data = ast.BinOp(ast.Constant(factor), ast.Mult(), data)
        if isinstance(data, ast.Constant) and data.value in (1, True):
            terms.append(par)
        else:
            terms.append(ast.BinOp(par, ast.Mult(), data))

    for label, tree, factor, those in groups:
        first = next(iter(those.values()))
        keyed = any(coefs.by_segment(c) for c in those.values())
        keys: list[ast.expr] = [ast.Name(key, ast.Load())] if keyed else []
        if plain(those) and not isinstance(first, str) and len(set(those.values())) == 1:  # the same number
            term(ast.Constant(first), tree, factor)
            continue
        if plain(those) and isinstance(first, str):
            name, columns = first, None
        else:
            name, columns = named(label, those), those
            keys.append(ast.Name("alt", ast.Load()))
        par: ast.expr = ast.Attribute(ast.Name("p", ast.Load()), name, ast.Load())
        if keys:
            index = keys[0] if len(keys) == 1 else ast.Tuple(keys, ast.Load())
            par = ast.Subscript(par, index, ast.Load())
        term(par, tree, factor)
        if name in written:
            continue
        written.add(name)
        for seg in coefs.segments if keyed else [None]:
            index_of = "" if seg is None else str(seg)
            row = {"name": name, "index": index_of, "value": None}
            if columns is None:
                row["value"] = coefs.value(first, seg)
                sources.append((name, index_of, "", *coefs.source(first, seg)))
            else:
                row |= {a: coefs.value(c, seg) for a, c in columns.items()}
                sources += [(name, index_of, a, *coefs.source(c, seg)) for a, c in columns.items()]
            rows_out.append(row)
    return terms, [label for label, *_ in groups], rows_out, sources
