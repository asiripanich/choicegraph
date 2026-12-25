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
  x.map({a: 1, b: 2})               -> where(x == a, 1, where(x == b, 2, a blank))
  code.str[0], code.str[0:2]        -> left(code, 1), left(code, 2)
  other_than(df.household_id, cond) -> household.n_<cond> - cond > 0
  _tmp@expr temporaries             -> inlined
"""

from __future__ import annotations

import ast
import copy
import math
import re
from collections.abc import Callable, Collection, Mapping
from typing import Any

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


class Translator(ast.NodeTransformer):
    """Translates the expressions of one file, a row at a time.

    constants:    name -> a number, a list or a table; one with a name of its own (constants.py) is written c.name
    names:        column -> 'ns.column', or the value it has in every row (e.g. {'start': 'alt.start'})
    default_ns:   the namespace of every other column
    flags:        what the import knows of the chooser: 'has:column' -> whether it has it, 'reindex:table:key' -> the
                  namespace of the table's row that the key names, 'count:column' -> the column that counts the ids that
                  the text of this one joins ...
    coefficients: a coefficient that an expression may read by name -> what it reads there

    numbers:      the columns known to hold numbers, as 'ns.column'
    members:      a condition on persons -> the name of the households column that counts those who meet it
    missing:      a column that the project has in another form, as 'ns.column' -> when ActivitySim's is a blank, or -1

    made:   what the rows before this one made, name -> what it reads as: the caller adds each row's
    reach:  the columns that reindex made of the chooser, read through a link: name -> 'link.column'
    absent: the columns that df.get(name, default) read: name -> the value for a chooser that has no such column
    remark: what the report has to say of the row translated last, which does not do what it seems to
    """

    BLANK: ast.expr = ast.BinOp(ast.Constant(0), ast.Div(), ast.Constant(0))  # a missing number, which stops a run
    BARE: tuple[str, ...] = ("df", "np", "pd")  # a row may only read something of these

    def __init__(
        self,
        constants: Mapping,
        names: Mapping[str, str | float] | None = None,
        *,
        default_ns: str = "chooser",
        flags: Mapping[str, Any] | None = None,
        coefficients: Mapping[str, ast.expr] | None = None,
        numbers: Collection[str] = (),
        members: Callable[[ast.expr], str] | None = None,
        missing: Mapping[str, ast.expr] | None = None,
    ):
        self.constants, self.names, self.default_ns = constants, names or {}, default_ns
        self.flags, self.coefficients = flags or {}, coefficients or {}
        self.numbers, self.members, self.missing = numbers, members, missing or {}
        self.remark = ""
        self.made: dict[str, ast.expr] = {}
        self.reach: dict[str, str] = {}
        self.absent: dict[str, Any] = {}

    def translate(self, text: str) -> ast.expr:
        """One row's expression in choicegraph's names. An ImportError_ says why it has none."""
        text, self.remark = text.strip(), ""
        try:  # an @ row is Python's; the others are pandas.eval's
            return self.visit(parse(text.removeprefix("@"), python=text.startswith("@")))
        except UNREADABLE as exc:
            raise ImportError_(str(exc)) from exc

    # ---- names
    def _data(self, name: str, *, column: bool = False, code: bool = False) -> ast.expr:
        """What a name reads as. column: it is written df.name, so it is no coefficient and no constant; code: it is
        only compared for being equal, so a constant is its plain number."""
        if name in self.made:
            return self.made[name]
        if name in self.names:
            target = self.names[name]
            return ast.Constant(target) if isinstance(target, (int, float)) else attribute(*target.split(".", 1))
        if not column and name in self.coefficients:
            return self.coefficients[name]
        if column or name not in self.constants:
            return self.own_column(name)
        v = self.constants[name]
        if isinstance(v, (list, tuple)):
            return ast.List([ast.Constant(x) for x in v], ast.Load())
        if isinstance(v, dict):
            raise ImportError_(f"constant {name} is a mapping")
        if not isinstance(v, Named):
            return ast.Constant(v)
        if code:
            v.book.inline(v)
            return ast.Constant(plain(v))
        return attribute("c", v.book.use(v))

    def own_column(self, name: str) -> ast.expr:
        """A column of the chooser."""
        return attribute(self.default_ns, name)

    def blank(self, x: ast.expr) -> ast.expr:
        """x.isna()."""
        if ast.unparse(x) in self.missing:
            return self.missing[ast.unparse(x)]
        if ast.unparse(x) in BLANKS:
            return ast.Constant(True)
        return ast.Constant(False) if isinstance(x, ast.Constant) else call("isnull", x)

    def has_column(self, name: str) -> bool:
        """Does the chooser have a column of this name (df.get reads it only then)."""
        return name in self.made or name in self.names or bool(self.flags.get(f"has:{name}"))

    def _named_table(self, name: str) -> "NamedTable | None":
        """The named table a bare name stands for (a data name of the same spec takes its place)."""
        if name in self.made or name in self.names or name in self.coefficients:
            return None
        v = self.constants.get(name)
        return v if isinstance(v, NamedTable) else None

    def _lookup(self, table: "NamedTable", key: ast.expr) -> ast.expr | None:
        """c.name[key]: the table read by the column the expression indexes by. A spec indexes a table only by a
        column, so a key that is computed (a derived density class) gets None: the caller writes the values out."""
        if not (isinstance(key, ast.Attribute) and isinstance(key.value, ast.Name)):
            table.book.computed_key(table)
            return None
        return ast.Subscript(attribute("c", table.book.use(table)), key, ast.Load())

    def visit_Name(self, node, code: bool = False):
        if node.id in self.BARE:
            raise ImportError_(f"bare {node.id}")
        if node.id in self.flags:
            return ast.Constant(self.flags[node.id])
        return self._data(node.id, code=code)

    def visit_IfExp(self, node):
        test = self.visit(node.test)
        if isinstance(test, ast.Constant):  # resolved at import time (e.g. 'tour_type' in df.columns)
            return self.visit(node.body) if test.value else self.visit(node.orelse)
        return call("where", test, self.visit(node.body), self.visit(node.orelse))

    def visit_Attribute(self, node):
        if isinstance(node.value, ast.Name) and node.value.id == "df":
            return self._data(node.attr, column=True)
        if isinstance(node.value, ast.Name) and node.value.id == "np" and node.attr in NP_CONSTANTS:
            return ast.Constant(NP_CONSTANTS[node.attr])
        if ast.unparse(node) in ("np.nan", "np.NaN"):
            return self.BLANK
        if isinstance(node.value, ast.Name) and node.value.id in ("np", "pd"):
            raise ImportError_(f"{node.value.id}.{node.attr} outside a call")
        if node.attr == "values":  # a column without its index
            return self.visit(node.value)
        raise ImportError_(f"attribute {ast.unparse(node)}")

    def visit_Subscript(self, node):
        v = node.value
        key = node.slice
        if isinstance(v, ast.Name) and v.id == "df" and isinstance(key, ast.Constant) and isinstance(key.value, str):
            return self._data(key.value, column=True)
        if isinstance(v, ast.Name) and (table := self._named_table(v.id)) is not None:
            if (found := self._lookup(table, self.visit(key))) is not None:
                return found
            raise ImportError_(f"constant {v.id} is a mapping read by a computed value")
        if isinstance(v, ast.Name) and v.id in SKIM_NS:
            return attribute(SKIM_NS[v.id], "__".join(skim_of(node)))
        if isinstance(v, ast.Attribute) and v.attr == "str" and (n := _first_letters(key)):
            return call("left", self.visit(v.value), ast.Constant(n))
        raise ImportError_(f"subscript {ast.unparse(node)}")

    def visit_BinOp(self, node):
        left, right = self.visit(node.left), self.visit(node.right)
        if isinstance(node.op, (ast.BitAnd, ast.BitOr)) and (_is_number(left) or _is_number(right)):
            out = _of_bits(node.op, left, right)
            if isinstance(out, ast.Constant):
                self.remark = (
                    f"Python reads `{ast.unparse(node)}` before the comparison beside it, and it is {out.value!r} for "
                    "every row. The import keeps that; parentheses around the comparison would change it"
                )
            return out
        if isinstance(node.op, ast.BitAnd):
            return ast.BoolOp(ast.And(), [left, right])
        if isinstance(node.op, ast.BitOr):
            for flag, other in ((left, right), (right, left)):
                if isinstance(flag, ast.Constant) and isinstance(flag.value, bool):
                    return flag if flag.value else other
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
        if (nxt := self.next_tour_type(node)) is not None:
            return self.visit(nxt)
        if (
            len(node.ops) == 1
            and isinstance(node.ops[0], ast.In)
            and isinstance(node.left, ast.Constant)
            and isinstance(node.left.value, str)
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
            and isinstance(node.left.value, str)
            and isinstance(node.comparators[0], ast.Name)
        ):
            key = f"has:{node.comparators[0].id}.{node.left.value}"
            if key not in self.flags:
                raise ImportError_(f"no flag for {ast.unparse(node)}")
            return ast.Constant(self.flags[key])
        exact = [isinstance(op, (ast.Eq, ast.NotEq, ast.In, ast.NotIn)) for op in node.ops]
        left, *comps = (  # a constant that is compared like this is a code
            self.visit_Name(o, code=True)
            if isinstance(o, ast.Name) and any(exact[max(i - 1, 0) : i + 1])
            else self.visit(o)
            for i, o in enumerate([node.left, *node.comparators])
        )
        out = []
        for op, c in zip(node.ops, comps):
            if isinstance(op, (ast.In, ast.NotIn)):
                if not isinstance(c, (ast.List, ast.Tuple)):
                    raise ImportError_("'in' needs a list")
                eq = isin(left, c.elts)
                out.append(ast.UnaryOp(ast.Not(), eq) if isinstance(op, ast.NotIn) else eq)
            elif isinstance(op, ast.Lt) and _is_zone(left) and isinstance(c, ast.Constant) and c.value == 0:
                out.append(call("isnull", left))  # ActivitySim's -1 for no zone is a null here
            else:
                out.append(self._compared(left, op, c))
            left = c
        return out[0] if len(out) == 1 else ast.BoolOp(ast.And(), out)

    def _compared(self, left: ast.expr, op: ast.cmpop, right: ast.expr) -> ast.expr:
        """left op right. A number is equal to no text in pandas: `industry == '20'` of a column of numbers is never
        true, and choicegraph refuses to compare the two."""
        if isinstance(op, ast.Eq) and ast.unparse(left) in self.missing and getattr(right, "value", None) == "":
            return ast.Constant(False)  # it is a blank where there is none, and no empty text
        if isinstance(op, (ast.Gt, ast.GtE)) and (gone := self.missing.get(ast.unparse(left))) is not None:
            return ast.BoolOp(ast.And(), [_negated(gone), ast.Compare(left, [op], [right])])
        for number, text in ((left, right), (right, left)):
            if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(getattr(text, "value", None), str):
                if _is_number(number) or ast.unparse(number) in self.numbers:
                    column = ast.unparse(number).split(".")[-1]
                    self.remark = f"`{column}` is a number, and it is compared with a text, which it is never equal to"
                    return ast.Constant(isinstance(op, ast.NotEq))
        return ast.Compare(left, [op], [right])

    def next_tour_type(self, node) -> ast.AST | None:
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
        keyname = ast.unparse(key)
        ns = self.flags.get(f"reindex:{table}:{keyname}")
        if ns is None:
            raise ImportError_(f"no namespace for reindex({table}, {keyname})")
        if ns.startswith("link:"):  # the chooser's person or tour: a chooser column that reads it through the link
            name = f"{ns[5:]}_{col}"
            self.reach[name] = f"{ns[5:]}.{col}"
            return attribute(self.default_ns, name)
        return attribute(ns, col)

    def visit_Call(self, node):
        if (special := self._special(node)) is not None:
            return special
        args = [self.visit(a) for a in node.args]
        options = {k.arg: self.visit(k.value) for k in node.keywords}
        out: ast.expr | None = None
        match node.func:
            case ast.Attribute(ast.Name("np"), name):
                out = numpy_call(name, args, options)
            case ast.Attribute(column, "isna" | "isnull"):
                out = self.blank(self.visit(column))
            case ast.Attribute(column, "notna" | "notnull"):
                out = _negated(self.blank(self.visit(column)))
            case ast.Attribute(column, name):
                out = _method(self.visit(column), name, args, options)
            case ast.Name("abs" | "min" | "max" as name):
                out = call(name, *args)
        if out is None:
            raise ImportError_(f"call {ast.unparse(node)}")
        return out

    def _special(self, node: ast.Call) -> ast.expr | None:
        """A call that means more than its arguments' values: its own tree says what it reads."""
        match node:
            case ast.Call(ast.Attribute(ast.Name("df"), "get"), [ast.Constant(str(name)), default, *_]) | ast.Call(
                ast.Attribute(ast.Name("df"), "get"), [ast.Constant(str(name))], [ast.keyword("default", default)]
            ):  # a column that only a model this project does not import would add: the default stands for it
                if not self.has_column(name):
                    return self.visit(default)
                if isinstance(default, ast.Constant):
                    self.absent[name] = default.value
                return self._data(name)
            case ast.Call(ast.Attribute(ast.Name("size_terms"), "get"), args):
                if [ast.unparse(a) for a in args[1:]] != ["df.purpose"]:
                    raise ImportError_("a size term that is not by the trip's purpose")
                return attribute("chooser", "size_term")  # location.py writes it out
            case ast.Call(ast.Attribute(ast.Name("tt"), name), args):
                return _timetable_call(name, args)
            case ast.Call(ast.Name("setting"), [ast.Constant(str(name))]):
                return ast.Constant(self.constants[f"setting:{name}"])
            case ast.Call(ast.Name("reindex"), [source, key]):
                return self._reindexed(source, key)
            case ast.Call(ast.Attribute(ast.Name("pd"), "cut"), [x, *_], keywords):
                options = {k.arg: k.value for k in keywords}
                bins, labels = self._literal(options["bins"]), self._literal(options["labels"])
                return _cut(self.visit(x), bins, labels, options)
            case ast.Call(ast.Name("other_than"), [key, cond]):
                return self.other_than(key, cond)
            case ast.Call(ast.Attribute(ast.Name("pd"), "Series"), [x, *_]):  # a column with the rows' index
                return self.visit(x)
            case ast.Call(ast.Attribute(ast.Name("np" | "pd"), "isnan" | "isna" | "isnull"), [x]):
                return self.blank(self.visit(x))
            case ast.Call(ast.Attribute(ast.Name("pd"), "notna" | "notnull"), [x]):
                return _negated(self.blank(self.visit(x)))
            case ast.Call(ast.Attribute(x, "map"), [table, *_]):
                return self._mapped(x, table)
            case ast.Call(ast.Attribute(ast.Name(skims), "reverse" | "max" as how)) if skims in SKIM_NS:
                skim = "__".join(skim_of(node))
                back = attribute("do", skim)
                return back if how == "reverse" else call("max", attribute("od", skim), back)
            case ast.Call(ast.Attribute(_, "lognormal_for_df"), _, keywords):
                # MTC's TNC/taxi wait-time sd are all zero: the draw is the mean (scale=True), so it is deterministic
                if self.flags.get("lognormal_sd_zero"):
                    return self.visit({k.arg: k.value for k in keywords}["mu"])
                raise ImportError_("random draw in an expression")
            case ast.Call(ast.Attribute(x, "astype")) if ast.unparse(x) != "np":
                return _as_type(self.visit(x), node)
            case ast.Call(ast.Attribute(x, "apply"), [ast.Attribute(ast.Name("np")) as function]):
                return self.visit(ast.Call(function, [x], []))  # column.apply(np.log1p): the function of the column
            case ast.Call(
                ast.Attribute(ast.Call(ast.Attribute(x, "fillna"), [ast.Constant("")]), "apply"), [ast.Lambda() as f]
            ) if (
                ast.unparse(f) == "lambda x: len(x.split('_'))"
            ):  # ids joined by _: a column of the project counts them
                if (count := self.flags.get(f"count:{ast.unparse(x).removeprefix('df.')}")) is None:
                    raise ImportError_(f"no column counts the parts of {ast.unparse(x)}")
                self.remark = (
                    "ActivitySim counts 1 also for a text without any id (Python splits '' into one part), so it does"
                )
                return call("max", self._data(count, column=True), ast.Constant(1))
        return None

    def other_than(self, key: ast.expr, cond: ast.expr) -> ast.expr:
        """other_than(df.household_id, cond): is there another person in the household for whom cond holds."""
        if self.members is None or ast.unparse(key) not in ("persons.household_id", "df.household_id"):
            raise ImportError_(f"other_than over {ast.unparse(key)}")
        others = ast.BinOp(attribute("household", self.members(cond)), ast.Sub(), self.visit(cond))
        return ast.Compare(others, [ast.Gt()], [ast.Constant(0)])

    def _mapped(self, x: ast.expr, arg: ast.expr) -> ast.expr:
        """x.map({a: 1, b: 2}), x.map(NAME) or x.map({k: v for k, v in NAME.items()}), where setting('name') may stand for NAME: the value
        of each key, and a blank for a key the table does not have."""
        named = arg
        match arg:
            case ast.DictComp(generators=[ast.comprehension(iter=ast.Call(ast.Attribute(source, "items")))]):
                named = source
        table: Any = None
        match named:
            case ast.Name(name):
                table = self.constants.get(name)
            case ast.Call(ast.Name("setting"), [ast.Constant(str(name))]):
                table = self.constants.get(f"setting:{name}")
            case ast.Dict():
                table = ast.literal_eval(named)
        if not isinstance(table, dict):
            raise ImportError_(f"map over {ast.unparse(arg)}")
        key = self.visit(x)
        if isinstance(table, NamedTable) and (found := self._lookup(table, key)) is not None:
            return found
        out = self.BLANK
        for k, v in reversed(list(table.items())):
            out = call("where", ast.Compare(key, [ast.Eq()], [ast.Constant(k)]), ast.Constant(v), out)
        return out

    def _literal(self, node: ast.expr) -> Any:
        """The value of a number, a text, np.inf, a constant's name, or a list of them."""
        match node:
            case ast.List(elts) | ast.Tuple(elts):
                return [self._literal(e) for e in elts]
            case ast.Name(name):
                return plain(self.constants[name])
        return ast.literal_eval(ast.unparse(node).replace("np.inf", "1e300"))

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
TT_COUNTS = ("tt.adjacent_before", "tt.adjacent_after", "tt.remaining", "tt.longest_free")  # the others are flags


