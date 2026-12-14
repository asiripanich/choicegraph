"""ActivitySim spec importer: expression CSV + coefficients -> choicegraph format 2.

Plain rows (pandas eval syntax) and most @ rows convert directly:

  column, df.column, df['column']   -> chooser.column        (or a name from `names`)
  odt_skims['X'], od_skims['X']     -> od.X                   (orig -> dest at the out period)
  dot_skims['X']                    -> do.X                   (dest -> orig at the in period)
  odr_skims['X'] / dor_skims['X']   -> od_back.X / do_out.X   (one-way tolls)
  skims['X'] in interaction specs   -> od.X                   (orig -> each alternative)
  CONSTANTS from the model yaml     -> numbers
  &, |, ~                           -> and, or, not
  np.where/minimum/maximum/log/exp/log1p/clip, .clip(), .isin(), .between(), .astype()
  _tmp@expr temporaries             -> inlined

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
import copy
import re
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl
import yaml

UNAVAILABLE = -999.0
NP_FUNCS = {
    "where": "where",
    "minimum": "min",
    "maximum": "max",
    "log": "log",
    "exp": "exp",
    "clip": "clip",
    "abs": "abs",
    "sqrt": "sqrt",
    "fmin": "min",
    "fmax": "max",
}
SKIM_NS = {
    "odt_skims": "od",
    "od_skims": "od",
    "skims": "od",
    "dot_skims": "do",
    "do_skims": "do",
    "odt_skim": "od",
    "dot_skim": "do",
    "odr_skims": "od_back",
    "dor_skims": "do_out",
}


class ImportError_(ValueError):
    pass


@dataclass
class Imported:
    yaml: dict
    coefficients: pl.DataFrame
    skipped: list = field(default_factory=list)  # (label, expression, reason)
    rows: int = 0

    def write(self, folder: str | Path, name: str | None = None) -> Path:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        name = name or self.yaml["model"]
        self.yaml["coefficients"] = f"{name}.csv"
        path = folder / f"{name}.yaml"
        path.write_text(dump_yaml(self.yaml))
        self.coefficients.write_csv(folder / f"{name}.csv")
        return path


def dump_yaml(d: dict) -> str:
    class Folded(str):
        pass

    def rep(dumper, data):
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")

    yaml.add_representer(Folded, rep)

    def fold(v):
        if isinstance(v, dict):
            return {k: fold(x) for k, x in v.items()}
        if isinstance(v, list):
            return [fold(x) for x in v]
        if isinstance(v, str) and len(v) > 100:
            return Folded(v)
        return v

    return yaml.dump(fold(d), sort_keys=False, width=110, allow_unicode=True)


# ---------------------------------------------------------------- expressions
class _Translate(ast.NodeTransformer):
    def __init__(self, constants, names, temps, default_ns="chooser", flags=None, locals_=()):
        self.constants, self.names, self.temps, self.default_ns = constants, names, temps, default_ns
        self.flags = flags or {}
        self.locals = set(locals_)
        self.coef_values, self.segment = {}, None

    def _data(self, name: str) -> ast.AST:
        if name in self.temps:
            return self.temps[name]
        if name in self.locals:  # a derived variable of the same spec
            return ast.Name(name, ast.Load())
        if name in self.names:
            target = self.names[name]
            if isinstance(target, (int, float, bool)):
                return ast.Constant(target)
            ns, col = target.split(".", 1)
            return ast.Attribute(ast.Name(ns, ast.Load()), col, ast.Load())
        if name in self.coef_values:  # a (fixed) coefficient used inside an expression
            v = self.coef_values[name]
            if not isinstance(v, dict):
                return ast.Constant(v)
            seg_ns, seg_col = self.segment.split(".", 1)
            seg = ast.Attribute(ast.Name(seg_ns, ast.Load()), seg_col, ast.Load())
            groups: dict = {}
            for k, x in v.items():
                groups.setdefault(x, []).append(k)
            ordered = sorted(groups.items(), key=lambda kv: len(kv[1]))  # most common value is the default
            out = ast.Constant(ordered[-1][0])
            for x, keys in reversed(ordered[:-1]):
                test = (
                    ast.Compare(seg, [ast.Eq()], [ast.Constant(keys[0])])
                    if len(keys) == 1
                    else _isin(seg, [ast.Constant(k) for k in keys])
                )  # specs have no 'in'
                out = _call("where", test, ast.Constant(x), out)
            return out
        if name in self.constants:
            v = self.constants[name]
            if isinstance(v, (list, tuple)):
                return ast.List([ast.Constant(x) for x in v], ast.Load())
            if isinstance(v, dict):
                raise ImportError_(f"constant {name} is a mapping")
            return ast.Constant(v)
        return ast.Attribute(ast.Name(self.default_ns, ast.Load()), name, ast.Load())

    def visit_Name(self, node):
        if node.id in ("True", "False"):
            return ast.Constant(node.id == "True")
        if node.id in ("df", "np", "pd"):
            raise ImportError_(f"bare {node.id}")
        if node.id in self.flags:
            return ast.Constant(self.flags[node.id])
        return self._data(node.id)

    def visit_IfExp(self, node):
        test = self.visit(node.test)
        if isinstance(test, ast.Constant):  # resolved at import time (e.g. 'tour_type' in df.columns)
            return self.visit(node.body) if test.value else self.visit(node.orelse)
        return _call("where", test, self.visit(node.body), self.visit(node.orelse))

    def visit_Attribute(self, node):
        if isinstance(node.value, ast.Name) and node.value.id == "df":
            return self._data(node.attr)
        if isinstance(node.value, ast.Name) and node.value.id in ("np", "pd"):
            raise ImportError_(f"{node.value.id}.{node.attr} outside a call")
        raise ImportError_(f"attribute {ast.unparse(node)}")

    def visit_Subscript(self, node):
        v = node.value
        key = node.slice
        if isinstance(v, ast.Name) and v.id == "df" and isinstance(key, ast.Constant):
            return self._data(key.value)
        if isinstance(v, ast.Name) and v.id in SKIM_NS:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                return ast.Attribute(ast.Name(SKIM_NS[v.id], ast.Load()), key.value, ast.Load())
            raise ImportError_(f"skim lookup with a fixed period {ast.unparse(node)}")
        raise ImportError_(f"subscript {ast.unparse(node)}")

    def visit_BinOp(self, node):
        left, right = self.visit(node.left), self.visit(node.right)
        if isinstance(node.op, ast.BitAnd):
            return ast.BoolOp(ast.And(), [left, right])
        if isinstance(node.op, ast.BitOr):
            return ast.BoolOp(ast.Or(), [left, right])
        return ast.BinOp(left, node.op, right)

    def visit_UnaryOp(self, node):
        operand = self.visit(node.operand)
        if isinstance(node.op, ast.Invert):
            return ast.UnaryOp(ast.Not(), operand)
        return ast.UnaryOp(node.op, operand)

    def visit_Compare(self, node):
        if (
            len(node.ops) == 1
            and isinstance(node.ops[0], ast.In)
            and isinstance(node.left, ast.Constant)
            and isinstance(node.comparators[0], ast.Attribute)
            and node.comparators[0].attr == "columns"
        ):
            key = f"has:{node.left.value}"
            if key not in self.flags:
                raise ImportError_(f"no flag for {ast.unparse(node)}")
            return ast.Constant(self.flags[key])
        if (
            len(node.ops) == 1
            and isinstance(node.ops[0], ast.In)
            and isinstance(node.left, ast.Constant)
            and isinstance(node.comparators[0], ast.Name)
        ):
            key = f"has:{node.comparators[0].id}.{node.left.value}"
            if key not in self.flags:
                raise ImportError_(f"no flag for {ast.unparse(node)}")
            return ast.Constant(self.flags[key])
        left = self.visit(node.left)
        comps = [self.visit(c) for c in node.comparators]
        out = []
        for op, c in zip(node.ops, comps):
            if isinstance(op, (ast.In, ast.NotIn)):
                if not isinstance(c, (ast.List, ast.Tuple)):
                    raise ImportError_("'in' needs a list")
                eq = _isin(left, c.elts)
                out.append(ast.UnaryOp(ast.Not(), eq) if isinstance(op, ast.NotIn) else eq)
            else:
                out.append(ast.Compare(left, [op], [c]))
            left = c
        return out[0] if len(out) == 1 else ast.BoolOp(ast.And(), out)

    def visit_Call(self, node):
        f = node.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "tt":
            return _timetable_call(node)  # tt.<method>(owner, start/end) -> tt.<feature>
        if isinstance(f, ast.Name) and f.id == "setting":
            return ast.Constant(self.constants[f"setting:{node.args[0].value}"])
        if isinstance(f, ast.Name) and f.id == "reindex":
            src, key = node.args
            if not (isinstance(src, ast.Attribute) and isinstance(src.value, ast.Name)):
                raise ImportError_(f"reindex of {ast.unparse(src)}")
            table, col = src.value.id, src.attr
            keyname = self.flags.get(ast.unparse(key), ast.unparse(key))
            ns = self.flags.get(f"reindex:{table}:{keyname}")
            if ns is None:
                raise ImportError_(f"no namespace for reindex({table}, {keyname})")
            return ast.Attribute(ast.Name(ns, ast.Load()), col, ast.Load())
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "pd" and f.attr == "cut":
            kw = {k.arg: k.value for k in node.keywords}
            bins = ast.literal_eval(ast.unparse(kw["bins"]).replace("np.inf", "1e300"))
            labels = ast.literal_eval(ast.unparse(kw["labels"]))
            x = self.visit(node.args[0])
            out = ast.Constant(labels[-1])
            for b, lab in reversed(list(zip(bins[1:-1], labels[:-1]))):  # right-closed bins
                out = _call("where", ast.Compare(x, [ast.LtE()], [ast.Constant(b)]), ast.Constant(lab), out)
            return out
        if (
            isinstance(f, ast.Attribute)
            and f.attr == "map"
            and node.args
            and (
                isinstance(node.args[0], ast.DictComp)
                or (isinstance(node.args[0], ast.Name) and isinstance(self.constants.get(node.args[0].id), dict))
            )
        ):
            if isinstance(node.args[0], ast.Name):  # .map(CONST) with a mapping constant
                mapping = self.constants[node.args[0].id]
            else:
                it = node.args[0].generators[0].iter  # {k: v for k, v in CONST.items()}
                mapping = self.constants[it.func.value.id]
            x = self.visit(f.value)
            items = list(mapping.items())
            out = ast.Constant(items[-1][1])
            for k, v in reversed(items[:-1]):
                out = _call("where", ast.Compare(x, [ast.Eq()], [ast.Constant(k)]), ast.Constant(v), out)
            return out
        if (
            isinstance(f, ast.Attribute)
            and isinstance(f.value, ast.Name)
            and f.value.id in SKIM_NS
            and f.attr in ("reverse", "max")
            and isinstance(node.args[0], ast.Constant)
        ):
            name = node.args[0].value  # od_skims.reverse('X') / od_skims.max('X')
            back = ast.Attribute(ast.Name("do", ast.Load()), name, ast.Load())
            if f.attr == "reverse":
                return back
            return _call("max", ast.Attribute(ast.Name("od", ast.Load()), name, ast.Load()), back)
        if isinstance(f, ast.Attribute) and f.attr == "lognormal_for_df":
            kw = {k.arg: k.value for k in node.keywords}
            # MTC's TNC/taxi wait-time sd are all zero: the draw is the mean (scale=True), so it is deterministic
            if self.flags.get("lognormal_sd_zero"):
                return self.visit(kw["mu"])
            raise ImportError_("random draw in an expression")
        args = [self.visit(a) for a in node.args]
        kw = {k.arg: self.visit(k.value) for k in node.keywords}
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "np":
            if f.attr == "log1p":
                return _call("log", ast.BinOp(ast.Constant(1), ast.Add(), args[0]))
            if f.attr in NP_FUNCS:
                if kw:
                    raise ImportError_(f"np.{f.attr} with keywords")
                return _call(NP_FUNCS[f.attr], *args)
            if f.attr in ("int8", "int16", "int32", "int64", "float32", "float64") and len(args) == 1:
                return args[0]
            raise ImportError_(f"np.{f.attr}")
        if isinstance(f, ast.Attribute):  # method on a column
            obj = self.visit(f.value)
            m = f.attr
            if m == "isin":
                lst = args[0]
                if not isinstance(lst, (ast.List, ast.Tuple)):
                    raise ImportError_(".isin needs a literal list")
                return _isin(obj, lst.elts)
            if m == "between":
                lo, hi = args[0], args[1]
                return ast.Compare(lo, [ast.LtE(), ast.LtE()], [obj, hi])
            if m == "clip":
                lo = kw.get("lower", args[0] if args else None)
                hi = kw.get("upper", args[1] if len(args) > 1 else None)
                if lo is not None:
                    obj = _call("max", obj, lo)
                if hi is not None:
                    obj = _call("min", obj, hi)
                return obj
            if m in ("astype", "fillna"):
                return obj
            if m == "where" and len(args) == 2:  # Series.where(cond, other): keep where cond
                return _call("where", args[0], obj, args[1])
            raise ImportError_(f"method .{m}")
        if isinstance(f, ast.Name) and f.id in ("abs", "min", "max"):
            return _call(f.id, *args)
        raise ImportError_(f"call {ast.unparse(node)}")

    def visit_List(self, node):
        return ast.List([self.visit(e) for e in node.elts], ast.Load())


# ActivitySim timetable calls -> choicegraph timetable features. The owner
# (person, joint tour, parent tour) comes from the data context; the hours from the alternative.
TT_CALLS = {
    "adjacent_window_before": ("adjacent_before", ("start",)),
    "adjacent_window_after": ("adjacent_after", ("end",)),
    "previous_tour_ends": ("ends_at_start", ("start",)),
    "previous_tour_begins": ("begins_at_end", ("end",)),
    "remaining_periods_available": ("remaining", ("start", "end")),
}


def _timetable_call(node):
    name = node.func.attr
    if name not in TT_CALLS:
        raise ImportError_(f"timetable call tt.{name}")
    feature, hours = TT_CALLS[name]
    got = tuple(a.attr if isinstance(a, ast.Attribute) else getattr(a, "id", "?") for a in node.args[1:])
    if got != hours:
        raise ImportError_(f"tt.{name} with hours {got}, expected {hours}")
    return ast.Attribute(ast.Name("tt", ast.Load()), feature, ast.Load())


def _call(name, *args):
    return ast.Call(ast.Name(name, ast.Load()), list(args), [])


def _isin(obj, elts):
    eqs = [ast.Compare(obj, [ast.Eq()], [e]) for e in elts]
    return eqs[0] if len(eqs) == 1 else ast.BoolOp(ast.Or(), eqs)


def translate(
    expr: str,
    constants: dict,
    names: dict,
    temps: dict,
    default_ns="chooser",
    flags=None,
    locals_=(),
    coef_values=None,
    segment=None,
) -> ast.AST:
    text = expr.strip()
    if text.startswith("@"):
        text = text[1:]
    text = " ".join(text.split())
    tree = ast.parse(text, mode="eval").body
    tr = _Translate(constants, names, temps, default_ns, flags, locals_)
    tr.coef_values, tr.segment = coef_values or {}, segment
    return ast.fix_missing_locations(tr.visit(tree))


def import_preprocessor(
    csv,
    *,
    constants: dict,
    names: dict | None = None,
    flags: dict | None = None,
    default_ns="chooser",
    skip: set = frozenset(),
) -> tuple[dict, list]:
    """An ActivitySim annotate/preprocessor CSV (Description, Target, Expression) -> attributes: block.

    Each target becomes a local name; later rows may use earlier ones. Targets that are
    assigned more than once get the last definition with earlier ones inlined.
    """
    df = pl.read_csv(csv, infer_schema=False, comment_prefix=None, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    derived: dict[str, str] = {}
    trees: dict[str, ast.AST] = {}
    skipped = []
    for r in df.iter_rows(named=True):
        desc = (r.get("Description") or "").strip()
        target = (r.get("Target") or "").strip()
        expr = (r.get("Expression") or "").strip()
        if desc.startswith("#") or not target or not expr or target in skip:
            continue
        if flags and target in flags:  # resolved at import time (e.g. _DF_IS_TOUR)
            continue
        try:
            tree = translate(expr, constants, names or {}, {}, default_ns, flags, set(derived))
        except (ImportError_, SyntaxError, KeyError) as exc:
            skipped.append((target, expr, str(exc)))
            continue
        if target in trees:  # x = f(x): inline the earlier definition
            old = trees[target]

            class _Inline(ast.NodeTransformer):
                def visit_Name(self, node, old=old, target=target):
                    return copy.deepcopy(old) if node.id == target else node

            tree = ast.fix_missing_locations(_Inline().visit(tree))
        trees[target] = tree
        derived.pop(target, None)  # a redefinition moves to its new place
        derived[target] = ast.unparse(tree)
    return derived, skipped


# ---------------------------------------------------------------- specs
def _read_spec(path) -> pl.DataFrame:
    df = pl.read_csv(path, infer_schema=False, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    lab = df.columns[0]
    return df.filter(pl.col(lab).is_null() | ~pl.col(lab).str.strip_chars().str.starts_with("#"))


def read_coefficients(path) -> dict:
    df = pl.read_csv(path, infer_schema=False, comment_prefix="#")
    return {r["coefficient_name"].strip(): float(r["value"]) for r in df.iter_rows(named=True) if r["coefficient_name"]}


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
    default_ns="chooser",
    alternatives_from: str | None = None,
    alt_name: str = "alt",
    od: dict | None = None,
    drop_rows: set | None = None,
    header: str = "",
    derived: dict | None = None,
    flags: dict | None = None,
    share: bool = False,
) -> Imported:
    """Import a simple_simulate (alternatives as columns) or interaction spec (one Coefficient column).

    coefs:     coefficient name -> value (read_coefficients)
    template:  coefficient name -> {segment value -> coefficient name or number}
    segment:   chooser column that indexes templated coefficients (e.g. chooser.tour_purpose)
    names:     column name -> 'ns.column' (e.g. {'start': 'alt.start', 'size_term': 'dest.size_work'})
    nests:     ActivitySim NESTS block (nested logit)
    share:     move rows that give alternatives coefficients of their own into
               `utilities: all:` terms (see share_terms)
    """
    constants, names = dict(constants or {}), dict(names or {})
    df = _read_spec(spec_csv)
    cols = df.columns
    label_col, expr_col = cols[0], "Expression"
    interaction = "Coefficient" in cols
    alts = (
        [alt_name]
        if interaction
        else (alternatives or [c for c in cols if c not in (label_col, "Description", "Expression")])
    )
    utilities = {a: [] for a in alts}
    unavail = {a: [] for a in alts}
    temps: dict[str, ast.AST] = {}
    locals_ = set(derived or {})
    coef_values: dict = {}  # coefficient names used as numbers in expressions
    for c, v in coefs.items():
        coef_values[c] = v
    for c, segs in (template or {}).items():
        coef_values[c] = {k: (coefs[t] if isinstance(t, str) else t) for k, t in segs.items()}
    skipped = []
    used_coefs: set[str] = set()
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
        try:
            if m:  # temporary variable
                temps[m.group(1)] = translate(
                    m.group(2), constants, names, temps, default_ns, flags, locals_, coef_values, segment
                )
                continue
            if label.startswith("_") and not interaction and all(not (r.get(a) or "").strip() for a in alts):
                continue
            tree = translate(expr, constants, names, temps, default_ns, flags, locals_, coef_values, segment)
        except (ImportError_, SyntaxError, KeyError) as exc:
            skipped.append((label, expr, str(exc)))
            continue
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
                continue
            if value is not None:
                if value != 0:
                    utilities[a].append(ast.BinOp(ast.Constant(value), ast.Mult(), tree))
                continue
            used_coefs.add(coef)
            if factor is not None:
                tree_a = ast.BinOp(ast.Constant(factor if factor != int(factor) else int(factor)), ast.Mult(), tree)
            else:
                tree_a = tree
            par = ast.Attribute(ast.Name("p", ast.Load()), coef, ast.Load())
            if template is not None and coef in template:
                par = ast.Subscript(
                    par,
                    ast.Attribute(ast.Name(segment.split(".")[0], ast.Load()), segment.split(".")[1], ast.Load()),
                    ast.Load(),
                )
            utilities[a].append(ast.BinOp(par, ast.Mult(), tree_a))

    def fmt(terms) -> list:
        """The utility as written: one term per item."""
        if not terms:
            return [0]
        parts = []
        for t in terms:
            if isinstance(t, ast.BinOp) and isinstance(t.right, ast.Constant) and t.right.value in (1, True):
                parts.append(ast.unparse(t.left))
            else:
                s = ast.unparse(t)
                parts.append(s)
        return parts

    out: dict = {"model": model, "type": "mnl", "unit": unit}
    if header:
        out = {"# ": header, **out}
    if alternatives_from:
        out["alternatives_from"] = alternatives_from
    if od:
        out["od"] = od
    out["coefficients"] = f"{model}.csv"
    if derived:  # keep only what the utilities reach
        text = " ".join(
            " ".join(map(str, fmt(utilities[a]))) + " " + " ".join(ast.unparse(t) for t in unavail[a]) for a in alts
        )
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
    out["utilities"] = {a: fmt(utilities[a]) for a in alts}
    avail = {}
    for a in alts:
        if unavail[a]:
            conds = [f"not ({ast.unparse(t)})" for t in unavail[a]]
            avail[a] = " and ".join(conds)
    if avail:
        out["availability"] = avail

    # coefficients table
    rows_out = []
    if template is None:
        for c in sorted(used_coefs):
            rows_out.append((c, "", coefs[c]))
    else:
        for c in sorted(used_coefs):
            if c in template:
                for seg, target in template[c].items():
                    v = coefs[target] if isinstance(target, str) else float(target)
                    rows_out.append((c, str(seg), v))
            else:
                rows_out.append((c, "", coefs[c]))

    if nests:
        # ActivitySim nest coefficients are relative to the parent nest; choicegraph scales are
        # absolute (Daly form). The absolute scale of a nest is the product down its path.
        flat = {}

        def value(coef, seg=None):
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
            members = [walk(ch, here, depth + 1) for ch in node["alternatives"]]
            if depth > 0:
                pname = f"nest_scale_{name}"
                if templated:
                    flat[name] = {"scale": f"p.{pname}[{segment}]", "members": members}
                    for sg in segs:
                        v = 1.0
                        for c in here:
                            v *= value(c, sg)
                        rows_out.append((pname, str(sg), v))
                else:
                    v = 1.0
                    for c in here:
                        v *= value(c)
                    flat[name] = {"scale": f"p.{pname}", "members": members}
                    rows_out.append((pname, "", v))
            return name

        walk(nests, [])
        out["type"] = "nested_logit"
        out["nests"] = flat
    coef_df = pl.DataFrame(rows_out, schema=["name", "index", "value"], orient="row").unique(
        subset=["name", "index"], keep="first", maintain_order=True
    )
    if share and not interaction and len(alts) > 1:
        shared = share_terms(out["utilities"], coef_df, dump_yaml(out))
        if shared.all:
            utilities = {"all": shared.all, **shared.utilities}
            head = {k: v for k, v in out.items() if k != "utilities"}
            out = {}
            for k, v in head.items():
                out[k] = v
                if k == "coefficients" and shared.base is not None:
                    out["base"] = shared.base
            out["utilities"] = utilities
            coef_df = shared.coefficients
    return Imported(out, coef_df, skipped, rows)


def _nest_nodes(node):
    if isinstance(node, dict):
        yield node
        for ch in node["alternatives"]:
            yield from _nest_nodes(ch)


def read_template(path) -> dict:
    """coefficient template: name -> {segment -> target name or number}; blank cells mean 'same name'."""
    df = pl.read_csv(path, infer_schema=False, comment_prefix="#")
    segs = [c for c in df.columns if c != "coefficient_name"]
    out = {}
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


# ---------------------------------------------------------------- shared terms


@dataclass
class Shared:
    """A spec's utilities with the terms that alternatives repeat moved under `all:`."""

    all: list[str]
    utilities: dict[str, list]  # one term per item
    coefficients: pl.DataFrame
    base: str | None


