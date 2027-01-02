"""The one table of functions and operators (choicegraph/expressions.py): every entry gives
the same numbers in every evaluator.

An evaluator reads an expression tree and gives numbers: the NumPy engine (specs, and
joint constraints through the same `apply_numpy`), Polars (entity expressions), and the
scalar source the generated Numba kernels run. This runs each entry through each of them
on the same rows, edge cases included (zero, negative, infinite and NaN values), and
fails for an entry that has no case here, so a function added to the table comes with its
forms for every backend or the suite fails."""

import itertools
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from choicegraph.core.tables import table_formulas
from choicegraph.core.tables.constants import Constants
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.errors import SpecError
from choicegraph.expressions import BINARY, BOOLEAN, COMPARE, FUNCTIONS, NODES, OPERATIONS, UNARY
from choicegraph.spec import parse_spec
from kerneldata import A_Z, every_pair, named_context, named_model, numpy_logsums

pytestmark = pytest.mark.usefixtures("nan_is_compared")


@pytest.fixture(scope="module")
def ctx():
    return named_context()


NAN, INF = float("nan"), float("inf")
NUMBERS = [0.0, 1.0, -1.0, 2.5, 0.5, 3.0, -0.25, NAN, INF, -INF]
FLAGS = [False, True]

# each entry: how its expression reads over arguments {0}, {1}, {2}, and the kind of each
# argument ("n" a number, "f" a true or false value); arities below lists the counts tried
CASES: dict[str, tuple[str, str]] = {
    "log": ("log({0})", "n"),
    "exp": ("exp({0})", "n"),
    "abs": ("abs({0})", "n"),
    "sqrt": ("sqrt({0})", "n"),
    "sin": ("sin({0})", "n"),
    "cos": ("cos({0})", "n"),
    "log1p": ("log1p({0})", "n"),
    "isnull": ("isnull({0})", "n"),
    "min": ("min({0}, {1})", "nn"),
    "max": ("max({0}, {1})", "nn"),
    "clip": ("clip({0}, {1}, {2})", "nnn"),
    "where": ("where({0}, {1}, {2})", "fnn"),
    "boxcox": ("boxcox({0}, {1})", "nn"),
    "add": ("{0} + {1}", "nn"),
    "sub": ("{0} - {1}", "nn"),
    "mul": ("{0} * {1}", "nn"),
    "div": ("{0} / {1}", "nn"),
    "pow": ("{0} ** {1}", "nn"),
    "floordiv": ("{0} // {1}", "nn"),
    "mod": ("{0} % {1}", "nn"),
    "eq": ("{0} == {1}", "nn"),
    "ne": ("{0} != {1}", "nn"),
    "lt": ("{0} < {1}", "nn"),
    "le": ("{0} <= {1}", "nn"),
    "gt": ("{0} > {1}", "nn"),
    "ge": ("{0} >= {1}", "nn"),
    "neg": ("-{0}", "n"),
    "pos": ("+{0}", "n"),
    "not": ("not {0}", "f"),
    "and": ("{0} and {1}", "ff"),
    "or": ("{0} or {1}", "ff"),
}
LISTS = ("in", "not in")  # a value and a list, with tests of their own
# of text: what each gives for each of these codes, read as a number so that every evaluator can show it
CODES = ["5617", "3MS", "-9", "", None]
TEXT_CASES = {
    "left": ("to_number(left({0}, 2))", [56.0, None, -9.0, None, None]),
    "to_number": ("to_number({0})", [5617.0, None, -9.0, None, None]),
}
NAMES = "abc"
POLARS_NAN_OPS = {
    "eq",
    "ne",
    "lt",
    "le",
    "gt",
    "ge",
    "in",
    "not in",
}  # Polars sorts NaN as the largest value, and null is missing

# the NaN rows are for what NumPy and the kernels give; entity columns hold null for missing values
ONLY_NUMBERS = [x for x in NUMBERS if x == x]
FINITE = [x for x in NUMBERS if abs(x) < INF]  # floor division and remainder by an infinite number differ in Polars
POLARS_FINITE_OPS = {"floordiv", "mod"}