def skim_of(lookup: ast.Subscript | ast.Call) -> tuple[str, ...]:
    """The skim that od_skims[key] or od_skims.reverse(key) names: 'X' is skim X at the model's period; ('X', 'MD') is
    X at MD (ActivitySim's od_skims[('SOV_TIME', 'MD')]; the store names a matrix at a period NAME__PERIOD)."""
    match lookup.slice if isinstance(lookup, ast.Subscript) else lookup.args[-1]:
        case ast.Constant(str(name)):
            return (name,)
        case ast.Tuple([ast.Constant(str(name)), ast.Constant(str(period))]):
            return name, period
    raise ImportError_(f"skim lookup that is not a name or a (name, period) pair {ast.unparse(lookup)}")


def _timetable_call(name: str, args: list[ast.expr]) -> ast.expr:
    """tt.<method>(owner, start or end) as tt.<feature>."""
    if name not in TT_CALLS:
        raise ImportError_(f"timetable call tt.{name}")
    feature, hours = TT_CALLS[name]
    got = tuple(a.attr if isinstance(a, ast.Attribute) else getattr(a, "id", "?") for a in args[1:])
    if got != hours:
        raise ImportError_(f"tt.{name} with hours {got}, expected {hours}")
    return attribute("tt", feature)


def numpy_call(name: str, args: list[ast.expr], options: dict) -> ast.expr:
    """np.name(*args)."""
    if name == "log1p":
        return call("log", ast.BinOp(ast.Constant(1), ast.Add(), args[0]))
    if name == "log10" and len(args) == 1:
        return ast.BinOp(call("log", args[0]), ast.Div(), ast.Constant(math.log(10)))
    if name in ("fmin", "fmax") and len(args) == 2 and not options:  # a blank on one side gives the other
        x, y = args
        return call(name[1:], _filled(x, y), _filled(y, x))
    if name in NP_FUNCS:
        if options:
            raise ImportError_(f"np.{name} with keywords")
        if name == "where" and isinstance(args[0], ast.Constant):
            return args[1] if args[0].value else args[2]
        if name == "where" and ast.unparse(args[0]) == f"isnull({ast.unparse(args[2])})":
            return _filled(args[2], args[1])
        return call(NP_FUNCS[name], *args)
    if re.fullmatch(r"(int|float)\d+", name) and len(args) == 1 and not options:
        return _truncated(args[0]) if name.startswith("int") else args[0]
    raise ImportError_(f"np.{name}")


