"""ActivitySim's pandas expressions as choicegraph expressions.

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
"""

from __future__ import annotations

import ast
import copy
import math
import re

from polars.exceptions import PolarsError

from choicegraph.expressions import BINARY

from .constants import Named, NamedTable, plain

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


# What a config that is not as expected raises on its way to a spec: its rows are any Python, its files any table.
UNREADABLE = (ValueError, LookupError, AttributeError, TypeError, SyntaxError, NotImplementedError, PolarsError)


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
    """One expression of a spec or a preprocessor in choicegraph's names. An ImportError_ says why it has none."""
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
    tr = _Translate(constants, names, temps, default_ns, flags, locals_)
    tr.coef_values, tr.segment = coef_values or {}, segment
    if reach is not None:
        tr.reach = reach
    try:
        return ast.fix_missing_locations(tr.visit(ast.parse(text, mode="eval").body))
    except UNREADABLE as exc:
        raise ImportError_(str(exc)) from exc


def inlined(tree: ast.AST, name: str, old: ast.AST) -> ast.AST:
    """tree with `name` written out as the expression `old`."""

    class Inline(ast.NodeTransformer):
        def visit_Name(self, node):
            return copy.deepcopy(old) if node.id == name else node

    return ast.fix_missing_locations(Inline().visit(tree))