def _p_ref(node) -> tuple[str, str] | None:
    """(name, key source) of p.name or p.name[keys], else None."""
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "p":
        return node.attr, ""
    if isinstance(node, ast.Subscript):
        ref = _p_ref(node.value)
        if ref and not ref[1]:
            return ref[0], ast.unparse(node.slice)
    return None


def _terms(src: str) -> list[tuple[int, ast.AST]]:
    """The signed terms of a sum, in order."""
    node = ast.parse(src.strip(), mode="eval").body

    def walk(n, sign):
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub)):
            return walk(n.left, sign) + walk(n.right, sign if isinstance(n.op, ast.Add) else -sign)
        return [(sign, n)]

    return walk(node, 1)


def share_terms(utilities: dict[str, list], coefficients: pl.DataFrame, text: str = "") -> Shared:
    """Move each term that two or more alternatives write the same way, each with a
    coefficient of its own, into one `all:` term with an `[alt]` coefficient.

    A term qualifies when its expression and coefficient keys are the same in every
    alternative that has it and its coefficients are used nowhere else (`text` is the
    whole spec, and any other spec that reads the same coefficients, so nests,
    availability and the like count). Their rows become one
    parameter indexed `key/alt` (or `alt`), 0 for the alternatives without the term. A
    term that every alternative has with one coefficient moves as it is. An
    alternative whose utility is 0 becomes `base:`. Nothing else changes, so the
    utilities are the same sums.
    """
    own = {a: [str(t).strip() for t in terms if str(t).strip() != "0"] for a, terms in utilities.items()}
    text = text or "\n".join(t for terms in own.values() for t in terms)
    alts = list(utilities)
    src = {a: " + ".join(f"({t})" for t in own[a]) for a in alts}  # bracketed: a term may span lines
    parsed = {a: (_terms(src[a]) if own[a] else []) for a in alts}
    base = next((a for a in alts if not parsed[a]), None)
    rows: dict[str, dict[str, float]] = {}
    for r in coefficients.iter_rows(named=True):
        rows.setdefault(r["name"], {})[r["index"] or ""] = r["value"]

    # (keys, expression) -> {alt: (term position, coefficient name)}
    groups: dict[tuple[str, str], dict[str, tuple[int, str]]] = {}
    expr_src: dict[tuple[str, str], str] = {}
    for a in alts:
        for i, (sign, node) in enumerate(parsed[a]):
            if sign < 0:
                continue
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult) and _p_ref(node.left):
                (name, keys), expr = _p_ref(node.left), node.right
            elif _p_ref(node):
                (name, keys), expr = _p_ref(node), None
            else:
                continue
            if "alt" in re.findall(r"\w+", keys):
                continue
            g = (keys, ast.dump(expr) if expr is not None else "")
            if a not in groups.setdefault(g, {}):
                groups[g][a] = (i, name)
                if g not in expr_src and expr is not None:
                    seg = ast.get_source_segment(src[a], expr)
                    expr_src[g] = seg if isinstance(expr, (ast.Name, ast.Attribute, ast.Call)) else f"({seg})"
    words: dict[str, int] = {}  # a coefficient may be named without p. too (cdap's coef: lists)
    for w in re.findall(r"\w+", text):
        words[w] = words.get(w, 0) + 1
    uses = {n: words.get(n, 0) for n in rows}

    shared: list[str] = []
    moved: dict[str, set[int]] = {a: set() for a in alts}
    new_rows: list[tuple[str, str, float]] = []
    taken, retired = set(rows), set()
    for (keys, expr_key), members in groups.items():
        names = [n for _, n in members.values()]
        g_expr = expr_src.get((keys, expr_key))
        times = f" * {g_expr}" if g_expr else ""
        if len(set(names)) == 1 and len(members) == len(alts):
            ref = f"p.{names[0]}[{keys}]" if keys else f"p.{names[0]}"
            shared.append(ref + times)
            for a, (i, _n) in members.items():
                moved[a].add(i)
            continue
        if len(members) < 2 or any(uses.get(n, 0) != names.count(n) for n in set(names)):
            continue  # one alternative only, or a coefficient used elsewhere too
        index_sets = {frozenset(rows.get(n, {})) for n in names}
        idx = next(iter(index_sets))
        if len(index_sets) != 1 or any(("*" in k or "|" in k) for k in idx) or (bool(keys) != (idx != {""})):
            continue
        retired |= set(names)
        name = _shared_name(names, taken - set(names))
        taken.add(name)
        ks = sorted(idx)
        vec = {a: tuple(rows[members[a][1]][k] if a in members else 0.0 for k in ks) for a in alts if a != base}
        new_rows += _alt_rows(name, ks, vec, keyed=bool(keys))
        ref = f"p.{name}[{keys}, alt]" if keys else f"p.{name}[alt]"
        shared.append(ref + times)
        for a, (i, _n) in members.items():
            moved[a].add(i)

    out: dict[str, list] = {}
    for a in alts:
        parts: list = []
        for i, (sign, node) in enumerate(parsed[a]):
            if i in moved[a]:
                continue
            seg = ast.get_source_segment(src[a], node)
            parts.append(f"-({seg})" if sign < 0 else seg)
        out[a] = parts or [0]
    kept = coefficients.filter(~pl.col("name").is_in(sorted(retired)))  # unused rows stay: a comment may name them
    extra = pl.DataFrame(new_rows, schema=coefficients.schema, orient="row")
    return Shared(shared, out, pl.concat([kept, extra]), base if shared else None)