def rows(kinds: str, numbers=NUMBERS) -> pl.DataFrame:
    """Every combination of values for the arguments (a few fewer for three)."""
    pools = [numbers if k == "n" else FLAGS for k in kinds]
    if len(kinds) == 3:
        pools = [p if k == "f" else [0.0, 1.0, -1.0, 2.5, NAN, INF] for p, k in zip(pools, kinds)]
    combos = list(itertools.product(*pools))
    return pl.DataFrame({NAMES[i]: [c[i] for c in combos] for i in range(len(kinds))})


def test_isnull_of_a_column_that_holds_no_numbers():
    df = pl.DataFrame(
        {"text": ["a", None, "nan"], "flag": [True, None, False], "x": [1.0, None, NAN], "none": [None] * 3}
    )
    empty = {"text": [False, True, False], "flag": [False, True, False], "x": [False, True, True], "none": [True] * 3}
    df = df.with_columns(kind=df["text"].cast(pl.Enum(["a", "nan"])))
    for name, want in {**empty, "kind": empty["text"]}.items():
        got = df.select(table_formulas.to_polars(table_formulas.parse(f"isnull({name})"), None, df.schema)).to_series()
        assert got.to_list() == want, name


def expression(template: str, n: int) -> str:
    return template.format(*NAMES[:n])


def reference(op, df: pl.DataFrame) -> np.ndarray:
    """The registry's NumPy form on the rows, as numbers."""
    with np.errstate(all="ignore"):
        got = op.numpy(*[df[c].to_numpy() for c in df.columns])
    return np.asarray(got, dtype=float)


def same(got, want, what: str, rtol=1e-12):
    got, want = np.asarray(got, dtype=float), np.asarray(want, dtype=float)
    np.testing.assert_allclose(got, want, rtol=rtol, atol=0, equal_nan=True, err_msg=what)


# ---------------------------------------------------------------- the table itself
def test_every_entry_has_a_case():
    others = {*LISTS, *TEXT_CASES}
    assert set(OPERATIONS) - others == set(CASES), "add a case for a new function or operator"
    assert others <= set(OPERATIONS)
    assert all(op.takes(len(CASES[name][1])) for name, op in OPERATIONS.items() if name in CASES)


def test_names_are_unique_and_match_their_node_types():
    assert len(OPERATIONS) == len(FUNCTIONS) + len(NODES)
    assert {t.__name__ for t in BINARY} == {"Add", "Sub", "Mult", "Div", "Pow", "FloorDiv", "Mod"}
    assert {t.__name__ for t in COMPARE} >= {"Eq", "NotEq", "Lt", "LtE", "Gt", "GtE", "In", "NotIn"}
    assert {t.__name__ for t in UNARY} == {"USub", "UAdd", "Not"} and {t.__name__ for t in BOOLEAN} == {"And", "Or"}


def test_what_a_source_reads_twice_is_found_from_it():
    assert FUNCTIONS["min"].reads_twice == (0, 1)  # both sides appear twice in its source
    assert FUNCTIONS["boxcox"].reads_twice == (0, 1)
    assert FUNCTIONS["where"].reads_twice == ()
    assert OPERATIONS["add"].reads_twice == ()


# ---------------------------------------------------------------- the scalar source
def scalar_value(op, args: list[float]) -> float:
    """Evaluate the kernel source of an operation on one set of numbers, as float64."""
    sources = [
        "np.nan" if a != a else f"np.float64({'np.inf' if a == INF else '-np.inf' if a == -INF else repr(a)})"
        for a in args
    ]
    with np.errstate(all="ignore"):
        return float(eval(op.scalar(sources), {"np": np}))  # our own templates


def with_scalar_rows(name: str, df: pl.DataFrame) -> pl.Series:
    """The rows to compare: numpy's array power of -inf to a fraction is inf, its scalar power nan."""
    return df["a"] != -INF if name in ("pow", "boxcox") else pl.repeat(True, df.height, eager=True)


