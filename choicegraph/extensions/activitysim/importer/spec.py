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
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl
import yaml

from .configs import expression_rows
from .translator import ImportError_, Translator, attribute, call, inlined, isin

UNAVAILABLE = -999.0


@dataclass
class Imported:
    yaml: dict
    coefficients: pl.DataFrame
    skipped: list = field(default_factory=list)  # (label, expression, reason)
    unavailable: list = field(
        default_factory=list
    )  # (label, alternative, coefficient, segments or None): -999 made availability
    rows: int = 0
    header: str = ""  # a comment above the spec: the file it comes from
    labels: list = field(default_factory=list)  # the label of the row each utility term comes from
    conditions: list = field(default_factory=list)  # what makes each of `unavailable` unavailable, as an expression

    def rename_alternatives(self, new: Mapping[str, str | int]) -> None:
        """Every place that names an alternative says its new name: {old: new}."""
        self.yaml["alternatives"] = [new.get(a, a) for a in self.yaml["alternatives"]]
        if "availability" in self.yaml:
            self.yaml["availability"] = {new.get(a, a): v for a, v in self.yaml["availability"].items()}
        if "nests" in self.yaml:  # NL: the members of a nest are alternatives too
            self.yaml["nests"] = {k: [str(new.get(a, a)) for a in v] for k, v in self.yaml["nests"].items()}
        self.coefficients = self.coefficients.rename({a: str(b) for a, b in new.items()}, strict=False)

    def text(self) -> str:
        """The spec as its YAML file has it."""
        return (f"# {self.header}\n" if self.header else "") + dump_yaml(self.yaml)

    def write(self, folder: str | Path, name: str | None = None) -> Path:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        name = name or self.yaml["model"]
        self.yaml["coefficients"] = f"{name}.csv"
        path = folder / f"{name}.yaml"
        path.write_text(self.text())
        self.coefficients.write_csv(folder / f"{name}.csv")
        return path


class _Block(str):
    """A long string, which its YAML file has as a | block."""


yaml.add_representer(_Block, lambda dumper, text: dumper.represent_scalar("tag:yaml.org,2002:str", text, style="|"))


def dump_yaml(d: dict) -> str:
    def blocks(v):
        if isinstance(v, dict):
            return {k: blocks(x) for k, x in v.items()}
        if isinstance(v, list):
            return [blocks(x) for x in v]
        return _Block(v) if isinstance(v, str) and len(v) > 100 else v

    return yaml.dump(blocks(d), sort_keys=False, width=110, allow_unicode=True)


@dataclass
class Preprocessed:
    """A mode choice's preprocessor as attributes of its spec."""

    attributes: dict[str, str] = field(default_factory=dict)  # name -> expression, in the order they are read
    skipped: list[tuple[str, str, str]] = field(default_factory=list)  # (target, expression, reason)
    reach: dict[str, str] = field(default_factory=dict)  # chooser columns they read that a link gives: 'link.column'
    not_tour: dict[str, float] = field(default_factory=dict)  # the number a target is for a chooser that is no tour


def import_preprocessor(csv, translator: Translator, skip: Collection[str] = ()) -> Preprocessed:
    """The rows of an ActivitySim preprocessor CSV (Description, Target, Expression), but for the targets to skip.

    Each target becomes a local name; later rows may use earlier ones. Targets that are
    assigned more than once get the last definition with earlier ones inlined.
    """
    out = Preprocessed(reach=translator.reach)
    trees: dict[str, ast.expr] = {}
    for target, expr in expression_rows(csv):
        if not expr or target in skip or target in translator.flags:  # a flag is known (e.g. _DF_IS_TOUR)
            continue
        if m := re.fullmatch(rf"df\.{re.escape(target)} if _DF_IS_TOUR else (-?[\d.]+)", expr):
            out.not_tour[target] = float(m[1]) if "." in m[1] else int(m[1])  # a person's logsum: this
        try:
            tree = translator.translate(expr)
        except ImportError_ as exc:
            out.skipped.append((target, expr, str(exc)))
            continue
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


