"""ActivitySim spec importer: expression CSV + coefficients -> choicegraph format 2.

Plain rows (pandas eval syntax) and most @ rows convert directly:

  column, df.column, df['column']   -> chooser.column        (or a name from `names`)
  odt_skims['X'], od_skims['X']     -> od.X                   (orig -> dest at the out period)
  dot_skims['X']                    -> do.X                   (dest -> orig at the in period)
  odr_skims['X'] / dor_skims['X']   -> od_back.X / do_out.X   (one-way tolls)
  skims['X'] in interaction specs   -> od.X                   (orig -> each alternative)
  CONSTANTS from the model yaml     -> numbers
  &, |, ~                           -> and, or, not
  np.where/minimum/maximum/log/exp/log1p/clip, .clip(), .isin(), .between()
  x.fillna(v)                       -> where(isnull(x), v, x)
  x.astype(int)                     -> x without its fraction; a column on its own is taken to be whole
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
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl
import yaml

from choicegraph.expressions import BINARY

from . import ties
from .constants import Named, NamedTable, plain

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
    "sin": "sin",
    "cos": "cos",
    "absolute": "abs",
}
NP_CONSTANTS = {"pi": math.pi, "e": math.e}  # np.pi * x: a number
SKIM_NS = {
    "odt_skims": "od",
    "od_skims": "od",
    "skims": "od",
    "dot_skims": "do",
    "do_skims": "do",
    "skim_od": "od",  # accessibility.csv: from the zone to each destination
    "skim_do": "do",  # and back
    "odt_skim": "od",
    "dot_skim": "do",
    "odr_skims": "od_back",
    "dor_skims": "do_out",
    "dp_skims": "dp",  # each candidate stop to the tour's primary destination (od.primary)
    "dpt_skims": "dp",
    "op_skims": "ov",  # origin to the parking zone (od.via: alt)
    "pd_skims": "vd",  # parking zone to the destination
}


class ImportError_(ValueError):
    pass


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
    sources: pl.DataFrame = field(default_factory=ties.empty)  # where each cell of `coefficients` came from (ties.py)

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
    BLANK: ast.expr = ast.BinOp(ast.Constant(0), ast.Div(), ast.Constant(0))  # a missing number, which stops a run

    def __init__(self, constants, names, temps, default_ns="chooser", flags=None, locals_=()):
        self.constants, self.names, self.temps, self.default_ns = constants, names, temps, default_ns
        self.flags = flags or {}
        self.locals = set(locals_)
        self.coef_values, self.segment = {}, None
        self.reach: dict[str, str] = {}  # chooser columns a reindex made, read through a link: name -> 'link.column'
        self._codes = False  # a named constant read as its plain number (it is being compared)

    def _data(self, name: str, column: bool = False) -> ast.AST:
        """A name of a row: one made by a row before it, a column or a constant. column: it is written df.name, so it
        is no constant."""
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
        if not column and name in self.coef_values:  # a (fixed) coefficient used inside an expression
            v = self.coef_values[name]
            if not isinstance(v, dict):
                return ast.Constant(v)
            seg_ns, seg_col = self.segment.split(".", 1)
            seg = ast.Attribute(ast.Name(seg_ns, ast.Load()), seg_col, ast.Load())
            groups: dict = {}
            for k, x in v.items():
                groups.setdefault(x, []).append(k)
            ordered = sorted(groups.items(), key=lambda kv: len(kv[1]))  # most common value is the default
            out: ast.expr = ast.Constant(ordered[-1][0])
            for x, keys in reversed(ordered[:-1]):
                test = (
                    ast.Compare(seg, [ast.Eq()], [ast.Constant(keys[0])])
                    if len(keys) == 1
                    else _isin(seg, [ast.Constant(k) for k in keys])
                )  # specs have no 'in'
                out = _call("where", test, ast.Constant(x), out)
            return out
        if not column and name in self.constants:
            v = self.constants[name]
            if isinstance(v, (list, tuple)):
                return ast.List([ast.Constant(x) for x in v], ast.Load())
            if isinstance(v, dict):
                raise ImportError_(f"constant {name} is a mapping")
            if isinstance(v, Named):
                return self._named(v)
            return ast.Constant(v)
        return ast.Attribute(ast.Name(self.default_ns, ast.Load()), name, ast.Load())

    def _named(self, v) -> ast.AST:
        """A named constant as c.name, or as its number when it is only being compared."""
        if self._codes:
            v.book.inline(v)
            return ast.Constant(plain(v))
        return ast.Attribute(ast.Name("c", ast.Load()), v.book.use(v), ast.Load())

    def _named_table(self, name: str) -> "NamedTable | None":
        """The named table a bare name stands for (a data name of the same spec takes its place)."""
        if name in self.temps or name in self.locals or name in self.names or name in self.coef_values:
            return None
        v = self.constants.get(name)
        return v if isinstance(v, NamedTable) else None

    def _lookup(self, table: "NamedTable", key: ast.AST) -> ast.AST | None:
        """c.name[key]: the table read by the column the expression indexes by. A spec indexes a table only by a
        column, so a key that is computed (a derived density class) gets None: the caller writes the values out."""
        if not (isinstance(key, ast.Attribute) and isinstance(key.value, ast.Name)):
            table.book.computed_key(table)
            return None
        name = ast.Attribute(ast.Name("c", ast.Load()), table.book.use(table), ast.Load())
        return ast.Subscript(name, key, ast.Load())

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
            return self._data(node.attr, column=True)
        if isinstance(node.value, ast.Name) and node.value.id == "np" and node.attr in NP_CONSTANTS:
            return ast.Constant(NP_CONSTANTS[node.attr])
        if isinstance(node.value, ast.Name) and node.value.id in ("np", "pd"):
            raise ImportError_(f"{node.value.id}.{node.attr} outside a call")
        raise ImportError_(f"attribute {ast.unparse(node)}")

    def visit_Subscript(self, node):
        v = node.value
        key = node.slice
        if isinstance(v, ast.Name) and v.id == "df" and isinstance(key, ast.Constant):
            return self._data(key.value, column=True)
        if isinstance(v, ast.Name) and (table := self._named_table(v.id)) is not None:
            if (found := self._lookup(table, self.visit(key))) is not None:
                return found
            raise ImportError_(f"constant {v.id} is a mapping read by a computed value")
        if isinstance(v, ast.Name) and v.id in SKIM_NS:
            name = _skim_key(key)
            if name is None:
                raise ImportError_(f"skim lookup that is not a name or a (name, period) pair {ast.unparse(node)}")
            return ast.Attribute(ast.Name(SKIM_NS[v.id], ast.Load()), name, ast.Load())
        raise ImportError_(f"subscript {ast.unparse(node)}")

    def visit_BinOp(self, node):
        left, right = self.visit(node.left), self.visit(node.right)
        if isinstance(node.op, (ast.BitAnd, ast.BitOr)) and (_is_number(left) or _is_number(right)):
            return _of_bits(node.op, left, right)
        if isinstance(node.op, ast.BitAnd):
            return ast.BoolOp(ast.And(), [left, right])
        if isinstance(node.op, ast.BitOr):
            return ast.BoolOp(ast.Or(), [left, right])
        if isinstance(node.op, ast.Add) and _is_flag(left) and _is_flag(right):  # numpy adds flags as `or`
            return ast.BoolOp(ast.Or(), [left, right])
        if type(node.op) not in BINARY:
            raise ImportError_(f"operator in {ast.unparse(node)}")
        return ast.BinOp(left, node.op, right)

    def visit_UnaryOp(self, node):
        operand = self.visit(node.operand)
        if isinstance(node.op, ast.Invert):
            return ast.UnaryOp(ast.Not(), operand)
        return ast.UnaryOp(node.op, operand)

    def visit_Compare(self, node):
        if (nxt := self._next_tour_type(node)) is not None:
            return self.visit(nxt)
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
        exact = (ast.Eq, ast.NotEq, ast.In, ast.NotIn)  # a constant that is compared like this is a code
        operands = [node.left, *node.comparators]
        seen = [
            any(isinstance(op, exact) for op in node.ops[max(i - 1, 0) : i + 1]) and isinstance(o, ast.Name)
            for i, o in enumerate(operands)
        ]

        def visit_operand(o, codes):
            before, self._codes = self._codes, codes
            try:
                return self.visit(o)
            finally:
                self._codes = before

        left = visit_operand(node.left, seen[0])
        comps = [visit_operand(c, codes) for c, codes in zip(node.comparators, seen[1:], strict=True)]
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

    def _next_tour_type(self, node) -> ast.AST | None:
        """df.tour_type.shift(-1) == 'work' on a person's mandatory tours (ActivitySim lists them in order: the
        tour after one of a type that has more is of that type, the tour after the last of its type is the other
        type): whether the person's next tour is of that type."""
        left = node.left
        if not (
            len(node.ops) == 1
            and isinstance(node.ops[0], ast.Eq)
            and isinstance(node.comparators[0], ast.Constant)
            and isinstance(left, ast.Call)
            and isinstance(left.func, ast.Attribute)
            and left.func.attr == "shift"
            and ast.unparse(left.args[0]) == "-1"
            and isinstance(left.func.value, ast.Attribute)
            and left.func.value.attr == "tour_type"
        ):
            return None
        want = str(node.comparators[0].value)
        other = {"work": "school", "school": "work"}.get(want)
        if other is None:
            return None
        same = f"tour_type == '{want}' and tour_type_num < tour_type_count"
        after = f"tour_type == '{other}' and tour_num < tour_count and tour_type_num == tour_type_count"
        return ast.parse(f"({same}) or ({after})", mode="eval").body

    def _reindexed(self, src, key):
        """reindex(land_use.X, key) as the namespace the caller names; reindex(land_use.X * 640, key) reads each
        column of the arithmetic the same way."""
        if isinstance(src, ast.BinOp):
            return ast.BinOp(self._reindexed(src.left, key), src.op, self._reindexed(src.right, key))
        if isinstance(src, ast.Constant):
            return src
        if not (isinstance(src, ast.Attribute) and isinstance(src.value, ast.Name)):
            raise ImportError_(f"reindex of {ast.unparse(src)}")
        table, col = src.value.id, src.attr
        keyname = self.flags.get(ast.unparse(key), ast.unparse(key))
        ns = self.flags.get(f"reindex:{table}:{keyname}")
        if ns is None:
            raise ImportError_(f"no namespace for reindex({table}, {keyname})")
        if ns.startswith(
            "link:"
        ):  # the chooser's person or tour: a column of the chooser that reads it through the link
            name = f"{ns[5:]}_{col}"
            self.reach[name] = f"{ns[5:]}.{col}"
            return ast.Attribute(ast.Name(self.default_ns, ast.Load()), name, ast.Load())
        return ast.Attribute(ast.Name(ns, ast.Load()), col, ast.Load())

    def _has(self, name: str) -> bool:
        """Does the chooser have a column of this name (df.get reads it only then)."""
        return name in self.temps or name in self.locals or name in self.names or bool(self.flags.get(f"has:{name}"))

    def _get(self, node):
        """df.get('col', default=X): the column where the table has it, X where it does not (a column that only a
        model this project does not import would add)."""
        name = node.args[0].value
        default = node.args[1] if len(node.args) > 1 else next(k.value for k in node.keywords if k.arg == "default")
        return self._data(name) if self._has(name) else self.visit(default)

    def visit_Call(self, node):
        f = node.func
        if (
            isinstance(f, ast.Attribute)
            and f.attr == "get"
            and isinstance(f.value, ast.Name)
            and f.value.id == "df"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and (len(node.args) > 1 or any(k.arg == "default" for k in node.keywords))
        ):
            return self._get(node)
        if isinstance(f, ast.Attribute) and f.attr == "get" and ast.unparse(f.value) == "size_terms":
            if len(node.args) != 2 or ast.unparse(node.args[1]) != "df.purpose":
                raise ImportError_("a size term that is not by the trip's purpose")
            return ast.parse("chooser.size_term", mode="eval").body  # location.py writes it out
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "tt":
            return _timetable_call(node)  # tt.<method>(owner, start/end) -> tt.<feature>
        if isinstance(f, ast.Name) and f.id == "setting":
            return ast.Constant(self.constants[f"setting:{node.args[0].value}"])
        if isinstance(f, ast.Name) and f.id == "reindex":
            src, key = node.args
            return self._reindexed(src, key)
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "pd" and f.attr == "cut":
            kw = {k.arg: k.value for k in node.keywords}
            bins = ast.literal_eval(ast.unparse(kw["bins"]).replace("np.inf", "1e300"))
            labels = ast.literal_eval(ast.unparse(kw["labels"]))
            return _cut(self.visit(node.args[0]), bins, labels, kw)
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
            if isinstance(mapping, NamedTable) and (found := self._lookup(mapping, x)) is not None:
                return found
            return _mapped(x, mapping, self.BLANK)
        if (
            isinstance(f, ast.Attribute)
            and isinstance(f.value, ast.Name)
            and f.value.id in SKIM_NS
            and f.attr in ("reverse", "max")
            and _skim_key(node.args[0]) is not None
        ):
            name = _skim_key(node.args[0])  # od_skims.reverse('X') / od_skims.max(('X', 'MD'))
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
        if (
            isinstance(f, ast.Attribute)
            and f.attr == "astype"
            and not (isinstance(f.value, ast.Name) and f.value.id == "np")
        ):
            return _as_type(self.visit(f.value), node)
        if (
            isinstance(f, ast.Attribute)
            and f.attr == "apply"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Attribute)
            and isinstance(node.args[0].value, ast.Name)
            and node.args[0].value.id == "np"
        ):  # column.apply(np.log1p): the function of the column
            return self.visit(ast.Call(node.args[0], [f.value], []))
        args = [self.visit(a) for a in node.args]
        kw = {k.arg: self.visit(k.value) for k in node.keywords}
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "np":
            if f.attr == "log1p":
                return _call("log", ast.BinOp(ast.Constant(1), ast.Add(), args[0]))
            if f.attr == "log10" and len(args) == 1:
                return ast.BinOp(_call("log", args[0]), ast.Div(), ast.Constant(math.log(10)))
            if f.attr in ("fmin", "fmax") and len(args) == 2 and not kw:  # a blank on one side gives the other
                x, y = args
                return _call(f.attr[1:], _filled(x, y), _filled(y, x))
            if f.attr in NP_FUNCS:
                if kw:
                    raise ImportError_(f"np.{f.attr} with keywords")
                return _call(NP_FUNCS[f.attr], *args)
            if re.fullmatch(r"(int|float)\d+", f.attr) and len(args) == 1 and not kw:
                return _truncated(args[0]) if f.attr.startswith("int") else args[0]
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
                ends = {**dict(zip(("left", "right", "inclusive"), args, strict=False)), **kw}
                which = getattr(ends.get("inclusive", ast.Constant("both")), "value", None)
                if which not in ("both", "left", "right", "neither") or not {"left", "right"} <= set(ends):
                    raise ImportError_(f"call {ast.unparse(node)}")
                lower, upper = (ast.LtE() if which in ("both", side) else ast.Lt() for side in ("left", "right"))
                return ast.Compare(ends["left"], [lower, upper], [obj, ends["right"]])
            if m == "clip":
                lo = kw.get("lower", args[0] if args else None)
                hi = kw.get("upper", args[1] if len(args) > 1 else None)
                if lo is not None:
                    obj = _call("max", obj, lo)
                if hi is not None:
                    obj = _call("min", obj, hi)
                return obj
            if m in ("isna", "isnull"):
                return _call("isnull", obj)
            if m in ("notna", "notnull"):
                return ast.UnaryOp(ast.Not(), _call("isnull", obj))
            if m == "fillna":
                if len(args) != 1 or kw:
                    raise ImportError_(f"call {ast.unparse(node)}")
                return _filled(obj, args[0])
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
    "max_time_block_available": ("longest_free", ()),
}


