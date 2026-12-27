"""The one table of functions and operators every expression evaluator reads.

Specs, entity filters and derived attributes, joint constraints and the compiled logsum
kernels all read the same small expression language. Each place that evaluates it turns
the same names into something else, so they used to keep a table each, and the tables
drifted. Now every function and operator is one entry here with a form for each backend:

    numpy    the reference: what the NumPy engine and joint constraints compute
    polars   a Polars expression, for entity filters and derived attributes
    scalar   Python source for one number, for the generated Numba kernels

A function that lacks a form for one backend cannot be added: `tests/test_expressions.py`
runs every entry through every backend and compares the results, so a new function
brings its three forms or fails the suite.

`apply_numpy` and `apply_polars` evaluate one node of an expression tree from its
children, so a caller keeps its own leaves (columns, parameters, skims) and cannot
disagree about the operators.
"""

from __future__ import annotations

import ast
import functools
import operator
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

# ---------------------------------------------------------------- numpy forms


def _blanks(v: Any) -> Any:
    """A column of true and false with an empty cell comes as objects, None among them, and numpy has no arithmetic
    of None: it is read as numbers here, NaN where it is empty, as a column of numbers with an empty cell is."""
    a = np.asarray(v)
    if a.dtype == object and all(x is None or isinstance(x, int | float) for x in a.flat):
        return a.astype(float)
    return v


def _num(v: Any) -> Any:
    """Every number is a float64 in arithmetic, as in the compiled kernels. numpy would add booleans as "or"
    (True + True is True), so a sum of conditions would count only once; it takes a whole number // 0 to be 0, and
    a product past about 9e18 wraps around; and the exp of a boolean is a float16, right to 3 or 4 digits."""
    if isinstance(v, (bool, int)):
        return float(v)
    a = np.asarray(v)
    return a.astype(float) if a.dtype.kind in "biu" else _blanks(v)


def _arith(op: Callable[..., Any]) -> Callable[[Any, Any], Any]:
    """Arithmetic on numbers (`_num`). A zero divisor is not an error: x / 0 is
    inf, -inf or NaN as it is in pandas, so in ActivitySim's specs, and in the compiled kernels
    (Numba's numpy error model), so numpy's warning about it is silenced."""

    def apply(a: Any, b: Any) -> Any:
        with np.errstate(divide="ignore", invalid="ignore"):
            return op(_num(a), _num(b))

    return apply


def _log(x: Any) -> Any:
    """The natural logarithm; of 0 it is -inf, with no warning, as in the compiled kernels."""
    with np.errstate(divide="ignore"):
        return np.log(_num(x))


def _of_number(op: np.ufunc) -> Callable[[Any], Any]:
    return lambda x: op(_num(x))


def isnull(x: Any) -> np.ndarray:
    """Which values are missing: NaN, or None in a column that holds no numbers."""
    values = np.asarray(x)
    if values.dtype.kind == "f":
        return np.isnan(values)
    if values.dtype.kind == "O":
        return np.fromiter((v is None or v != v for v in values.ravel()), bool, values.size).reshape(values.shape)
    return np.zeros(values.shape, dtype=bool)


def _equality(op: np.ufunc) -> Callable[[Any, Any], Any]:
    """== and != that also take a column with no values yet against text. Such a
    column (of a table no rows were added to, say) is read as NaN floats, which
    numpy cannot compare with text. Two empty cells are not equal, as two NaNs are
    not, where None == None is true in Python. Only a None that a formula writes out
    (its array has no dimension) is equal to an empty cell."""

    def compare(a: Any, b: Any) -> Any:
        x, y = np.asarray(a), np.asarray(b)
        for text, other in ((x, y), (y, x)):
            if text.dtype.kind == "U" and other.dtype.kind == "f" and np.isnan(other).all():
                return op(x.astype(object), y.astype(object)).astype(bool)
        if x.dtype.kind == y.dtype.kind == "O" and x.ndim and y.ndim:
            empty = np.equal(x, np.array(None))
            return op(x, y) | empty if op is np.not_equal else op(x, y) & ~empty
        return op(a, b)

    return compare