def test_the_scalar_source_gives_numpys_numbers():
    for name, op in OPERATIONS.items():
        if op.scalar is not None:
            df = rows(CASES[name][1])
            df = df.filter(with_scalar_rows(name, df))
            got = [scalar_value(op, [float(v) for v in r]) for r in df.iter_rows()]
            same(got, reference(op, df), name)


def test_operations_on_any_number_of_values_reduce_left_to_right():
    for name in ("min", "max"):
        op = OPERATIONS[name]
        for args in itertools.product([0.0, 1.0, NAN, -1.0], repeat=3):
            got = float(op.numpy(*args))
            assert got == pytest.approx(float(op.numpy(op.numpy(*args[:2]), args[2])), nan_ok=True), (name, args)
            left = scalar_value(op, [scalar_value(op, list(args[:2])), args[2]])
            assert left == pytest.approx(got, nan_ok=True), (name, args)
    for args in itertools.product(FLAGS, repeat=3):
        assert bool(OPERATIONS["and"].numpy(*args)) == all(args) and bool(OPERATIONS["or"].numpy(*args)) == any(args)


# ---------------------------------------------------------------- Polars
def test_polars_gives_numpys_numbers():
    for name, (template, kinds) in CASES.items():
        df = rows(kinds, FINITE if name in POLARS_FINITE_OPS else ONLY_NUMBERS if name in POLARS_NAN_OPS else NUMBERS)
        got = df.select(
            table_formulas.to_polars(table_formulas.parse(expression(template, len(kinds)), name)).alias("v")
        )["v"]
        same(got.cast(pl.Float64).fill_null(float("nan")).to_numpy(), reference(OPERATIONS[name], df), name)


def test_a_missing_value_stays_missing_in_min_max_and_clip():
    """As NumPy's NaN does: a blank must not become the bound, which would hide it from the check for blank utilities."""
    df = pl.DataFrame({"a": [None, 3.0, None], "b": [2.0, None, None], "n": pl.Series([None, 5, 1], dtype=pl.Int64)})
    for text, want in (
        ("min(a, b)", [None, None, None]),
        ("max(1, a, b)", [None, None, None]),
        ("clip(a, 0, b)", [None, None, None]),
        ("min(n, a)", [None, 3, None]),
        ("clip(n, 2, 4)", [None, 4, 2]),
        ("max(a, 1)", [None, 3, None]),
    ):
        assert df.select(table_formulas.to_polars(table_formulas.parse(text, "t")).alias("v"))["v"].to_list() == want, (
            text
        )


def test_no_number_is_not_more_than_one_in_polars():
    """Polars takes a NaN to be more than any number, and pandas to be more than none."""
    df = pl.DataFrame({"a": [0, 4, 5], "b": [0, 0, 2], "c": [-1.0, 0.25, 4.0]})
    for text, want in (
        ("a / b > 1", [None, True, True]),
        ("a // b", [None, None, 2]),
        ("log(c) > 1", [None, False, True]),
        ("sqrt(c) > 1", [None, False, True]),
    ):
        assert df.select(table_formulas.to_polars(table_formulas.parse(text, "t")).alias("v"))["v"].to_list() == want, (
            text
        )


def test_a_product_of_whole_numbers_does_not_wrap_at_32_bits():
    df = pl.DataFrame({"a": [1.0]})
    for text in ("60 * 60 * 24 * 30000 * a", "c.feet * c.feet * 100 * a"):
        tree = table_formulas.to_polars(table_formulas.parse(text, "t"), constants=Constants({"feet": 5280}, {}))
        got = df.select(tree.alias("v"))["v"][0]
        assert got == eval(text, {"a": 1, "c": SimpleNamespace(feet=5280)})  # our own text


OF_NUMBERS = [name for name, (_, kinds) in CASES.items() if set(kinds) == {"n"}]  # which count a flag as 1 or 0