def _skim_key(key: ast.AST) -> str | None:
    """The skim a lookup key names: 'X' is skim X at the model's period; ('X', 'MD') is X__MD, fixed to MD
    (ActivitySim's od_skims[('SOV_TIME', 'MD')]; the store names a matrix at a period NAME__PERIOD)."""
    if isinstance(key, ast.Constant) and isinstance(key.value, str):
        return key.value
    if isinstance(key, ast.Tuple) and len(key.elts) == 2:
        name, period = key.elts
        if (
            isinstance(name, ast.Constant)
            and isinstance(period, ast.Constant)
            and isinstance(name.value, str)
            and isinstance(period.value, str)
        ):
            return f"{name.value}__{period.value}"
    return None


def _timetable_call(node):
    name = node.func.attr
    if name not in TT_CALLS:
        raise ImportError_(f"timetable call tt.{name}")
    feature, hours = TT_CALLS[name]
    got = tuple(a.attr if isinstance(a, ast.Attribute) else getattr(a, "id", "?") for a in node.args[1:])
    if got != hours:
        raise ImportError_(f"tt.{name} with hours {got}, expected {hours}")
    return ast.Attribute(ast.Name("tt", ast.Load()), feature, ast.Load())


def _call(name: str, *args) -> ast.Call:
    return ast.Call(ast.Name(name, ast.Load()), list(args), [])


