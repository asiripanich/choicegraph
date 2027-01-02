"""Filters written with `and`, `or` and `not` over 0/1 columns, which older polars refuses to combine."""

import ast

import polars as pl
import pytest

from choicegraph.core.tables.table_formulas import _lookup_table, parse, to_polars
from choicegraph.errors import SpecError


def _filter(text: str, df: pl.DataFrame) -> list[int]:
    return df.filter(to_polars(ast.parse(text, mode="eval").body))["id"].to_list()


def test_and_or_not_treat_a_0_1_column_as_a_flag():
    df = pl.DataFrame({"id": [1, 2, 3, 4], "female": [1, 0, 1, 0], "partnered": [1, 1, 0, 0]})
    assert _filter("female and partnered == 1", df) == [1]
    assert _filter("female or partnered == 1", df) == [1, 2, 3]
    assert _filter("not female", df) == [2, 4]  # bitwise ~ would turn 0 and 1 into -1 and -2


def test_a_function_given_a_wrong_number_of_values_is_refused():
    with pytest.raises(SpecError, match=r"adult: exp takes 1 value, not 2: 'exp\(age, age\)'"):
        parse("exp(age, age)", "adult")


def test_a_row_of_a_constants_table_is_found_by_a_whole_float():
    """1.0 is the row 1, also in a column that has a 1.5."""
    table = {"1": 10.0, "2": 20.0, "1.5": 15.0}
    df = pl.DataFrame({"k": [1.0, 2.0, 1.5, None]})
    look = _lookup_table("c.rate[k]", table)
    assert look(df["k"]).to_list()[:3] == [10.0, 20.0, 15.0]