def test_a_flag_counts_as_1_or_0_in_every_evaluator(ctx, plain_logsums):
    for name in OF_NUMBERS:
        template, kinds = CASES[name]
        df = rows("f" * len(kinds))
        if name in POLARS_FINITE_OPS:  # whole numbers divided by 0 are missing in Polars, not infinite
            df = df.filter(pl.col("b"))
        want = reference(OPERATIONS[name], df.cast(pl.Float64))
        tree = table_formulas.parse(expression(template, len(kinds)), name)
        got = df.select(table_formulas.to_polars(tree, None, df.schema).alias("v"))["v"]
        same(got.cast(pl.Float64).to_numpy(), want, name)
        text = template.format(*[f"chooser.{c}" for c in df.columns])
        same(bind(text, df).utilities()[:, 0], want, name)
        for args in kernel_arguments("f" * len(kinds)):
            text = template.format(*args)
            same(*kernel_and_numpy(ctx, f"is_a * p.b * ({text})"), text)


def test_a_blank_flag_is_a_blank_number_in_the_engine():
    for name in OF_NUMBERS:
        template, kinds = CASES[name]
        values = list(itertools.product([True, False, None], repeat=len(kinds)))
        df = pl.DataFrame(values, list(NAMES[: len(kinds)]), orient="row")
        text = template.format(*[f"chooser.{c}" for c in df.columns])
        # flags, blanks and a number in one column
        either = template.format(*[f"where(isnull(chooser.a), chooser.{c}, 0)" for c in df.columns])
        for t in (text, either):
            same(bind(t, df).utilities()[:, 0], bind(t, df.cast(pl.Float64)).utilities()[:, 0], t)


def test_two_blanks_of_text_are_not_equal_as_two_blank_numbers_are_not():
    codes = [("x", "x"), ("x", "y"), ("x", None), (None, "x"), (None, None)]
    df = pl.DataFrame(codes, ["a", "b"], orient="row")
    for text, want in (
        ("chooser.a == chooser.b", [1, 0, 0, 0, 0]),
        ("chooser.a != chooser.b", [0, 1, 1, 1, 1]),
        ("chooser.a == 'x'", [1, 1, 1, 0, 0]),
        ("chooser.a == None", [0, 0, 0, 1, 1]),  # written out, it asks for the blanks
    ):
        assert bind(text, df).utilities()[:, 0].tolist() == want, text


@pytest.mark.parametrize("rows", [slice(None), slice(3, None)])  # the last two have no text in a
def test_the_first_letters_of_a_blank_are_a_blank(rows):
    codes = [("56", "561"), ("57", "561"), ("56", None), (None, "561"), (None, None)]
    df = pl.DataFrame(codes, {"a": pl.String, "b": pl.String}, orient="row")[rows]
    for text, want in (
        ("left({a}, 2) == left({b}, 2)", [1, 0, 0, 0, 0]),
        ("left({a}, 2) != left({b}, 2)", [0, 1, 1, 1, 1]),
        ("left({a}, 2) == ''", [0, 0, 0, 0, 0]),
        ("isnull(left({a}, 2))", [0, 0, 0, 1, 1]),
        ("left({a}, 2) < '57'", [1, 0, 1, 0, 0]),
        ("'57' <= {a}", [0, 1, 0, 0, 0]),  # text has an order, and a blank has none
    ):
        assert bind(text.format(a="chooser.a", b="chooser.b"), df).utilities()[:, 0].tolist() == want[rows], text
        polars = table_formulas.to_polars(table_formulas.parse(text.format(a="a", b="b"), "t")).fill_null("!=" in text)
        assert df.select(polars.cast(pl.Int64).alias("v"))["v"].to_list() == want[rows], text