def _is_flag(x: ast.expr) -> bool:
    """Is a translated expression true or false by its form."""
    if isinstance(x, ast.Constant):
        return isinstance(x.value, bool)
    return (
        isinstance(x, (ast.Compare, ast.BoolOp))
        or (isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.Not))
        or (isinstance(x, ast.Call) and ast.unparse(x.func) == "isnull")
    )


def _is_number(x: ast.expr) -> bool:
    """Is a translated expression a number other than true or false by its form. A column on its own can be either."""
    if isinstance(x, ast.Constant):
        return isinstance(x.value, (int, float)) and not isinstance(x.value, bool)
    return isinstance(x, ast.BinOp)


def _of_bits(op: ast.operator, left: ast.expr, right: ast.expr) -> ast.expr:
    """& or | of a flag and a whole number, which pandas works out bit by bit: `a == 1 & b` is `a == (1 & b)`, and a
    flag & 2 is never true."""
    flag, number = (left, right) if _is_flag(left) else (right, left)
    if not (_is_flag(flag) and _is_whole(number)):
        raise ImportError_("& and | of numbers work on their bits")
    if isinstance(number, ast.Constant):
        value = int(str(number.value))
        if isinstance(op, ast.BitAnd):
            return flag if value % 2 else ast.Constant(False)
        return ast.Constant(True) if value else flag
    if isinstance(op, ast.BitAnd):
        odd = ast.Compare(ast.BinOp(number, ast.Mod(), ast.Constant(2)), [ast.Eq()], [ast.Constant(1)])
        return ast.BoolOp(ast.And(), [flag, odd])
    return ast.BoolOp(ast.Or(), [flag, ast.Compare(number, [ast.NotEq()], [ast.Constant(0)])])