def _order(op: np.ufunc) -> Callable[[Any, Any], Any]:
    """<, <=, > and >=, which hold for no empty cell. Of text an empty cell is a None, which Python cannot order."""

    def compare(a: Any, b: Any) -> Any:
        x, y = np.asarray(_blanks(a)), np.asarray(_blanks(b))
        if not {x.dtype.kind, y.dtype.kind} & {"O", "U"}:
            return op(x, y)
        no_x, no_y = isnull(x), isnull(y)
        x = np.where(no_x, "", x) if x.dtype.kind == "O" or no_x.all() else x  # numbers stay, and are an error
        y = np.where(no_y, "", y) if y.dtype.kind == "O" or no_y.all() else y
        return op(x, y) & ~(no_x | no_y)

    return compare


def _boxcox(x: Any, lam: Any) -> Any:
    x, lam = np.asarray(x, dtype=float), np.asarray(lam, dtype=float)
    safe = np.where(np.abs(lam) < 1e-12, 1.0, lam)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(np.abs(lam) < 1e-12, np.log(x), (np.power(x, lam) - 1.0) / safe)


def _cells(v: Any) -> pl.Series:
    """The cells of a value of any shape (a row for each chooser, a column for each alternative), one after another. Objects
    are given as a list: Polars tells the type of an array of them by its first cell, which may be empty."""
    a = np.ravel(np.asarray(v))
    return pl.Series(a.tolist() if a.dtype.kind == "O" else a, nan_to_null=True)


def _left(text: Any, n: Any) -> Any:
    """The first n letters of a text, and None of a missing one, as a column of text has it."""
    letters = _cells(text).cast(pl.String).str.head(int(np.max(n)))
    out = letters.to_numpy()
    return (out if letters.null_count() else out.astype(str)).reshape(np.shape(text))


def _to_number(text: Any) -> Any:
    return _cells(text).cast(pl.Float64, strict=False).to_numpy().reshape(np.shape(text))


def _of_any(op: np.ufunc) -> Callable[..., Any]:
    """min and max of any number of values. numpy's take two: a third would be the array
    they write their result to, so it would be left out of the result and overwritten."""
    return lambda *values: functools.reduce(op, values)


# ---------------------------------------------------------------- polars forms


def _pl_or_null(op: Callable[..., pl.Expr]) -> Callable[..., pl.Expr]:
    """op with a null where it is no number (0 / 0, the log of -1): Polars takes a NaN to be more than any number, so
    `a / b > 1` would hold for it."""
    return lambda *values: op(*values).fill_nan(None)


def _pl_boxcox(x: pl.Expr, lam: pl.Expr) -> pl.Expr:
    return pl.when(lam.abs() < 1e-12).then(x.log()).otherwise((x.pow(lam) - 1.0) / lam)


def _pl_reduce(op: Callable[[pl.Expr, pl.Expr], pl.Expr], as_flags: bool = False) -> Callable[..., pl.Expr]:
    """Apply op to the values pairwise, left to right; as_flags reads each as true or false
    first, so `and` and `not` also take a column of 0 and 1."""
    if as_flags:
        return lambda *values: functools.reduce(op, [v.cast(pl.Boolean) for v in values])
    return lambda *values: functools.reduce(op, values)


def _pl_extreme(pick: Callable[..., pl.Expr]) -> Callable[[pl.Expr, pl.Expr], pl.Expr]:
    """numpy's minimum and maximum: a missing value or a NaN on either side gives the same. (Polars' own leave a null
    out, so the distance to work of someone with no workplace, capped at 50, would be 50.)"""

    def two(a: pl.Expr, b: pl.Expr) -> pl.Expr:
        both = pl.when(a.is_nan() | b.is_nan()).then(float("nan")).otherwise(pick(a, b))
        return pl.when(a.is_not_null() & b.is_not_null()).then(both)

    return two


_pl_min, _pl_max = _pl_extreme(pl.min_horizontal), _pl_extreme(pl.max_horizontal)


def _pl_in(left: pl.Expr, values: Sequence[Any]) -> pl.Expr:
    """left == value for any of the values. Polars looks only for values of the column's own type, and a list may hold
    whole numbers for a column of real ones or of flags, so all are compared as real numbers. (Beside an empty real
    number a column of numbers or flags is real and one of text stays text, where a cast would read '1' as 1.) Past
    2**53 real numbers are not exact: those values are compared one by one."""
    if not values or not all(isinstance(v, int | float) for v in values):
        return left.is_in(list(values))
    found = pl.coalesce(left, pl.lit(None, pl.Float64)).is_in([float(v) for v in values if abs(v) < 2**53])
    return functools.reduce(operator.or_, [left == v for v in values if abs(v) >= 2**53], found)