def test_flags_in_a_formula_are_whole_numbers():
    """Polars adds two flags in a type with no number below 0, and has no product, difference or minimum of them."""
    df = pl.DataFrame({"a": [True, False, False], "b": [True, True, False], "c": [False, True, True], "n": [3, -1, 0]})
    df = df.with_columns(pl.col("a").alias("home.open"), pl.col("b").alias("any(members, worker)"))
    for text, want in (
        ("a + b - c", [2, 0, -1]),
        ("a + b - c < 0", [False, False, True]),
        ("-(a + b)", [-2, -1, 0]),
        ("a * b", [1, 0, 0]),
        ("a * (not b)", [0, 0, 0]),
        ("isnull(n) + isnull(a) - b", [-1, -1, 0]),
        ("where(a, b, c) - c", [1, 0, 0]),
        ("where(b, c, None) * b", [0, 1, None]),
        ("home.open * any(members, worker) - c", [1, -1, -1]),
        ("a - True", [0, -1, -1]),
        ("min(max(n > 0, 0), 1)", [1, 0, 0]),
        ("-(n > 0)", [-1, 0, 0]),
        ("abs(+a)", [1, 0, 0]),
        ("a ** n", [1, INF, 1]),
        ("where((n > -1) * (b < c), 10, 20)", [20, 20, 10]),  # a number as the condition, as ARC writes
    ):
        got = df.select(table_formulas.to_polars(table_formulas.parse(text, "t"), None, df.schema).alias("v"))["v"]
        assert got.to_list() == want, text
    tree = table_formulas.parse("a + b - c", "t")
    assert df.select(table_formulas.to_polars(tree, None, df.schema).alias("v")).schema["v"] == pl.Int64


def test_in_is_a_list_of_equals_for_any_column_of_numbers_or_flags():
    big = 2**60 + 1  # a real number cannot tell it from 2**60
    df = pl.DataFrame({"n": [1, 2, big, None], "x": [1.0, 2.5, NAN, None], "f": [True, False, True, None]})
    for text, want in (
        ("{x} in [1, 2]", [True, False, False]),
        ("{x} in [1, 2.5]", [True, True, False]),
        ("{x} not in [1, 2]", [False, True, True]),
        ("{n} in [1.0, 2.5]", [True, False, False]),
        (f"{{n}} in [2, {big}]", [False, True, True]),
        (f"{{n}} in [2, {big - 1}]", [False, True, False]),
        (f"{{n}} not in [{big}]", [True, True, False]),
        (f"{{x}} in [1, {2**53}]", [True, False, False]),
        ("{n} in [True, 2]", [True, True, False]),
        ("{f} in [1]", [True, False, True]),
        ("{f} in [True]", [True, False, True]),
        ("({n} > 1) in [0]", [True, False, False]),
    ):
        tree = table_formulas.parse(text.format(n="n", x="x", f="f"), "t")
        got = df.select(table_formulas.to_polars(tree, None, df.schema).alias("v"))["v"]
        assert got.to_list() == [*want, None], text
        engine = bind(text.format(n="chooser.n", x="chooser.x", f="chooser.f"), df.head(3)).utilities()[:, 0]
        assert engine.tolist() == want, text


def test_numbers_are_not_looked_for_in_a_column_of_text():
    df = pl.DataFrame({"code": ["1", "2"]})
    for text in ("code in [1, 2]", f"code not in [1, {2**53}]"):
        with pytest.raises(pl.exceptions.PolarsError, match="^'is_in' cannot check for .*String"):
            df.select(table_formulas.to_polars(table_formulas.parse(text, "t"), None, df.schema))


def test_min_and_max_take_any_number_of_values_in_polars():
    df = pl.DataFrame({"a": [3.0, 1.0], "b": [2.0, 5.0], "c": [4.0, 0.0]})
    got = df.select(
        table_formulas.to_polars(table_formulas.parse("min(a, b, c)", "t")).alias("lo"),
        table_formulas.to_polars(table_formulas.parse("max(a, b, c)", "t")).alias("hi"),
    )
    assert got["lo"].to_list() == [2.0, 0.0] and got["hi"].to_list() == [4.0, 5.0]