VALUES = {"od", "do", "dp", "ov", "vd", "od_back", "do_out", "logsum", "c"}  # X.name is no column of a table


def _is_whole(x: ast.expr) -> bool:
    """Is a translated expression a whole number by its form. A column on its own is taken to be one: a table's
    codes, counts, hours and flags are."""
    if _is_flag(x):
        return True
    if isinstance(x, ast.Constant):
        return x.value is None or (isinstance(x.value, (int, float)) and float(x.value).is_integer())
    if isinstance(x, ast.Name):
        return True
    if isinstance(x, ast.Attribute):
        return ast.unparse(x).split(".")[0] not in VALUES
    if isinstance(x, ast.UnaryOp):
        return _is_whole(x.operand)
    if isinstance(x, ast.BinOp):
        return isinstance(x.op, (ast.Add, ast.Sub, ast.Mult, ast.FloorDiv)) and _is_whole(x.left) and _is_whole(x.right)
    if isinstance(x, ast.Call):
        name = ast.unparse(x.func)
        if name == "count":
            return True
        if name in ("where", "min", "max", "abs", "clip", "sum"):
            return all(_is_whole(a) for a in (x.args[1:] if name in ("where", "sum") else x.args))
    return False


def _truncated(x: ast.expr) -> ast.expr:
    """x as a whole number, towards zero, as numpy makes one."""
    if _is_whole(x):
        return x
    one = ast.Constant(1)
    up = ast.UnaryOp(ast.USub(), ast.BinOp(ast.UnaryOp(ast.USub(), x), ast.FloorDiv(), one))
    return _call("where", ast.Compare(x, [ast.GtE()], [ast.Constant(0)]), ast.BinOp(x, ast.FloorDiv(), one), up)