def _pl_isnull(x: pl.Expr) -> pl.Expr:
    """An empty cell of any column, or a NaN of a column of numbers."""

    def flags(s: pl.Series) -> pl.Series:
        return s.is_null() | s.is_nan() if s.dtype.is_float() else s.is_null()  # Polars has no is_nan of text

    return x.map_batches(flags, return_dtype=pl.Boolean, is_elementwise=True)


# ---------------------------------------------------------------- scalar forms
def _t(template: str) -> Callable[[Sequence[str]], str]:
    """Source for one number from a template over the sources of its arguments."""
    return lambda a: template.format(*a)


def _flag(a: Sequence[str], word: str) -> str:
    op = "&" if word == "and" else "|"
    return "np.float64(" + f" {op} ".join(f"({x} != 0.0)" for x in a) + ")"


@dataclass(frozen=True)
class Op:
    """One function or operator, with a form for each backend.

    `args` is (fewest, most) arguments; most is None for any number, and such an
    operation is applied to its arguments pairwise, left to right (min, max, and, or).
    `lower` rewrites an operation with the others, for a backend that has no form of its
    own for it (clip is min and max); it takes the arguments and `make(name, *args)`.
    `scalar` is None where the operation has no form for one number (it needs text, or a
    list), which a compiled kernel then refuses.
    `numbers` is False for a function that takes a value as it is; to the others a true or
    false value is 1 or 0, and an empty one no number.
    """

    name: str
    args: tuple[int, int | None]
    numpy: Callable[..., Any]
    polars: Callable[..., pl.Expr]
    scalar: Callable[[Sequence[str]], str] | None = None
    lower: Callable[..., Any] | None = None
    numbers: bool = True

    def takes(self, n: int) -> bool:
        low, high = self.args
        return n >= low and (high is None or n <= high)

    def mistake(self, n: int) -> str:
        """What to say of a call with n values that does not take them: exp takes 1 value, not 2."""
        low, high = self.args
        many = f"{low} value{'s' if low != 1 else ''}"
        return f"{self.name} takes {many if high == low else f'{many} or more'}, not {n}"

    @functools.cached_property
    def reads_twice(self) -> tuple[int, ...]:
        """Which arguments the scalar source names more than once: a generator gives
        such an argument a name of its own first, so it is worked out once."""
        if self.scalar is None:
            return ()
        probe = [f"<{k}>" for k in range(max(self.args[0], 2))]
        text = self.scalar(probe)
        return tuple(k for k, p in enumerate(probe) if text.count(p) > 1)


FUNCTIONS: dict[str, Op] = {
    op.name: op
    for op in (
        Op("log", (1, 1), _log, _pl_or_null(lambda x: x.log()), _t("np.log({0})")),
        Op("exp", (1, 1), _of_number(np.exp), lambda x: x.exp(), _t("np.exp({0})")),
        Op("abs", (1, 1), np.abs, lambda x: x.abs(), _t("abs({0})")),
        Op("sqrt", (1, 1), _of_number(np.sqrt), _pl_or_null(lambda x: x.sqrt()), _t("np.sqrt({0})")),
        Op("sin", (1, 1), _of_number(np.sin), lambda x: x.sin(), _t("np.sin({0})")),
        Op("cos", (1, 1), _of_number(np.cos), lambda x: x.cos(), _t("np.cos({0})")),
        Op("log1p", (1, 1), _of_number(np.log1p), _pl_or_null(lambda x: x.log1p()), _t("np.log1p({0})")),
        # a missing value: a NaN or a None in an array, a null in a column
        Op(
            "isnull",
            (1, 1),
            isnull,
            _pl_isnull,
            _t("np.float64({0} != {0})"),
            numbers=False,
        ),
        # of text codes ('5617'): the first letters, and the number a text is (missing when it is none)
        Op("left", (2, 2), _left, lambda x, n: x.cast(pl.String).str.head(n), numbers=False),
        Op("to_number", (1, 1), _to_number, lambda x: x.cast(pl.Float64, strict=False), numbers=False),
        # numpy's minimum and maximum: a NaN on either side gives NaN
        Op(
            "min",
            (1, None),
            _of_any(np.minimum),
            _pl_reduce(_pl_min),
            _t("({0} if ({0} <= {1} or {0} != {0}) else {1})"),
        ),
        Op(
            "max",
            (1, None),
            _of_any(np.maximum),
            _pl_reduce(_pl_max),
            _t("({0} if ({0} >= {1} or {0} != {0}) else {1})"),
        ),
        Op(
            "clip",
            (3, 3),
            np.clip,
            lambda x, lo, hi: _pl_min(_pl_max(x, lo), hi),
            lower=lambda x, lo, hi, make: make("min", make("max", x, lo), hi),
        ),
        Op(
            "where",
            (3, 3),
            np.where,
            lambda c, a, b: pl.when(c.cast(pl.Boolean)).then(a).otherwise(b),
            _t("({1} if {0} != 0.0 else {2})"),
            numbers=False,
        ),
        Op(
            "boxcox",
            (2, 2),
            _boxcox,
            _pl_boxcox,
            _t("(np.log({0}) if abs({1}) < 1e-12 else (np.power({0}, {1}) - 1.0) / {1})"),
        ),
    )
}