# ---------------------------------------------------------------- the NumPy engine
def bind(text: str, df: pl.DataFrame):
    table = df.with_columns(id=pl.int_range(1, df.height + 1))
    ctx = DataContext({"rows": table}, {"rows": "id"}, {}, None, None)
    spec = parse_spec(
        {
            "model": "m",
            "unit": "rows",
            "alternatives": ["x", "y"],
            "utilities": [f"p.one * ({text})"],
        }
    )
    model = compile_model(spec, {"one": 1.0})
    model.allow_stranded = True  # a value of -inf is compared too
    return model.bind(ctx)


def test_the_engine_gives_the_registrys_numbers():
    for name, (template, kinds) in CASES.items():
        df = rows(kinds)
        text = template.format(*[f"chooser.{c}" for c in NAMES[: len(kinds)]])
        with np.errstate(all="ignore"):
            got = bind(text, df).utilities()[:, 0]
        # p.one * -inf is -inf too, and the engine turns nothing else; a chooser of NaN stays NaN
        same(got, reference(OPERATIONS[name], df), name)


def test_a_zero_divisor_gives_the_numbers_pandas_gives_without_a_warning(recwarn):
    # MTC's non-mandatory scheduling divides by the periods left, which is 0 for an alternative that fills them
    got = {n: OPERATIONS[n].numpy(np.array([1.0, -2.0, 0.0, True]), np.zeros(4)) for n in ("div", "floordiv", "mod")}
    assert not [w for w in recwarn if issubclass(w.category, RuntimeWarning)]
    assert got["div"][[0, 1, 3]].tolist() == [INF, -INF, INF] and np.isnan(got["div"][2])


def test_a_function_of_text_gives_the_same_in_polars_and_the_engine():
    for name, (template, whole) in TEXT_CASES.items():
        for step in (1, -1):  # backwards the first cell is empty
            want, df = whole[::step], pl.DataFrame({"a": CODES[::step]})
            polars = df.select(table_formulas.to_polars(table_formulas.parse(template.format("a"), name)).alias("v"))[
                "v"
            ]
            assert polars.to_list() == want, (name, step)
            got = bind(template.format("chooser.a"), df).utilities()[:, 0]
            same(got, [NAN if v is None else v for v in want], name)


def test_the_first_letters_of_a_code_compare_with_text():
    df = pl.DataFrame({"a": CODES})
    text = "left({0}, 2) == '3M' or left({0}, 1) == '5'"
    assert df.select(table_formulas.to_polars(table_formulas.parse(text.format("a"), "t")).fill_null(False).alias("v"))[
        "v"
    ].to_list() == [
        True,
        True,
        False,
        False,
        False,
    ]
    assert bind(text.format("chooser.a"), df).utilities()[:, 0].tolist() == [1, 1, 0, 0, 0]


def test_a_function_of_text_reads_the_choosers_and_the_rows_that_they_choose_among():
    persons = pl.DataFrame({"id": [1, 2, 3], "job": [None, "56a", "9"]})
    zones = pl.DataFrame({"id": [7, 8], "x": [1.0, 2.0], "code": ["5", "9z"]})
    ctx = DataContext({"persons": persons, "zones": zones}, {"persons": "id", "zones": "id"})
    for text, want in (
        ("(left(chooser.job, 2) == '56') * dest.x", [[0, 0], [1, 2], [0, 0]]),
        ("(to_number(left(chooser.job, 2)) > 9) * dest.x", [[0, 0], [1, 2], [0, 0]]),
        ("(to_number(chooser.job) == 9) * dest.x", [[0, 0], [0, 0], [1, 2]]),
        ("left(dest.code, 1) == left(chooser.job, 1)", [[0, 0], [1, 0], [0, 1]]),
        ("isnull(to_number(dest.code))", [[0, 1], [0, 1], [0, 1]]),
    ):
        m = {"model": "m", "unit": "persons", "alternatives_from": "zones", "alternatives": ["zone"]}
        got = compile_model(parse_spec({**m, "utilities": [text]}), {}).bind(ctx).utilities()
        assert got.tolist() == want, text