def _as_type(x: ast.expr, node: ast.Call) -> ast.expr:
    """x.astype(int), float or bool: the value it gives. Numbers are computed in double precision, so a float stays."""
    text = " ".join(ast.unparse(a) for a in [*node.args, *(k.value for k in node.keywords)])
    kind = text.strip("'\"").removeprefix("np.").removeprefix("pd.").lower()
    if re.fullmatch(r"u?int\d*(dtype\(\))?", kind):
        return _truncated(x)
    if re.fullmatch(r"float\d*(dtype\(\))?", kind):
        return x
    if kind.startswith("bool"):
        return x if _is_flag(x) else ast.Compare(x, [ast.NotEq()], [ast.Constant(0)])
    raise ImportError_(f"astype({text})")


def _filled(x: ast.expr, value: ast.expr) -> ast.expr:
    """x.fillna(value)."""
    if isinstance(x, ast.Constant) or (isinstance(x, ast.Call) and ast.unparse(x.func) == "count"):
        return x  # never blank
    if (whole := _with_other(x, value)) is not None:
        return whole
    if isinstance(value, ast.Constant) and isinstance(value.value, str):  # isnull is of numbers
        return _call("where", ast.Compare(x, [ast.Eq()], [x]), x, value)
    return _call("where", _call("isnull", x), value, x)


