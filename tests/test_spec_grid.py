"""alternatives_from: {grid: ...}: a spec builds its own alternatives table."""

import numpy as np
import polars as pl
import pytest

from choicegraph import SpecError
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.spec import parse_spec


def spec(alts_from, utility="p.b_dur * alt.duration"):
    return {
        "model": "schedule",
        "unit": "tours",
        "alternatives": ["tdd"],
        "alternatives_from": alts_from,
        "utilities": [utility],
    }


GRID = {"grid": {"start": "5..23", "end": "start..23"}, "columns": {"duration": "end - start"}}


def test_grid_matches_activitysim_tdd_table():
    m = parse_spec(spec(GRID))
    t = m.alternatives_table
    assert m.alternatives_from == "tdd"
    assert t.columns == ["tdd", "start", "end", "duration"]
    assert t.height == 190  # MTC's departure-duration alternatives
    assert t["tdd"].to_list() == list(range(190))
    assert t.row(0) == (0, 5, 5, 0) and t.row(1) == (1, 5, 6, 1) and t.row(189) == (189, 23, 23, 0)
    assert (t["end"] >= t["start"]).all()


def test_lists_and_number_ends():
    t = parse_spec(spec({"grid": {"period": ["am", "pm"], "stops": "0..2"}}, "p.b * alt.stops")).alternatives_table
    assert t.height == 6 and t["period"].to_list() == ["am"] * 3 + ["pm"] * 3


def test_the_true_and_false_columns_of_a_grid_count_as_1_and_0():
    columns = {"early": "start < 7", "late": "start > 6", "gap": "late - (early + late)"}
    t = parse_spec(spec({"grid": {"start": "5..8"}, "columns": columns}, "p.b * alt.gap")).alternatives_table
    assert t["gap"].to_list() == [-1, -1, 0, 0]


def test_every_row_of_a_grid_decides_the_type_of_its_columns():
    t = parse_spec(spec({"grid": {"stops": [*range(1, 121), 1.5]}}, "p.b * alt.stops")).alternatives_table
    assert t["stops"].dtype == pl.Float64 and t["stops"][-1] == 1.5


@pytest.mark.parametrize(
    "bad, msg",
    [
        ({"grid": {"end": "start..23"}}, "not an earlier grid column"),
        ({"grid": {"start": "5-23"}}, "range like 5..23"),
        ({"grid": {"tdd": "1..3"}}, "id column"),
        ({"grid": {"start": "1..3"}, "columns": {"d": "end - start"}}, "not grid columns"),
        ({"rows": {"start": "1..3"}}, "unknown keys"),
    ],
)
def test_grid_errors(bad, msg):
    with pytest.raises(SpecError, match=msg):
        parse_spec(spec(bad))


def test_model_reads_alt_columns_from_its_grid():
    m = compile_model(
        parse_spec(spec({"grid": {"start": "8..9", "end": "start..10"}, "columns": {"duration": "end - start"}})),
        coefficients={"b_dur": 1.0},
    )
    tours = pl.DataFrame({"tour_id": [1, 2]})
    ctx = DataContext({"tours": tours}, {"tours": "tour_id"})
    P = m.bind(ctx, tours).probabilities()
    dur = np.array([0, 1, 2, 0, 1])  # (8,8) (8,9) (8,10) (9,9) (9,10)
    expect = np.exp(dur) / np.exp(dur).sum()
    assert np.allclose(P, expect[None, :])