# ---------------------------------------------------------------- the generated kernels
POOL = ["chooser.x", "od.asym / 10 - 1", "do.asym / 20", "2", "-0.5", "dest.is_cbd"]
FLAG_POOL = ["(chooser.x > 0)", "(od.asym > do.asym)", "(dest.is_cbd == 1)"]


def kernel_arguments(kinds: str) -> list[list[str]]:
    pools = [POOL if k == "n" else FLAG_POOL for k in kinds]
    combos = list(itertools.product(*pools))
    return [list(c) for c in combos[:: len(combos) // 5 + 1]]


def kernel_and_numpy(ctx, utility: str) -> tuple[np.ndarray, np.ndarray]:
    """The logsums of a model with this utility for one of its two alternatives, by the kernel and by NumPy."""
    tours = ctx.table("tours")[:30]
    zone_ids, row, zone = every_pair(ctx, tours.height)
    m = named_model([utility, "is_z * p.b * do.dist"], **A_Z)
    with np.errstate(all="ignore"):
        got = m.kernel_logsums(ctx, tours, row, zone_ids, zone)
        assert got is not None, f"no kernel form: {utility}"
        return got, numpy_logsums(m, ctx, tours, zone_ids, row, zone)


def test_the_kernel_reads_each_entry_as_the_engine_does(ctx, plain_logsums):
    for name, op in OPERATIONS.items():
        if op.scalar is not None or op.lower is not None:
            template, kinds = CASES[name]
            for args in kernel_arguments(kinds):
                text = template.format(*args)
                same(*kernel_and_numpy(ctx, f"is_a * p.b * ({text})"), text)


def test_the_kernel_reads_the_list_after_in(ctx, plain_logsums):
    for name in LISTS:
        same(*kernel_and_numpy(ctx, f"is_a * p.b * od.dist * (dest.is_cbd {name} [0, 2])"), name)


def test_entity_expressions_and_specs_allow_the_same_functions():
    from choicegraph.spec_expressions import FUNCTIONS as SPEC_FUNCTIONS

    assert SPEC_FUNCTIONS == set(FUNCTIONS) == table_formulas._FUNCS - {"skim"}
    with pytest.raises(SpecError, match="unknown function"):
        table_formulas.parse("clamp(a, 0, 1)", "t")
    with pytest.raises(SpecError, match="unknown function"):
        parse_spec({"model": "m", "unit": "rows", "alternatives": ["x", "y"], "utilities": ["clamp(chooser.a, 0, 1)"]})


def test_numba_compiles_the_scalar_source_to_numpys_numbers():
    """The source through Numba, as the kernels run it (error_model numpy, so no exceptions): one function
    for all entries that take the same arguments."""
    import numba

    names = [n for n, op in OPERATIONS.items() if op.scalar is not None]
    for kinds in sorted({CASES[n][1] for n in names}):
        mine, args = [n for n in names if CASES[n][1] == kinds], NAMES[: len(kinds)]
        values = "".join(f"{OPERATIONS[n].scalar(list(args))}, " for n in mine)
        scope: dict = {"np": np}
        exec(f"def f({', '.join(args)}):\n    return ({values})\n", scope)  # our own templates
        f, df = numba.njit(error_model="numpy")(scope["f"]), rows(kinds)
        found = zip(*[f(*[float(v) for v in r]) for r in df.iter_rows()], strict=True)
        for name, got in zip(mine, found, strict=True):
            keep = with_scalar_rows(name, df)
            same(np.asarray(got, dtype=float)[keep.to_numpy()], reference(OPERATIONS[name], df.filter(keep)), name)


# ---------------------------------------------------------------- columns that are not float64
def test_whole_numbers_and_flags_count_as_numbers():
    """A column of whole numbers or flags gives what its values give as float64, which is what a kernel reads."""
    for name in OF_NUMBERS:
        for values in ([0, 1, 2, -3, 4_000_000_000_000_000_000], FLAGS):
            df = rows(CASES[name][1], values)
            same(reference(OPERATIONS[name], df), reference(OPERATIONS[name], df.cast(pl.Float64)), name)