def _method(x: ast.expr, name: str, args: list[ast.expr], options: dict) -> ast.expr | None:
    """x.name(*args) of a column x; None for arguments it does not take here."""
    if name == "isin":
        if not isinstance(args[0], (ast.List, ast.Tuple)):
            raise ImportError_(".isin needs a literal list")
        return isin(x, args[0].elts)
    if name == "between":
        ends = {**dict(zip(("left", "right", "inclusive"), args, strict=False)), **options}
        which = getattr(ends.get("inclusive", ast.Constant("both")), "value", None)
        if which not in ("both", "left", "right", "neither") or not {"left", "right"} <= set(ends):
            return None
        lower, upper = (ast.LtE() if which in ("both", side) else ast.Lt() for side in ("left", "right"))
        return ast.Compare(ends["left"], [lower, upper], [x, ends["right"]])
    if name == "clip":
        ends = {**dict(zip(("lower", "upper"), args, strict=False)), **options}
        if "lower" in ends:
            x = call("max", x, ends["lower"])
        return call("min", x, ends["upper"]) if "upper" in ends else x
    if name == "replace" and len(args) == 2 and all(isinstance(a, ast.Constant) for a in args):
        return call("where", ast.Compare(x, [ast.Eq()], [args[0]]), args[1], x)
    if name == "fillna":
        return _filled(x, args[0]) if len(args) == 1 and not options else None
    if name == "where" and len(args) == 2:  # x.where(cond, other): x where cond holds
        return call("where", args[0], x, args[1])
    raise ImportError_(f"method .{name}")