# arithmetic: the node type of a spec's + - * / ** // %
BINARY: dict[type, Op] = {
    ast.Add: Op("add", (2, 2), _arith(np.add), operator.add, _t("({0} + {1})")),
    ast.Sub: Op("sub", (2, 2), _arith(np.subtract), operator.sub, _t("({0} - {1})")),
    ast.Mult: Op("mul", (2, 2), _arith(np.multiply), operator.mul, _t("({0} * {1})")),
    ast.Div: Op("div", (2, 2), _arith(np.divide), _pl_or_null(operator.truediv), _t("({0} / {1})")),
    ast.Pow: Op("pow", (2, 2), _arith(np.power), _pl_or_null(operator.pow), _t("np.power({0}, {1})")),
    ast.FloorDiv: Op("floordiv", (2, 2), _arith(np.floor_divide), _pl_or_null(operator.floordiv), _t("({0} // {1})")),
    ast.Mod: Op("mod", (2, 2), _arith(np.mod), _pl_or_null(operator.mod), _t("({0} % {1})")),
}

# comparisons: 1.0 or 0.0 as a number
COMPARE: dict[type, Op] = {
    ast.Eq: Op("eq", (2, 2), _equality(np.equal), operator.eq, _t("np.float64({0} == {1})")),
    ast.NotEq: Op("ne", (2, 2), _equality(np.not_equal), operator.ne, _t("np.float64({0} != {1})")),
    ast.Lt: Op("lt", (2, 2), _order(np.less), operator.lt, _t("np.float64({0} < {1})")),
    ast.LtE: Op("le", (2, 2), _order(np.less_equal), operator.le, _t("np.float64({0} <= {1})")),
    ast.Gt: Op("gt", (2, 2), _order(np.greater), operator.gt, _t("np.float64({0} > {1})")),
    ast.GtE: Op("ge", (2, 2), _order(np.greater_equal), operator.ge, _t("np.float64({0} >= {1})")),
    # in and not in take a written-out list; a kernel reads them as == joined by or
    ast.In: Op("in", (2, 2), np.isin, _pl_in),
    ast.NotIn: Op("not in", (2, 2), functools.partial(np.isin, invert=True), lambda a, v: ~_pl_in(a, v)),
}

UNARY: dict[type, Op] = {
    ast.USub: Op("neg", (1, 1), lambda v: -_num(v), operator.neg, _t("(-{0})")),
    ast.UAdd: Op("pos", (1, 1), lambda v: v, lambda v: v, _t("{0}")),
    ast.Not: Op("not", (1, 1), np.logical_not, lambda v: ~v.cast(pl.Boolean), _t("np.float64({0} == 0.0)")),
}

# and, or: any number of operands, which may differ in shape
BOOLEAN: dict[type, Op] = {
    ast.And: Op(
        "and",
        (2, None),
        lambda *v: functools.reduce(np.logical_and, [np.asarray(x) for x in v]),
        _pl_reduce(operator.and_, as_flags=True),
        lambda a: _flag(a, "and"),
    ),
    ast.Or: Op(
        "or",
        (2, None),
        lambda *v: functools.reduce(np.logical_or, [np.asarray(x) for x in v]),
        _pl_reduce(operator.or_, as_flags=True),
        lambda a: _flag(a, "or"),
    ),
}

NODES = {**BINARY, **COMPARE, **UNARY, **BOOLEAN}  # operator node type -> its entry
OPERATIONS: dict[str, Op] = {op.name: op for op in (*FUNCTIONS.values(), *NODES.values())}