BLANKS = ("None", "0 / 0")


def _with_other(x: ast.expr, value: ast.expr) -> ast.expr | None:
    """`_mapped`'s where(x == a, 1, where(x == b, 2, blank)) with `value` for its blank; None for anything else."""
    if ast.unparse(x) in BLANKS:
        return value
    if isinstance(x, ast.Call) and ast.unparse(x.func) == "where" and isinstance(x.args[1], ast.Constant):
        other = _with_other(x.args[2], value)
        return None if other is None else _call("where", x.args[0], x.args[1], other)
    return None


def _mapped(x: ast.expr, mapping: dict, other: ast.expr) -> ast.expr:
    """x.map(mapping): the value of each key, and `other`, a blank, for a key the mapping does not have."""
    out = other
    for k, v in reversed(list(mapping.items())):
        out = _call("where", ast.Compare(x, [ast.Eq()], [ast.Constant(k)]), ast.Constant(v), out)
    return out


def _cut(x: ast.expr, bins: list, labels: list, options: dict) -> ast.expr:
    """pd.cut(x, bins=, labels=): the label of the bin. right=False closes the bins on the left."""
    if unknown := set(options) - {"bins", "labels", "right", "include_lowest", "x"}:
        raise ImportError_(f"pd.cut with {', '.join(sorted(unknown))}")
    right = getattr(options.get("right", ast.Constant(True)), "value", None)
    if not isinstance(right, bool) or len(labels) != len(bins) - 1:
        raise ImportError_("pd.cut with these options")
    out: ast.expr = ast.Constant(labels[-1])
    for b, label in reversed(list(zip(bins[1:-1], labels[:-1], strict=True))):
        test = ast.Compare(x, [ast.LtE() if right else ast.Lt()], [ast.Constant(b)])
        out = _call("where", test, ast.Constant(label), out)
    return out


def _isin(obj, elts):
    eqs = [ast.Compare(obj, [ast.Eq()], [e]) for e in elts]
    return eqs[0] if len(eqs) == 1 else ast.BoolOp(ast.Or(), eqs)