def call(name: str, *args: ast.expr) -> ast.Call:
    return ast.Call(ast.Name(name, ast.Load()), list(args), [])


def identifier(name: str) -> str:
    """A column's name as an expression can write it: vehicle_occup_3.5 is vehicle_occup_3_5."""
    return re.sub(r"\W", "_", name)


def attribute(owner: str, name: str) -> ast.Attribute:
    return ast.Attribute(ast.Name(owner, ast.Load()), name, ast.Load())


def _first_letters(key: ast.expr) -> int:
    """How many letters `[0]` or `[0:n]` takes from the start of a text; 0 for any other place in it."""
    match key:
        case ast.Constant(0):
            return 1
        case ast.Slice(None | ast.Constant(0), ast.Constant(int(n)), None) if n > 0:
            return n
    return 0


def _negated(x: ast.expr) -> ast.expr:
    return ast.Constant(not x.value) if isinstance(x, ast.Constant) else ast.UnaryOp(ast.Not(), x)


def _is_zone(x: ast.expr) -> bool:
    """Is a translated expression a column of zones (workplace_zone_id)."""
    return isinstance(x, (ast.Name, ast.Attribute)) and ast.unparse(x).endswith("zone_id")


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
    return isinstance(x, ast.BinOp) or ast.unparse(x) in TT_COUNTS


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
    return call("where", ast.Compare(x, [ast.GtE()], [ast.Constant(0)]), ast.BinOp(x, ast.FloorDiv(), one), up)


