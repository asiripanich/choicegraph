"""Data layer (Polars): ID lookups, relations, memory-mapped skims."""

import numpy as np
import polars as pl
import pytest

from choicegraph import DataError
from choicegraph.data import RowIndex, Skims
from toy_data import build_context


def test_relations_resolve_through_id_columns_not_row_order():
    ctx = build_context(n_tours=50)
    shuffled = ctx.table("households").sample(fraction=1.0, shuffle=True, seed=1)
    ctx2 = ctx.with_table("households", shuffled)
    tours = ctx.table("tours")
    assert np.array_equal(ctx.related(tours, "hh", "cars"), ctx2.related(tours, "hh", "cars"))


@pytest.mark.parametrize(
    "ids",
    [
        [3, 1, 2, 7, 1],  # near each other: read off an array
        [3, 1, 10**9, 7, 1],  # far apart: searched for
        [3, 1, -2, 7, 1],
        np.array([3, 1, 2, 7, 1], np.uint8),
        [3.0, 1.0, 2.5, 7.0, 1.0],
        ["c", "a", "b", "g", "a"],
    ],
)
def test_a_row_index_finds_the_first_row_of_an_id_or_minus_one(ids):
    index = RowIndex(ids)
    ids = np.asarray(ids)
    assert index.find(ids).tolist() == [0, 1, 2, 3, 1]
    assert index.find(ids[:4].reshape(2, 2)).tolist() == [[0, 1], [2, 3]]
    assert index.find([]).tolist() == [] and index.find(ids[3]) == 3
    if ids.dtype.kind == "U":
        assert index.find(["g", "h", ""]).tolist() == [3, -1, -1]
    else:
        assert index.find([7, 8, -1, 10**12]).tolist() == [3, -1, -1, -1]
        assert index.find([7.0, 3.5, np.nan]).tolist() == [3, -1, -1]  # a column with gaps is one of floats
    assert RowIndex(ids[:0]).find(ids[:2]).tolist() == [-1, -1]


def test_positions_are_the_rows_of_the_ids_whatever_their_type():
    ctx = build_context(n_tours=10)
    zones = ctx.table("zones")
    ids = zones["zone_id"].to_numpy()
    asked = ids[[3, 0, 3, 7]]
    for table in (zones, zones.with_columns(pl.col("zone_id").cast(pl.String))):  # small whole numbers, or not
        c = ctx.with_table("zones", table)
        keys = asked if table is zones else asked.astype(str)
        assert c.positions("zones", keys).tolist() == [3, 0, 3, 7]
        assert c.positions("zones", keys.reshape(2, 2)).tolist() == [[3, 0], [3, 7]]
    for missing in (ids.max() + 1, -1, 10**12):
        with pytest.raises(DataError, match=f"1 keys have no match in zones: {missing}$"):
            ctx.positions("zones", np.array([ids[0], missing]))
    with pytest.raises(DataError, match="3 keys have no match in zones: empty, 990$"):
        ctx.positions("zones", np.array([ids[0], np.nan, 990, np.nan]))
    with pytest.raises(DataError, match=r"skim 'dist' has no period 'None' \(has \['AM'\]\)"):
        Skims([1, 2], {("dist", "AM"): np.zeros((2, 2))}).matrix("dist", "None")
    twice = ctx.with_table("zones", pl.concat([zones, zones[:2]]))
    assert twice.positions("zones", ids[:3]).tolist() == [0, 1, 2]  # the first row of an id