def _pandas_precedence(text: str) -> str:
    """pandas.eval (a spec row without @) reads `a == 1 & b` as `(a == 1) & b`: & and | join whole comparisons,
    where Python binds them tighter. Each piece between the top-level & and | is put in parentheses."""
    pieces: list[str] = []
    ops: list[str] = []
    depth, start, quote = 0, 0, ""
    for i, ch in enumerate(text):
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch in "&|" and depth == 0:
            pieces.append(text[start:i])
            ops.append(ch)
            start = i + 1
    pieces.append(text[start:])
    if not ops:
        if text.startswith("(") and text.endswith(")") and _closes_at_end(text):
            return "(" + _pandas_precedence(text[1:-1].strip()) + ")"
        return text
    out = []
    for piece in pieces:
        piece = piece.strip()
        inner = _pandas_precedence(piece)
        out.append(inner if (piece.startswith("(") and _closes_at_end(piece)) else f"({inner})")
    return " ".join(x for pair in zip(out, [*ops, ""], strict=True) for x in pair if x)


def _closes_at_end(text: str) -> bool:
    """Does the parenthesis the text opens with close at its last character."""
    depth = 0
    for i, ch in enumerate(text):
        depth += ch == "("
        depth -= ch == ")"
        if depth == 0:
            return i == len(text) - 1
    return False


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
    reach: dict | None = None,
) -> ast.AST:
    text = expr.strip()
    python = text.startswith("@")  # an @ row is Python's; the others are pandas.eval's
    if python:
        text = text[1:]
    text = " ".join(text.split())
    if not python and ("&" in text or "|" in text):
        text = _pandas_precedence(text)
    text = re.sub(
        r"\s*&\s*not\b", " and not", re.sub(r"\s*\|\s*not\b", " or not", text)
    )  # pandas' eval reads `a & not b`
    tree = ast.parse(text, mode="eval").body
    tr = _Translate(constants, names, temps, default_ns, flags, locals_)
    tr.coef_values, tr.segment = coef_values or {}, segment
    if reach is not None:
        tr.reach = reach
    return ast.fix_missing_locations(tr.visit(tree))