def _as_type(x: ast.expr, node: ast.Call) -> ast.expr:
    """x.astype(int), float or bool: the value it gives. Numbers are computed in double precision, so a float stays."""
    text = " ".join(ast.unparse(a) for a in [*node.args, *(k.value for k in node.keywords)])
    kind = text.strip("'\"").removeprefix("np.").removeprefix("pd.").lower()
    if re.fullmatch(r"u?int\d*(dtype\(\))?", kind):
        return call("to_number", x) if isinstance(x, ast.Call) and ast.unparse(x.func) == "left" else _truncated(x)
    if re.fullmatch(r"float\d*(dtype\(\))?", kind):
        return x
    if kind.startswith("bool"):
        return x if _is_flag(x) else ast.Compare(x, [ast.NotEq()], [ast.Constant(0)])
    if kind.endswith(".dtype"):  # the categories of another column: a value stays itself
        return x
    raise ImportError_(f"astype({text})")


def _filled(x: ast.expr, value: ast.expr) -> ast.expr:
    """x.fillna(value)."""
    if isinstance(x, ast.Constant) or (isinstance(x, ast.Call) and ast.unparse(x.func) == "count"):
        return x  # never blank
    if (whole := _with_other(x, value)) is not None:
        return whole
    if isinstance(value, ast.Constant) and isinstance(value.value, str):  # isnull is of numbers
        return call("where", ast.Compare(x, [ast.Eq()], [x]), x, value)
    return call("where", call("isnull", x), value, x)


