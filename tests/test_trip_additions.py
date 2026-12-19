"""Trip-model additions: indexed parameter lookup with memo, allow_stranded, dp. (detour second leg)."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

from choicegraph import DataError, SpecError
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.spec import parse_spec
from choicegraph.data import Skims


def _coefs(rows):
    return pl.DataFrame(rows, schema=["name", "index", "value"], orient="row")


# ---------------------------------------------------------------- parameter lookup
def _table_model(rows):
    spec = parse_spec(
        {
            "model": "t",
            "unit": "trips",
            "alternatives": ["a", "b"],
            "utilities": [
                "is_a * log(max(p.share['a', chooser.k1, chooser.k2], 1e-300))",
                "is_b * log(max(p.share['b', chooser.k1, chooser.k2], 1e-300))",
            ],
            "attributes": {"a": {"is_a": 1}, "b": {"is_b": 1}},
        }
    )
    return compile_model(spec, coefficients=_coefs(rows))


def test_parameter_lookup_most_specific_wins_and_is_memoised():
    m = _table_model(
        [
            ("share", "*", 0.5),
            ("share", "a/x/*", 0.2),
            ("share", "a/x/1", 0.9),
            ("share", "b/*/*", 0.3),
            ("share", "b/y/2", 0.1),
            ("other", "", 7.0),
        ]
    )
    assert m.parameter("share", ("a", "x", "1")) == 0.9  # exact
    assert m.parameter("share", ("a", "x", "2")) == 0.2  # wildcard on the last position
    assert m.parameter("share", ("b", "y", "2")) == 0.1
    assert m.parameter("share", ("b", "z", "9")) == 0.3
    assert m.parameter("share", ("a", "q", "3")) == 0.5  # lone '*' matches anything
    assert m.parameter("other") == 7.0
    for _ in range(2):  # memo returns the same values
        assert m.parameter("share", ("a", "x", "2")) == 0.2
        assert m.parameter("share", ("a", "x", "1")) == 0.9
    with pytest.raises(SpecError):
        m.parameter("missing", ("a",))


def test_probability_table_as_log_share_mnl():
    m = _table_model(
        [("share", "a/x/1", 0.25), ("share", "b/x/1", 0.75), ("share", "a/*/*", 1.0), ("share", "b/*/*", 0.0)]
    )
    trips = pl.DataFrame({"trip_id": [1, 2], "k1": ["x", "y"], "k2": [1, 1]})
    b = m.bind(DataContext(tables={"trips": trips}, ids={"trips": "trip_id"}, relations={}), trips)
    assert np.allclose(b.probabilities(), [[0.25, 0.75], [1.0, 0.0]])
    assert np.allclose(np.exp(b.logsums()), [1.0, 1.0])  # mass of the table row


# ---------------------------------------------------------------- allow_stranded
def test_allow_stranded_keeps_rows_without_alternatives():
    spec = parse_spec(
        {
            "model": "s",
            "unit": "trips",
            "alternatives": [5, 6, 7],
            "sets": {"h": [5, 6, 7]},
            "attributes": {"for a in h": {"minutes": "a"}},
            "utilities": ["p.b * minutes"],
            "availability": {"for a in h": "chooser.earliest <= a and a <= chooser.latest"},
        }
    )
    m = compile_model(spec, coefficients=_coefs([("b", "", 0.1)]))
    trips = pl.DataFrame({"trip_id": [1, 2], "earliest": [6, 99], "latest": [7, 7]})
    ctx = DataContext(tables={"trips": trips}, ids={"trips": "trip_id"}, relations={})
    with pytest.raises(DataError):
        m.bind(ctx, trips).probabilities()
    m.allow_stranded = True
    b = m.bind(ctx, trips)
    P = b.probabilities()
    e = np.exp([0.6, 0.7])
    assert np.allclose(P[0], [0, *(e / e.sum())])
    assert np.allclose(np.nan_to_num(P[1]), 0)
    with np.errstate(divide="ignore"):
        assert np.isneginf(b.logsums()[1])


# ---------------------------------------------------------------- dp
def _zone_ctx(trips):
    zones = pl.DataFrame({"zone_id": [0, 1, 2], "size": [1.0, 2.0, 3.0]})
    d = np.array([[0.5, 1.0, 2.0], [1.0, 0.5, 1.5], [2.0, 1.5, 0.5]])
    skims = Skims([0, 1, 2], {("DIST", "AM"): d, ("DIST", "PM"): 2 * d})
    return DataContext(
        tables={"trips": trips, "zones": zones},
        ids={"trips": "trip_id", "zones": "zone_id"},
        relations={},
        skims=skims,
        zones="zones",
    ), d


def test_dp_is_the_second_leg_of_a_detour():
    trips = pl.DataFrame({"trip_id": [1, 2], "origin": [0, 2], "primary": [1, 0], "per": ["AM", "PM"]})
    ctx, d = _zone_ctx(trips)
    spec = parse_spec(
        {
            "model": "stop",
            "unit": "trips",
            "alternatives_from": "zones",
            "alternatives": ["z"],
            "od": {"orig": "chooser.origin", "primary": "chooser.primary", "period": "chooser.per"},
            "utilities": ["p.b * (od.DIST + dp.DIST)", "log(alt.size)"],
        }
    )
    m = compile_model(spec, coefficients=_coefs([("b", "", -1.0)]))
    assert ctx.check(trips, spec.requires()) == []
    P = m.bind(ctx, trips).probabilities()
    f = np.array([1.0, 2.0])[:, None]
    o, p = np.array([0, 2]), np.array([1, 0])
    U = -f * (d[o, :] + d[:, p].T) + np.log([1.0, 2.0, 3.0])[None, :]
    E = np.exp(U)
    assert np.allclose(P, E / E.sum(axis=1, keepdims=True))


def test_dp_without_alternatives_from_uses_od_dest():
    trips = pl.DataFrame({"trip_id": [1], "origin": [0], "stop": [2], "primary": [1], "per": ["AM"]})
    ctx, d = _zone_ctx(trips)
    spec = parse_spec(
        {
            "model": "m",
            "unit": "trips",
            "alternatives": ["x", "y"],
            "od": {
                "orig": "chooser.origin",
                "dest": "chooser.stop",
                "primary": "chooser.primary",
                "period": "chooser.per",
            },
            "utilities": ["is_x * p.b * dp.DIST", "is_y * p.b * od.DIST"],
            "attributes": {"x": {"is_x": 1}, "y": {"is_y": 1}},
        }
    )
    m = compile_model(spec, coefficients=_coefs([("b", "", 1.0)]))
    U = m.bind(ctx, trips).utilities()
    assert np.allclose(U, [[d[2, 1], d[0, 2]]])