def import_preprocessor(
    csv,
    *,
    constants: dict,
    names: dict | None = None,
    flags: dict | None = None,
    default_ns="chooser",
    skip: set | frozenset = frozenset(),
    reach: dict | None = None,
    not_tour: dict | None = None,
    coef_values: dict | None = None,
    segment: str | None = None,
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
        target = "_".join((r.get("Target") or "").split())
        expr = (r.get("Expression") or "").strip()
        if desc.startswith("#") or not target or not expr or target in skip:
            continue
        if flags and target in flags:  # resolved at import time (e.g. _DF_IS_TOUR)
            continue
        if not_tour is not None and (
            m := re.fullmatch(rf"df\.{re.escape(target)} if _DF_IS_TOUR else (-?[\d.]+)", expr)
        ):
            not_tour[target] = float(m.group(1)) if "." in m.group(1) else int(m.group(1))  # a person's logsum: this
        try:
            tree = translate(
                expr, constants, names or {}, {}, default_ns, flags, set(derived), coef_values, segment, reach=reach
            )
        except (ImportError_, SyntaxError, KeyError, IndexError, AttributeError, ValueError, TypeError) as exc:
            skipped.append((target, expr, str(exc)))
            continue
        if target in trees:  # x is given again: the rows so far, and f(x) in x = f(x), read the earlier definition
            old = trees[target]
            tree = inlined(tree, target, old)
            for other in [t for t in trees if t != target and t in derived]:
                trees[other] = inlined(trees[other], target, old)
                derived[other] = ast.unparse(trees[other])
        if isinstance(tree, ast.Attribute) and ast.unparse(tree) == f"{default_ns}.{target}":
            continue  # df.ptype -> ptype: the chooser already has the column (a prepare: column of the same name)
        trees[target] = tree
        derived.pop(target, None)  # a redefinition moves to its new place
        derived[target] = ast.unparse(tree)
    return derived, skipped


def inlined(tree: ast.AST, name: str, old: ast.AST) -> ast.AST:
    """tree with `name` written out as the expression `old`."""

    class Inline(ast.NodeTransformer):
        def visit_Name(self, node):
            return copy.deepcopy(old) if node.id == name else node

    return ast.fix_missing_locations(Inline().visit(tree))


# ---------------------------------------------------------------- specs
def _read_spec(path) -> pl.DataFrame:
    df = pl.read_csv(path, infer_schema=False, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    lab = df.columns[0]
    return df.filter(pl.col(lab).is_null() | ~pl.col(lab).str.strip_chars().str.starts_with("#"))


def read_coefficients(path) -> ties.Coefficients:
    """name -> value; `.held` are the names its `constrain` column holds fixed."""
    return ties.read(path, pl.read_csv(path, infer_schema=False, comment_prefix="#"))


def name_cells(spec_csv, columns: list[str], folder) -> tuple[Path, dict[str, dict]]:
    """A spec whose columns hold the coefficients as numbers (ARC's trip_departure_choice: a column per direction),
    written to `folder` with each row's numbers named after the row, the same name in every column, so the columns
    merge into one term each. Returns the new file and each column's named values."""
    df = _read_spec(spec_csv)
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


def coefficient_values(coefs: dict, template: dict | None) -> dict:
    """The coefficients an expression may read by name: a number, or a number per segment (a template's)."""
    out: dict = dict(coefs)
    for c, segs in (template or {}).items():
        out[c] = {k: (coefs[t] if isinstance(t, str) else t) for k, t in segs.items()}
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
    default_ns="chooser",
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
    cells: list[tuple[str, ast.AST, dict]] = []  # (row label, data, {alternative: (coefficient, factor)})
    unavail: dict[str, list] = {a: [] for a in alts}
    converted: list[tuple] = []  # (row label, alternative, coefficient or number, segments or None for all)
    temps: dict[str, ast.AST] = {}
    locals_ = set(derived or {})
    coef_values = coefficient_values(coefs, template)  # coefficient names used as numbers in expressions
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
                temps[m.group(1)] = translate(
                    m.group(2), constants, names, temps, default_ns, flags, locals_, coef_values, segment
                )
                continue
            if label.startswith("_") and not interaction and all(not (r.get(a) or "").strip() for a in alts):
                continue
            tree = translate(expr, constants, names, temps, default_ns, flags, locals_, coef_values, segment)
        except (ImportError_, SyntaxError, KeyError, IndexError, AttributeError, ValueError, TypeError) as exc:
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
                    both: list[ast.expr] = [tree, _isin(seg_expr, [ast.Constant(k) for k in low])]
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
    utilities, labels, rows_out, sources = _terms_and_rows(cells, listed, coefs, template, key)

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

    nest_sources: list[tuple] = []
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
                nest_sources.append(("mu", name, "", *_nest_source(here, template, segs[0], templated, coefs)))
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
        sources=ties.records(sources + nest_sources),
    )


def _seg_value(coef: str, seg, coefs: dict, template: dict) -> float:
    target = template[coef][seg]
    return coefs[target] if isinstance(target, str) else float(target)


def _terms_and_rows(cells, listed, coefs, template, key) -> tuple[list[ast.AST], list[str], list[dict], list[tuple]]:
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

    held: frozenset[str] = getattr(coefs, "held", frozenset())

    def source(coef, seg) -> tuple[str, bool]:
        """ActivitySim's coefficient that gives a cell its value, and whether ActivitySim holds it: a number the
        spec writes is held."""
        if not isinstance(coef, str):
            return "", True
        target = template[coef][seg] if coef in template else coef
        return (target, target in held) if isinstance(target, str) else ("", True)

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
            seg_index = "" if seg is None else str(seg)
            row = {"name": name, "index": seg_index, "value": None}
            if columns is None:
                row["value"] = value(first, seg)
                sources.append((name, seg_index, "", *source(first, seg)))
            else:
                row |= {a: value(c, seg) for a, c in columns.items()}
                sources += [(name, seg_index, a, *source(c, seg)) for a, c in columns.items()]
            rows_out.append(row)
    return terms, [label for label, *_ in groups], rows_out, sources


def _nest_source(path: list, template, seg, templated: bool, coefs) -> tuple[str, bool]:
    """A nest's scale is the product of the coefficients down its path: one number for every nest with the same path
    of ActivitySim coefficients. Held when ActivitySim holds all of them."""
    held: frozenset[str] = getattr(coefs, "held", frozenset())
    names = [(template[c][seg] if templated and template and c in template else c) for c in path]
    names = [n for n in names if isinstance(n, str)]
    return (ties.NEST + " x ".join(names), all(n in held for n in names)) if names else ("", True)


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
