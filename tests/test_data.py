"""Data layer (Polars): ID lookups, relations, memory-mapped skims."""

import numpy as np
import polars as pl
import pytest


from choicegraph import DataError
from choicegraph.data import Skims
from toy_data import build_context


def test_relations_resolve_through_id_columns_not_row_order():
    ctx = build_context(n_tours=50)
    shuffled = ctx.table("households").sample(fraction=1.0, shuffle=True, seed=1)
    ctx2 = ctx.with_table("households", shuffled)
    tours = ctx.table("tours")
    assert np.array_equal(ctx.related(tours, "hh", "cars"), ctx2.related(tours, "hh", "cars"))


def test_whole_numbers_stay_whole_where_none_asked_for_is_empty():
    """A coefficient is looked up by them: b[3], not b[3.0]."""
    ctx = build_context(n_tours=50)
    tours = ctx.table("tours")
    one = ctx.related(tours, "person", "hh_id")[0]
    kind = pl.when(pl.col("hh_id") != one).then(3)
    ctx = ctx.with_table("households", ctx.table("households").with_columns(kind=kind.cast(pl.Int8)))
    kinds = ctx.related(tours, "hh", "kind")
    assert np.isnan(kinds[0]) and set(kinds[~np.isnan(kinds)]) == {3.0}
    whole = ctx.related(tours.filter(pl.Series(~np.isnan(kinds))), "hh", "kind")
    assert whole.dtype == np.int64 and set(whole) == {3}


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
    with pytest.raises(DataError, match=r"not in skim zone system: 990, 991, 992, 993, 994, \.\.\.$"):
        Skims([1, 2], {}).positions(np.arange(990, 999))
    with pytest.raises(DataError, match=r"skim 'dist' has no period 'None' \(has \['AM'\]\)"):
        Skims([1, 2], {("dist", "AM"): np.zeros((2, 2))}).matrix("dist", "None")
    twice = ctx.with_table("zones", pl.concat([zones, zones[:2]]))
    assert twice.positions("zones", ids[:3]).tolist() == [0, 1, 2]  # the first row of an id