def read_spec(path) -> pl.DataFrame:
    df = pl.read_csv(path, infer_schema=False, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    lab = df.columns[0]
    return df.filter(pl.col(lab).is_null() | ~pl.col(lab).str.strip_chars().str.starts_with("#"))


def read_coefficients(path) -> dict:
    df = pl.read_csv(path, infer_schema=False, comment_prefix="#")
    return {r["coefficient_name"].strip(): float(r["value"]) for r in df.iter_rows(named=True) if r["coefficient_name"]}


def name_cells(spec_csv, columns: list[str], folder) -> tuple[Path, dict[str, dict]]:
    """A spec whose columns hold the coefficients as numbers (ARC's trip_departure_choice: a column per direction),
    written to `folder` with each row's numbers named after the row, the same name in every column, so the columns
    merge into one term each. Returns the new file and each column's named values."""
    df = read_spec(spec_csv)
    label = df.columns[0]
    seen: dict[str, int] = {}
    rows: list = []
    values: dict[str, dict] = {c: {} for c in columns}
    for r in df.iter_rows(named=True):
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
    out = Path(folder) / Path(spec_csv).name
    pl.DataFrame(rows, schema=df.schema).write_csv(out)
    return out, values


def coefficient_expressions(coefs: dict, template: dict | None, segment: str | None) -> dict[str, ast.expr]:
    """What an expression reads that names a coefficient: its number, or a template's number for the segment."""
    out: dict[str, ast.expr] = {c: ast.Constant(v) for c, v in coefs.items()}
    for c, cells in (template or {}).items():
        assert segment is not None
        segments: dict[float, list] = {}
        for k, t in cells.items():
            segments.setdefault(coefs[t] if isinstance(t, str) else t, []).append(ast.Constant(k))
        *rest, (value, _) = sorted(segments.items(), key=lambda kv: len(kv[1]))  # the most common number is the default
        expr: ast.expr = ast.Constant(value)
        for value, those in reversed(rest):
            expr = call("where", isin(attribute(*segment.split(".", 1)), those), ast.Constant(value), expr)
        out[c] = expr
    return out


def import_spec(
    spec_csv,
    coefs,
    *,
    model: str,
    unit: str,
    constants: dict | None = None,
    names: dict | None = None,
    nests: dict | None = None,
    template: dict | None = None,
    segment: str | None = None,
    alternatives: list | None = None,
    alternatives_from: str | None = None,
    alt_name: str = "alt",
    od: dict | None = None,
    drop_rows: set | None = None,
    header: str = "",
    derived: dict | None = None,
    flags: dict | None = None,
) -> Imported:
    """Import a simple_simulate (alternatives as columns) or interaction spec (one Coefficient column).

    coefs:     coefficient name -> value (read_coefficients)
    template:  coefficient name -> {segment value -> coefficient name or number}
    segment:   chooser column that indexes templated coefficients (e.g. chooser.tour_purpose)
    names:     column name -> 'ns.column' (e.g. {'start': 'alt.start', 'size_term': 'dest.size_work'})
    nests:     ActivitySim NESTS block (nested logit)

    Each row is one term of `utilities:`. Its cells are one row of the coefficients CSV:
    `value` when every alternative reads the same coefficient, else a column per
    alternative and `p.name[alt]`.
    """
    df = read_spec(spec_csv)
    cols = df.columns
    label_col, expr_col = cols[0], "Expression"
    interaction = "Coefficient" in cols
    alts = (
        [alt_name]
        if interaction
        else (alternatives or [c for c in cols if c not in (label_col, "Description", "Expression")])
    )
    cells: list[tuple[str, ast.AST, dict]] = []  # (row label, data, {alternative: (coefficient, factor)})
    unavail: dict[str, list] = {a: [] for a in alts}
    converted: list[tuple] = []  # (row label, alternative, coefficient or number, segments or None for all)
    translator = Translator(
        constants or {}, names, flags=flags, coefficients=coefficient_expressions(coefs, template, segment)
    )
    translator.made = {name: ast.Name(name, ast.Load()) for name in derived or {}}
    skipped = []
    rows = 0
    for r in df.iter_rows(named=True):
        expr = (r.get(expr_col) or "").strip()
        label = (r.get(label_col) or "").strip()
        if not expr:
            continue
        if drop_rows and label in drop_rows:
            skipped.append((label, expr, "dropped on purpose"))
            continue
        rows += 1
        m = re.match(r"^(_\w+)\s*@(.*)$", expr, re.S)
        if not m and not any(((r.get("Coefficient") if interaction else r.get(a)) or "").strip() for a in alts):
            continue  # a row with no coefficient in any column is no term, whatever its expression reads
        try:
            if m:  # temporary variable
                translator.made[m.group(1)] = translator.translate(m.group(2))
                continue
            tree = translator.translate(expr)
        except ImportError_ as exc:
            skipped.append((label, expr, str(exc)))
            continue
        row: dict[str, tuple] = {}
        for a in alts:
            cell = (r.get("Coefficient") if interaction else r.get(a)) or ""
            cell = cell.strip()
            if not cell:
                continue
            factor = None
            fm = re.match(r"^([-+]?\d*\.?\d+)\s*\*\s*([A-Za-z_]\w*)$", cell)
            if fm:  # "2 * coef_x": the factor goes on the data side
                factor, cell = float(fm.group(1)), fm.group(2)
            try:
                value = float(cell)
                coef = None
            except ValueError:
                coef, value = cell, None
            if coef is not None and template is None and coef not in coefs:
                raise ImportError_(f"{model}: coefficient {coef!r} not in the coefficients file")
            if (value is not None and value <= UNAVAILABLE) or (
                coef is not None and template is None and coefs[coef] <= UNAVAILABLE
            ):
                unavail[a].append(tree)
                converted.append((label, a, cell, None))
                continue
            if coef is not None and template is not None and coef in template and segment:
                low = sorted(k for k in template[coef] if _seg_value(coef, k, coefs, template) <= UNAVAILABLE)
                if low and len(low) == len(template[coef]):  # unavailable in every segment
                    unavail[a].append(tree)
                    converted.append((label, a, coef, None))
                    continue
                if low:  # unavailable in some segments: the row is a term for the others
                    seg_expr = ast.parse(segment, mode="eval").body
                    assert isinstance(tree, ast.expr)
                    both: list[ast.expr] = [tree, isin(seg_expr, [ast.Constant(k) for k in low])]
                    unavail[a].append(ast.BoolOp(ast.And(), both))
                    converted.append((label, a, coef, tuple(low)))
            if value is not None:
                if value != 0:
                    row[a] = (value, 1)
                continue
            if factor is not None and factor == int(factor):
                factor = int(factor)
            row[a] = (coef, 1 if factor is None else factor)
        if row:
            cells.append((label, tree, row))

    listed = alts if not (interaction or alternatives_from) else []
    key = segment.split(".")[1] if segment else None  # the name the coefficients index by
    if key in (derived or {}):
        key = segment
    utilities, labels, rows_out = _terms_and_rows(cells, listed, coefs, template, key)

    def fmt(terms) -> list:
        """The utility as written: one term per item."""
        return [ast.unparse(t) for t in terms] or [0]

    out: dict = {"model": model, "type": "mnl", "unit": unit}
    if alternatives_from:
        out["alternatives_from"] = alternatives_from
    if od:
        out["od"] = od
    out["coefficients"] = f"{model}.csv"
    segments = sorted({k for v in (template or {}).values() for k in v})
    if segments and key != segment:
        out["keys"] = {key: {"from": segment, "values": segments}}
    if derived:  # keep only what the utilities reach
        text = " ".join(map(str, fmt(utilities))) + " " + " ".join(ast.unparse(t) for a in alts for t in unavail[a])
        keep: set[str] = set()
        frontier = set(re.findall(r"[A-Za-z_]\w*", text)) & set(derived)
        while frontier:
            keep |= frontier
            nxt = set()
            for n in frontier:
                nxt |= set(re.findall(r"[A-Za-z_]\w*", derived[n])) & set(derived)
            frontier = nxt - keep
        out["attributes"] = {k: v for k, v in derived.items() if k in keep}
    out["alternatives"] = alts
    out["utilities"] = fmt(utilities)
    avail = {}
    for a in alts:
        if unavail[a]:
            conds = [f"not ({ast.unparse(t)})" for t in unavail[a]]
            avail[a] = " and ".join(conds)
    if avail:
        out["availability"] = avail

    if nests:
        # ActivitySim nest coefficients are relative to the parent nest; choicegraph scales are
        # absolute (Daly form). The absolute scale of a nest is the product down its path.
        flat = {}

        def nest_value(coef, seg=None):
            if not isinstance(coef, str):
                return float(coef)
            if template is not None and coef in template and seg is not None:
                t = template[coef][seg]
                return coefs[t] if isinstance(t, str) else float(t)
            return coefs[coef]

        segs = sorted({k for v in (template or {}).values() for k in v}) or [None]
        templated = template is not None and any(
            isinstance(n, dict) and n.get("coefficient") in template for n in _nest_nodes(nests)
        )

        def walk(node, path, depth=0):
            if isinstance(node, str):
                return node
            name, coef = node["name"], node["coefficient"]
            here = path + [coef]
            if depth == 0 and any(nest_value(coef, sg) != 1 for sg in segs):
                given = ", ".join(f"{v:g}" for v in sorted({nest_value(coef, sg) for sg in segs}))
                skipped.append(
                    ("NESTS", f"{name}: {given}", "the coefficient of the top nest: divide every term by it")
                )
            members = [walk(ch, here, depth + 1) for ch in node["alternatives"]]
            if depth > 0:
                by_segment = set()
                for sg in segs if templated else [None]:
                    v = 1.0
                    for c in here:
                        v *= nest_value(c, sg)
                    by_segment.add(v)
                if len(by_segment) > 1:
                    raise NotImplementedError(f"nest {name}: its scale differs by segment, and a nest has one p.mu row")
                flat[name] = members
                rows_out.append({"name": "mu", "index": name, "value": by_segment.pop()})
            return name

        walk(nests, [])
        out["type"] = "nested_logit"
        out["nests"] = flat
    used = [c for c in listed if any(c in r for r in rows_out)]
    schema = {"name": pl.String, "index": pl.String, "value": pl.Float64, **{c: pl.Float64 for c in used}}
    coef_df = pl.DataFrame(rows_out, schema=schema).unique(subset=["name", "index"], keep="first", maintain_order=True)
    each = {a: iter(trees) for a, trees in unavail.items()}
    conditions = [ast.unparse(next(each[a])) for _, a, _, _ in converted]
    return Imported(
        out,
        coef_df,
        skipped,
        rows=rows,
        unavailable=converted,
        header=header,
        labels=labels,
        conditions=conditions,
    )


def _seg_value(coef: str, seg, coefs: dict, template: dict) -> float:
    target = template[coef][seg]
    return coefs[target] if isinstance(target, str) else float(target)


def _terms_and_rows(cells, listed, coefs, template, key) -> tuple[list[ast.AST], list[str], list[dict]]:
    """One term, its label and the coefficient rows for each spec row. `listed` are the
    alternatives that can have a column of their own (none for a table of alternatives
    or an interaction spec, which has one Coefficient column)."""
    template = template or {}
    segs = sorted({k for v in template.values() for k in v})
    groups = []  # (label, data, factor, {alternative: coefficient name or number})
    for label, tree, row in cells:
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

    def value(coef, seg) -> float:
        if not isinstance(coef, str):
            return float(coef)
        if coef in template:
            target = template[coef][seg]
            return coefs[target] if isinstance(target, str) else float(target)
        return coefs[coef]

    terms, rows_out, written = [], [], set()

    def term(par, data, factor):
        if factor != 1:
            data = ast.BinOp(ast.Constant(factor), ast.Mult(), data)
        if isinstance(data, ast.Constant) and data.value in (1, True):
            terms.append(par)
        else:
            terms.append(ast.BinOp(par, ast.Mult(), data))

    for label, tree, factor, those in groups:
        first = next(iter(those.values()))
        keyed = any(isinstance(c, str) and c in template for c in those.values())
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
        for seg in segs if keyed else [None]:
            row = {"name": name, "index": "" if seg is None else str(seg), "value": None}
            if columns is None:
                row["value"] = value(first, seg)
            else:
                row |= {a: value(c, seg) for a, c in columns.items()}
            rows_out.append(row)
    return terms, [label for label, *_ in groups], rows_out


def _nest_nodes(node):
    if isinstance(node, dict):
        yield node
        for ch in node["alternatives"]:
            yield from _nest_nodes(ch)


def read_template(path) -> dict:
    """coefficient template: name -> {segment -> target name or number}; blank cells mean 'same name'."""
    df = pl.read_csv(path, infer_schema=False, comment_prefix="#")
    segs = [c for c in df.columns if c != "coefficient_name"]
    out: dict = {}
    for r in df.iter_rows(named=True):
        name = (r["coefficient_name"] or "").strip()
        if not name:
            continue
        cells = {s: (r[s] or "").strip() for s in segs}
        if not any(cells.values()):
            continue
        out[name] = {}
        for s, v in cells.items():
            target = v or name
            try:
                out[name][s] = float(target)
            except ValueError:
                out[name][s] = target
    return out