BLANKS = ("None", "0 / 0")


def _with_other(x: ast.expr, value: ast.expr) -> ast.expr | None:
    """.map()'s where(x == a, 1, where(x == b, 2, blank)) with `value` for its blank; None for anything else."""
    if ast.unparse(x) in BLANKS:
        return value
    if isinstance(x, ast.Call) and ast.unparse(x.func) == "where":
        other = _with_other(x.args[2], value)
        if other is value and ast.unparse(x.args[1]) == ast.unparse(value):
            return value
        if other is not None and isinstance(x.args[1], ast.Constant):
            return call("where", x.args[0], x.args[1], other)
    return None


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
        out = call("where", test, ast.Constant(label), out)
    return out


def isin(obj: ast.expr, elts: list[ast.expr]) -> ast.expr:
    """obj == a or obj == b ...: specs have no `in`."""
    eqs: list[ast.expr] = [ast.Compare(obj, [ast.Eq()], [e]) for e in elts]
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


def parse(text: str, *, python: bool = False) -> ast.expr:
    """The tree of an expression as pandas.eval reads it, or as Python does."""
    text = " ".join(text.split())
    if not python and ("&" in text or "|" in text):
        text = _pandas_precedence(text)
    text = re.sub(r"\s*&\s*not\b", " and not", re.sub(r"\s*\|\s*not\b", " or not", text))  # as in `a & not b`
    return ast.parse(text, mode="eval").body