def function_names() -> frozenset[str]:
    """The names a spec or an entity expression may call."""
    return frozenset(FUNCTIONS)


# ---------------------------------------------------------------- evaluating a node
def _chain(node: ast.Compare, ev: Callable[[ast.AST], Any], hold: Callable[[Op, Any, Any], Any], both: Callable) -> Any:
    left, out = ev(node.left), None
    for op, comp in zip(node.ops, node.comparators, strict=True):
        right = ev(comp)
        term = hold(COMPARE[type(op)], left, right)
        out = term if out is None else both(out, term)
        left = right
    return out


def apply_numpy(node: ast.AST, ev: Callable[[ast.AST], Any]) -> Any:
    """The value of an operator or function node, given `ev` for its children. Raises
    TypeError for a node that is not one (a column, a parameter, a constant): that is
    the caller's to read."""
    if isinstance(node, ast.BinOp):
        return BINARY[type(node.op)].numpy(ev(node.left), ev(node.right))
    if isinstance(node, ast.UnaryOp):
        return UNARY[type(node.op)].numpy(ev(node.operand))
    if isinstance(node, ast.BoolOp):
        return BOOLEAN[type(node.op)].numpy(*[ev(v) for v in node.values])
    if isinstance(node, ast.Compare):
        return _chain(node, ev, lambda op, a, b: op.numpy(a, b), np.logical_and)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS:
        function = FUNCTIONS[node.func.id]
        return function.numpy(*[_blanks(ev(a)) if function.numbers else ev(a) for a in node.args])
    raise TypeError(f"{type(node).__name__} is not an operator or a function")


def _is_flag(node: ast.AST, column: Callable[[ast.AST], bool]) -> bool:
    """Whether an expression is true or false in Polars. `column` says it of one that is no operator or function."""
    if isinstance(node, ast.Compare | ast.BoolOp):
        return True
    if isinstance(node, ast.UnaryOp):
        return isinstance(node.op, ast.Not) or (isinstance(node.op, ast.UAdd) and _is_flag(node.operand, column))
    if isinstance(node, ast.BinOp):
        return False
    if isinstance(node, ast.Constant):
        return node.value is None or isinstance(node.value, bool)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS:
        if node.func.id == "where":
            return all(_is_flag(value, column) for value in node.args[1:])
        return node.func.id == "isnull"
    return column(node)


def apply_polars(
    node: ast.AST,
    ev: Callable[[ast.AST], pl.Expr],
    literal: Callable[[ast.AST], Any],
    flag: Callable[[ast.AST], bool] = lambda leaf: False,
) -> pl.Expr:
    """apply_numpy for Polars expressions. `literal` reads the list after in and not in, and `flag` says whether a
    column holds true and false."""

    def number(n: ast.AST, dtype: type[pl.DataType] = pl.Int64) -> pl.Expr:
        """n with 1 for true and 0 for false. Polars has no product, difference or minimum of two flags, and it adds
        them in a type with no number below 0."""
        return ev(n).cast(dtype) if _is_flag(n, flag) else ev(n)

    if isinstance(node, ast.BinOp):

        def operand(n: ast.AST) -> pl.Expr:  # Polars has no negative power of a whole number
            real = isinstance(node.op, ast.Pow) or isinstance(n, ast.Compare | ast.BoolOp)
            return number(n, pl.Float64 if real else pl.Int64)

        return BINARY[type(node.op)].polars(operand(node.left), operand(node.right))
    if isinstance(node, ast.UnaryOp):
        value = number(node.operand) if isinstance(node.op, ast.USub) else ev(node.operand)
        return UNARY[type(node.op)].polars(value)
    if isinstance(node, ast.BoolOp):
        return BOOLEAN[type(node.op)].polars(*[ev(v) for v in node.values])
    if isinstance(node, ast.Compare):

        def hold(op: Op, a: pl.Expr, b: Any) -> pl.Expr:
            return op.polars(a, b)

        def child(n: ast.AST) -> Any:
            return literal(n) if isinstance(n, ast.List) else ev(n)

        return _chain(node, child, hold, operator.and_)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS:
        function = FUNCTIONS[node.func.id]
        return function.polars(*[number(a) if function.numbers else ev(a) for a in node.args])
    raise TypeError(f"{type(node).__name__} is not an operator or a function")