def _shared_name(names: list[str], taken: set[str]) -> str:
    """The words the coefficients' names share at the start and the end
    (`joint_walk_ASC_no_auto` and `joint_sr2_ASC_no_auto` give `joint_ASC_no_auto`), or
    the first name when they share none."""
    if len(set(names)) == 1:
        return names[0] if names[0] not in taken else _numbered(names[0], taken)
    coef = all(n.startswith("coef_") for n in names)
    words = [n.removeprefix("coef_").split("_") for n in names]

    def common(lists):
        out = []
        for t in zip(*lists, strict=False):
            if len(set(t)) > 1:
                break
            out.append(t[0])
        return out

    pre = "_".join(common(words)).strip("_")
    suf = "_".join(reversed(common([w[::-1] for w in words]))).strip("_")
    shared = "_".join(w for w in (pre, suf) if w)  # joint_sr2_ASC_no_auto, joint_walk_ASC_no_auto: joint_ASC_no_auto
    if not shared:
        return _numbered(names[0], taken)
    return _numbered(("coef_" if coef else "") + shared, taken)


def _numbered(common: str, taken: set[str]) -> str:
    name, n = common, 2
    while name in taken:
        name, n = f"{common}_{n}", n + 1
    return name


def _alt_rows(name: str, keys: list[str], vec: dict, keyed: bool) -> list[tuple[str, str, float]]:
    """Rows for an [alt] parameter: one `*/a|b` (or `a|b`) row per value that is the
    same across the keys, then `key/a|b` rows for the alternatives that vary."""
    out = []
    flat: dict[float, list[str]] = {}
    varying: dict[tuple, list[str]] = {}
    for a, v in vec.items():
        if len(set(v)) == 1:
            flat.setdefault(v[0], []).append(a)
        else:
            varying.setdefault(v, []).append(a)
    for value, alts in flat.items():
        out.append((name, ("*/" if keyed else "") + "|".join(alts), value))
    for v, alts in varying.items():
        for k, value in zip(keys, v, strict=True):
            out.append((name, f"{k}/{'|'.join(alts)}", value))
    return out