class _Settled(ast.NodeTransformer):
    """A comparison with a blank is false in pandas, and != is true; in a column of choicegraph's it is a blank. A test
    of where() may stay as it is: a blank takes its other branch, unless the test turns it around."""

    def test(self, node: ast.expr) -> ast.expr:
        if isinstance(node, ast.BoolOp):
            return ast.BoolOp(node.op, [self.test(value) for value in node.values])
        if isinstance(node, ast.Compare) and not isinstance(node.ops[0], ast.NotEq):
            return node
        return self.visit(node)

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id == "where":
            return call("where", self.test(node.args[0]), *map(self.visit, node.args[1:]))
        return self.generic_visit(node)

    def visit_BoolOp(self, node):
        compares = any(
            isinstance(n, ast.Compare) for value in node.values for n in [value, *getattr(value, "values", [])]
        )
        test = self.test(node)
        return call("where", test, ast.Constant(True), ast.Constant(False)) if compares else test

    def visit_Compare(self, node):
        if isinstance(node.ops[0], ast.NotEq) and len(node.ops) == 1:
            return ast.UnaryOp(ast.Not(), self.visit(ast.Compare(node.left, [ast.Eq()], node.comparators)))
        return call("where", node, ast.Constant(True), ast.Constant(False))


def settled(tree: ast.expr) -> ast.expr:
    """tree as a column that is never a blank for a comparison with one."""
    return _Settled().visit(copy.deepcopy(tree))


def guarded(tree: ast.expr, blanks: Collection[str]) -> ast.expr:
    """A rule of availability: whose comparisons with a blank of one of `blanks` are false, as in pandas, and != true: a
    rule that a blank decides stops the run."""

    class Guard(ast.NodeTransformer):
        def visit_Compare(self, node: ast.Compare) -> ast.expr:
            read = {ast.unparse(n): n for n in ast.walk(node) if isinstance(n, ast.Attribute) and n.attr in blanks}
            tests: list[ast.expr] = [call("isnull", n) for _, n in sorted(read.items())]
            if not tests:
                return node
            if isinstance(node.ops[0], ast.NotEq):
                return ast.BoolOp(ast.Or(), [*tests, node])
            return ast.BoolOp(ast.And(), [*(ast.UnaryOp(ast.Not(), test) for test in tests), node])

    return Guard().visit(copy.deepcopy(tree))


def blank_with(columns: dict[str, str], known: Collection[str]) -> set[str]:
    """`known`, columns of other tables that are a blank for some rows, and those of `columns` that are where one of them
    is."""
    blank = set(known)

    def says(node: ast.AST) -> bool:
        match node:
            case ast.Name(name) | ast.Attribute(_, name):
                return name in blank
            case ast.Call(ast.Name("where"), [test, value, _]) if "isnull(" in ast.unparse(test):
                return says(value)  # x.fillna(value)
            case ast.Call(ast.Name("where"), [_, *values]):
                return any(map(says, values))
        return any(map(says, ast.iter_child_nodes(node)))

    for name, text in columns.items():
        if says(ast.parse(f"({text})", mode="eval").body):
            blank.add(name)
    return blank


def inlined(tree: ast.expr, name: str, old: ast.expr) -> ast.expr:
    """tree with `name` written out as the expression `old`."""

    class Inline(ast.NodeTransformer):
        def visit_Name(self, node):
            return copy.deepcopy(old) if node.id == name else node

    return Inline().visit(copy.deepcopy(tree))
