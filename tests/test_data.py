"""Data layer (Polars): derived variables, schemas, ID lookups, memory-mapped skims."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

from choicegraph import Column, DataError, DerivedRegistry, Schema, Skims  # noqa: E402
from toy_data import build_context  # noqa: E402


def test_derived_inputs_are_read_from_the_expression():
    reg = DerivedRegistry()
    d = reg("households", "income_per_car", pl.col("income") / (pl.col("cars") + 1))
    assert sorted(d.inputs) == ["cars", "income"]


def test_derived_reports_missing_inputs():
    reg = DerivedRegistry()
    reg("households", "x", pl.col("not_there") * 2)
    with pytest.raises(DataError, match="not_there"):
        reg.apply({"households": pl.DataFrame({"hh_id": [1]})})


def test_derived_variables_can_build_on_each_other():
    reg = DerivedRegistry()
    reg("t", "a", pl.col("x") * 2)
    reg("t", "b", pl.col("a") + 1)
    out = reg.apply({"t": pl.DataFrame({"x": [1.0, 2.0]})})["t"]
    assert out["b"].to_list() == [3.0, 5.0]


def test_schema_checks_dtypes_ranges_nulls_and_ids():
    schema = Schema("hh", "hh_id", {"cars": Column("int", ge=0, le=6), "income": Column("float")})
    bad = pl.DataFrame({"hh_id": [1, 1, 2], "cars": [0, 9, None], "income": ["a", "b", "c"]})
    problems = " | ".join(schema.validate(bad))
    for expected in ("duplicates", "values above 6", "1 null values", "expected float"):
        assert expected in problems


def test_relations_resolve_through_id_columns_not_row_order():
    ctx = build_context(n_tours=50)
    shuffled = ctx.table("households").sample(fraction=1.0, shuffle=True, seed=1)
    ctx2 = ctx.with_table("households", shuffled)
    tours = ctx.table("tours")
    assert np.array_equal(ctx.related(tours, "hh", "cars"), ctx2.related(tours, "hh", "cars"))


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
        with pytest.raises(DataError, match="1 keys have no match in zones"):
            ctx.positions("zones", np.array([ids[0], missing]))
    twice = ctx.with_table("zones", pl.concat([zones, zones[:2]]))
    assert twice.positions("zones", ids[:3]).tolist() == [0, 1, 2]  # the first row of an id


def test_skims_round_trip_through_memory_mapped_files(tmp_path):
    ctx = build_context(n_tours=10)
    ctx.skims.save(tmp_path / "skims")
    opened = Skims.open(tmp_path / "skims")
    m = opened.matrix("car_time", "AM")
    assert isinstance(m, np.memmap) and not m.flags.writeable
    o, d = np.array([101, 105]), np.array([108, 101])
    assert np.allclose(opened.lookup("car_time", o, d, "AM"), ctx.skims.lookup("car_time", o, d, "AM"))
