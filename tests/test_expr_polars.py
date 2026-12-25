"""Filters written with `and`, `or` and `not` over 0/1 columns, which older polars refuses to combine."""

import ast

import polars as pl

from choicegraph.core.tables.expr import to_polars


def _filter(text: str, df: pl.DataFrame) -> list[int]:
    return df.filter(to_polars(ast.parse(text, mode="eval").body))["id"].to_list()


def test_and_or_not_treat_a_0_1_column_as_a_flag():
    df = pl.DataFrame({"id": [1, 2, 3, 4], "female": [1, 0, 1, 0], "partnered": [1, 1, 0, 0]})
    assert _filter("female and partnered == 1", df) == [1]
    assert _filter("female or partnered == 1", df) == [1, 2, 3]
    assert _filter("not female", df) == [2, 4]  # bitwise ~ would turn 0 and 1 into -1 and -2
