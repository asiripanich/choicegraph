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
  x.astype(int)                     -> x without its fraction; a column is taken to be whole unless its data file has fractions
  x.map({a: 1, b: 2})               -> where(x == a, 1, where(x == b, 2, a blank))
  code.str[0], code.str[0:2]        -> left(code, 1), left(code, 2)
  other_than(df.household_id, cond) -> household.n_<cond> - cond > 0
  _tmp@expr temporaries             -> inlined
"""

from __future__ import annotations

import ast
import copy
import functools
import math
import re
from collections.abc import Callable, Collection, Mapping
from typing import Any

from polars.exceptions import PolarsError

from choicegraph.core.tables.table_formulas import one_line
from choicegraph.expressions import BINARY

from .constants import Named, NamedList, NamedTable, plain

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
    "opt_skims": "ov",
    "pd_skims": "vd",  # parking zone to the destination
    "pdt_skims": "vd",
    "olt_skims": "ov",  # origin to the park and ride lot, at the out period
    "ol_skims": "ov",
    "ldt_skims": "vd",  # the lot to the destination
    "ld_skims": "vd",
    "dlt_skims": "dv",  # and back, at the in period
    "lot_skims": "vo",
}


# Every call that a translator reads: how many arguments it may have, the least and the most, and its keywords. `parse`
# refuses a row with any other, so nothing that a call holds goes unread.
CALLS: dict[str, tuple[int, int, tuple[str, ...]]] = {
    **dict.fromkeys(("abs", "absolute", "sqrt", "sin", "cos", "log", "log10", "log1p", "exp", "isnan"), (1, 1, ())),
    **dict.fromkeys(("minimum", "maximum", "fmin", "fmax", "other_than", "replace"), (2, 2, ())),
    **dict.fromkeys(("isna", "isnull", "notna", "notnull"), (0, 1, ())),
    **dict.fromkeys(
        ("astype", "isin", "fillna", "apply", "reverse", "groupby", "set_index", "query", "split"), (1, 1, ())
    ),
    **dict.fromkeys(("size", "sum", "mean", "mode", "items"), (0, 0, ())),
    **dict.fromkeys(("setting", "shift", "skim_time_period_label"), (1, 1, ())),
    "min": (2, 9, ()),
    "max": (1, 9, ()),  # od_skims.max('DIST')
    "where": (2, 3, ()),  # x.where(cond, other)
    "clip": (0, 3, ("lower", "upper")),
    "between": (0, 3, ("left", "right", "inclusive")),
    "get": (1, 2, ("default",)),
    "map": (1, 1, ("na_action",)),
    "len": (0, 1, ()),
    "contains": (1, 1, ("na",)),
    "reindex": (1, 2, ()),
    "reindex_i": (2, 2, ()),
    "lookup": (3, 3, ()),
    "cut": (1, 1, ("bins", "labels", "right", "include_lowest")),
    "Series": (1, 2, ("index",)),
    "zeros": (1, 1, ("dtype",)),
    "ones": (1, 1, ("dtype",)),
    "lognormal_for_df": (1, 1, ("mu", "sigma", "broadcast", "scale")),
    "merge": (2, 2, ("left_on", "right_index", "how")),
}


class ImportError_(ValueError):
    pass


# What a config that is not as expected raises on its way to a spec: its rows are any Python, its files any table.
UNREADABLE = (ValueError, LookupError, AttributeError, TypeError, SyntaxError, NotImplementedError, PolarsError)


INFINITE = 1e300  # np.inf, as an end of pd.cut's bins


class Translator(ast.NodeTransformer):
    """Translates the expressions of one file, a row at a time.

    constants:    name -> a number, a list or a table; one with a name of its own (constants.py) is written c.name
    names:        column -> 'ns.column', or the value it has in every row (e.g. {'start': 'alt.start'})
    default_ns:   the namespace of every other column
    flags:        what the import knows of the chooser: 'has:column' -> whether it has it, or a condition on the
                  chooser that says so where a spec has choosers of several kinds, 'reindex:table:key' -> the
                  namespace of the table's row that the key names, 'count:column' -> the column that counts the ids that
                  the text of this one joins ...
    coefficients: a coefficient that an expression may read by name -> what it reads there

    kinds:        a column's name -> what is known of its values (kind_of)
    members:      a condition on persons -> the name of the households column that counts those who meet it
    missing:      a column that the project has in another form, as 'ns.column' -> when ActivitySim's is a blank, or -1

    of_alternatives: ActivitySim's table has a row for each of a chooser's alternatives
    on_table:     the rows are of a file that makes columns of df. It gives them to df after its last row, so df.x is the
                  column from before the file, and the plain x what a row of the file gave

    made:   what the rows before this one made, name -> what it reads as: the caller adds each row's
    reach:  the columns that reindex made of the chooser, read through a link: name -> 'link.column'
    absent: the columns that df.get(name, default) read: name -> the value for a chooser that has no such column
    remarks: what the report has to say of the row translated last, which does not do what it seems to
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
        kinds: Mapping[str, str] | None = None,
        members: Callable[[ast.expr], str] | None = None,
        missing: Mapping[str, ast.expr] | None = None,
        on_table: bool = False,
        of_alternatives: bool = False,
    ):
        self.constants, self.names, self.default_ns = constants, names or {}, default_ns
        self.flags, self.coefficients = flags or {}, coefficients or {}
        self.kinds, self.members, self.missing = dict(kinds or {}), members, missing or {}
        self.on_table = on_table
        self.of_alternatives = of_alternatives
        self.remarks: list[str] = []
        self.python = True  # whether the row is Python's, or pandas.eval's
        self.asked: set[str] = set()  # the named tables that the row asks if they have a value
        self.made: dict[str, ast.expr] = {}
        self.zeros: set[str] = set()  # those of them that are 0 for every chooser
        self.reach: dict[str, str] = {}
        self.absent: dict[str, Any] = {}

    def translate(self, text: str) -> ast.expr:
        """One row's expression in choicegraph's names. An ImportError_ says why it has none."""
        text, self.remarks = text.strip(), []
        # an @ row is Python's, as those are that make columns; the others are pandas.eval's
        self.python = text.startswith("@") or self.on_table
        try:
            return self.read(parse(text.removeprefix("@"), python=self.python))
        except UNREADABLE as exc:
            raise ImportError_(str(exc)) from exc

    def read(self, row: ast.expr) -> ast.expr:
        """The tree of a row in choicegraph's names."""
        self.asked = self._asked(row)
        tree = self.visit(row)
        tree.asked = self.asked
        self.about_zones(tree)
        return tree

    def _asked(self, row: ast.expr) -> set[str]:
        """The named tables that a row asks if they have a value, itself or in what an earlier row made: c.NAME[key] stops
        the run at a key that the table does not have, where map(NAME).fillna(0) is 0."""
        if not any(isinstance(value, NamedTable) for value in self.constants.values()):
            return set()  # as for most rows

        def names(tree: ast.AST) -> set[str]:
            return {str(getattr(n, "id", getattr(n, "attr", ""))) for n in ast.walk(tree)}

        asked = {name for n in ast.walk(row) if isinstance(n, ast.Call) and _asks(n) for name in names(n)}
        tables = [self.constants.get(name) for name in asked]
        for name in asked & self.made.keys():
            tables += [getattr(node, "table", None) for node in ast.walk(self.made[name])]
        found = {table.cname for table in tables if isinstance(table, NamedTable)}
        for name in names(row) & self.made.keys():  # a row that reads _none, from _none@_wait.isna()
            found |= getattr(self.made[name], "asked", set())
        return found

    def say(self, remark: str) -> None:
        """Something that the report has to say of the row."""
        if remark not in self.remarks:
            self.remarks.append(remark)

    def about_zones(self, tree: ast.expr) -> None:
        """Say so if a row's expression holds the number of a zone, which is another zone's in ActivitySim. (Once: a later
        row that reads this one's column holds it too.)"""
        for node in ast.walk(tree):
            if _of_zone_numbers(node) and not hasattr(node, "said"):
                node.said = True  # type: ignore[attr-defined]
                self.say(ZONE_NUMBERS)

    def visit(self, node):
        """A node in choicegraph's names. A column remembers what is known of its values."""
        out = super().visit(node)
        name = out.attr if isinstance(out, ast.Attribute) else out.id if isinstance(out, ast.Name) else None
        if name in self.kinds and not hasattr(out, "kind"):
            out.kind = self.kinds[name]
        return out

    def generic_visit(self, node):
        if not isinstance(node, (ast.BoolOp, ast.Constant, ast.Tuple, ast.boolop, ast.expr_context)):
            raise ImportError_(f"{type(node).__name__} in {ast.unparse(node)}")
        return super().generic_visit(node)

    # ---- names
    def _data(self, name: str, *, column: bool = False, code: bool = False) -> ast.expr:
        """What a name reads as. column: it is written df.name, so it is no coefficient and no constant; code: it is
        only compared for being equal, so a constant is its plain number."""
        if name in self.made and not (column and self.on_table):
            made = self.made[name]
            return self._written_out(copy.deepcopy(made)) if self.asked else made
        if name in self.names:
            target = self.names[name]
            return ast.Constant(target) if isinstance(target, (int, float)) else attribute(*target.split(".", 1))
        if not column and name in self.coefficients:
            return self.coefficients[name]
        if column or name not in self.constants:
            return self.own_column(name)
        v = self.constants[name]
        if isinstance(v, (list, tuple)):
            listed = ast.List([ast.Constant(x) for x in v], ast.Load())
            if isinstance(v, NamedList):
                listed.named = v  # type: ignore[attr-defined]  # `x in` it is written `x in c.name`
            return listed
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
        made = name in self.made and not self.on_table
        return bool(self.flags.get(f"has:{name}", made or name in self.names))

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
        found = ast.Subscript(attribute("c", table.book.use(table)), key, ast.Load())
        found.table = table  # type: ignore[attr-defined]
        return self._written_out(found)

    def _written_out(self, tree: ast.expr) -> ast.expr:
        """tree with the tables written out that the row asks for a value, a blank for a key that they lack."""
        asked, blank = self.asked, self.BLANK

        class WriteOut(ast.NodeTransformer):
            def visit_Subscript(self, node):
                table = getattr(node, "table", None)
                if table is None or table.cname not in asked:
                    return node
                table.book.may_lack_a_key(table)
                return _from_table(table, node.slice, blank)

        return WriteOut().visit(tree)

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
        if ast.unparse(node) in ("df.index", "df.shape", "df.size", "df.values"):
            raise ImportError_(f"{ast.unparse(node)} is of ActivitySim's table, not a column of it")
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
                self.say(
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
            return ast.BoolOp(ast.Or(), [_as_and(left), _as_and(right)])
        if type(node.op) not in BINARY:
            raise ImportError_(f"operator in {ast.unparse(node)}")
        if isinstance(node.op, (ast.Mult, ast.Pow)) and any(map(_in_few_bits, (node.left, node.right))):
            self.say(
                "ActivitySim works this out in 8 or 16 bits, where a number that is too large becomes another one: 100 * 2 "
                "is -56 in 8 bits. The import keeps the number"
            )
        whole = isinstance(node.op, (ast.FloorDiv, ast.Mod))
        if whole and self.python and not self._never_zero(node.right, right):
            return self._whole_division(left, node.op, right)
        return ast.BinOp(left, node.op, right)

    def _never_zero(self, written: ast.expr, divisor: ast.expr) -> bool:
        """Is a divisor a number that is not 0."""
        value = getattr(divisor, "value", None)
        if isinstance(written, ast.Name) and ast.unparse(divisor).startswith("c."):
            value = plain(self.constants.get(written.id))
        return bool(value) and isinstance(value, (int, float))

    def _whole_division(self, x: ast.expr, op: ast.operator, y: ast.expr) -> ast.expr:
        """x // y and x % y of whole numbers where y is 0: pandas gives inf or a blank, and a kernel 0. (pandas.eval gives 0
        too, so a spec's row without @ stays as it is.)"""
        zero = ast.Compare(y, [ast.Eq()], [ast.Constant(0)])
        at_zero = ast.BinOp(x, ast.Div(), y) if isinstance(op, ast.FloorDiv) else self.BLANK
        return call("where", zero, at_zero, ast.BinOp(x, op, y))

    def visit_UnaryOp(self, node):
        operand = self.visit(node.operand)
        if isinstance(node.op, ast.Invert):
            if kind_of(operand) not in (FLAG, None):
                raise ImportError_(f"~ of a number works on its bits: {ast.unparse(node)}")
            return ast.UnaryOp(ast.Not(), operand)
        return ast.UnaryOp(node.op, operand)

    def visit_Compare(self, node):
        match node:
            case ast.Compare(ast.Call(ast.Attribute(column, "shift"), [by]), [ast.Eq()], [ast.Constant(str(want))]) if (
                ast.unparse(by) == "-1" and ast.unparse(column) in ("df.tour_type", "tour_type")
            ):
                return self.next_tour_type(column, want)
        if any(isinstance(side, ast.Constant) and side.value is None for side in node.comparators):
            raise ImportError_("a comparison with None holds for no row, blank or not: .isna() asks for a blank")
        if (
            len(node.ops) == 1
            and isinstance(node.ops[0], ast.In)
            and isinstance(node.left, ast.Constant)
            and isinstance(node.left.value, str)
            and isinstance(node.comparators[0], ast.Attribute)
            and node.comparators[0].attr == "columns"
        ):
            key = f"has:{node.left.value}"
            return self._flag(key, node)
        if (
            len(node.ops) == 1
            and isinstance(node.ops[0], ast.In)
            and isinstance(node.left, ast.Constant)
            and isinstance(node.left.value, str)
            and isinstance(node.comparators[0], ast.Name)
        ):
            return self._flag(f"has:{node.comparators[0].id}.{node.left.value}", node)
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
                eq = member_of(left, c)
                out.append(ast.UnaryOp(ast.Not(), eq) if isinstance(op, ast.NotIn) else eq)
            elif _is_zone(left) and (no := _no_zone(left, op, c)) is not None:
                if _of_zone_numbers(ast.Compare(left, [op], [c])):  # < 1: ActivitySim's first zone too
                    self.say(ZONE_NUMBERS)
                out.append(call("isnull", left) if no else _negated(call("isnull", left)))
            else:
                out.append(self._compared(left, op, c))
            left = c
        return out[0] if len(out) == 1 else ast.BoolOp(ast.And(), out)

    def _flag(self, key: str, node: ast.expr) -> ast.expr:
        """Whether a table has a column."""
        if key not in self.flags:
            raise ImportError_(f"the import does not know whether {ast.unparse(node)}")
        flag = self.flags[key]
        return with_kind(ast.parse(flag, mode="eval").body, FLAG) if isinstance(flag, str) else ast.Constant(flag)

    def _compared(self, left: ast.expr, op: ast.cmpop, right: ast.expr) -> ast.expr:
        """left op right. A number is equal to no text in pandas: `industry == '20'` of a column of numbers is never
        true, and choicegraph refuses to compare the two."""
        if isinstance(right, (ast.List, ast.Tuple)):
            raise ImportError_(f"{ast.unparse(left)} compared with a list")
        if isinstance(op, ast.Eq) and ast.unparse(left) in self.missing and getattr(right, "value", None) == "":
            return ast.Constant(False)  # it is a blank where there is none, and no empty text
        if isinstance(op, (ast.Gt, ast.GtE)) and (gone := self.missing.get(ast.unparse(left))) is not None:
            return ast.BoolOp(ast.And(), [_negated(gone), ast.Compare(left, [op], [right])])
        for number, text in ((left, right), (right, left)):
            if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(getattr(text, "value", None), str):
                if kind_of(number) in (NUMBER, FRACTION):
                    column = ast.unparse(number).split(".")[-1]
                    self.say(f"`{column}` is a number, and it is compared with a text, which it is never equal to")
                    return ast.Constant(isinstance(op, ast.NotEq))
        return ast.Compare(left, [op], [right])

    def next_tour_type(self, column: ast.expr, want: str) -> ast.expr:
        """df.tour_type.shift(-1) == 'work' in a spec: of a tour's rows, one for each start and end, the next is the same
        tour's too."""
        if not self.of_alternatives:
            raise ImportError_("shift reads the next row of ActivitySim's table, which is another chooser's")
        self.say(
            "`df.tour_type.shift(-1)` is the next row of ActivitySim's table, which here has a row for each start and end of "
            "a tour. So it is the tour's own type (but for the last of its rows, where it is the next chooser's), and the "
            "import reads it so, not as the type of the person's next tour"
        )
        return ast.Compare(self.visit(column), [ast.Eq()], [ast.Constant(want)])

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
            case ast.Name("min" | "max" as name) if len(args) == 1:
                raise ImportError_(f"{ast.unparse(node)} is one number for the whole of ActivitySim's table")
            case ast.Name("abs" | "min" | "max" as name) if len(args) == 1 or name != "abs":
                out = call(name, *args)
        if out is None:
            raise ImportError_(f"call {ast.unparse(node)}")
        return out

    def _special(self, node: ast.Call) -> ast.expr | None:
        """A call that means more than its arguments' values: its own tree says what it reads."""
        match node:
            case ast.Call(ast.Attribute(ast.Name("df"), "get"), [ast.Constant(str(name)), default]) | ast.Call(
                ast.Attribute(ast.Name("df"), "get"), [ast.Constant(str(name))], [ast.keyword("default", default)]
            ):  # a column that only a model this project does not import would add: the default stands for it
                if not self.has_column(name):
                    return self.visit(default)
                if isinstance(default, ast.Constant):
                    self.absent[name] = default.value
                return self.visit(ast.Attribute(ast.Name("df"), name))
            case ast.Call(ast.Attribute(ast.Name("size_terms"), "get"), args):
                if [ast.unparse(a) for a in args[1:]] != ["df.purpose"]:
                    raise ImportError_("a size term that is not by the trip's purpose")
                return attribute("chooser", "size_term")  # location.py writes it out
            case ast.Call(ast.Attribute(ast.Name("tt"), name), args):
                return _timetable_call(name, args)
            case ast.Call(ast.Name("setting"), [ast.Constant(str(name))]):
                if f"setting:{name}" not in self.constants:
                    raise ImportError_(f"settings.yaml has no {name}")
                return ast.Constant(self.constants[f"setting:{name}"])
            case ast.Call(ast.Name("reindex"), [source, key]):
                return self._reindexed(source, key)
            case ast.Call(ast.Attribute(ast.Name("pd"), "cut"), [x], keywords):
                return self._cut(self.visit(x), {str(k.arg): self._literal(k.value) for k in keywords})
            case ast.Call(ast.Attribute(ast.Call(ast.Attribute(ast.Name("pd"), "cut"), [x], keywords), "astype")):
                options = {str(k.arg): self._literal(k.value) for k in keywords}
                whole = "int" in ast.unparse(node.args[0])  # which a blank would stop, and a float keeps
                return _as_type(self._cut(self.visit(x), options, blank=not whole), node)
            case ast.Call(ast.Name("other_than"), [key, cond]):
                return self.other_than(key, cond)
            case ast.Call(ast.Attribute(ast.Name("pd"), "Series"), [x, *more]):  # a column with the rows' index
                index = [*more, *(k.value for k in node.keywords)]
                if not index or not ast.unparse(index[0]).endswith(".index"):
                    raise ImportError_(f"call {ast.unparse(node)}")
                return self.visit(x)
            case ast.Call(ast.Attribute(ast.Name("np" | "pd"), "isnan" | "isna" | "isnull"), [x]):
                return self.blank(self.visit(x))
            case ast.Call(ast.Attribute(ast.Name("pd"), "notna" | "notnull"), [x]):
                return _negated(self.blank(self.visit(x)))
            case ast.Call(ast.Attribute(x, "map"), [table]):  # na_action: a blank is no key of a table either way
                return self._mapped(x, table)
            case ast.Call(ast.Attribute(ast.Name(skims), "reverse" | "max" as how)) if skims in SKIM_NS:
                skim, there = "__".join(skim_of(node)), SKIM_NS[skims]
                if there not in (ways := {"od": "do", "do": "od"}):
                    raise ImportError_(f"{skims}.{how}: no name for the way back")
                back = attribute(ways[there], skim)
                return back if how == "reverse" else call("max", attribute(there, skim), back)
            case ast.Call(ast.Attribute(_, "lognormal_for_df"), _, keywords):
                given = {k.arg: k.value for k in keywords}
                if ast.unparse(given.get("scale", node)) == "True" and self._only_zero(self.visit(given["sigma"])):
                    return self.visit(given["mu"])  # MTC's waits for a taxi: with scale=True, mu is the draws' mean
                raise ImportError_(
                    f"a random draw, with a deviation ({ast.unparse(given.get('sigma', node))}) that is not 0: a mode "
                    "choice of the project draws none"
                )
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
                self.say(
                    "ActivitySim counts 1 also for a text without any id (Python splits '' into one part), so it does"
                )
                return call("max", self._data(count, column=True), ast.Constant(1))
        return None

    def _only_zero(self, x: ast.expr) -> bool:
        """Is a translated number 0 for every chooser, or a blank."""
        match x:
            case ast.Constant(value):
                return value == 0
            case ast.Name(name):
                return name in self.zeros
            case ast.Call(ast.Name("where"), [_, *values]):
                return all(ast.unparse(v) in BLANKS or self._only_zero(v) for v in values)
            case ast.Attribute(ast.Name("c"), name) | ast.Subscript(ast.Attribute(ast.Name("c"), name), _):
                value = plain(next(v for v in self.constants.values() if getattr(v, "cname", None) == name))
                return not any(value.values() if isinstance(value, dict) else [value])
        return False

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
            case ast.DictComp(
                ast.Name(key_), ast.Name(value_), [ast.comprehension(ast.Tuple([ast.Name(k), ast.Name(v)]), items, [])]
            ) if (key_, value_) == (k, v):
                match items:
                    case ast.Call(ast.Attribute(source, "items")):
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
        return _from_table(table, key, self.BLANK)

    def _cut(self, x: ast.expr, options: dict[str, Any], blank: bool = True) -> ast.expr:
        """pd.cut(x, bins=, labels=): the label of the bin, and a blank outside the bins or where x is one. right=False
        closes the bins on the left. blank: may x be one."""
        bins, labels, right = options["bins"], options["labels"], options.get("right", True)
        if not isinstance(right, bool) or not isinstance(labels, list) or len(labels) != len(bins) - 1:
            raise ImportError_("pd.cut with these options")
        ends = [ast.Constant(end) for end in bins]
        out: ast.expr = ast.Constant(labels[-1])
        if bins[-1] < INFINITE:
            out = call("where", ast.Compare(x, [ast.LtE() if right else ast.Lt()], [ends[-1]]), out, self.BLANK)
        elif blank:
            out = call("where", ast.Compare(x, [ast.Gt() if right else ast.GtE()], [ends[-2]]), out, self.BLANK)
        for end, label in reversed(list(zip(ends[1:-1], labels[:-1], strict=True))):
            test = ast.Compare(x, [ast.LtE() if right else ast.Lt()], [end])
            out = call("where", test, ast.Constant(label), out)
        if bins[0] > -INFINITE:
            closed = not right or options.get("include_lowest")  # is the first bin closed on the left
            out = call("where", ast.Compare(x, [ast.Lt() if closed else ast.LtE()], [ends[0]]), self.BLANK, out)
        return out

    def _literal(self, node: ast.expr) -> Any:
        """The value of a number, a text, np.inf, a constant's name, or a list of them."""
        match node:
            case ast.List(elts) | ast.Tuple(elts):
                return [self._literal(e) for e in elts]
            case ast.Name(name):
                return plain(self.constants[name])
        text = ast.unparse(node)
        try:
            return ast.literal_eval(re.sub(r"\bnp\.inf\b", repr(INFINITE), text))
        except ValueError:  # its words are the tree's, with the address of a node
            raise ImportError_(f"{text} is not a number, a text or a constant") from None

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


def _asks(node: ast.Call) -> bool:
    """Does a call ask if what it is given is a blank."""
    asks = ("isna", "isnull", "notna", "notnull", "isnan", "fillna", "fmin", "fmax")
    return isinstance(node.func, ast.Attribute) and node.func.attr in asks


def _between(x: ast.expr, lower: ast.expr | None, upper: ast.expr | None) -> ast.expr:
    """x.clip(lower, upper), where None is no end."""
    for name, end in (("max", lower), ("min", upper)):
        if end is not None and ast.unparse(end) != "None":
            x = call(name, x, end)
    return x


def numpy_call(name: str, args: list[ast.expr], options: dict) -> ast.expr:
    """np.name(*args)."""
    if name == "clip" and len(args) == 3 and "None" in map(ast.unparse, args):
        return _between(*args)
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
        return _truncated(args[0]) if name.startswith("int") or _is_flag(args[0]) else args[0]
    raise ImportError_(f"np.{name}")


def _method(x: ast.expr, name: str, args: list[ast.expr], options: dict) -> ast.expr | None:
    """x.name(*args) of a column x; None for arguments it does not take here."""
    if name == "isin":
        if not isinstance(args[0], (ast.List, ast.Tuple)):
            raise ImportError_(".isin needs a literal list")
        return member_of(x, args[0])
    if name == "between":
        ends = {**dict(zip(("left", "right", "inclusive"), args, strict=False)), **options}
        which = getattr(ends.get("inclusive", ast.Constant("both")), "value", None)
        if which not in ("both", "left", "right", "neither") or not {"left", "right"} <= set(ends):
            return None
        lower, upper = (ast.LtE() if which in ("both", side) else ast.Lt() for side in ("left", "right"))
        return ast.Compare(ends["left"], [lower, upper], [x, ends["right"]])
    if name == "clip":
        if len(args) > 2:
            return None
        ends = {**dict(zip(("lower", "upper"), args, strict=False)), **options}
        return _between(x, ends.get("lower"), ends.get("upper"))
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


LOT = ("pnr_zone",)  # a tour's park and ride lot, which many have none of


def _is_zone(x: ast.expr) -> bool:
    """Is a translated expression a column of zones (workplace_zone_id)."""
    return isinstance(x, (ast.Name, ast.Attribute)) and ast.unparse(x).endswith(("zone_id", *LOT))


# What is known of an expression's values. A column's is in the `kind` that Translator.visit gives its node.
ZONE_ID = "zone"  # the number of a zone, which ActivitySim gives another one, from 0 (Configs.kinds)
ZONE_NUMBERS = (
    "the row has the number of a zone in it. ActivitySim numbers the zones itself, from 0 in the order of their "
    "numbers in the file (recode_columns), so there the number is another zone's, and `> 0` leaves out the first zone. Here a zone has the "
    "number that the file gives it"
)
FLAG = "flag"  # true or false
ZERO_ONE = "01"  # a flag as a number: (a > 1).astype(int)
NUMBER, FRACTION = "number", "fraction"  # a whole number, or any
CODE = "code"  # a column of the input that is compared with numbers other than 0 and 1 (Configs.codes)


def kind_of(x: ast.expr) -> str | None:
    """What is known of the values of a translated expression; None for a column that can hold anything, which is taken
    for a flag in `&`, `|` and `~`, for a number in `+`, and for whole in .astype(int)."""
    if (known := getattr(x, "kind", None)) is not None:
        return known
    match x:
        case (
            ast.Constant(bool()) | ast.Compare() | ast.BoolOp() | ast.UnaryOp(ast.Not()) | ast.Call(ast.Name("isnull"))
        ):
            return FLAG
        case ast.BinOp(left, ast.Mult(), right) if kind_of(left) == kind_of(right) == FLAG:
            return FLAG  # numpy multiplies flags as `and`
        case ast.UnaryOp(ast.USub(), of):
            return kind_of(of)
        case ast.Call(ast.Name("where"), [_, *values]) | ast.Call(ast.Name("min" | "max" | "clip"), values):
            texts = {ast.unparse(v): v for v in values}
            kinds = {ZERO_ONE if text in ("0", "1") else kind_of(v) for text, v in texts.items() if text not in BLANKS}
            if kinds & {NUMBER, FRACTION, CODE}:
                return NUMBER if all(map(_is_whole, values)) else FRACTION
            return kinds.pop() if len(kinds) == 1 else None
        case ast.Constant(int() | float()) | ast.BinOp() | ast.Call(ast.Name("count" | "sum" | "mean" | "skim")):
            return NUMBER if _is_whole(x) else FRACTION
        case ast.Call(ast.Name("log" | "exp" | "sqrt" | "sin" | "cos")):
            return FRACTION
        case ast.Call(ast.Name("to_number")):
            return NUMBER
    return NUMBER if ast.unparse(x) in TT_COUNTS else None


def note_kind(kinds: dict[str, str], column: str, tree: ast.expr) -> None:
    """Keep what a row's expression says of the column that it makes; nothing of what another column of that name held."""
    kinds.pop(column, None)
    if (kind := kind_of(tree)) is not None:
        kinds[column] = kind


def with_kind(x: ast.expr, kind: str) -> ast.expr:
    """x, of which this is known."""
    x = copy.copy(x)
    x.kind = kind  # type: ignore[attr-defined]
    return x


def _is_flag(x: ast.expr) -> bool:
    return kind_of(x) == FLAG


def _is_number(x: ast.expr) -> bool:
    return kind_of(x) in (NUMBER, FRACTION, CODE)


def _of_zone_numbers(x: ast.AST) -> bool:
    """Is it arithmetic with the number of a zone, or a comparison with a number, but for one that asks if there is a
    zone at all: a zone's number is 0 or more in ActivitySim, and -1 is none."""
    match x:
        case ast.Compare(left, ops, rights):
            for a, op, b in zip([left, *rights], ops, rights, strict=False):
                sign = _ARE[type(op)] if type(op) in _ARE else "in"
                a, b, sign = (b, a, _TURNED.get(sign, sign)) if kind_of(b) == ZONE_ID else (a, b, sign)
                if kind_of(a) == ZONE_ID and _is_number(b) and f"{sign} {ast.unparse(b)}" not in _ANY_ZONE:
                    return True
            return False
        case ast.BinOp(a, _, b):
            return ZONE_ID in (kind_of(a), kind_of(b))
        case ast.Call(ast.Name("min" | "max" | "clip" | "abs" | "log" | "exp" | "sqrt" | "to_number"), args):
            return any(kind_of(arg) == ZONE_ID for arg in args)
        case ast.Subscript(_, key):
            return kind_of(key) == ZONE_ID
    return False


def _as_and(x: ast.expr) -> ast.expr:
    """A flag, with a product of flags as `and`."""
    return ast.BoolOp(ast.And(), [_as_and(x.left), _as_and(x.right)]) if isinstance(x, ast.BinOp) else x


def _of_bits(op: ast.operator, left: ast.expr, right: ast.expr) -> ast.expr:
    """& or | of a flag and a whole number, which pandas works out bit by bit: `a == 1 & b` is `a == (1 & b)`, and a
    flag & 2 is never true."""
    flag, number = (left, right) if kind_of(left) in (FLAG, ZERO_ONE) else (right, left)
    if not (kind_of(flag) in (FLAG, ZERO_ONE) and _is_whole(number)):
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


VALUES = {
    "od",
    "do",
    "dp",
    "ov",
    "vd",
    "dv",
    "vo",
    "od_back",
    "do_out",
    "logsum",
    "c",
}  # X.name is no column of a table


def _is_whole(x: ast.expr) -> bool:
    """Is a translated expression a whole number by its form. A column on its own is taken to be one: a table's
    codes, counts, hours and flags are. (One with fractions in the data file has a kind that says so.)"""
    if (known := getattr(x, "kind", None)) is not None:
        return known != FRACTION
    if isinstance(x, (ast.Compare, ast.BoolOp)) or ast.unparse(x).startswith("isnull("):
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


def _in_few_bits(x: ast.expr) -> bool:
    """Is it x.astype(np.int8), of a number that is no flag as it is written."""
    match x:
        case ast.Call(ast.Attribute(of, "astype"), [kind]):
            return re.search(r"int(8|16)\b", ast.unparse(kind)) is not None and not isinstance(of, ast.Compare)
    return False


def _truncated(x: ast.expr) -> ast.expr:
    """x as a whole number, towards zero, as numpy makes one."""
    if _is_flag(x):
        return with_kind(x, ZERO_ONE)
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
        return with_kind(x, ZERO_ONE) if _is_flag(x) else x
    if kind.startswith("bool"):
        if kind_of(x) in (FLAG, ZERO_ONE):
            return with_kind(x, FLAG)
        return ast.Compare(x, [ast.NotEq()], [ast.Constant(0)])
    if kind.endswith(".dtype"):  # the categories of another column: a value stays itself
        return x
    raise ImportError_(f"astype({text})")


def _from_table(table: Mapping, key: ast.expr, other: ast.expr) -> ast.expr:
    """The table's value for the key, and `other` for a key that it does not have."""
    for k, v in reversed(list(table.items())):
        other = call("where", ast.Compare(key, [ast.Eq()], [ast.Constant(k)]), ast.Constant(v), other)
    return other


def _filled(x: ast.expr, value: ast.expr) -> ast.expr:
    """x.fillna(value)."""
    if isinstance(x, ast.Constant) or (isinstance(x, ast.Call) and ast.unparse(x.func) == "count"):
        return x  # never blank
    if (whole := _with_other(x, value)) is not None:
        return whole
    if isinstance(value, ast.Constant) and isinstance(value.value, str):  # isnull is of numbers
        return call("where", ast.Compare(x, [ast.Eq()], [x]), x, value)
    return call("where", call("isnull", x), value, x)


_ARE = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!="}
_TURNED = {"<": ">", "<=": ">=", ">": "<", ">=": "<="}
_ANY_ZONE = {"< 0", ">= 0", "<= -1", "> -1", "== -1", "!= -1"}  # there is no zone, or any
BLANKS = ("None", "0 / 0")
# Tests of a column of zones for ActivitySim's -1, no zone, which is a blank here: whether they hold for a blank
_X = ast.Name("x")
_NO_ZONE = {"x < 0": True, "x <= 0": True, "x < 1": True, "x <= -1": True, "x == -1": True, "x != -1": False}


def _no_zone(x: ast.expr, op: ast.cmpop, number: ast.expr) -> bool | None:
    """Whether a test of a column of zones holds for a blank, if it is a test for one. That of a tour's lot may ask if
    there is one, too."""
    test = ast.unparse(ast.Compare(_X, [op], [number]))
    there = {"x >= 0": False, "x > 0": False, "x > -1": False} if ast.unparse(x).endswith(LOT) else {}
    return {**_NO_ZONE, **there}.get(test)


def _with_other(x: ast.expr, value: ast.expr) -> ast.expr | None:
    """.map()'s where(x == a, 1, where(x == b, 2, blank)) with `value` for its blank; None for anything else."""
    if ast.unparse(x) in BLANKS:
        return value
    if isinstance(x, ast.Call) and ast.unparse(x.func) == "where":
        other = _with_other(x.args[2], value)
        then = value if ast.unparse(x.args[1]) in BLANKS else x.args[1]
        if other is value and ast.unparse(then) == ast.unparse(value):
            return value
        if other is not None and isinstance(then, ast.Constant):
            return call("where", x.args[0], then, other)
    return None


def member_of(obj: ast.expr, listed: ast.List | ast.Tuple) -> ast.expr:
    """Is obj one of a list: `obj in c.name` for a list that is a named constant, else written out."""
    named = getattr(listed, "named", None)
    if named is None:
        return isin(obj, listed.elts)
    return ast.Compare(obj, [ast.In()], [attribute("c", named.book.use(named))])


def isin(obj: ast.expr, elts: list[ast.expr]) -> ast.expr:
    """obj == a or obj == b ...: specs have no `in`."""
    eqs: list[ast.expr] = [ast.Compare(obj, [ast.Eq()], [e]) for e in elts]
    return ast.BoolOp(ast.Or(), eqs) if len(eqs) > 1 else eqs[0] if eqs else ast.Constant(False)


_SIGNS = re.compile(r"""('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")|([&|])""")


class _Signs(ast.NodeTransformer):
    """and, or and not as the signs &, | and ~, which is how pandas.eval works them out."""

    def visit_BoolOp(self, node):
        self.generic_visit(node)
        sign = ast.BitAnd() if isinstance(node.op, ast.And) else ast.BitOr()
        return functools.reduce(lambda left, right: ast.BinOp(left, sign, right), node.values)

    def visit_UnaryOp(self, node):
        self.generic_visit(node)
        return ast.UnaryOp(ast.Invert(), node.operand) if isinstance(node.op, ast.Not) else node


def parse(text: str, *, python: bool = False) -> ast.expr:
    """The tree of an expression as pandas.eval reads it, or as Python does."""
    text = one_line(text)
    if python:
        tree = ast.parse(text, mode="eval").body
    else:
        words = _SIGNS.sub(lambda m: m[1] or {"&": " and ", "|": " or "}[m[2]], text)
        tree = _Signs().visit(ast.parse(words, mode="eval").body)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            least, most, keywords = CALLS.get(name, (0, 99, ()))
            given = len(node.args)
            odd = [f"{k.arg}=" for k in node.keywords if k.arg not in keywords]
            if odd or not least <= given <= most:
                raise ImportError_(
                    f"{name}(...) with {', '.join(odd) or f'{given} arguments'}, which the import does not read"
                )
    return tree


def says(expr: str, known: Collection[str]) -> bool:
    """Is a row's expression one of these."""
    try:
        return bool(known) and ast.dump(ast.parse(expr, mode="eval")) in [
            ast.dump(ast.parse(k, mode="eval")) for k in known
        ]
    except SyntaxError:
        return False


class _Settled(ast.NodeTransformer):
    """A comparison with a blank is false in pandas, and != is true; in a column of choicegraph's it is a blank. A test
    of where() may stay as it is: a blank takes its other branch, unless the test turns it around. blank: whether an
    expression may be one."""

    def __init__(self, blank: Callable[[ast.AST], bool]):
        self.blank = blank

    def visit(self, node: ast.AST) -> Any:
        """A node settled. What was known of its value still is: (a > 1).astype(int) is a flag as a number."""
        out = super().visit(node)
        kind = getattr(node, "kind", None)
        return out if kind is None or hasattr(out, "kind") else with_kind(out, kind)

    def test(self, node: ast.expr) -> ast.expr:
        if isinstance(node, ast.BoolOp):
            return ast.BoolOp(node.op, [self.test(value) for value in node.values])
        if isinstance(node, ast.BinOp) and kind_of(node) == FLAG:  # (a > 0) * (b > 0)
            return ast.BinOp(self.test(node.left), node.op, self.test(node.right))
        if isinstance(node, ast.Compare) and not isinstance(node.ops[0], ast.NotEq):
            self.generic_visit(node)  # what it compares may hold another comparison
            return node
        return self.visit(node)

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id == "where":
            return call("where", self.test(node.args[0]), *map(self.visit, node.args[1:]))
        return self.generic_visit(node)

    def visit_BoolOp(self, node):
        compares = self.compares(node)
        test = self.test(node)
        return call("where", test, ast.Constant(True), ast.Constant(False)) if compares else test

    def compares(self, node: ast.expr) -> bool:
        """Does a test compare something that may be a blank: Python nests `a & b & c & d` as deep as it is long."""
        if isinstance(node, ast.BoolOp):
            return any(map(self.compares, node.values))
        if isinstance(node, ast.BinOp) and kind_of(node) == FLAG:
            return self.compares(node.left) or self.compares(node.right)
        return isinstance(node, ast.Compare) and self.blank(node)

    def visit_Compare(self, node):
        self.generic_visit(node)
        if not self.blank(node):
            return node
        if isinstance(node.ops[0], ast.NotEq) and len(node.ops) == 1:
            return ast.UnaryOp(ast.Not(), self.visit(ast.Compare(node.left, [ast.Eq()], node.comparators)))
        return call("where", node, ast.Constant(True), ast.Constant(False))


def settled(tree: ast.expr, blanks: Collection[str] | None = None, *, test: bool = False) -> ast.expr:
    """tree as a column that is never a blank for a comparison with one. blanks: the columns that may be one; None: any.
    test: only whether it holds counts, as for a condition of count()."""
    settle = _Settled(lambda node: blanks is None or may_be_blank(node, blanks))
    return (settle.test if test else settle.visit)(copy.deepcopy(tree))


def no_if_blank(tree: ast.expr, chosen: Collection[str], kept: Collection[ast.expr] = ()) -> ast.expr:
    """tree with a blank of a column of `chosen`, a yes or no that a model gives its choosers only (work_from_home), read as
    a no: ActivitySim has False for everyone else. kept: parts to leave as they are, the import's own tests."""

    class Read(ast.NodeTransformer):
        def visit(self, node: ast.AST) -> Any:
            return node if node in kept else super().visit(node)

        def visit_Attribute(self, node: ast.Attribute) -> ast.expr:
            return ast.Compare(node, [ast.Eq()], [ast.Constant(True)]) if node.attr in chosen else node

        def visit_Compare(self, node: ast.Compare) -> ast.AST:
            match node:
                case ast.Compare(ast.Attribute(_, name), [ast.Eq()], [ast.Constant(True)]) if name in chosen:
                    return node  # it is so already
            return self.generic_visit(node)

        def visit_Call(self, node: ast.Call) -> ast.AST:
            match node:
                case ast.Call(ast.Name("isnull"), [ast.Attribute(_, name)]) if name in chosen:
                    return ast.Constant(False)
                case ast.Call(ast.Name("where"), [test, _, ast.Attribute(_, name) as x]) if name in chosen:
                    if _holds_for_a_blank(test, x):  # x.fillna(value)
                        return self.visit(x)
            return self.generic_visit(node)

    return Read().visit(tree)


def parsed(text: str) -> ast.expr:
    """The tree of a translated expression."""
    return ast.parse(f"({text})", mode="eval").body


def guarded_attributes(
    attributes: dict[str, str], blanks: Collection[str], links: Collection[str]
) -> tuple[dict[str, str], set[str]]:
    """A spec's attributes as a rule of availability has to read them (guarded), and the names of those that may be a
    blank."""
    out: dict[str, str] = {}
    blank: set[str] = set()
    for name, text in attributes.items():  # each may read those before it
        tree = guarded(parsed(text), blanks, links, blank)
        out[name] = ast.unparse(tree)
        if _blank_parts(tree, blanks, blank):
            blank.add(name)
    return out, blank


def guarded(
    tree: ast.expr, blanks: Collection[str], links: Collection[str] = (), attributes: Collection[str] = ()
) -> ast.expr:
    """A rule of availability: whose comparisons with a blank of one of `blanks`, or of the spec's `attributes`, are false,
    as in pandas, and != true: a rule that a blank decides stops the run. Those with one of `links` itself are so already."""

    class Guard(ast.NodeTransformer):
        def visit_Compare(self, node: ast.Compare) -> ast.expr:
            self.generic_visit(node)  # a comparison inside this one is true or false from here on
            sides = [side for side in (node.left, *node.comparators) if getattr(side, "attr", None) not in links]
            parts = {k: part for side in sides for k, part in _blank_parts(side, blanks, attributes).items()}
            tests: list[ast.expr] = [call("isnull", part) for _, part in sorted(parts.items())]
            if not tests:
                return node
            if isinstance(node.ops[0], ast.NotEq):
                return ast.BoolOp(ast.Or(), [*tests, node])
            return ast.BoolOp(ast.And(), [*(ast.UnaryOp(ast.Not(), test) for test in tests), node])

    return Guard().visit(copy.deepcopy(tree))


def _blank_parts(node: ast.AST, blanks: Collection[str], attributes: Collection[str]) -> dict[str, ast.expr]:
    """The parts of a value, by their text, that make it a blank where they are one: the columns of `blanks` and the
    `attributes` that it reads, and a where() that gives one of them to some."""
    match node:
        case ast.Attribute(_, name) if name in blanks:
            return {ast.unparse(node): node}
        case ast.Name(name) if name in attributes:
            return {name: node}
        case ast.Compare() | ast.Call(ast.Name("isnull")):
            return {}
        case ast.Call(ast.Name("where"), [test, value, x]):
            given = [value] if _holds_for_a_blank(test, x) else [value, x]  # x.fillna(value)
            return {ast.unparse(node): node} if any(_blank_parts(v, blanks, attributes) for v in given) else {}
    parts = [_blank_parts(child, blanks, attributes) for child in ast.iter_child_nodes(node)]
    return {k: part for those in parts for k, part in those.items()}


def blank_with(columns: dict[str, str], known: Collection[str]) -> set[str]:
    """`known`, columns of other tables that are a blank for some rows, and those of `columns` that are where one of them
    is."""
    blank = set(known)
    for name, text in columns.items():
        if may_be_blank(parsed(text), blank):
            blank.add(name)
    return blank


def may_be_blank(node: ast.AST, blanks: Collection[str]) -> bool:
    """May a translated expression be a blank, where these columns may."""
    match node:
        case ast.Constant(None):
            return True
        case ast.Name(name):
            return name in blanks
        case ast.Attribute(link, name):  # a column of a zone that is not there for all: workplace_zone_id.area_type
            return name in blanks or may_be_blank(link, blanks)
        case ast.Call(ast.Name("isnull" | "count" | "sum")):
            return False
        case ast.Call(ast.Name("mean")):  # of no rows
            return True
        case ast.BinOp(_, ast.Div() | ast.FloorDiv() | ast.Mod(), by) if not getattr(by, "value", None):
            return True  # 0 / 0
        case ast.Call(ast.Name("where"), [test, value, x]) if _holds_for_a_blank(test, x):
            return may_be_blank(value, blanks)  # x.fillna(value)
        case ast.Call(ast.Name("where"), [_, *values]):
            return any(may_be_blank(value, blanks) for value in values)
    return any(may_be_blank(part, blanks) for part in ast.iter_child_nodes(node))


def _holds_for_a_blank(test: ast.expr, x: ast.expr) -> bool:
    """Is a test, or one part of its `or`, isnull(x)."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        return any(_holds_for_a_blank(part, x) for part in test.values)
    return ast.unparse(test) == f"isnull({ast.unparse(x)})"


def inlined(tree: ast.expr, name: str, old: ast.expr) -> ast.expr:
    """tree with `name` written out as the expression `old`."""

    class Inline(ast.NodeTransformer):
        def visit_Name(self, node):
            return copy.deepcopy(old) if node.id == name else node

    return Inline().visit(copy.deepcopy(tree))
